package store

import (
	"testing"
	"time"
)

func TestStore_V3EHardwarePayloadsAndSessions(t *testing.T) {
	st, err := Open(":memory:")
	if err != nil {
		t.Fatalf("Open: %v", err)
	}
	defer st.Close()

	if err := st.UpsertDeviceInfo("dev1", "Timur Yoto", "v3e", "v2.23.5", true); err != nil {
		t.Fatalf("UpsertDeviceInfo: %v", err)
	}

	// Real hardware v3e status payload captured in live session
	statusJSON := []byte(`{
		"status": {
			"fwVersion": "v2.23.5",
			"productType": "v3e",
			"batteryLevel": 71,
			"charging": 0,
			"activeCard": "PYExV",
			"cardInserted": 1,
			"nightlightMode": "off"
		}
	}`)
	dev, err := st.ApplyStatusPayload("dev1", statusJSON, 1797288890)
	if err != nil {
		t.Fatalf("ApplyStatusPayload: %v", err)
	}
	if dev.BatteryLevel != 71 || dev.ActiveCard != "PYExV" || !dev.CardInserted || dev.NightlightMode != "off" {
		t.Fatalf("unexpected device state: %+v", dev)
	}

	offsets := []BlockOffset{
		{Block: "intro", Start: 0, End: 20},
		{Block: "weather", Start: 20, End: 50},
		{Block: "schedule", Start: 50, End: 90},
		{Block: "outro", Start: 90, End: 110},
	}
	offsetsFn := func() []BlockOffset { return offsets }

	// 1. Initial playing event (Yoto v3e starts without trackTitle)
	ev1 := []byte(`{"cardId":"PYExV","volume":5,"volumeMax":16,"playbackStatus":"playing","eventUtc":1797288893}`)
	_, out, err := st.ApplyEventPayload("dev1", ev1, 1797288893, "/digest/", offsetsFn)
	if err != nil {
		t.Fatalf("ApplyEventPayload 1: %v", err)
	}
	if out.Session == nil || out.Session.Status != "playing" {
		t.Fatalf("expected active playing session, got %+v", out.Session)
	}

	// 2. Late track metadata event 2s later identifies digest stream
	ev2 := []byte(`{"cardId":"PYExV","chapterKey":"00","trackTitle":"https://yoto.kharevich.com/digest/abc/episode.mp3","trackKey":"01","eventUtc":1797288895}`)
	_, out, err = st.ApplyEventPayload("dev1", ev2, 1797288895, "/digest/", offsetsFn)
	if err != nil {
		t.Fatalf("ApplyEventPayload 2: %v", err)
	}
	if !out.Session.IsDigest || len(out.Session.BlockOffsets) != 4 {
		t.Fatalf("expected open session to be enriched as digest with offsets, got %+v", out.Session)
	}

	// 3. Paused after 58s (at eventUtc 1797288951)
	ev3 := []byte(`{"playbackStatus":"paused","eventUtc":1797288951}`)
	_, out, err = st.ApplyEventPayload("dev1", ev3, 1797288951, "/digest/", offsetsFn)
	if err != nil {
		t.Fatalf("ApplyEventPayload 3: %v", err)
	}
	if out.AddedSeconds != 58 || out.AppKind != "digest" {
		t.Fatalf("expected AddedSeconds=58 AppKind=digest, got %+v", out)
	}

	// 4. Resumed at 1797289021, stopped at 1797289086 (+65s -> total 123s)
	ev4 := []byte(`{"playbackStatus":"playing","eventUtc":1797289021}`)
	if _, _, err := st.ApplyEventPayload("dev1", ev4, 1797289021, "/digest/", offsetsFn); err != nil {
		t.Fatalf("ApplyEventPayload 4: %v", err)
	}
	ev5 := []byte(`{"cardId":"none","playbackStatus":"stopped","eventUtc":1797289086}`)
	_, out, err = st.ApplyEventPayload("dev1", ev5, 1797289086, "/digest/", offsetsFn)
	if err != nil {
		t.Fatalf("ApplyEventPayload 5: %v", err)
	}
	if out.AddedSeconds != 65 || out.Session.ActiveSeconds != 123 || out.Session.Status != "stopped" {
		t.Fatalf("expected cumulative ActiveSeconds=123 stopped, got %+v (added=%d)", out.Session, out.AddedSeconds)
	}
	if len(out.Session.BlocksHeard) != 4 {
		t.Fatalf("expected all 4 blocks heard, got %v", out.Session.BlocksHeard)
	}

	// Verify PlaybackSummaryForDate for local date of eventUtc 1797288893
	dateStr := time.Unix(1797288893, 0).In(time.UTC).Format("2006-01-02")
	sum, err := st.PlaybackSummaryForDate(dateStr, time.UTC)
	if err != nil {
		t.Fatalf("PlaybackSummaryForDate: %v", err)
	}
	if sum.TotalSeconds != 123 || !sum.Completed || len(sum.BlocksHeard) != 4 || len(sum.Sessions) != 1 {
		t.Fatalf("unexpected playback summary: %+v", sum)
	}
}

func TestStore_PruneOldEvents(t *testing.T) {
	st, err := Open(":memory:")
	if err != nil {
		t.Fatalf("Open: %v", err)
	}
	defer st.Close()

	now := int64(1800000000)
	if err := st.LogMQTTEvent("dev1", "t/old", []byte(`{}`), now-int64(10*86400)); err != nil {
		t.Fatalf("LogMQTTEvent old: %v", err)
	}
	if err := st.LogMQTTEvent("dev1", "t/new", []byte(`{}`), now-int64(86400)); err != nil {
		t.Fatalf("LogMQTTEvent new: %v", err)
	}
	if err := st.PruneOldEvents(7, now); err != nil {
		t.Fatalf("PruneOldEvents: %v", err)
	}
	var cnt int
	if err := st.db.QueryRow(`SELECT COUNT(*) FROM mqtt_events_log`).Scan(&cnt); err != nil {
		t.Fatalf("count query: %v", err)
	}
	if cnt != 1 {
		t.Fatalf("expected 1 retained event after prune, got %d", cnt)
	}
}
