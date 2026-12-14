package auth

import (
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

const (
	DefaultYotoAuthURL  = "https://login.yotoplay.com/authorize"
	DefaultYotoTokenURL = "https://login.yotoplay.com/oauth/token"
	DefaultYotoAudience = "https://api.yotoplay.com"
	YotoScopes          = "user:content:manage family:devices:view family:devices:control offline_access"
)

// YotoTokens holds an OAuth access + refresh token pair.
type YotoTokens struct {
	ClientID     string `json:"client_id"`
	AccessToken  string `json:"access_token"`
	RefreshToken string `json:"refresh_token"`
	ExpiresIn    int64  `json:"expires_in"`
	ExpiresAt    int64  `json:"expires_at"`
}

// PKCEState stores short-lived PKCE challenge material in a signed browser cookie.
type PKCEState struct {
	State       string `json:"state"`
	Verifier    string `json:"verifier"`
	RedirectURI string `json:"redirect_uri"`
	Exp         int64  `json:"exp"`
}

// YotoOAuthClient performs PKCE code exchanges and token refreshes against login.yotoplay.com.
type YotoOAuthClient struct {
	AuthURL  string
	TokenURL string
	Audience string
	HTTP     *http.Client
}

// NewYotoOAuthClient returns a client configured for official Yoto OAuth endpoints.
func NewYotoOAuthClient() *YotoOAuthClient {
	return &YotoOAuthClient{
		AuthURL:  DefaultYotoAuthURL,
		TokenURL: DefaultYotoTokenURL,
		Audience: DefaultYotoAudience,
		HTTP:     &http.Client{Timeout: 15 * time.Second},
	}
}

func randomBase64URL(nBytes int) (string, error) {
	b := make([]byte, nBytes)
	if _, err := rand.Read(b); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(b), nil
}

// StartPKCE builds an authorization URL and short-lived PKCE state struct.
func (c *YotoOAuthClient) StartPKCE(clientID, redirectURI string, now time.Time) (string, PKCEState, error) {
	verifier, err := randomBase64URL(48)
	if err != nil {
		return "", PKCEState{}, err
	}
	state, err := randomBase64URL(16)
	if err != nil {
		return "", PKCEState{}, err
	}
	sum := sha256.Sum256([]byte(verifier))
	challenge := base64.RawURLEncoding.EncodeToString(sum[:])

	q := url.Values{
		"client_id":             {clientID},
		"audience":              {c.Audience},
		"response_type":         {"code"},
		"redirect_uri":          {redirectURI},
		"scope":                 {YotoScopes},
		"code_challenge":        {challenge},
		"code_challenge_method": {"S256"},
		"state":                 {state},
	}
	st := PKCEState{
		State:       state,
		Verifier:    verifier,
		RedirectURI: redirectURI,
		Exp:         now.Add(10 * time.Minute).Unix(),
	}
	return c.AuthURL + "?" + q.Encode(), st, nil
}

func (c *YotoOAuthClient) postForm(vals url.Values) (YotoTokens, error) {
	req, err := http.NewRequest(http.MethodPost, c.TokenURL, strings.NewReader(vals.Encode()))
	if err != nil {
		return YotoTokens{}, err
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	req.Header.Set("User-Agent", "yoto-hub-remote/1.0")
	resp, err := c.HTTP.Do(req)
	if err != nil {
		return YotoTokens{}, err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return YotoTokens{}, err
	}
	if resp.StatusCode >= 400 {
		return YotoTokens{}, fmt.Errorf("yoto oauth HTTP %d: %s", resp.StatusCode, string(body))
	}
	var tok YotoTokens
	if err := json.Unmarshal(body, &tok); err != nil {
		return YotoTokens{}, err
	}
	if tok.ExpiresIn <= 0 {
		tok.ExpiresIn = 3600
	}
	tok.ExpiresAt = time.Now().Unix() + tok.ExpiresIn
	return tok, nil
}

// ExchangeCode exchanges an authorization code and PKCE verifier for OAuth tokens.
func (c *YotoOAuthClient) ExchangeCode(clientID, code, verifier, redirectURI string) (YotoTokens, error) {
	tok, err := c.postForm(url.Values{
		"grant_type":    {"authorization_code"},
		"client_id":     {clientID},
		"code":          {code},
		"code_verifier": {verifier},
		"redirect_uri":  {redirectURI},
	})
	if err != nil {
		return YotoTokens{}, err
	}
	tok.ClientID = clientID
	return tok, nil
}

// Refresh exchanges a refresh_token for a new access_token (preserving refresh_token if unrotated).
func (c *YotoOAuthClient) Refresh(clientID, refreshToken string) (YotoTokens, error) {
	tok, err := c.postForm(url.Values{
		"grant_type":    {"refresh_token"},
		"client_id":     {clientID},
		"refresh_token": {refreshToken},
	})
	if err != nil {
		return YotoTokens{}, err
	}
	tok.ClientID = clientID
	if tok.RefreshToken == "" {
		tok.RefreshToken = refreshToken
	}
	return tok, nil
}
