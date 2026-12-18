# Architecture

How AnywhereInput is put together - useful before changing the server, the
client, or the capture backends.

## Overview

```
 Phone / laptop browser                Host machine
┌────────────────────┐   WebSocket   ┌───────────────────────────────────────┐
│ Browser client      │◄────────────►│ aiohttp server (asyncio event loop)    │
│ (static/, ES       │      /ws       │  ├─ WebSocketHandler (input + video)   │
│  modules)          │◄────────────►│  ├─ AudioWebSocketHandler (/ws/audio)  │
│                     │   /ws/audio   │  ├─ BroadcastManager (JPEG frames)     │
└────────────────────┘               │  ├─ MessageHandler → MouseWorker thread│
                                     │  └─ ScreenCapture (mss/PIL, executor)   │
                                     └──────────────▲────────────────────────┘
                                                    │ optional
                                     ┌──────────────┴────────────────────────┐
                                     │ Tunnel subprocess (cloudflared / ssh / │
                                     │ zrok / tailscale)                      │
                                     └───────────────────────────────────────┘
```

The admin app (`anywhereinput --app`) is a separate PyQt6 process that spawns
and monitors the server through the normal CLI.

## Entry points

| Command | Path |
|---|---|
| `anywhereinput` | `launcher.main` → `AnywhereInputServer` |
| `anywhereinput-server` | `server.server_core.main` → same server class |
| `anywhereinput --app` | `admin.run_admin_app` (spawns the CLI server as a subprocess) |
| `python -m anywhereinput` | `__main__.main` → launcher |

Shared CLI flags live in `cli.py` (`add_server_arguments`) so both server entry
points stay in sync.

## Server composition

`AnywhereInputServer` (`server/server_core.py`) is the composition root. It
owns state and wires these components:

| Component | File | Responsibility |
|---|---|---|
| `HTTPHandlers` | `server_http.py` | `/health` (open), `/api/screen`, `/api/engine`, `/api/monitors`, `/api/monitor/{i}` (loopback-trusted, token for remote clients) |
| `WebSocketHandler` | `server_ws.py` | `/ws`: Origin check, token auth, message loop |
| `MessageHandler` | `server_messages.py` | Validates permissions/engine state, translates messages into `MouseWorker` queue items |
| `BroadcastManager` | `server_broadcast.py` | Capture loop, frame fan-out, adaptive FPS, bandwidth window |
| `ClientManager` | `server_clients.py` | Client set pruning, ping/staleness checks |
| `AudioWebSocketHandler` | `server_audio.py` | `/ws/audio`: auth, PCM fan-out |
| `TokenAPI` | `_token_handlers.py` | Token CRUD, clients/kick, blocked IPs (localhost + Origin checked) |
| `RequestAPI` | `_request_handlers.py` | Phone-initiated connection requests + approval flow |
| `ServerLifecycle` | `server_lifecycle.py` | Start/stop, tunnel setup + watchdog, token rotation |
| `TokenManager` | `auth.py` | Token store, validation, IP allow/block checks, atomic persistence |

## Concurrency model

- **One asyncio event loop** (`server_lifecycle.start`) runs all networking,
  the capture/broadcast loop, and the audio broadcast loop.
- **Capture** runs in the default executor (`run_in_executor`) because mss/PIL
  are blocking and mss objects are thread-affine (each backend tracks the
  creating thread id and rebuilds when it changes).
- **`MouseWorker`** is a daemon thread fed by a bounded queue (moves are
  batched; clicks/keys execute under a shared `pyautogui` lock). Slow ops
  (typing, hotkeys) go through a second queue.
- **Audio capture** is another daemon thread (`audio_capture.py`) feeding a
  bounded PCM queue; `server_audio.broadcast_loop` reads it via the executor.
- **Tunnel readers** are daemon threads parsing subprocess output for the
  public URL; the tunnel watchdog restarts the process once if it dies.
- **Token rotation** is a daemon thread polling stdin / `AITOKEN_ROTATE`,
  hopping back onto the loop with `call_soon_threadsafe`.

## Data flows

**Video:** `ScreenCapture.capture()` (executor) → JPEG bytes →
`BroadcastManager.run` → `ws.send_bytes(frame)` per client. A client whose
previous send hasn't completed is skipped; the effective FPS is reduced when
frames fall behind and slowly recovers.

**Input:** client JSON → `WebSocketHandler` → `MessageHandler.handle` →
`MouseWorker.enqueue` → batched pyautogui/X11 calls.

**Audio:** speaker loopback → s16le PCM chunks → queue →
`AudioWebSocketHandler.broadcast_loop` → binary frames on `/ws/audio`.
The browser schedules chunks on the Web Audio API with a small jitter buffer.

**Auth:** every launch creates a fresh token (`TokenManager` clears the store
on startup). Clients authenticate over the WS with `{"type": "auth", ...}`.
Tokens carry a permission list (`move`, `click`, `scroll`, `keyboard`,
`screen_toggle`, `audio`, `ping`) and optional IP allow/block lists.
`X-Forwarded-For` is only trusted from a loopback peer (local tunnel agent).

## State machines

**Capture engine** (`screen_capture/models.CaptureEngineState`):
`HEALTHY → DEGRADED → REBUILDING → FAILED → OFFLINE`, with exponential
rebuild backoff and a PIL fallback in `FAILED`.

**Input engine** (`MouseWorker.get_engine_state`): `healthy → degraded →
recovering → offline` from consecutive failures and the recovery window.

## Browser client

`static/core/AnywhereInputClient.js` is the orchestrator; subsystems are
`ConnectionManager` (socket lifecycle), `ScreenManager` (frame rendering),
`EngineMonitor` (health polling), input handlers (`TouchpadHandler`,
`ScreenClickHandler`, `KeyboardHandler`, `ControlButtons`), `AudioPlayer`,
and UI helpers (`UIManager`, `ScreenStatusOverlay`, `Viewport`, `Storage`,
`RequestConnect`). `static/app.js` boots it.

## Configuration

Layered YAML: `config/settings.yaml` (defaults) merged with
`config/local_settings.yaml` (user overrides), then CLI flags win
(`config_loader.py`). The admin settings panel writes merged overrides and
never discards unrelated keys.

## Logging

Structured rotating logs (`logging_config.py`) plus a separate JSONL audit
log for security events (`logs/audit.log`). On Windows, console handlers
sanitize unencodable characters instead of crashing.
