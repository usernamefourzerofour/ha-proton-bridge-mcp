// SPDX-License-Identifier: GPL-3.0-only
package cli

import (
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"sync"
	"time"
)

// Tickets identify one address and one explicit scope. Never store credentials
// in the ticket table. A restart invalidates all outstanding setup codes.
type setupGrant struct {
	account, address string
	management       bool
	expires          time.Time
}
type setupCodes struct {
	mu     sync.Mutex
	grants map[[32]byte]setupGrant
}

func (s *setupCodes) issue(account, address string, management bool) (string, error) {
	var b [32]byte
	if _, err := rand.Read(b[:]); err != nil {
		return "", err
	}
	secret := hex.EncodeToString(b[:])
	key := sha256.Sum256([]byte(secret))
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.grants == nil {
		s.grants = make(map[[32]byte]setupGrant)
	}
	for k, grant := range s.grants {
		if (grant.account == account && grant.address == address) || !time.Now().Before(grant.expires) {
			delete(s.grants, k)
		}
	}
	s.grants[key] = setupGrant{account, address, management, time.Now().Add(5 * time.Minute)}
	time.AfterFunc(5*time.Minute, func() { s.mu.Lock(); delete(s.grants, key); s.mu.Unlock() })
	return secret, nil
}

func (s *setupCodes) redeem(secret string) (setupGrant, bool) {
	key := sha256.Sum256([]byte(secret))
	s.mu.Lock()
	defer s.mu.Unlock()
	grant, ok := s.grants[key]
	delete(s.grants, key)
	return grant, ok && time.Now().Before(grant.expires)
}
