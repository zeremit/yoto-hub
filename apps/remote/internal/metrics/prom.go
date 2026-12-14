package metrics

import (
	"fmt"
	"net/http"
	"sync"

	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promhttp"
	"github.com/zeremit/yoto-hub/apps/remote/internal/store"
)

// Metrics holds Prometheus counters and gauges for the remote daemon and Yoto hardware.
type Metrics struct {
	Registry       *prometheus.Registry
	MQTTConnected  prometheus.Gauge
	OAuthValid     prometheus.Gauge
	MQTTEvents     *prometheus.CounterVec
	ListenedSecs   *prometheus.CounterVec
	PlayerOnline   *prometheus.GaugeVec
	BatteryLevel   *prometheus.GaugeVec
	Charging       *prometheus.GaugeVec
	Volume         *prometheus.GaugeVec
	CardInserted   *prometheus.GaugeVec
	Playing        *prometheus.GaugeVec
	mu             sync.Mutex
	knownDevices   map[string]string
}

// New creates an isolated Prometheus registry and registers all remote/player metrics.
func New() *Metrics {
	reg := prometheus.NewRegistry()
	m := &Metrics{
		Registry: reg,
		MQTTConnected: prometheus.NewGauge(prometheus.GaugeOpts{
			Name: "yoto_remote_mqtt_connected",
			Help: "1 if Yoto MQTT client is connected, else 0",
		}),
		OAuthValid: prometheus.NewGauge(prometheus.GaugeOpts{
			Name: "yoto_remote_oauth_valid",
			Help: "1 if valid Yoto OAuth tokens are loaded, else 0",
		}),
		MQTTEvents: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "yoto_remote_mqtt_events_total",
			Help: "Total MQTT messages received by topic kind",
		}, []string{"kind"}),
		ListenedSecs: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "yoto_player_listened_seconds_total",
			Help: "Accumulated active listening seconds reported via MQTT playback transitions",
		}, []string{"device_id", "app"}),
		PlayerOnline: prometheus.NewGaugeVec(prometheus.GaugeOpts{
			Name: "yoto_player_online",
			Help: "1 if the Yoto player is online, else 0",
		}, []string{"device_id", "name"}),
		BatteryLevel: prometheus.NewGaugeVec(prometheus.GaugeOpts{
			Name: "yoto_player_battery_level",
			Help: "Yoto player battery percentage (0-100)",
		}, []string{"device_id", "name"}),
		Charging: prometheus.NewGaugeVec(prometheus.GaugeOpts{
			Name: "yoto_player_charging",
			Help: "1 if Yoto player is charging, else 0",
		}, []string{"device_id", "name"}),
		Volume: prometheus.NewGaugeVec(prometheus.GaugeOpts{
			Name: "yoto_player_volume",
			Help: "Current Yoto player volume",
		}, []string{"device_id", "name"}),
		CardInserted: prometheus.NewGaugeVec(prometheus.GaugeOpts{
			Name: "yoto_player_card_inserted",
			Help: "1 if a physical card is inserted, else 0",
		}, []string{"device_id", "name"}),
		Playing: prometheus.NewGaugeVec(prometheus.GaugeOpts{
			Name: "yoto_player_playing",
			Help: "1 if the Yoto player is currently playing, else 0",
		}, []string{"device_id", "name"}),
		knownDevices: make(map[string]string),
	}
	reg.MustRegister(
		m.MQTTConnected, m.OAuthValid, m.MQTTEvents, m.ListenedSecs,
		m.PlayerOnline, m.BatteryLevel, m.Charging, m.Volume, m.CardInserted, m.Playing,
	)
	return m
}

// UpdateDevice updates all hardware telemetry gauges for one player.
func (m *Metrics) UpdateDevice(d store.DeviceState) {
	labelName := d.Name
	if labelName == "" {
		labelName = d.DeviceID
	}
	m.mu.Lock()
	if prev, ok := m.knownDevices[d.DeviceID]; ok && prev != labelName {
		m.PlayerOnline.DeleteLabelValues(d.DeviceID, prev)
		m.BatteryLevel.DeleteLabelValues(d.DeviceID, prev)
		m.Charging.DeleteLabelValues(d.DeviceID, prev)
		m.Volume.DeleteLabelValues(d.DeviceID, prev)
		m.CardInserted.DeleteLabelValues(d.DeviceID, prev)
		m.Playing.DeleteLabelValues(d.DeviceID, prev)
	}
	m.knownDevices[d.DeviceID] = labelName
	m.mu.Unlock()

	boolFloat := func(b bool) float64 {
		if b {
			return 1
		}
		return 0
	}
	m.PlayerOnline.WithLabelValues(d.DeviceID, labelName).Set(boolFloat(d.Online))
	m.BatteryLevel.WithLabelValues(d.DeviceID, labelName).Set(float64(d.BatteryLevel))
	m.Charging.WithLabelValues(d.DeviceID, labelName).Set(boolFloat(d.Charging))
	m.Volume.WithLabelValues(d.DeviceID, labelName).Set(float64(d.Volume))
	m.CardInserted.WithLabelValues(d.DeviceID, labelName).Set(boolFloat(d.CardInserted))
	m.Playing.WithLabelValues(d.DeviceID, labelName).Set(boolFloat(d.PlaybackStatus == "playing"))
}

// Handler returns the Prometheus HTTP handler for /metrics.
func (m *Metrics) Handler() http.Handler {
	return promhttp.HandlerFor(m.Registry, promhttp.HandlerOpts{})
}

// StartServer starts a dedicated internal HTTP metrics server on port (> 0).
func (m *Metrics) StartServer(port int) *http.Server {
	if port <= 0 {
		return nil
	}
	mux := http.NewServeMux()
	mux.Handle("/metrics", m.Handler())
	srv := &http.Server{
		Addr:    fmt.Sprintf("0.0.0.0:%d", port),
		Handler: mux,
	}
	go func() {
		_ = srv.ListenAndServe()
	}()
	return srv
}
