package web

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"

	"github.com/zeremit/yoto-hub/apps/remote/internal/auth"
	"github.com/zeremit/yoto-hub/apps/remote/internal/config"
	"github.com/zeremit/yoto-hub/apps/remote/internal/metrics"
	"github.com/zeremit/yoto-hub/apps/remote/internal/store"
)

type fakeWatcher struct {
	woken int
}

func (f *fakeWatcher) Status() (bool, string) { return true, "" }
func (f *fakeWatcher) Wake()                  { f.woken++ }

func makeAdminCookie(t *testing.T, secret, email string) *http.Cookie {
	t.Helper()
	val, err := auth.SignPayload(auth.Session{
		Email:    email,
		Name:     "Parent",
		Provider: "google",
		Exp:      time.Now().Add(time.Hour).Unix(),
	}, secret)
	if err != nil {
		t.Fatalf("SignPayload: %v", err)
	}
	return &http.Cookie{Name: auth.SessionCookieName, Value: val}
}

func TestServer_SSOAndStateSecurity(t *testing.T) {
	st, err := store.Open(":memory:")
	if err != nil {
		t.Fatalf("store.Open: %v", err)
	}
	defer st.Close()

	// Fail closed when AdminSessionSecret is empty
	unconfigured := NewServer(config.Config{}, st, auth.NewYotoOAuthClient(), &fakeWatcher{}, metrics.New())
	rec := httptest.NewRecorder()
	unconfigured.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/", nil))
	if rec.Code != http.StatusServiceUnavailable {
		t.Fatalf("expected 503 when AdminSessionSecret empty, got %d", rec.Code)
	}

	cfg := config.Config{
		AdminSessionSecret: "s3cr3t",
		AdminAllowedEmails: map[string]bool{"ok@example.com": true},
		AdminLoginURL:      "/digest/admin/login",
		YotoClientID:       "tpc_test",
	}
	_ = st.SaveYotoTokens(auth.YotoTokens{
		ClientID:     "tpc_test",
		AccessToken:  "SECRET_ACCESS_TOKEN",
		RefreshToken: "SECRET_REFRESH_TOKEN",
		ExpiresAt:    time.Now().Add(time.Hour).Unix(),
	})

	srv := NewServer(cfg, st, auth.NewYotoOAuthClient(), &fakeWatcher{}, metrics.New())

	// Unauthenticated browser -> 302 to AdminLoginURL
	rec = httptest.NewRecorder()
	srv.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/", nil))
	if rec.Code != http.StatusFound || rec.Header().Get("Location") != "/digest/admin/login" {
		t.Fatalf("expected 302 redirect to /digest/admin/login, got %d %q", rec.Code, rec.Header().Get("Location"))
	}

	// Unauthenticated API -> 401
	rec = httptest.NewRecorder()
	srv.ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/api/state", nil))
	if rec.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401 on unauthenticated /api/state, got %d", rec.Code)
	}

	// Authenticated /api/state -> 200 without leaking raw tokens
	req := httptest.NewRequest(http.MethodGet, "/api/state", nil)
	req.AddCookie(makeAdminCookie(t, cfg.AdminSessionSecret, "ok@example.com"))
	rec = httptest.NewRecorder()
	srv.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("expected 200 on authenticated /api/state, got %d", rec.Code)
	}
	body := rec.Body.String()
	if strings.Contains(body, "SECRET_ACCESS_TOKEN") || strings.Contains(body, "SECRET_REFRESH_TOKEN") {
		t.Fatalf("raw OAuth tokens leaked in /api/state response: %s", body)
	}
}

type roundTripFunc func(*http.Request) (*http.Response, error)

func (f roundTripFunc) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestServer_YotoOAuthPKCEFlowAndInternalPlayback(t *testing.T) {
	st, err := store.Open(":memory:")
	if err != nil {
		t.Fatalf("store.Open: %v", err)
	}
	defer st.Close()

	oauthClient := auth.NewYotoOAuthClient()
	oauthClient.TokenURL = "https://oauth.example.test/oauth/token"
	oauthClient.HTTP = &http.Client{
		Transport: roundTripFunc(func(r *http.Request) (*http.Response, error) {
			rec := httptest.NewRecorder()
			_ = json.NewEncoder(rec).Encode(map[string]any{
				"access_token":  "fresh-access",
				"refresh_token": "fresh-refresh",
				"expires_in":    3600,
			})
			return rec.Result(), nil
		}),
	}
	fw := &fakeWatcher{}

	cfg := config.Config{
		AdminSessionSecret: "s3cr3t",
		AdminAllowedEmails: map[string]bool{"ok@example.com": true},
		PublicURL:          "https://yoto.kharevich.com/remote",
		YotoClientID:       "tpc_test",
	}
	srv := NewServer(cfg, st, oauthClient, fw, metrics.New())
	adminCookie := makeAdminCookie(t, cfg.AdminSessionSecret, "ok@example.com")

	// Start PKCE flow
	reqStart := httptest.NewRequest(http.MethodGet, "/auth/yoto", nil)
	reqStart.AddCookie(adminCookie)
	recStart := httptest.NewRecorder()
	srv.ServeHTTP(recStart, reqStart)
	if recStart.Code != http.StatusFound {
		t.Fatalf("expected 302 from /auth/yoto, got %d", recStart.Code)
	}
	loc, _ := url.Parse(recStart.Header().Get("Location"))
	state := loc.Query().Get("state")
	if state == "" {
		t.Fatalf("missing state in authorize redirect: %s", loc.String())
	}

	// Callback with PKCE cookie
	reqCB := httptest.NewRequest(http.MethodGet, "/auth/yoto/callback?code=mycode&state="+url.QueryEscape(state), nil)
	reqCB.AddCookie(adminCookie)
	for _, c := range recStart.Result().Cookies() {
		reqCB.AddCookie(c)
	}
	recCB := httptest.NewRecorder()
	srv.ServeHTTP(recCB, reqCB)
	if recCB.Code != http.StatusFound || recCB.Header().Get("Location") != "https://yoto.kharevich.com/remote" {
		t.Fatalf("expected 302 back to /remote, got %d %q (%s)", recCB.Code, recCB.Header().Get("Location"), recCB.Body.String())
	}
	if fw.woken != 1 {
		t.Fatalf("expected watcher.Wake() to be called once, got %d", fw.woken)
	}
	saved, err := st.LoadYotoTokens()
	if err != nil || saved == nil || saved.RefreshToken != "fresh-refresh" {
		t.Fatalf("expected saved OAuth tokens, got %+v err=%v", saved, err)
	}

	// /internal/playback returns JSON summary
	recInt := httptest.NewRecorder()
	srv.ServeHTTP(recInt, httptest.NewRequest(http.MethodGet, "/internal/playback?date=2026-12-15", nil))
	if recInt.Code != http.StatusOK {
		t.Fatalf("expected 200 on /internal/playback, got %d", recInt.Code)
	}
	var sum store.PlaybackSummary
	if err := json.Unmarshal(recInt.Body.Bytes(), &sum); err != nil {
		t.Fatalf("unmarshal summary: %v", err)
	}
	if sum.Date != "2026-12-15" {
		t.Fatalf("unexpected summary date: %q", sum.Date)
	}
}
