package config

import (
	"crypto/sha256"
	"encoding/hex"
	"os"
	"strconv"
	"strings"
)

// Config holds runtime settings loaded from environment variables.
type Config struct {
	DataDir            string
	HTTPPort           int
	MetricsPort        int
	PublicURL          string // e.g. https://yoto.kharevich.com/remote
	AdminSessionSecret string
	AdminAllowedEmails map[string]bool
	AdminLoginURL      string // default /digest/admin/login
	YotoClientID       string
	YotoRefreshToken   string // optional seed override
	DigestURL          string // e.g. http://digest:8080
	DigestToken        string
	DigestStreamMatch  string // substring identifying digest trackTitle, default "/digest/"
	RetentionDays      int
}

func envInt(key string, fallback int) int {
	v := strings.TrimSpace(os.Getenv(key))
	if v == "" {
		return fallback
	}
	n, err := strconv.Atoi(v)
	if err != nil {
		return fallback
	}
	return n
}

func envStr(key, fallback string) string {
	v := strings.TrimSpace(os.Getenv(key))
	if v == "" {
		return fallback
	}
	return v
}

// FromEnv constructs Config from process environment variables.
func FromEnv() Config {
	allowed := make(map[string]bool)
	for _, raw := range strings.Split(os.Getenv("ADMIN_ALLOWED_EMAILS"), ",") {
		e := strings.ToLower(strings.TrimSpace(raw))
		if e != "" {
			allowed[e] = true
		}
	}
	digestToken := strings.TrimSpace(os.Getenv("DIGEST_SECRET_TOKEN"))
	sessionSecret := strings.TrimSpace(os.Getenv("ADMIN_SESSION_SECRET"))
	if sessionSecret == "" && digestToken != "" {
		sum := sha256.Sum256([]byte("yoto-admin:" + digestToken))
		sessionSecret = hex.EncodeToString(sum[:])
	}
	return Config{
		DataDir:            envStr("DATA_DIR", "/data"),
		HTTPPort:           envInt("HTTP_PORT", 8080),
		MetricsPort:        envInt("METRICS_PORT", 0),
		PublicURL:          strings.TrimRight(envStr("REMOTE_PUBLIC_URL", ""), "/"),
		AdminSessionSecret: sessionSecret,
		AdminAllowedEmails: allowed,
		AdminLoginURL:      envStr("ADMIN_LOGIN_URL", "/digest/admin/login"),
		YotoClientID:       strings.TrimSpace(os.Getenv("YOTO_CLIENT_ID")),
		YotoRefreshToken:   strings.TrimSpace(os.Getenv("YOTO_REFRESH_TOKEN")),
		DigestURL:          strings.TrimRight(envStr("DIGEST_URL", "http://digest:8080"), "/"),
		DigestToken:        digestToken,
		DigestStreamMatch:  envStr("DIGEST_STREAM_MATCH", "/digest/"),
		RetentionDays:      envInt("RETENTION_DAYS", 7),
	}
}
