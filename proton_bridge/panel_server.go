// SPDX-License-Identifier: GPL-3.0-only
// The UI stays up while Bridge restarts. Only the Supervisor ingress relay
// can reach this loopback listener. No credentials are stored here.
package main

import (
	"embed"
	"io"
	"log"
	"net/http"
	"time"
)

//go:embed panel.html panel.css panel.js
var assets embed.FS

var backend = &http.Client{Timeout: 125 * time.Second, Transport: &http.Transport{
	DisableKeepAlives: true,
}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}

func serve(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Referrer-Policy", "no-referrer")
	w.Header().Set("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'")
	if r.Method == "GET" {
		name := ""
		switch r.URL.Path {
		case "/":
			name = "panel.html"
		case "/panel.css", "/panel.js":
			name = r.URL.Path[1:]
		default:
			http.NotFound(w, r)
			return
		}
		content, _ := assets.ReadFile(name)
		w.Header().Set("Content-Type", map[string]string{"panel.html": "text/html; charset=utf-8", "panel.css": "text/css", "panel.js": "text/javascript"}[name])
		_, _ = w.Write(content)
		return
	}
	if r.Method != "POST" || r.Header.Get("X-Bridge-Panel") != "1" || r.Header.Get("Content-Type") != "application/json" {
		w.WriteHeader(http.StatusForbidden)
		return
	}
	switch r.URL.Path {
	case "/setup-code", "/status", "/login", "/cancel", "/pairing", "/password", "/logout", "/all-mail/show", "/all-mail/hide", "/check", "/check/status", "/updates":
	default:
		w.WriteHeader(404)
		return
	}
	// No forwarding client cookies or authorization, and no retry of actions.
	req, err := http.NewRequestWithContext(r.Context(), "POST", "http://127.0.0.1:8098"+r.URL.Path, http.MaxBytesReader(w, r.Body, 16384))
	if err != nil {
		w.WriteHeader(400)
		return
	}
	req.Header.Set("X-Bridge-Panel", "1")
	req.Header.Set("Content-Type", "application/json")
	resp, err := backend.Do(req)
	if err != nil {
		w.WriteHeader(503)
		return
	}
	defer resp.Body.Close()
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(resp.StatusCode)
	_, _ = io.Copy(w, resp.Body)
}

func main() {
	s := &http.Server{Addr: "127.0.0.1:8097", Handler: http.HandlerFunc(serve), ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 15 * time.Second, WriteTimeout: 130 * time.Second, IdleTimeout: 30 * time.Second}
	log.Fatal(s.ListenAndServe())
}
