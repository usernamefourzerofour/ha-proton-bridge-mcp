// SPDX-License-Identifier: GPL-3.0-only
// This server is reachable only through the Supervisor ingress relay.
// Its sign-in and credential endpoints are never mounted on the MCP listener.
package cli

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"fmt"
	"net/http"
	"os"
	"strings"
	"sync"
	"time"

	"github.com/ProtonMail/go-proton-api"
	"github.com/ProtonMail/proton-bridge/v3/internal/bridge"
	"github.com/ProtonMail/proton-bridge/v3/internal/hv"
	"github.com/ProtonMail/proton-bridge/v3/internal/vault"
)

// Emit fixed event labels only. Never copy CLI output or user data to the log.
func panelEvent(event string) {
	_ = os.WriteFile("/run/bridge-panel-event", []byte(event+"\n"), 0600)
}

type panelInput struct {
	Username, Password, Code, Mailbox, Ticket, Account string
	Management                                         bool
}

type loginStep struct {
	resume func(context.Context, panelInput) haResult
	cancel func()
}

func (s loginStep) discard() {
	if s.cancel != nil {
		s.cancel()
	}
}

type panelLogin struct {
	f     *frontendCLI
	mu    sync.Mutex
	steps map[string]loginStep
}

func (p *panelLogin) pause(result haResult, next func(context.Context, panelInput) haResult, cancel func()) haResult {
	step := loginStep{next, cancel}
	var nonce [32]byte
	if _, err := rand.Read(nonce[:]); err != nil {
		step.discard()
		return haResult{"error": "Please try again."}
	}
	id := hex.EncodeToString(nonce[:])
	p.mu.Lock()
	if len(p.steps) >= 8 {
		p.mu.Unlock()
		step.discard()
		return haResult{"error": "Too many pending requests. Wait three minutes."}
	}
	p.steps[id] = step
	p.mu.Unlock()
	time.AfterFunc(3*time.Minute, func() { p.take(id).discard() })
	result["ticket"] = id
	return result
}

func (p *panelLogin) take(id string) loginStep {
	p.mu.Lock()
	defer p.mu.Unlock()
	next := p.steps[id]
	delete(p.steps, id)
	return next
}

func (p *panelLogin) verification(err error, username, password string) haResult {
	challenge, problem := hv.VerifyAndExtractHvRequest(err)
	if problem != nil || challenge == nil {
		return haResult{"error": "Could not sign in. Check your credentials, connection and Proton plan."}
	}
	return p.pause(haResult{"verification": fmt.Sprint(hv.FormatHvURL(challenge))}, func(ctx context.Context, _ panelInput) haResult {
		return p.login(ctx, username, password, challenge)
	}, nil)
}

func (p *panelLogin) login(ctx context.Context, username, password string, verification *proton.APIHVDetails) haResult {
	if username == "" || password == "" {
		return haResult{"error": "Enter your username and password."}
	}
	client, auth, err := p.f.bridge.LoginAuth(ctx, username, []byte(password), verification)
	if err != nil {
		return p.verification(err, username, password)
	}
	abandon := func() {
		cleanup, stop := context.WithTimeout(context.Background(), 8*time.Second)
		defer stop()
		_ = client.AuthDelete(cleanup)
	}
	totp := auth.TwoFA.Enabled&proton.HasTOTP != 0
	if auth.TwoFA.Enabled != 0 && !totp {
		abandon()
		return haResult{"error": "This sign-in requires a hardware security key. This panel supports authenticator codes only."}
	}
	mailbox := auth.PasswordMode == proton.TwoPasswordMode
	finish := func(ctx context.Context, in panelInput) haResult {
		if totp {
			if err := client.Auth2FA(ctx, proton.Auth2FAReq{TwoFactorCode: strings.TrimSpace(in.Code)}); err != nil {
				abandon()
				return haResult{"error": "Code rejected. Sign in again with a fresh code."}
			}
		}
		key := password
		if mailbox {
			key = in.Mailbox
		}
		if key == "" {
			abandon()
			return haResult{"error": "A mailbox password is required."}
		}
		_, err := p.f.bridge.LoginUser(ctx, client, auth, []byte(key), verification)
		if err != nil {
			return p.verification(err, username, password)
		}
		panelEvent("login completed")
		return haResult{"ok": true}
	}
	if totp || mailbox {
		return p.pause(haResult{"totp": totp, "mailbox": mailbox}, finish, abandon)
	}
	return finish(ctx, panelInput{})
}

func panelHost() string {
	host, _ := os.Hostname()
	return strings.ToLower(strings.ReplaceAll(host, "_", "-"))
}

func (f *frontendCLI) mailPin() string {
	cert, _ := f.bridge.GetBridgeTLSCert()
	if block, _ := pem.Decode(cert); block != nil {
		return fmt.Sprintf("%x", sha256.Sum256(block.Bytes))
	}
	return ""
}

func setupAddress(user bridge.UserInfo, address string) bool {
	for i, candidate := range user.Addresses {
		if (i == 0 || user.AddressMode != vault.CombinedMode) && candidate == address && address != "" {
			return true
		}
	}
	return false
}

func (f *frontendCLI) panelStatus() haResult {
	data := haResult{"version": fmt.Sprint(f.bridge.GetCurrentVersion()), "host": panelHost(), "visible": f.bridge.GetShowAllMail(), "fingerprint": f.mailPin()}
	rows := []haResult{}
	for _, id := range f.bridge.GetUserIDs() {
		user, err := f.bridge.GetUserInfo(id)
		if err != nil {
			return haResult{"error": "Could not read account status. Refresh to try again."}
		}
		state := "Locked"
		if user.State == bridge.Connected {
			state = "Connected"
		} else if user.State == bridge.SignedOut {
			state = "Signed out"
		}
		addresses := user.Addresses
		if user.AddressMode == vault.CombinedMode && len(addresses) > 1 {
			addresses = addresses[:1]
		}
		rows = append(rows, haResult{"id": id, "username": user.Username, "addresses": addresses, "state": state, "mode": fmt.Sprint(user.AddressMode)})
	}
	data["accounts"] = rows
	return data
}

func (f *frontendCLI) startPanel(control http.Handler, token, pairing string, codes *setupCodes) {
	login := &panelLogin{f: f, steps: make(map[string]loginStep)}
	handler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		if r.Method != "POST" || r.Header.Get("X-Bridge-Panel") != "1" || r.Header.Get("Content-Type") != "application/json" {
			w.WriteHeader(http.StatusForbidden)
			return
		}
		var in panelInput
		if json.NewDecoder(http.MaxBytesReader(w, r.Body, 16384)).Decode(&in) != nil {
			w.WriteHeader(400)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		out := haResult{}
		switch r.URL.Path {
		case "/status":
			out = f.panelStatus()
		case "/login":
			if in.Ticket == "" {
				out = login.login(r.Context(), strings.TrimSpace(in.Username), in.Password, nil)
			} else if next := login.take(in.Ticket); next.resume != nil {
				out = next.resume(r.Context(), in)
			} else {
				out = haResult{"error": "Sign-in expired. Please start again."}
			}
		case "/cancel":
			login.take(in.Ticket).discard()
		case "/setup-code":
			user, err := f.bridge.GetUserInfo(in.Account)
			if err != nil || user.State != bridge.Connected || !setupAddress(user, in.Username) || f.mailPin() == "" {
				out["error"] = "Refresh the account and try again."
			} else if secret, err := codes.issue(in.Account, in.Username, in.Management); err != nil {
				out["error"] = "Unable to create setup code."
			} else {
				pin, _, _ := strings.Cut(pairing, ".")
				out["value"] = "PB1." + panelHost() + "." + pin + "." + secret
			}
		case "/pairing":
			out["value"] = pairing
		case "/password", "/logout":
			user, err := f.bridge.GetUserInfo(in.Account)
			if err != nil || user.State != bridge.Connected {
				out["error"] = "Account unavailable. Refresh and try again."
			} else if r.URL.Path == "/password" {
				out["value"] = string(user.BridgePass)
			} else if err := f.bridge.LogoutUser(r.Context(), user.UserID); err != nil {
				out["error"] = "Could not sign out. Refresh to check the account."
			}
		case "/all-mail/show", "/all-mail/hide", "/check", "/check/status", "/updates":
			r.Header.Set("Authorization", "Bearer "+token)
			control.ServeHTTP(w, r)
			return
		default:
			w.WriteHeader(404)
			return
		}
		_ = json.NewEncoder(w).Encode(out)
	})
	server := &http.Server{Addr: "127.0.0.1:8098", Handler: handler, ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 15 * time.Second, WriteTimeout: 120 * time.Second, IdleTimeout: 30 * time.Second}
	go func() {
		panelEvent("panel API starting")
		if err := server.ListenAndServe(); err != nil {
			panelEvent("panel API failed")
			log.Error("HA panel unavailable")
		}
	}()
}
