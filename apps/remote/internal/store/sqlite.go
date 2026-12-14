package store

import (
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"time"

	"github.com/zeremit/yoto-hub/apps/remote/internal/auth"
	_ "modernc.org/sqlite"
)

const maxIntervalClamp = 7200 // 2h cap per single interval to guard against clock jumps

// Store wraps SQLite persistence for Yoto OAuth, device states, and playback sessions.
type Store struct {
	db *sql.DB
	mu sync.Mutex
}

// Open initializes (and migrates) the SQLite database at dbPath.
func Open(dbPath string) (*Store, error) {
	if dbPath != ":memory:" {
		if err := os.MkdirAll(filepath.Dir(dbPath), 0o755); err != nil {
			return nil, err
		}
	}
	dsn := dbPath
	if dbPath != ":memory:" {
		dsn = fmt.Sprintf("file:%s?_pragma=busy_timeout(5000)&_pragma=journal_mode(WAL)", dbPath)
	}
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, err
	}
	if dbPath == ":memory:" {
		db.SetMaxOpenConns(1)
	}
	s := &Store{db: db}
	if err := s.migrate(); err != nil {
		_ = db.Close()
		return nil, err
	}
	return s, nil
}

// Close closes the underlying database connection.
func (s *Store) Close() error {
	return s.db.Close()
}

func (s *Store) migrate() error {
	const schema = `
	CREATE TABLE IF NOT EXISTS yoto_oauth (
		id INTEGER PRIMARY KEY CHECK (id = 1),
		client_id TEXT NOT NULL,
		access_token TEXT NOT NULL,
		refresh_token TEXT NOT NULL,
		expires_at INTEGER NOT NULL,
		updated_at INTEGER NOT NULL
	);
	CREATE TABLE IF NOT EXISTS device_state (
		device_id TEXT PRIMARY KEY,
		name TEXT NOT NULL DEFAULT '',
		product_type TEXT NOT NULL DEFAULT '',
		fw_version TEXT NOT NULL DEFAULT '',
		online INTEGER NOT NULL DEFAULT 0,
		battery_level INTEGER NOT NULL DEFAULT 0,
		charging INTEGER NOT NULL DEFAULT 0,
		volume INTEGER NOT NULL DEFAULT 0,
		volume_max INTEGER NOT NULL DEFAULT 16,
		nightlight_mode TEXT NOT NULL DEFAULT '',
		card_inserted INTEGER NOT NULL DEFAULT 0,
		active_card TEXT NOT NULL DEFAULT '',
		playback_status TEXT NOT NULL DEFAULT '',
		track_title TEXT NOT NULL DEFAULT '',
		updated_at INTEGER NOT NULL DEFAULT 0,
		raw_status_json TEXT NOT NULL DEFAULT '{}'
	);
	CREATE TABLE IF NOT EXISTS playback_sessions (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		device_id TEXT NOT NULL,
		card_id TEXT NOT NULL DEFAULT '',
		track_title TEXT NOT NULL DEFAULT '',
		is_digest INTEGER NOT NULL DEFAULT 0,
		started_at INTEGER NOT NULL,
		interval_start_utc INTEGER NOT NULL DEFAULT 0,
		last_event_at INTEGER NOT NULL,
		ended_at INTEGER NOT NULL DEFAULT 0,
		active_seconds INTEGER NOT NULL DEFAULT 0,
		status TEXT NOT NULL,
		blocks_heard_json TEXT NOT NULL DEFAULT '[]',
		block_offsets_json TEXT NOT NULL DEFAULT '[]'
	);
	CREATE INDEX IF NOT EXISTS idx_sessions_started ON playback_sessions(started_at DESC);
	CREATE TABLE IF NOT EXISTS mqtt_events_log (
		id INTEGER PRIMARY KEY AUTOINCREMENT,
		device_id TEXT NOT NULL,
		topic TEXT NOT NULL,
		payload_json TEXT NOT NULL,
		created_at INTEGER NOT NULL
	);
	CREATE INDEX IF NOT EXISTS idx_mqtt_log_created ON mqtt_events_log(created_at);
	`
	_, err := s.db.Exec(schema)
	return err
}

// SaveYotoTokens persists OAuth tokens cleanly (single-row upsert).
func (s *Store) SaveYotoTokens(tok auth.YotoTokens) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	_, err := s.db.Exec(`
		INSERT INTO yoto_oauth (id, client_id, access_token, refresh_token, expires_at, updated_at)
		VALUES (1, ?, ?, ?, ?, ?)
		ON CONFLICT(id) DO UPDATE SET
			client_id=excluded.client_id,
			access_token=excluded.access_token,
			refresh_token=excluded.refresh_token,
			expires_at=excluded.expires_at,
			updated_at=excluded.updated_at
	`, tok.ClientID, tok.AccessToken, tok.RefreshToken, tok.ExpiresAt, time.Now().Unix())
	return err
}

// LoadYotoTokens returns stored OAuth tokens, or nil if not connected yet.
func (s *Store) LoadYotoTokens() (*auth.YotoTokens, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var t auth.YotoTokens
	err := s.db.QueryRow(`
		SELECT client_id, access_token, refresh_token, expires_at FROM yoto_oauth WHERE id = 1
	`).Scan(&t.ClientID, &t.AccessToken, &t.RefreshToken, &t.ExpiresAt)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &t, nil
}

// UpsertDeviceInfo stores device metadata from GET /device-v2/devices/mine.
func (s *Store) UpsertDeviceInfo(deviceID, name, productType, fw string, online bool) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	onInt := 0
	if online {
		onInt = 1
	}
	_, err := s.db.Exec(`
		INSERT INTO device_state (device_id, name, product_type, fw_version, online, updated_at)
		VALUES (?, ?, ?, ?, ?, ?)
		ON CONFLICT(device_id) DO UPDATE SET
			name=CASE WHEN excluded.name != '' THEN excluded.name ELSE device_state.name END,
			product_type=CASE WHEN excluded.product_type != '' THEN excluded.product_type ELSE device_state.product_type END,
			fw_version=CASE WHEN excluded.fw_version != '' THEN excluded.fw_version ELSE device_state.fw_version END,
			online=excluded.online,
			updated_at=excluded.updated_at
	`, deviceID, name, productType, fw, onInt, time.Now().Unix())
	return err
}

// LogMQTTEvent appends a raw MQTT message for diagnostics.
func (s *Store) LogMQTTEvent(deviceID, topic string, payload []byte, nowUnix int64) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	_, err := s.db.Exec(
		`INSERT INTO mqtt_events_log (device_id, topic, payload_json, created_at) VALUES (?, ?, ?, ?)`,
		deviceID, topic, string(payload), nowUnix,
	)
	return err
}

// PruneOldEvents removes diagnostic MQTT log entries older than retentionDays.
func (s *Store) PruneOldEvents(retentionDays int, nowUnix int64) error {
	if retentionDays <= 0 {
		return nil
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	cutoff := nowUnix - int64(retentionDays)*86400
	_, err := s.db.Exec(`DELETE FROM mqtt_events_log WHERE created_at < ?`, cutoff)
	return err
}

// ApplyStatusPayload parses device/{id}/data/status and updates device_state.
func (s *Store) ApplyStatusPayload(deviceID string, raw []byte, nowUnix int64) (*DeviceState, error) {
	var env statusEnvelope
	if err := json.Unmarshal(raw, &env); err != nil {
		return nil, err
	}
	st := env.statusFields
	if env.Status != nil {
		st = *env.Status
	}
	s.mu.Lock()
	defer s.mu.Unlock()

	cur, err := s.getDeviceLocked(deviceID)
	if err != nil {
		return nil, err
	}
	cur.Online = true
	cur.UpdatedAt = nowUnix
	if st.FWVersion != "" {
		cur.FWVersion = st.FWVersion
	}
	if st.ProductType != "" {
		cur.ProductType = st.ProductType
	}
	if st.BatteryLevel != nil {
		cur.BatteryLevel = *st.BatteryLevel
	}
	if st.Charging != nil {
		cur.Charging = *st.Charging != 0
	}
	if st.CardInserted != nil {
		cur.CardInserted = *st.CardInserted != 0
	}
	if st.ActiveCard != "" {
		cur.ActiveCard = st.ActiveCard
	}
	if st.NightlightMode != "" {
		cur.NightlightMode = st.NightlightMode
	}
	if err := s.saveDeviceLocked(cur, string(raw)); err != nil {
		return nil, err
	}
	return &cur, nil
}

// ApplyEventPayload updates device_state and playback_sessions from device/{id}/data/events.
func (s *Store) ApplyEventPayload(
	deviceID string,
	raw []byte,
	nowUnix int64,
	digestMatch string,
	offsetsFn func() []BlockOffset,
) (*DeviceState, *EventOutcome, error) {
	var ev eventPayload
	if err := json.Unmarshal(raw, &ev); err != nil {
		return nil, nil, err
	}
	evTime := ev.EventUTC
	if evTime <= 0 {
		evTime = nowUnix
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	cur, err := s.getDeviceLocked(deviceID)
	if err != nil {
		return nil, nil, err
	}
	cur.Online = true
	cur.UpdatedAt = nowUnix
	if ev.Volume != nil {
		cur.Volume = *ev.Volume
	}
	if ev.VolumeMax != nil && *ev.VolumeMax > 0 {
		cur.VolumeMax = *ev.VolumeMax
	}
	if ev.CardID != "" {
		if ev.CardID == "none" {
			cur.ActiveCard = ""
			cur.CardInserted = false
			cur.TrackTitle = ""
		} else {
			cur.ActiveCard = ev.CardID
			cur.CardInserted = true
		}
	}
	if ev.TrackTitle != "" {
		cur.TrackTitle = ev.TrackTitle
	}
	if ev.PlaybackStatus != "" {
		cur.PlaybackStatus = ev.PlaybackStatus
	}
	if err := s.saveDeviceLocked(cur, ""); err != nil {
		return nil, nil, err
	}

	outcome, err := s.updateSessionLocked(deviceID, cur, ev, evTime, digestMatch, offsetsFn)
	if err != nil {
		return &cur, nil, err
	}
	return &cur, outcome, nil
}

func (s *Store) updateSessionLocked(
	deviceID string,
	dev DeviceState,
	ev eventPayload,
	evTime int64,
	digestMatch string,
	offsetsFn func() []BlockOffset,
) (*EventOutcome, error) {
	openSess, err := s.getOpenSessionLocked(deviceID)
	if err != nil {
		return nil, err
	}

	// If card/track switched while another session was open, finalize the previous one.
	if openSess != nil && ev.CardID != "" && ev.CardID != "none" && openSess.CardID != "" && openSess.CardID != ev.CardID {
		_, err := s.finishSessionLocked(openSess, evTime, "stopped", offsetsFn)
		if err != nil {
			return nil, err
		}
		openSess = nil
	}

	// Enrich metadata on an open session (Yoto emits trackTitle 1-2s after playing starts).
	if openSess != nil {
		changed := false
		if ev.CardID != "" && ev.CardID != "none" && openSess.CardID == "" {
			openSess.CardID = ev.CardID
			changed = true
		}
		if ev.TrackTitle != "" && openSess.TrackTitle == "" {
			openSess.TrackTitle = ev.TrackTitle
			openSess.IsDigest = isDigestTrack(ev.TrackTitle, digestMatch)
			if openSess.IsDigest && len(openSess.BlockOffsets) == 0 && offsetsFn != nil {
				openSess.BlockOffsets = offsetsFn()
			}
			changed = true
		}
		if changed {
			if err := s.persistSessionLocked(openSess); err != nil {
				return nil, err
			}
		}
	}

	out := &EventOutcome{Session: openSess}
	switch ev.PlaybackStatus {
	case "playing":
		if openSess != nil {
			if openSess.Status == "paused" {
				openSess.Status = "playing"
				openSess.IntervalStartUTC = evTime
				openSess.LastEventAt = evTime
				if err := s.persistSessionLocked(openSess); err != nil {
					return nil, err
				}
			}
			out.Session = openSess
		} else {
			title := ev.TrackTitle
			if title == "" {
				title = dev.TrackTitle
			}
			card := ev.CardID
			if card == "" || card == "none" {
				card = dev.ActiveCard
			}
			isDig := isDigestTrack(title, digestMatch)
			var offs []BlockOffset
			if isDig && offsetsFn != nil {
				offs = offsetsFn()
			}
			sess := &PlaybackSession{
				DeviceID:         deviceID,
				CardID:           card,
				TrackTitle:       title,
				IsDigest:         isDig,
				StartedAt:        evTime,
				IntervalStartUTC: evTime,
				LastEventAt:      evTime,
				Status:           "playing",
				BlockOffsets:     offs,
			}
			if err := s.insertSessionLocked(sess); err != nil {
				return nil, err
			}
			out.Session = sess
		}
	case "paused", "stopped":
		if openSess != nil {
			added, err := s.finishSessionLocked(openSess, evTime, ev.PlaybackStatus, offsetsFn)
			if err != nil {
				return nil, err
			}
			out.Session = openSess
			out.AddedSeconds = added
		}
	}

	if out.Session != nil {
		if out.Session.IsDigest {
			out.AppKind = "digest"
		} else {
			out.AppKind = "other"
		}
	}
	return out, nil
}

func (s *Store) finishSessionLocked(
	sess *PlaybackSession,
	evTime int64,
	newStatus string,
	offsetsFn func() []BlockOffset,
) (int64, error) {
	var added int64
	if sess.IntervalStartUTC > 0 && evTime > sess.IntervalStartUTC {
		d := evTime - sess.IntervalStartUTC
		if d > maxIntervalClamp {
			d = maxIntervalClamp
		}
		added = d
		sess.ActiveSeconds += added
	}
	sess.IntervalStartUTC = 0
	sess.LastEventAt = evTime
	sess.Status = newStatus
	if newStatus == "stopped" {
		sess.EndedAt = evTime
	}
	if sess.IsDigest {
		if len(sess.BlockOffsets) == 0 && offsetsFn != nil {
			sess.BlockOffsets = offsetsFn()
		}
		sess.BlocksHeard, _ = ComputeBlocksHeard(sess.BlockOffsets, sess.ActiveSeconds)
	}
	return added, s.persistSessionLocked(sess)
}

func (s *Store) getDeviceLocked(deviceID string) (DeviceState, error) {
	var cur DeviceState
	var onlineInt, chgInt, cardInt int
	err := s.db.QueryRow(`
		SELECT device_id, name, product_type, fw_version, online, battery_level, charging,
		       volume, volume_max, nightlight_mode, card_inserted, active_card, playback_status, track_title, updated_at
		FROM device_state WHERE device_id = ?
	`, deviceID).Scan(
		&cur.DeviceID, &cur.Name, &cur.ProductType, &cur.FWVersion, &onlineInt, &cur.BatteryLevel, &chgInt,
		&cur.Volume, &cur.VolumeMax, &cur.NightlightMode, &cardInt, &cur.ActiveCard, &cur.PlaybackStatus, &cur.TrackTitle, &cur.UpdatedAt,
	)
	if errors.Is(err, sql.ErrNoRows) {
		return DeviceState{DeviceID: deviceID, VolumeMax: 16}, nil
	}
	if err != nil {
		return DeviceState{}, err
	}
	cur.Online = onlineInt != 0
	cur.Charging = chgInt != 0
	cur.CardInserted = cardInt != 0
	return cur, nil
}

func (s *Store) saveDeviceLocked(d DeviceState, rawStatus string) error {
	onInt, chgInt, cardInt := 0, 0, 0
	if d.Online {
		onInt = 1
	}
	if d.Charging {
		chgInt = 1
	}
	if d.CardInserted {
		cardInt = 1
	}
	if rawStatus == "" {
		rawStatus = "{}"
	}
	_, err := s.db.Exec(`
		INSERT INTO device_state (
			device_id, name, product_type, fw_version, online, battery_level, charging,
			volume, volume_max, nightlight_mode, card_inserted, active_card, playback_status,
			track_title, updated_at, raw_status_json
		) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
		ON CONFLICT(device_id) DO UPDATE SET
			name=CASE WHEN excluded.name != '' THEN excluded.name ELSE device_state.name END,
			product_type=CASE WHEN excluded.product_type != '' THEN excluded.product_type ELSE device_state.product_type END,
			fw_version=CASE WHEN excluded.fw_version != '' THEN excluded.fw_version ELSE device_state.fw_version END,
			online=excluded.online,
			battery_level=excluded.battery_level,
			charging=excluded.charging,
			volume=excluded.volume,
			volume_max=excluded.volume_max,
			nightlight_mode=excluded.nightlight_mode,
			card_inserted=excluded.card_inserted,
			active_card=excluded.active_card,
			playback_status=excluded.playback_status,
			track_title=excluded.track_title,
			updated_at=excluded.updated_at,
			raw_status_json=CASE WHEN excluded.raw_status_json != '{}' THEN excluded.raw_status_json ELSE device_state.raw_status_json END
	`, d.DeviceID, d.Name, d.ProductType, d.FWVersion, onInt, d.BatteryLevel, chgInt,
		d.Volume, d.VolumeMax, d.NightlightMode, cardInt, d.ActiveCard, d.PlaybackStatus,
		d.TrackTitle, d.UpdatedAt, rawStatus)
	return err
}

func (s *Store) getOpenSessionLocked(deviceID string) (*PlaybackSession, error) {
	var sess PlaybackSession
	var isDig int
	var blocksRaw, offsetsRaw string
	err := s.db.QueryRow(`
		SELECT id, device_id, card_id, track_title, is_digest, started_at, interval_start_utc,
		       last_event_at, ended_at, active_seconds, status, blocks_heard_json, block_offsets_json
		FROM playback_sessions
		WHERE device_id = ? AND status IN ('playing', 'paused')
		ORDER BY id DESC LIMIT 1
	`, deviceID).Scan(
		&sess.ID, &sess.DeviceID, &sess.CardID, &sess.TrackTitle, &isDig, &sess.StartedAt, &sess.IntervalStartUTC,
		&sess.LastEventAt, &sess.EndedAt, &sess.ActiveSeconds, &sess.Status, &blocksRaw, &offsetsRaw,
	)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	sess.IsDigest = isDig != 0
	sess.BlocksHeard = decodeBlocks(blocksRaw)
	sess.BlockOffsets = decodeOffsets(offsetsRaw)
	return &sess, nil
}

func (s *Store) insertSessionLocked(sess *PlaybackSession) error {
	isDig := 0
	if sess.IsDigest {
		isDig = 1
	}
	offsJSON, _ := json.Marshal(sess.BlockOffsets)
	res, err := s.db.Exec(`
		INSERT INTO playback_sessions (
			device_id, card_id, track_title, is_digest, started_at, interval_start_utc,
			last_event_at, ended_at, active_seconds, status, blocks_heard_json, block_offsets_json
		) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?)
	`, sess.DeviceID, sess.CardID, sess.TrackTitle, isDig, sess.StartedAt, sess.IntervalStartUTC,
		sess.LastEventAt, sess.EndedAt, sess.ActiveSeconds, sess.Status, string(offsJSON))
	if err != nil {
		return err
	}
	sess.ID, _ = res.LastInsertId()
	return nil
}

func (s *Store) persistSessionLocked(sess *PlaybackSession) error {
	isDig := 0
	if sess.IsDigest {
		isDig = 1
	}
	blocksJSON, _ := json.Marshal(sess.BlocksHeard)
	offsJSON, _ := json.Marshal(sess.BlockOffsets)
	_, err := s.db.Exec(`
		UPDATE playback_sessions SET
			card_id=?, track_title=?, is_digest=?, interval_start_utc=?, last_event_at=?,
			ended_at=?, active_seconds=?, status=?, blocks_heard_json=?, block_offsets_json=?
		WHERE id=?
	`, sess.CardID, sess.TrackTitle, isDig, sess.IntervalStartUTC, sess.LastEventAt,
		sess.EndedAt, sess.ActiveSeconds, sess.Status, string(blocksJSON), string(offsJSON), sess.ID)
	return err
}

// ListDevices returns all known players ordered by name/ID.
func (s *Store) ListDevices() ([]DeviceState, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	rows, err := s.db.Query(`
		SELECT device_id, name, product_type, fw_version, online, battery_level, charging,
		       volume, volume_max, nightlight_mode, card_inserted, active_card, playback_status, track_title, updated_at
		FROM device_state ORDER BY name, device_id
	`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []DeviceState
	for rows.Next() {
		var d DeviceState
		var on, chg, card int
		if err := rows.Scan(
			&d.DeviceID, &d.Name, &d.ProductType, &d.FWVersion, &on, &d.BatteryLevel, &chg,
			&d.Volume, &d.VolumeMax, &d.NightlightMode, &card, &d.ActiveCard, &d.PlaybackStatus, &d.TrackTitle, &d.UpdatedAt,
		); err != nil {
			return nil, err
		}
		d.Online = on != 0
		d.Charging = chg != 0
		d.CardInserted = card != 0
		out = append(out, d)
	}
	return out, rows.Err()
}

// ListSessions returns the newest playback sessions (up to limit).
func (s *Store) ListSessions(limit int) ([]PlaybackSession, error) {
	if limit <= 0 {
		limit = 20
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	rows, err := s.db.Query(`
		SELECT id, device_id, card_id, track_title, is_digest, started_at, interval_start_utc,
		       last_event_at, ended_at, active_seconds, status, blocks_heard_json
		FROM playback_sessions ORDER BY id DESC LIMIT ?
	`, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var out []PlaybackSession
	for rows.Next() {
		var ps PlaybackSession
		var isDig int
		var blocksRaw string
		if err := rows.Scan(
			&ps.ID, &ps.DeviceID, &ps.CardID, &ps.TrackTitle, &isDig, &ps.StartedAt, &ps.IntervalStartUTC,
			&ps.LastEventAt, &ps.EndedAt, &ps.ActiveSeconds, &ps.Status, &blocksRaw,
		); err != nil {
			return nil, err
		}
		ps.IsDigest = isDig != 0
		ps.BlocksHeard = decodeBlocks(blocksRaw)
		out = append(out, ps)
	}
	return out, rows.Err()
}

// PlaybackSummaryForDate aggregates digest listening history on a local YYYY-MM-DD date.
func (s *Store) PlaybackSummaryForDate(dateStr string, loc *time.Location) (*PlaybackSummary, error) {
	if loc == nil {
		loc = time.UTC
	}
	dayStart, err := time.ParseInLocation("2006-01-02", dateStr, loc)
	if err != nil {
		return nil, err
	}
	fromUnix := dayStart.Unix()
	toUnix := dayStart.AddDate(0, 0, 1).Unix()

	s.mu.Lock()
	defer s.mu.Unlock()
	rows, err := s.db.Query(`
		SELECT id, device_id, card_id, track_title, is_digest, started_at,
		       last_event_at, ended_at, active_seconds, status, blocks_heard_json, block_offsets_json
		FROM playback_sessions
		WHERE is_digest = 1 AND started_at >= ? AND started_at < ?
		ORDER BY id ASC
	`, fromUnix, toUnix)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	sum := &PlaybackSummary{Date: dateStr}
	heardSet := make(map[string]bool)
	for rows.Next() {
		var ps PlaybackSession
		var isDig int
		var blocksRaw, offsRaw string
		if err := rows.Scan(
			&ps.ID, &ps.DeviceID, &ps.CardID, &ps.TrackTitle, &isDig, &ps.StartedAt,
			&ps.LastEventAt, &ps.EndedAt, &ps.ActiveSeconds, &ps.Status, &blocksRaw, &offsRaw,
		); err != nil {
			return nil, err
		}
		ps.IsDigest = isDig != 0
		ps.BlocksHeard = decodeBlocks(blocksRaw)
		offs := decodeOffsets(offsRaw)
		if _, done := ComputeBlocksHeard(offs, ps.ActiveSeconds); done {
			sum.Completed = true
		}
		sum.TotalSeconds += ps.ActiveSeconds
		for _, b := range ps.BlocksHeard {
			if !heardSet[b] {
				heardSet[b] = true
				sum.BlocksHeard = append(sum.BlocksHeard, b)
			}
		}
		sum.Sessions = append(sum.Sessions, ps)
	}
	return sum, rows.Err()
}
