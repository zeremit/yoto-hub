package auth

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"
)

type roundTripFunc func(*http.Request) (*http.Response, error)

func (f roundTripFunc) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func signPythonCompatible(v any, secret string) string {
	raw, _ := json.Marshal(v)
	body := base64.RawURLEncoding.EncodeToString(raw)
	mac := hmac.New(sha256.New, []byte(secret))
	mac.Write([]byte(body))
	return body + "." + hex.EncodeToString(mac.Sum(nil))
}

func TestVerifyCookie_PythonCompatibleAndValidation(t *testing.T) {
	secret := "test-super-secret"
	now := time.Unix(1797000000, 0)
	allowed := map[string]bool{"parent@example.com": true}

	validTok := signPythonCompatible(Session{
		Email:    "Parent@Example.com",
		Name:     "Parent",
		Provider: "google",
		Exp:      now.Add(time.Hour).Unix(),
	}, secret)

	sess, ok := VerifyCookie(validTok, secret, now, allowed)
	if !ok || sess == nil {
		t.Fatalf("expected valid cookie to pass, got ok=%v sess=%v", ok, sess)
	}
	if sess.Email != "Parent@Example.com" {
		t.Fatalf("unexpected email: %q", sess.Email)
	}

	// Wrong secret
	if _, ok := VerifyCookie(validTok, "wrong-secret", now, allowed); ok {
		t.Fatalf("expected wrong secret to fail")
	}

	// Empty secret (fail closed)
	if _, ok := VerifyCookie(validTok, "", now, allowed); ok {
		t.Fatalf("expected empty secret to fail")
	}

	// Disallowed email for google provider
	disallowedTok := signPythonCompatible(Session{
		Email:    "stranger@example.com",
		Provider: "google",
		Exp:      now.Add(time.Hour).Unix(),
	}, secret)
	if _, ok := VerifyCookie(disallowedTok, secret, now, allowed); ok {
		t.Fatalf("expected disallowed google email to fail")
	}

	// Expired token
	expiredTok := signPythonCompatible(Session{
		Email:    "parent@example.com",
		Provider: "google",
		Exp:      now.Add(-time.Second).Unix(),
	}, secret)
	if _, ok := VerifyCookie(expiredTok, secret, now, allowed); ok {
		t.Fatalf("expected expired token to fail")
	}

	// Signed payload helper round-trip
	pkce := PKCEState{State: "abc", Verifier: "ver", RedirectURI: "https://example.com/cb", Exp: now.Add(time.Minute).Unix()}
	signed, err := SignPayload(pkce, secret)
	if err != nil {
		t.Fatalf("SignPayload: %v", err)
	}
	var gotPKCE PKCEState
	if !VerifySignedPayload(signed, secret, &gotPKCE) || gotPKCE.Verifier != "ver" {
		t.Fatalf("VerifySignedPayload failed: %+v", gotPKCE)
	}
}

func TestYotoOAuthClient_PKCEExchangeAndRefresh(t *testing.T) {
	c := NewYotoOAuthClient()
	c.TokenURL = "https://oauth.example.test/oauth/token"
	c.HTTP = &http.Client{
		Transport: roundTripFunc(func(r *http.Request) (*http.Response, error) {
			rec := httptest.NewRecorder()
			if err := r.ParseForm(); err != nil {
				t.Fatalf("ParseForm: %v", err)
			}
			if r.Header.Get("User-Agent") == "" {
				t.Fatalf("expected non-empty User-Agent")
			}
			gt := r.Form.Get("grant_type")
			switch gt {
			case "authorization_code":
				if r.Form.Get("code") != "code-123" || r.Form.Get("code_verifier") == "" {
					rec.WriteHeader(http.StatusBadRequest)
					return rec.Result(), nil
				}
				_ = json.NewEncoder(rec).Encode(map[string]any{
					"access_token":  "acc-1",
					"refresh_token": "ref-1",
					"expires_in":    3600,
				})
			case "refresh_token":
				if r.Form.Get("refresh_token") != "ref-1" {
					rec.WriteHeader(http.StatusUnauthorized)
					return rec.Result(), nil
				}
				_ = json.NewEncoder(rec).Encode(map[string]any{
					"access_token": "acc-2",
					"expires_in":   1800,
				})
			default:
				rec.WriteHeader(http.StatusBadRequest)
			}
			res := rec.Result()
			if res.Body == nil {
				res.Body = io.NopCloser(strings.NewReader(""))
			}
			return res, nil
		}),
	}

	authURL, st, err := c.StartPKCE("tpc_client", "https://host/remote/auth/yoto/callback", time.Now())
	if err != nil {
		t.Fatalf("StartPKCE: %v", err)
	}
	u, err := url.Parse(authURL)
	if err != nil {
		t.Fatalf("url.Parse: %v", err)
	}
	if !strings.Contains(u.Query().Get("scope"), "family:devices:view") {
		t.Fatalf("missing family:devices:view scope: %q", u.Query().Get("scope"))
	}
	if u.Query().Get("code_challenge_method") != "S256" || st.Verifier == "" {
		t.Fatalf("invalid PKCE parameters")
	}

	tok, err := c.ExchangeCode("tpc_client", "code-123", st.Verifier, st.RedirectURI)
	if err != nil {
		t.Fatalf("ExchangeCode: %v", err)
	}
	if tok.AccessToken != "acc-1" || tok.RefreshToken != "ref-1" {
		t.Fatalf("unexpected exchanged tokens: %+v", tok)
	}

	refreshed, err := c.Refresh("tpc_client", tok.RefreshToken)
	if err != nil {
		t.Fatalf("Refresh: %v", err)
	}
	if refreshed.AccessToken != "acc-2" || refreshed.RefreshToken != "ref-1" {
		t.Fatalf("expected rotated access_token and preserved refresh_token, got %+v", refreshed)
	}
}
