package web

import (
	_ "embed"
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"time"

	"github.com/zeremit/yoto-hub/apps/remote/internal/auth"
	"github.com/zeremit/yoto-hub/apps/remote/internal/config"
	"github.com/zeremit/yoto-hub/apps/remote/internal/metrics"
	"github.com/zeremit/yoto-hub/apps/remote/internal/store"
)

//go:embed ui.html
var uiHTML []byte

const pkceCookieName = "yoto_pkce"

// WatcherControl exposes runtime status and wake signaling from mqtt.Watcher.
type WatcherControl interface {
	Status() (bool, string)
	Wake()
}

// Server serves the parent UI, shared-SSO API, Yoto OAuth PKCE flow, and internal endpoints.
type Server struct {
	cfg     config.Config
	store   *store.Store
	oauth   *auth.YotoOAuthClient
	watcher WatcherControl
	prom    *metrics.Metrics
	mux     *http.ServeMux
}

// NewServer constructs an HTTP handler implementing all remote routes.
func NewServer(
	cfg config.Config,
	st *store.Store,
	oauth *auth.YotoOAuthClient,
	watcher WatcherControl,
	prom *metrics.Metrics,
) *Server {
	s := &Server{
		cfg:     cfg,
		store:   st,
		oauth:   oauth,
		watcher: watcher,
		prom:    prom,
		mux:     http.NewServeMux(),
	}
	s.mux.HandleFunc("/health", s.handleHealth)
	s.mux.HandleFunc("/internal/playback", s.handleInternalPlayback)
	s.mux.HandleFunc("/", s.withAdminAuth(s.handleIndex, false))
	s.mux.HandleFunc("/api/state", s.withAdminAuth(s.handleAPIState, true))
	s.mux.HandleFunc("/auth/yoto", s.withAdminAuth(s.handleYotoAuthStart, false))
	s.mux.HandleFunc("/auth/yoto/callback", s.withAdminAuth(s.handleYotoAuthCallback, false))
	return s
}

// ServeHTTP dispatches incoming requests to the internal ServeMux.
func (s *Server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	s.mux.ServeHTTP(w, r)
}

func (s *Server) withAdminAuth(next func(http.ResponseWriter, *http.Request, *auth.Session), isAPI bool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if strings.TrimSpace(s.cfg.AdminSessionSecret) == "" {
			http.Error(w, "admin session authentication is not configured", http.StatusServiceUnavailable)
			return
		}
		sess, ok := auth.ReadSessionFromRequest(r, s.cfg.AdminSessionSecret, s.cfg.AdminAllowedEmails)
		if !ok {
			if isAPI {
				writeJSON(w, http.StatusUnauthorized, map[string]string{"error": "unauthorized"})
				return
			}
			loginURL := s.cfg.AdminLoginURL
			if loginURL == "" {
				loginURL = "/digest/admin/login"
			}
			http.Redirect(w, r, loginURL, http.StatusFound)
			return
		}
		next(w, r, sess)
	}
}

func (s *Server) handleHealth(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	tok, _ := s.store.LoadYotoTokens()
	devices, err := s.store.ListDevices()
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]any{"ok": false, "error": err.Error()})
		return
	}
	mqttOK := false
	lastErr := ""
	if s.watcher != nil {
		mqttOK, lastErr = s.watcher.Status()
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":               true,
		"oauth_configured": tok != nil && tok.RefreshToken != "",
		"mqtt_connected":   mqttOK,
		"last_error":       lastErr,
		"devices":          len(devices),
	})
}

func (s *Server) handleIndex(w http.ResponseWriter, r *http.Request, _ *auth.Session) {
	if r.URL.Path != "/" {
		http.NotFound(w, r)
		return
	}
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(uiHTML)
}

func (s *Server) handleAPIState(w http.ResponseWriter, r *http.Request, sess *auth.Session) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	devices, err := s.store.ListDevices()
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": err.Error()})
		return
	}
	if devices == nil {
		devices = []store.DeviceState{}
	}
	sessions, err := s.store.ListSessions(30)
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": err.Error()})
		return
	}
	if sessions == nil {
		sessions = []store.PlaybackSession{}
	}
	tok, _ := s.store.LoadYotoTokens()
	mqttOK := false
	lastErr := ""
	if s.watcher != nil {
		mqttOK, lastErr = s.watcher.Status()
	}
	oauthState := map[string]any{
		"configured":     tok != nil && tok.RefreshToken != "",
		"client_id":      s.cfg.YotoClientID,
		"expires_at":     int64(0),
		"mqtt_connected": mqttOK,
		"last_error":     lastErr,
	}
	if tok != nil {
		oauthState["expires_at"] = tok.ExpiresAt
		if tok.ClientID != "" {
			oauthState["client_id"] = tok.ClientID
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"user": map[string]any{
			"email":    sess.Email,
			"name":     sess.Name,
			"provider": sess.Provider,
		},
		"oauth":    oauthState,
		"devices":  devices,
		"sessions": sessions,
	})
}

func (s *Server) handleInternalPlayback(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	dateStr := strings.TrimSpace(r.URL.Query().Get("date"))
	if dateStr == "" {
		dateStr = time.Now().Format("2006-01-02")
	}
	summary, err := s.store.PlaybackSummaryForDate(dateStr, time.Local)
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
		return
	}
	writeJSON(w, http.StatusOK, summary)
}

func (s *Server) callbackURL(r *http.Request) string {
	if s.cfg.PublicURL != "" {
		return s.cfg.PublicURL + "/auth/yoto/callback"
	}
	scheme := "http"
	if proto := r.Header.Get("X-Forwarded-Proto"); proto != "" {
		scheme = proto
	} else if r.TLS != nil {
		scheme = "https"
	}
	prefix := ""
	if strings.HasPrefix(r.Header.Get("X-Forwarded-Uri"), "/remote") {
		prefix = "/remote"
	}
	return fmt.Sprintf("%s://%s%s/auth/yoto/callback", scheme, r.Host, prefix)
}

func (s *Server) uiReturnURL() string {
	if s.cfg.PublicURL != "" {
		return s.cfg.PublicURL
	}
	return "/remote"
}

func (s *Server) handleYotoAuthStart(w http.ResponseWriter, r *http.Request, _ *auth.Session) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	if strings.TrimSpace(s.cfg.YotoClientID) == "" {
		http.Error(w, "YOTO_CLIENT_ID is not configured", http.StatusBadRequest)
		return
	}
	authURL, st, err := s.oauth.StartPKCE(s.cfg.YotoClientID, s.callbackURL(r), time.Now())
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}
	signed, err := auth.SignPayload(st, s.cfg.AdminSessionSecret)
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}
	http.SetCookie(w, &http.Cookie{
		Name:     pkceCookieName,
		Value:    signed,
		Path:     "/",
		MaxAge:   600,
		HttpOnly: true,
		SameSite: http.SameSiteLaxMode,
	})
	http.Redirect(w, r, authURL, http.StatusFound)
}

func (s *Server) handleYotoAuthCallback(w http.ResponseWriter, r *http.Request, _ *auth.Session) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	if errParam := r.URL.Query().Get("error"); errParam != "" {
		desc := r.URL.Query().Get("error_description")
		http.Error(w, fmt.Sprintf("yoto oauth error: %s %s", errParam, desc), http.StatusBadRequest)
		return
	}
	code := strings.TrimSpace(r.URL.Query().Get("code"))
	state := strings.TrimSpace(r.URL.Query().Get("state"))
	if code == "" || state == "" {
		http.Error(w, "missing code or state", http.StatusBadRequest)
		return
	}
	cookie, err := r.Cookie(pkceCookieName)
	if err != nil {
		http.Error(w, "missing pkce state cookie", http.StatusBadRequest)
		return
	}
	var st auth.PKCEState
	if !auth.VerifySignedPayload(cookie.Value, s.cfg.AdminSessionSecret, &st) {
		http.Error(w, "invalid pkce state signature", http.StatusBadRequest)
		return
	}
	if st.State != state || st.Exp < time.Now().Unix() {
		http.Error(w, "expired or mismatched pkce state", http.StatusBadRequest)
		return
	}
	tok, err := s.oauth.ExchangeCode(s.cfg.YotoClientID, code, st.Verifier, st.RedirectURI)
	if err != nil {
		http.Error(w, "oauth token exchange failed: "+err.Error(), http.StatusBadGateway)
		return
	}
	if err := s.store.SaveYotoTokens(tok); err != nil {
		http.Error(w, "failed to store oauth tokens: "+err.Error(), http.StatusInternalServerError)
		return
	}
	if s.prom != nil {
		s.prom.OAuthValid.Set(1)
	}
	if s.watcher != nil {
		s.watcher.Wake()
	}
	http.SetCookie(w, &http.Cookie{
		Name:     pkceCookieName,
		Value:    "",
		Path:     "/",
		MaxAge:   -1,
		HttpOnly: true,
		SameSite: http.SameSiteLaxMode,
	})
	http.Redirect(w, r, s.uiReturnURL(), http.StatusFound)
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}
