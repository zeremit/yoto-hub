# Digest — Architecture

## Modules
| Module | Responsibility |
|---|---|
| `digest/main.py` | FastAPI app factory, endpoints, token check, `/admin` routes |
| `digest/service.py` | `Renderer`: output files, render lock, background loop, `file_to_serve()`, `health()` |
| `digest/store.py` | `ConfigStore`: `:ro` YAML + SQLite overrides (`digest.db`) |
| `digest/admin.py`, `admin.html` | Parent web UI & API protected by Google OAuth (`web_auth.py`) |
| `digest/scheduler.py` | Pure logic: `RenderCfg`, `RenderMeta`, `render_due()`, `next_render_at()`, `choose_file()` |
| `digest/daypart.py` | Pure logic: `DaypartCfg`, `daypart_of()`, `target_date_of()`, `next_boundary_after()` |
| `digest/episode.py` | `build_segments()` runs blocks + writer; `fallback_segments()` |
| `digest/writer/` | Pluggable text writer (`local` default, `llm` with fallback to local; ADR 0004) |
| `digest/core.py` | `Context` passed to blocks |
| `digest/blocks/*` | Content blocks registered with `@block(name)` |
| `digest/config.py` | YAML loading with `${ENV}` interpolation |
| `digest/cli.py` | Local preview: transcript / MP3 |
| `digest/data/*.yaml` | Polish words, riddles |
| `yoto_common.*` | TTS, LLM, web auth, audio rendering, Russian text helpers (shared lib) |

## Block interface
```python
@block("name")
def my_block(ctx: Context, opts: dict) -> list[Segment]: ...
```
- `ctx.today`, `ctx.now` (config timezone), `ctx.config`, `ctx.http` (httpx client),
  `ctx.rng` / `ctx.pick()` (seeded by date), `ctx.name`, `ctx.name_pl`, `ctx.extra` (shared scratch).
- `Segment(text, lang="ru"|"pl", pause=seconds)` or `Segment(audio_file=Path, max_seconds, volume)`.
- Custom blocks from outside the package: `- type: "my_module:my_block"`.

## Rendering lifecycle

```mermaid
sequenceDiagram
    participant L as Background loop (every 30 s)
    participant S as scheduler.render_due()
    participant R as Renderer.render()
    participant F as data/out/
    participant Y as Yoto Player
    L->>S: now, meta.json, config mtime
    S-->>L: reason or None
    L->>R: render(reason)
    R->>R: fallback (if text changed) -> blocks -> TTS (cached) -> ffmpeg
    R->>F: episode.mp3, episode.txt, meta.json (atomic replace)
    Y->>F: GET /{token}/episode.mp3
    alt meta.date == today
        F-->>Y: episode.mp3
    else stale / missing
        F-->>Y: fallback.mp3 (and kick the loop)
    end
```

- Render reasons: `missing`, `new_day`, `config`, `daypart`, `schedule`, `daily`, `window`, `interval`, `manual`.
- One render at a time (`threading.Lock`); the loop skips if a render is in progress.
- Startup: warm up TTS models, render fallback, then the loop renders if due.
- Cost of a re-render ≈ synthesizing only changed phrases (weather) + one ffmpeg concat.

## Files (`DATA_DIR`, default `/data` -> `data/digest/` on the host)
| Path | Content |
|---|---|
| `voices/` | Piper models (auto-downloaded) |
| `tts-cache/<provider>/` | WAV per phrase (content-addressed) |
| `text-cache/` | Cached LLM-rewritten scripts (keyed by date, model, facts) |
| `silence/` | Cached pauses |
| `out/episode.mp3`, `episode.txt`, `meta.json`, `state.json` | Current episode & state |
| `out/fallback.mp3`, `fallback.txt` | Placeholder |

## Configuration
See `config.example.yaml` (commented). Sections: `child`, `timezone`, `location`, `dayparts`, `render`,
`fallback`, `writer`, `llm`, `tts`, `audio`, `blocks`, `schedule`, `countdown`, `music`.

## Runtime
- Container: `python:3.12-slim` + ffmpeg; `uvicorn digest.main:app_factory --factory` on `:8080`.
- Env: `SECRET_TOKEN` (required), `CONFIG_PATH`, `DATA_DIR`, `GOOGLE_TTS_API_KEY` (optional), `LOG_LEVEL`.
