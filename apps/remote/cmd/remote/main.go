package main

import (
	"context"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/zeremit/yoto-hub/apps/remote/internal/auth"
	"github.com/zeremit/yoto-hub/apps/remote/internal/config"
	"github.com/zeremit/yoto-hub/apps/remote/internal/metrics"
	"github.com/zeremit/yoto-hub/apps/remote/internal/mqtt"
	"github.com/zeremit/yoto-hub/apps/remote/internal/store"
	"github.com/zeremit/yoto-hub/apps/remote/internal/web"
)

func seedOAuthFromDiskOrEnv(cfg config.Config, st *store.Store) {
	existing, err := st.LoadYotoTokens()
	if err == nil && existing != nil && existing.RefreshToken != "" {
		return
	}
	legacyPath := filepath.Join(cfg.DataDir, "tokens.json")
	if raw, err := os.ReadFile(legacyPath); err == nil {
		var tok auth.YotoTokens
		if json.Unmarshal(raw, &tok) == nil && tok.RefreshToken != "" {
			if tok.ClientID == "" {
				tok.ClientID = cfg.YotoClientID
			}
			if err := st.SaveYotoTokens(tok); err == nil {
				log.Printf("remote: imported initial Yoto OAuth tokens from %s", legacyPath)
				return
			}
		}
	}
	if strings.TrimSpace(cfg.YotoRefreshToken) != "" {
		_ = st.SaveYotoTokens(auth.YotoTokens{
			ClientID:     cfg.YotoClientID,
			RefreshToken: cfg.YotoRefreshToken,
		})
		log.Printf("remote: seeded Yoto OAuth refresh token from environment")
	}
}

func main() {
	cfg := config.FromEnv()
	if err := os.MkdirAll(cfg.DataDir, 0o755); err != nil {
		log.Fatalf("remote: mkdir %s: %v", cfg.DataDir, err)
	}
	dbPath := filepath.Join(cfg.DataDir, "remote.db")
	st, err := store.Open(dbPath)
	if err != nil {
		log.Fatalf("remote: open sqlite %s: %v", dbPath, err)
	}
	defer st.Close()

	seedOAuthFromDiskOrEnv(cfg, st)

	prom := metrics.New()
	if tok, err := st.LoadYotoTokens(); err == nil && tok != nil && tok.RefreshToken != "" {
		prom.OAuthValid.Set(1)
	}

	metricsSrv := prom.StartServer(cfg.MetricsPort)
	if metricsSrv != nil {
		defer func() {
			ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			_ = metricsSrv.Shutdown(ctx)
		}()
	}

	oauthClient := auth.NewYotoOAuthClient()
	watcher := mqtt.NewWatcher(cfg, st, oauthClient, prom)

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	go watcher.Run(ctx)

	srv := web.NewServer(cfg, st, oauthClient, watcher, prom)
	httpSrv := &http.Server{
		Addr:              fmt.Sprintf(":%d", cfg.HTTPPort),
		Handler:           srv,
		ReadHeaderTimeout: 10 * time.Second,
	}

	go func() {
		log.Printf("remote: HTTP server listening on :%d", cfg.HTTPPort)
		if err := httpSrv.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			log.Fatalf("remote: HTTP server failed: %v", err)
		}
	}()

	<-ctx.Done()
	log.Printf("remote: shutting down...")
	shutdownCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	_ = httpSrv.Shutdown(shutdownCtx)
}
