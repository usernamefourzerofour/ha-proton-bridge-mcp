// SPDX-License-Identifier: GPL-3.0-only
// The management bearer cannot redeem setup grants or read mail passwords.
package cli

import (
	"context"
	"crypto/sha256"
	"crypto/subtle"
	"crypto/tls"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"strings"
	"sync"
	"time"

	"github.com/ProtonMail/proton-bridge/v3/internal/bridge"
	"github.com/ProtonMail/proton-bridge/v3/internal/events"
)

type haResult map[string]any

func (f *frontendCLI) setupHA() {
	const dir = "/data/.ha-control/"
	pair, err := tls.LoadX509KeyPair(dir+"cert.pem", dir+"key.pem")
	if err != nil {
		log.Error("HA management certificate unavailable")
		return
	}
	key, err := os.ReadFile(dir + "token")
	token := strings.TrimSpace(string(key))
	if err != nil || len(token) != 64 {
		log.Error("HA management key unavailable")
		return
	}
	var codes setupCodes
	pairing := fmt.Sprintf("%x.%s", sha256.Sum256(pair.Certificate[0]), token)
	var mu sync.Mutex
	check := haResult{"status": "idle"}
	var last time.Time
	handler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		if r.URL.Path == "/redeem" {
			// Separate, single-use authorization. The regular management token is never enough.
			secret, found := strings.CutPrefix(r.Header.Get("Authorization"), "Setup ")
			if r.Method != "POST" || !found || len(secret) != 64 {
				w.WriteHeader(403)
				return
			}
			grant, ok := codes.redeem(secret)
			if !ok {
				w.WriteHeader(403)
				return
			}
			user, err := f.bridge.GetUserInfo(grant.account)
			pin := f.mailPin()
			if err != nil || user.State != bridge.Connected || !setupAddress(user, grant.address) || pin == "" {
				w.WriteHeader(409)
				return
			}
			out := haResult{"username": grant.address, "password": string(user.BridgePass), "certificate_sha256": pin}
			if grant.management {
				out["management_pairing"] = pairing
			}
			w.Header().Set("Content-Type", "application/json")
			_ = json.NewEncoder(w).Encode(out)
			return
		}
		if r.Method != "POST" || subtle.ConstantTimeCompare([]byte(r.Header.Get("Authorization")), []byte("Bearer "+token)) != 1 {
			w.WriteHeader(http.StatusForbidden)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		out := haResult{}
		switch r.URL.Path {
		case "/version":
			out["version"] = fmt.Sprint(f.bridge.GetCurrentVersion())
		case "/accounts":
			accounts := []haResult{}
			for _, id := range f.bridge.GetUserIDs() {
				user, err := f.bridge.GetUserInfo(id)
				if err != nil {
					w.WriteHeader(503)
					return
				}
				state := "unknown"
				switch user.State {
				case bridge.Connected:
					state = "connected"
				case bridge.SignedOut:
					state = "signed_out"
				case bridge.Locked:
					state = "locked"
				}
				accounts = append(accounts, haResult{"account": user.Username, "state": state, "address_mode": fmt.Sprint(user.AddressMode)})
			}
			out["accounts"] = accounts
		case "/all-mail", "/all-mail/show", "/all-mail/hide":
			if r.URL.Path != "/all-mail" {
				visible := r.URL.Path == "/all-mail/show"
				if f.bridge.GetShowAllMail() != visible {
					if err := f.bridge.SetShowAllMail(visible); err != nil {
						w.WriteHeader(503)
						return
					}
				}
			}
			out["visible"] = f.bridge.GetShowAllMail()
		case "/updates":
			ch, done := f.bridge.GetEvents(events.UpdateAvailable{}, events.UpdateNotAvailable{})
			defer done()
			f.bridge.CheckForUpdates()
			select {
			case ev := <-ch:
				switch e := ev.(type) {
				case events.UpdateAvailable:
					out = haResult{"available": true, "latest": fmt.Sprint(e.GetLatestVersion())}
				case events.UpdateNotAvailable:
					out["available"] = false
				default:
					w.WriteHeader(503)
					return
				}
			case <-time.After(18 * time.Second):
				w.WriteHeader(504)
				return
			case <-r.Context().Done():
				return
			}
		case "/check", "/check/flags", "/check/status":
			mu.Lock()
			if r.URL.Path != "/check/status" && check["status"] != "running" && time.Since(last) > time.Minute {
				flags := r.URL.Path == "/check/flags"
				check = haResult{"status": "running", "flags": flags}
				last = time.Now()
				go func() {
					result := haResult{"status": "failed", "flags": flags}
					defer func() {
						if recover() != nil {
							result = haResult{"status": "failed"}
						}
						mu.Lock()
						check = result
						mu.Unlock()
					}()
					ctx, cancel := context.WithTimeout(context.Background(), 30*time.Minute)
					defer cancel()
					state, err := f.bridge.CheckClientState(ctx, flags, func(string) {})
					if err == nil {
						result = haResult{"status": "complete", "flags": flags, "missing_entries": len(state.MissingMessages)}
					}
				}()
			}
			out = check
			mu.Unlock()
		default:
			w.WriteHeader(404)
			return
		}
		_ = json.NewEncoder(w).Encode(out)
	})
	f.startPanel(handler, token, pairing, &codes)
	server := &http.Server{Addr: ":9443", Handler: handler, ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second, WriteTimeout: 25 * time.Second, IdleTimeout: 30 * time.Second, MaxHeaderBytes: 8192, TLSConfig: &tls.Config{Certificates: []tls.Certificate{pair}, MinVersion: tls.VersionTLS12}}
	go func() {
		if err := server.ListenAndServeTLS("", ""); err != nil {
			log.Error("HA management listener stopped")
		}
	}()
}
