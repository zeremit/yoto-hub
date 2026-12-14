package auth

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"strings"
	"time"
)

const SessionCookieName = "yoto_admin"

// Session represents a verified yoto_admin session payload compatible with yoto_common.web_auth.
type Session struct {
	Email    string `json:"email"`
	Name     string `json:"name"`
	Provider string `json:"provider"`
	Exp      int64  `json:"exp"`
}

// VerifyCookie validates a signed payload formatted as base64url(json).hex(hmac_sha256).
func VerifyCookie(raw, secret string, now time.Time, allowed map[string]bool) (*Session, bool) {
	var sess Session
	if !VerifySignedPayload(raw, secret, &sess) {
		return nil, false
	}
	if strings.TrimSpace(sess.Email) == "" || sess.Exp < now.Unix() {
		return nil, false
	}
	if len(allowed) > 0 && sess.Provider == "google" {
		if !allowed[strings.ToLower(strings.TrimSpace(sess.Email))] {
			return nil, false
		}
	}
	return &sess, true
}

// ReadSessionFromRequest inspects the yoto_admin cookie on an HTTP request.
func ReadSessionFromRequest(r *http.Request, secret string, allowed map[string]bool) (*Session, bool) {
	c, err := r.Cookie(SessionCookieName)
	if err != nil {
		return nil, false
	}
	return VerifyCookie(c.Value, secret, time.Now(), allowed)
}

// SignPayload creates a base64url.hex-hmac token compatible with yoto_common.web_auth.
func SignPayload(v any, secret string) (string, error) {
	raw, err := json.Marshal(v)
	if err != nil {
		return "", err
	}
	body := base64.RawURLEncoding.EncodeToString(raw)
	mac := hmac.New(sha256.New, []byte(secret))
	mac.Write([]byte(body))
	return body + "." + hex.EncodeToString(mac.Sum(nil)), nil
}

// VerifySignedPayload validates an arbitrary signed JSON payload using secret.
func VerifySignedPayload(raw, secret string, out any) bool {
	if raw == "" || secret == "" {
		return false
	}
	body, sig, ok := strings.Cut(raw, ".")
	if !ok || body == "" || sig == "" {
		return false
	}
	mac := hmac.New(sha256.New, []byte(secret))
	mac.Write([]byte(body))
	expected := hex.EncodeToString(mac.Sum(nil))
	if !hmac.Equal([]byte(strings.ToLower(sig)), []byte(expected)) {
		return false
	}
	decoded, err := base64.RawURLEncoding.DecodeString(body)
	if err != nil {
		return false
	}
	return json.Unmarshal(decoded, out) == nil
}
