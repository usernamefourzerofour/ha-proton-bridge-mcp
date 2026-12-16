// SPDX-License-Identifier: GPL-3.0-only
package cli

import (
	"crypto/sha256"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestGrant(t *testing.T) {
	var s setupCodes
	first, _ := s.issue("one", "demo", true)
	latest, _ := s.issue("one", "demo", false)
	if _, ok := s.redeem(first); ok {
		t.Fatal("old code accepted")
	}
	var n atomic.Int32
	var wg sync.WaitGroup
	for i := 0; i < 10; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if grant, ok := s.redeem(latest); ok {
				n.Add(1)
				if grant.management || grant.address != "demo" {
					t.Error("wrong scope")
				}
			}
		}()
	}
	wg.Wait()
	if n.Load() != 1 {
		t.Fatal("expected one successful redemption")
	}
	s.grants[sha256.Sum256([]byte("expired"))] = setupGrant{expires: time.Now().Add(-time.Second)}
	if _, ok := s.redeem("expired"); ok {
		t.Fatal("expired code accepted")
	}
}
