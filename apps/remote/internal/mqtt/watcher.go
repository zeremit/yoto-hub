package mqtt

import (
	"context"
	"crypto/tls"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net/http"
	"strings"
	"sync"
	"time"

	paho "github.com/eclipse/paho.mqtt.golang"
	"github.com/zeremit/yoto-hub/apps/remote/internal/auth"
	"github.com/zeremit/yoto-hub/apps/remote/internal/config"
	"github.com/zeremit/yoto-hub/apps/remote/internal/metrics"
	"github.com/zeremit/yoto-hub/apps/remote/internal/store"
)

const (
	BrokerURL      = "wss://aqrphjqbp3u2z-ats.iot.eu-west-2.amazonaws.com/mqtt"
	DevicesAPIURL  = "https://api.yotoplay.com/device-v2/devices/mine"
	tokenMarginSec = 300
)

type apiDevice struct {
	DeviceID    string `json:"deviceId"`
	Name        string `json:"name"`
	DeviceType  string `json:"deviceType"`
	FWVersion   string `json:"fwVersion"`
	Online      bool   `json:"online"`
}

// Watcher maintains Yoto OAuth freshness, device discovery, and persistent MQTT listeners.
type Watcher struct {
	cfg    config.Config
	store  *store.Store
	oauth  *auth.YotoOAuthClient
	prom   *metrics.Metrics
	http   *http.Client
	wakeCh chan struct{}

	mu        sync.Mutex
	connected bool
	lastErr   string
	clients   []paho.Client
}

// NewWatcher creates a resilient Yoto MQTT watcher.
func NewWatcher(cfg config.Config, st *store.Store, oauth *auth.YotoOAuthClient, prom *metrics.Metrics) *Watcher {
	return &Watcher{
		cfg:    cfg,
		store:  st,
		oauth:  oauth,
		prom:   prom,
		http:   &http.Client{Timeout: 15 * time.Second},
		wakeCh: make(chan struct{}, 1),
	}
}

// Wake interrupts reconnect/wait sleeps after a fresh web OAuth login.
func (w *Watcher) Wake() {
	select {
	case w.wakeCh <- struct{}{}:
	default:
	}
}

// Status reports current MQTT connectivity and latest error string.
func (w *Watcher) Status() (bool, string) {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.connected, w.lastErr
}

func (w *Watcher) setStatus(ok bool, errMsg string) {
	w.mu.Lock()
	w.connected = ok
	w.lastErr = errMsg
	w.mu.Unlock()
	if ok {
		w.prom.MQTTConnected.Set(1)
	} else {
		w.prom.MQTTConnected.Set(0)
	}
}

// Run runs the watcher loop until ctx is canceled.
func (w *Watcher) Run(ctx context.Context) {
	backoff := 5 * time.Second
	for {
		if ctx.Err() != nil {
			w.disconnectAll()
			return
		}
		err := w.runOnce(ctx)
		if ctx.Err() != nil {
			w.disconnectAll()
			return
		}
		if err != nil {
			log.Printf("MQTT watcher: %v (retry in %s)", err, backoff)
			w.setStatus(false, err.Error())
		}
		select {
		case <-ctx.Done():
			w.disconnectAll()
			return
		case <-w.wakeCh:
			backoff = 2 * time.Second
		case <-time.After(backoff):
			if backoff < 2*time.Minute {
				backoff *= 2
			}
		}
	}
}

func (w *Watcher) ensureAccessToken() (*auth.YotoTokens, error) {
	tok, err := w.store.LoadYotoTokens()
	if err != nil {
		return nil, err
	}
	if tok == nil {
		if w.cfg.YotoRefreshToken != "" && w.cfg.YotoClientID != "" {
			tok = &auth.YotoTokens{ClientID: w.cfg.YotoClientID, RefreshToken: w.cfg.YotoRefreshToken}
		} else {
			w.prom.OAuthValid.Set(0)
			return nil, fmt.Errorf("yoto oauth not connected yet (open /remote/auth/yoto)")
		}
	}
	clientID := tok.ClientID
	if clientID == "" {
		clientID = w.cfg.YotoClientID
	}
	if tok.AccessToken == "" || time.Now().Unix() >= tok.ExpiresAt-tokenMarginSec {
		if tok.RefreshToken == "" || clientID == "" {
			w.prom.OAuthValid.Set(0)
			return nil, fmt.Errorf("missing refresh_token or YOTO_CLIENT_ID")
		}
		refreshed, err := w.oauth.Refresh(clientID, tok.RefreshToken)
		if err != nil {
			w.prom.OAuthValid.Set(0)
			return nil, fmt.Errorf("oauth refresh failed: %w", err)
		}
		if err := w.store.SaveYotoTokens(refreshed); err != nil {
			return nil, err
		}
		tok = &refreshed
	}
	w.prom.OAuthValid.Set(1)
	return tok, nil
}

func (w *Watcher) fetchDevices(token string) ([]apiDevice, error) {
	req, err := http.NewRequest(http.MethodGet, DevicesAPIURL, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", "Bearer "+token)
	req.Header.Set("User-Agent", "yoto-hub-remote/1.0")
	resp, err := w.http.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return nil, err
	}
	if resp.StatusCode >= 400 {
		return nil, fmt.Errorf("devices API HTTP %d: %s", resp.StatusCode, string(body))
	}
	var out struct {
		Devices []apiDevice `json:"devices"`
	}
	if err := json.Unmarshal(body, &out); err != nil {
		return nil, err
	}
	return out.Devices, nil
}

func (w *Watcher) fetchDigestOffsets() []store.BlockOffset {
	if w.cfg.DigestURL == "" || w.cfg.DigestToken == "" {
		return nil
	}
	url := fmt.Sprintf("%s/%s/state", w.cfg.DigestURL, w.cfg.DigestToken)
	resp, err := w.http.Get(url)
	if err != nil {
		return nil
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return nil
	}
	var payload struct {
		LastRender *struct {
			BlockOffsets []store.BlockOffset `json:"block_offsets"`
		} `json:"last_render"`
	}
	if err := json.NewDecoder(io.LimitReader(resp.Body, 1<<20)).Decode(&payload); err != nil || payload.LastRender == nil {
		return nil
	}
	return payload.LastRender.BlockOffsets
}

func (w *Watcher) runOnce(ctx context.Context) error {
	tok, err := w.ensureAccessToken()
	if err != nil {
		return err
	}
	devices, err := w.fetchDevices(tok.AccessToken)
	if err != nil {
		return err
	}
	if len(devices) == 0 {
		return fmt.Errorf("no Yoto devices found on account")
	}

	w.disconnectAll()
	var active []paho.Client
	dropCh := make(chan error, len(devices))

	for _, d := range devices {
		_ = w.store.UpsertDeviceInfo(d.DeviceID, d.Name, d.DeviceType, d.FWVersion, d.Online)
		cli := w.connectDevice(d, tok.AccessToken, dropCh)
		if cli != nil {
			active = append(active, cli)
		}
	}
	if len(active) == 0 {
		return fmt.Errorf("failed to connect MQTT for any device")
	}
	w.mu.Lock()
	w.clients = active
	w.mu.Unlock()
	w.setStatus(true, "")
	log.Printf("MQTT connected for %d device(s)", len(active))

	// Refresh gauges from DB immediately on startup.
	if devs, err := w.store.ListDevices(); err == nil {
		for _, dv := range devs {
			w.prom.UpdateDevice(dv)
		}
	}

	refreshTicker := time.NewTicker(10 * time.Minute)
	pruneTicker := time.NewTicker(6 * time.Hour)
	defer refreshTicker.Stop()
	defer pruneTicker.Stop()

	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-w.wakeCh:
			return fmt.Errorf("reconnecting after OAuth update")
		case err := <-dropCh:
			return err
		case <-refreshTicker.C:
			if newTok, err := w.ensureAccessToken(); err != nil {
				return err
			} else if newTok.AccessToken != tok.AccessToken {
				return fmt.Errorf("rotating MQTT session with refreshed OAuth token")
			}
		case <-pruneTicker.C:
			_ = w.store.PruneOldEvents(w.cfg.RetentionDays, time.Now().Unix())
		}
	}
}

func (w *Watcher) connectDevice(d apiDevice, token string, dropCh chan<- error) paho.Client {
	opts := paho.NewClientOptions().
		AddBroker(BrokerURL).
		SetClientID("DASH" + d.DeviceID).
		SetUsername(d.DeviceID + "?x-amz-customauthorizer-name=PublicJWTAuthorizer").
		SetPassword(token).
		SetKeepAlive(45 * time.Second).
		SetPingTimeout(15 * time.Second).
		SetAutoReconnect(false).
		SetTLSConfig(&tls.Config{MinVersion: tls.VersionTLS12})

	devID := d.DeviceID
	opts.SetOnConnectHandler(func(c paho.Client) {
		topics := map[string]byte{
			fmt.Sprintf("device/%s/data/events", devID): 0,
			fmt.Sprintf("device/%s/data/status", devID): 0,
			fmt.Sprintf("device/%s/response", devID):    0,
		}
		tok := c.SubscribeMultiple(topics, nil)
		if tok.Wait() && tok.Error() != nil {
			log.Printf("MQTT subscribe failed for %s: %v", devID, tok.Error())
		}
	})
	opts.SetConnectionLostHandler(func(_ paho.Client, err error) {
		select {
		case dropCh <- fmt.Errorf("device %s connection lost: %w", devID, err):
		default:
		}
	})
	opts.SetDefaultPublishHandler(func(_ paho.Client, msg paho.Message) {
		w.handleMessage(devID, msg.Topic(), msg.Payload())
	})

	cli := paho.NewClient(opts)
	if tok := cli.Connect(); tok.Wait() && tok.Error() != nil {
		log.Printf("MQTT connect failed for %s: %v", devID, tok.Error())
		return nil
	}
	return cli
}

func (w *Watcher) handleMessage(deviceID, topic string, payload []byte) {
	now := time.Now().Unix()
	_ = w.store.LogMQTTEvent(deviceID, topic, payload, now)

	switch {
	case strings.HasSuffix(topic, "/data/status"):
		w.prom.MQTTEvents.WithLabelValues("status").Inc()
		if dev, err := w.store.ApplyStatusPayload(deviceID, payload, now); err == nil && dev != nil {
			w.prom.UpdateDevice(*dev)
		}
	case strings.HasSuffix(topic, "/data/events"):
		w.prom.MQTTEvents.WithLabelValues("events").Inc()
		dev, outcome, err := w.store.ApplyEventPayload(deviceID, payload, now, w.cfg.DigestStreamMatch, w.fetchDigestOffsets)
		if err == nil && dev != nil {
			w.prom.UpdateDevice(*dev)
		}
		if outcome != nil && outcome.AddedSeconds > 0 {
			w.prom.ListenedSecs.WithLabelValues(deviceID, outcome.AppKind).Add(float64(outcome.AddedSeconds))
		}
	default:
		w.prom.MQTTEvents.WithLabelValues("response").Inc()
	}
}

func (w *Watcher) disconnectAll() {
	w.mu.Lock()
	clients := w.clients
	w.clients = nil
	w.mu.Unlock()
	for _, c := range clients {
		c.Disconnect(250)
	}
}
