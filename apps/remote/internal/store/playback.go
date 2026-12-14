package store

import (
	"encoding/json"
	"strings"
)

// BlockOffset represents one digest block interval in seconds within episode.mp3.
type BlockOffset struct {
	Block string  `json:"block"`
	Start float64 `json:"start"`
	End   float64 `json:"end"`
}

// DeviceState holds the latest known telemetry for a Yoto player.
type DeviceState struct {
	DeviceID       string `json:"device_id"`
	Name           string `json:"name"`
	ProductType    string `json:"product_type"`
	FWVersion      string `json:"fw_version"`
	Online         bool   `json:"online"`
	BatteryLevel   int    `json:"battery_level"`
	Charging       bool   `json:"charging"`
	Volume         int    `json:"volume"`
	VolumeMax      int    `json:"volume_max"`
	NightlightMode string `json:"nightlight_mode"`
	CardInserted   bool   `json:"card_inserted"`
	ActiveCard     string `json:"active_card"`
	PlaybackStatus string `json:"playback_status"`
	TrackTitle     string `json:"track_title"`
	UpdatedAt      int64  `json:"updated_at"`
}

// PlaybackSession captures one continuous or paused/resumed listening session.
type PlaybackSession struct {
	ID               int64         `json:"id"`
	DeviceID         string        `json:"device_id"`
	CardID           string        `json:"card_id"`
	TrackTitle       string        `json:"track_title"`
	IsDigest         bool          `json:"is_digest"`
	StartedAt        int64         `json:"started_at"`
	IntervalStartUTC int64         `json:"-"`
	LastEventAt      int64         `json:"last_event_at"`
	EndedAt          int64         `json:"ended_at,omitempty"`
	ActiveSeconds    int64         `json:"active_seconds"`
	Status           string        `json:"status"`
	BlocksHeard      []string      `json:"blocks_heard"`
	BlockOffsets     []BlockOffset `json:"block_offsets,omitempty"`
}

// PlaybackSummary aggregates playback for a single calendar date (for /internal/playback).
type PlaybackSummary struct {
	Date         string            `json:"date"`
	TotalSeconds int64             `json:"total_seconds"`
	Completed    bool              `json:"completed"`
	BlocksHeard  []string          `json:"blocks_heard"`
	Sessions     []PlaybackSession `json:"sessions"`
}

// EventOutcome reports the result of applying one MQTT data/events payload.
type EventOutcome struct {
	Session      *PlaybackSession
	AddedSeconds int64
	AppKind      string // "digest" or "other"
}

// ComputeBlocksHeard returns blocks whose midpoint was reached by activeSeconds.
func ComputeBlocksHeard(offsets []BlockOffset, activeSeconds int64) ([]string, bool) {
	if len(offsets) == 0 || activeSeconds <= 0 {
		return nil, false
	}
	secs := float64(activeSeconds)
	var heard []string
	var maxEnd float64
	for _, b := range offsets {
		if b.End > maxEnd {
			maxEnd = b.End
		}
		threshold := (b.Start + b.End) / 2.0
		if secs >= threshold {
			heard = append(heard, b.Block)
		}
	}
	completed := maxEnd > 0 && secs >= (maxEnd-2.0)
	return heard, completed
}

type statusFields struct {
	FWVersion      string `json:"fwVersion"`
	ProductType    string `json:"productType"`
	BatteryLevel   *int   `json:"batteryLevel"`
	Charging       *int   `json:"charging"`
	ActiveCard     string `json:"activeCard"`
	CardInserted   *int   `json:"cardInserted"`
	NightlightMode string `json:"nightlightMode"`
}

type statusEnvelope struct {
	Status *statusFields `json:"status"`
	statusFields
}

type eventPayload struct {
	CardID         string `json:"cardId"`
	TrackTitle     string `json:"trackTitle"`
	PlaybackStatus string `json:"playbackStatus"`
	Volume         *int   `json:"volume"`
	VolumeMax      *int   `json:"volumeMax"`
	EventUTC       int64  `json:"eventUtc"`
}

func isDigestTrack(trackTitle, match string) bool {
	if trackTitle == "" || match == "" {
		return false
	}
	return strings.Contains(trackTitle, match)
}

func decodeBlocks(raw string) []string {
	if raw == "" {
		return nil
	}
	var out []string
	_ = json.Unmarshal([]byte(raw), &out)
	return out
}

func decodeOffsets(raw string) []BlockOffset {
	if raw == "" {
		return nil
	}
	var out []BlockOffset
	_ = json.Unmarshal([]byte(raw), &out)
	return out
}
