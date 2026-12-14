package config

import (
	"crypto/sha256"
	"encoding/hex"
	"testing"
)

func TestFromEnv_SessionSecretFallback(t *testing.T) {
	t.Setenv("ADMIN_SESSION_SECRET", "")
	t.Setenv("DIGEST_SECRET_TOKEN", "")
	if cfg := FromEnv(); cfg.AdminSessionSecret != "" {
		t.Fatalf("expected empty AdminSessionSecret when both unset, got %q", cfg.AdminSessionSecret)
	}

	t.Setenv("DIGEST_SECRET_TOKEN", "my-digest-token")
	cfg := FromEnv()
	sum := sha256.Sum256([]byte("yoto-admin:my-digest-token"))
	want := hex.EncodeToString(sum[:])
	if cfg.AdminSessionSecret != want {
		t.Fatalf("expected fallback %q, got %q", want, cfg.AdminSessionSecret)
	}

	t.Setenv("ADMIN_SESSION_SECRET", "explicit-secret")
	if cfg2 := FromEnv(); cfg2.AdminSessionSecret != "explicit-secret" {
		t.Fatalf("expected explicit secret to override fallback, got %q", cfg2.AdminSessionSecret)
	}
}
