# Project Audit & Improvement Plan

_Generated 2026-12-09 after the December 2026 reliability pass._

## 1. Audit snapshot

| Area | Size / state |
|------|--------------|
| Python source | ~12,600 lines across 66 files |
| Tests | ~3,800 lines, **371 passing, 12 skipped, 35% line coverage** |
| Browser client | ~2,150 lines JS (ES modules), ~1,070 lines CSS |
| Admin app | PyQt6, 27 modules (optional `[app]` extra) |
| Audio | Optional `[audio]` extra (`soundcard` + `numpy`), raw s16le PCM over `/ws/audio` |
| CI | `.github/workflows/python-tests.yml`: pytest matrix on Ubuntu + Windows, Python 3.10–3.14 (3.9 dropped during this plan) |

### Strengths

- Clean module split (`server/` composition root, per-concern handlers, platform capture backends).
- Security basics done right: zero-trust per-launch tokens, per-token permissions, IP allow/block lists, rate limiting, JSONL audit log, Origin checks.
- Good failure tolerance in capture (state machine, rebuild backoff, fallback backend).
- The browser client needs no install and the tunnel abstraction is genuinely useful.
- Reasonable test style: in-process server, mocks for OS-level libraries.

### Key weaknesses (evidence-based)

1. **Python 3.9 is claimed but does not work.** `X | None` annotations (PEP 604, 3.10+) appear in `_permissions.py`, `launcher.py`, `mouse_worker.py`, admin modules. On 3.9 the annotation is evaluated at import time and raises `TypeError`. The CI matrix still includes 3.9. (Note: 3.9 reached upstream EOL in October 2025.)
2. **Low coverage where it matters.** Overall 35%. Server hot paths: `server_broadcast` 27%, `server_ws` 38%, `server_lifecycle` 42%, `mouse_worker` 31%, `tunnel_manager` 38%, `launcher` 27%. Admin GUI mostly < 20%. **No JS tests at all** (2,150 lines untested beyond syntax checks).
3. **CI only runs pytest.** No `black`/`flake8`/`mypy` gate, no coverage report or threshold, no JS check, no macOS job.
4. **Duplicated logic.** The three screen backends (`windows.py`, `x11.py`, `macos.py`) are ~680 lines of near-identical code; a fix must be made three times. The CLI parser exists twice (`launcher.py` and `server/server_core.py:main`).
5. **Dead code.** `admin/_tunnel_status.py` (~150 lines, unreferenced), `admin/_engine_status.py` (~74), `qr_display.save_qr_image`, `ClientManager.get_active_clients`, `TunnelManager.list_providers`, `logging_config.init_audit_logging`.
6. **Docs vs reality mismatch.** README says all HTTP endpoints require a token; `/api/screen`, `/api/engine`, `/api/monitors`, `/api/monitor/{index}` are unauthenticated. Admin endpoints are localhost-only by design, but that should be stated explicitly.
7. **Admin GUI blocks its event loop** on synchronous `urllib` polling (up to ~13 s worst case per 4 s tick against a hung server).
8. **Audio bandwidth.** 48 kHz stereo PCM ≈ 192 KB/s (~1.5 Mbps) per client on top of video. Fine on LAN, heavy for Pinggy/Zrok free tiers.
9. **No operational packaging.** No Docker image, no Windows service/MSI (only a systemd unit in `contrib/`), no PWA manifest, no mDNS discovery.
10. **Dependency metadata drift.** `requirements.txt` duplicates pins already in `pyproject.toml`.

## 2. What would be most helpful to add

Ranked by user value, not effort:

**Connectivity / access**
- Docker image (`ghcr.io/...`) for headless or server deployments.
- mDNS/`_anywhereinput._tcp` discovery so LAN clients find the server without typing an IP.
- Clipboard sync (text) between client and host - the most requested remote-control nicety after input.
- File transfer (already on the README roadmap).

**Streaming quality**
- Compressed audio (Opus via WebCodecs where supported) with PCM fallback - cuts audio bandwidth ~10×.
- Adaptive JPEG quality (the FPS adaptation exists; quality is fixed).
- Wayland capture (portal/PipeWire) - currently X11 only on Linux.

**Client UX**
- PWA manifest + service worker (installable, offline shell).
- Screen Wake Lock while connected.
- i18n scaffolding (UI strings are hard-coded English today).

**Operations / security**
- Token check on the public HTTP endpoints (or explicitly document them as open).
- Prometheus-style `/metrics` endpoint.
- Optional per-token expiry and hashed-at-rest tokens.

**Developer experience**
- CI quality gates + coverage ratchet, pre-commit hooks, JS unit tests, pytest-qt smoke tests, Dependabot, issue/PR templates, architecture doc.

## 3. The plan

### Phase 0 - Correctness & hygiene 

- [x] **Drop Python 3.9** (EOL): `requires-python = ">=3.10"`, CI matrix 3.10–3.14, classifiers and docs updated. _(Done 2026-12-09.)_
- [x] Remove dead code listed above (or wire it in if intended). _(Done 2026-12-09: `_engine_status.py`, `_tunnel_status.py`, `get_active_clients`, `init_audit_logging`, unused request lock - ~255 lines.)_
- [x] Consolidate the two CLI parsers into one shared function. _(Done 2026-12-09: `cli.py` used by launcher and `anywhereinput-server`.)_
- [x] Trim `requirements.txt` to runtime pins or generate it from `pyproject.toml`; document the difference. _(Done 2026-12-09: now `-e .[dev,app,audio]`, pyproject is the single source.)_
- [x] Add `.pre-commit-config.yaml` (black, flake8, mypy optional hook). _(Done 2026-12-09: black, flake8 + standard hygiene hooks.)_

### Phase 1 - CI & test safety net

- [x] CI: `quality` job with `black --check src`, `flake8 src` and a blocking `mypy src/anywhereinput --ignore-missing-imports` (all 18 remaining errors fixed with platform guards / stub ignores - mypy is now clean). _(Done 2026-12-09.)_
- [x] CI: `coverage` job with `--cov --cov-report=xml`, artifact upload, `fail-under=65` (actual 67%). _(Done 2026-12-09, threshold raised 2026-12-10.)_
- [x] CI: `js` job running `node --check` on every client JS file. _(Done 2026-12-09; `node --test` deferred until JS tests exist.)_
- [x] Add a macOS job (unit tests only). _(Done 2026-12-09.)_
- [x] Coverage push, in priority order: _(Done 2026-12-09 - overall 35% → 44%)_
  - [x] Full WS integration: connect → auth → move/click/key → screen toggle → disconnect (`server_ws`, `server_messages`): ws 74%, messages 70%.
  - [x] Broadcast loop with a fake WebSocket: frames sent, dead clients pruned, adaptive FPS counters: 68%.
  - [x] Lifecycle start/stop: tasks created and cancelled, audio start/stop, tunnel fallback: 64%.
  - [x] MouseWorker batching: move accumulation, queue overflow, stuck-button release (mock pyautogui): 73%.
  - [x] TunnelManager: cloudflare/pinggy start with fake Popen, process-group kill: 53%.
  - [x] `launcher.main` flow with mocked tunnel selection: 49%.
  - Target of **50% overall** exceeded later: offscreen PyQt6 GUI tests raised overall coverage to 67% (2026-12-10). Remaining gap is platform-specific and error-path code.

### Phase 2 - Reliability & security hardening 

- [x] **HTTP API auth**: `/api/screen|engine|monitors|monitor` now require a valid token for non-loopback clients (the browser client sends `Authorization: Bearer`); loopback clients stay trusted for the local admin app. _(Done 2026-12-09.)_
- [x] Admin app: auto-refresh now fetches tokens/requests/clients/engine on a background `QThread` worker (`_refresh_worker.py`) with queued signals; blocking HTTP no longer runs on the GUI thread for polling. User-initiated actions still use the synchronous helpers. _(Done 2026-12-09; verified offscreen.)_
- [x] Tunnel supervision: watchdog restarts the tunnel process once if it dies while the server runs. _(Done 2026-12-09.)_
- [x] Unify the three capture backends into a shared base class with per-platform hooks. _(Done 2026-12-09: all capture logic now lives in `base.py`; `windows.py`/`x11.py`/`macos.py` are 29/9/9 lines of platform hooks. ~380 net lines removed, all three backends' mock tests pass.)_
- [x] Structured error codes for every WS error message so the client can react programmatically. _(Done 2026-12-09: stable `code` field added to auth, message, engine and audio errors; the client prefers codes with legacy message fallback.)_
- [x] Add `docs/ARCHITECTURE.md` (threads, event loop, data flow, state machines). _(Done 2026-12-09.)_

### Phase 3 - Streaming performance

- [x] Benchmark capture pipeline (mss grab → PIL convert → JPEG) and publish numbers in the repo. _(Done 2026-12-09: `benchmarks/bench_capture.py` + `docs/PERFORMANCE.md`. On the dev machine: grab 33 ms, convert 3.6 ms, resize 1.6 ms, JPEG q40 4.0 ms - the grab dominates.)_
- [x] Adaptive JPEG quality driven by the same congestion signal as the FPS adaptation. _(Done 2026-12-09: quality is lowered first (down to 20), frames are skipped only at the floor; both recover when pacing is healthy. Exposed via `/api/engine`.)_
- [x] Lean audio defaults: mono 24 kHz on tunnels / low-bandwidth unless explicitly configured (48 kHz stereo locally). _(Done 2026-12-09.)_
- [ ] Audio: per-client rate negotiation and Opus via WebCodecs (`AudioDecoder`).
  _Deferred: Opus needs a native encoder dependency server-side, and WebCodecs audio decode is Chrome/Edge-only - PCM stays the interoperable path._
- [x] Reduce per-frame allocations in the broadcast loop. _(Done 2026-12-09: black-frame sampling counts zeros in-place instead of copying 4 KB per frame; the deprecated `mss.mss` factory is replaced by `mss.MSS` when available. Bigger wins would need hardware encoding - the benchmark shows the grab itself is the bottleneck.)_

### Phase 4 - Browser-first capabilities

**Principle:** the client is always the web page served by the server - no native or companion app is required for any feature, ever. Even the PWA is the same web client, optionally installed to the home screen; it is not a separate app. Every client-side feature must work in a mobile browser (Chrome/Safari/Firefox as available), degrading gracefully where an API is missing.

Ordered by value for the browser-only workflow (Wayland is last):

- [x] **Clipboard sync (text, both directions)** - implemented 2026-12-11: explicit actions only, 64 KiB cap, `clipboard` permission.
- [x] **PWA + Wake Lock** - implemented 2026-12-10: same web page, installable, screen stays on.
- [x] **Per-token expiry** - implemented 2026-12-10: `expires_at` enforced everywhere.
- [x] **Prometheus `/metrics`** - implemented 2026-12-15 (plan below).
- [x] **Docker image + compose example** - implemented 2026-12-15 (plan below); build unverified here (no Docker host).
- [x] **File transfer + device chat** - implemented 2026-12-15 (chat 2026-12-15, files 2026-12-15; group call is sub-phase C, plan below).
- [x] **Self-signed HTTPS for LAN connections** - implemented 2026-12-15 (plan below).
- [ ] **Wayland portal capture** - last; X11-only capture is the current Linux limit.

#### Plan: Prometheus `/metrics`

**Goal:** homelab monitoring (clients, FPS, bandwidth, capture state) in Grafana, without weakening security.

**Access:** same rule as `/api/screen` - loopback is trusted, non-loopback needs a token (`Authorization: Bearer` or `?token=`). No new permission.

**Metrics** (Prometheus text format, `text/plain; version=0.0.4`):
- `anywhereinput_up` (1), `anywhereinput_uptime_seconds`
- `anywhereinput_clients`, `anywhereinput_tokens`
- `anywhereinput_fps`, `anywhereinput_target_fps`, `anywhereinput_jpeg_quality`, `anywhereinput_adaptive_skip_ratio`
- `anywhereinput_bandwidth_bytes_per_second`
- `anywhereinput_screen_state{state="healthy|degraded|rebuilding|failed|offline"}` (1 for the current state)
- `anywhereinput_frames_captured_total`, `anywhereinput_frames_failed_total`
- `anywhereinput_audio_available`

**Never exposed:** token values, client IPs, clipboard or chat content. Labels are fixed and low-cardinality.

**Steps:** `server_metrics.py` (`format_metrics(server) -> str` + handler) → route in `server_core.py` → reuse the HTTP token check → docs (`API.md`, `USAGE.md`, README) → tests.

**Acceptance:** `curl http://127.0.0.1:8008/metrics` returns valid text; remote request without token is 401, with token 200; output contains no secrets; suite green.

#### Plan: Docker image + compose example

**Goal:** run the server permanently on a Linux box (NAS/RPi/home server) without a Python setup. **Linux containers only** - capture and input need the host display server; Windows/macOS hosts keep the native install.

**Design:**
- `Dockerfile` on `python:3.12-slim`: X11 packages (`libx11-6`, `libxext6`, `libxrandr2`, `libxtst6`, `libxinerama1`, `python3-tk`), `xclip` for clipboard, `pip install .`, non-root user matching the host UID/GID, entry `anywhereinput-server --host 0.0.0.0 --tunnel local`.
- `docker-compose.yml`: `network_mode: host` (LAN access + simplest X11), volumes `/tmp/.X11-unix:/tmp/.X11-unix` and a config/state dir, env `DISPLAY`, PulseAudio socket mount for audio, `restart: unless-stopped`, healthcheck on `/health`.
- `.dockerignore`, and `docs/DOCKER.md` covering: X11 only (Wayland capture is not supported yet - XWayland works), UID matching for the X socket, tunnel choice inside the container (cloudflared works; Tailscale prefers host networking), and audio socket notes.

**Verification:** we cannot run Docker in this environment - the user builds and tests on their machine (`docker compose up`, check `/health` + browser client).

#### Plan: File transfer + device chat (+ group call)

**Goal:** all connected devices (phones, laptops) and the PC can talk to each other and exchange files through the host.

**Sub-phase A - chat (text):**
- Server relays: `chat_send {text}` → `chat_message {id, from, text, timestamp, kind:"text"}` broadcast to authenticated clients. Sender name comes from the token name - IPs are never shown.
- No persistence: nothing is written to disk, so nothing leaks after the session.
- Limits: 8 KiB/message, per-client rate limit, plain text rendered with `textContent` (never HTML).
- New `chat` permission, included in default tokens.

**Sub-phase B - file sharing:**
- Upload (client → host): `POST /files/upload`, multipart streamed to disk, token + `files` permission. Saved to `--receive-dir` (default: `Downloads/AnywhereInput`), filename sanitized (`..`, separators and control chars stripped, collision suffix), per-file cap (default 100 MB, configurable), never overwrites.
- Download (host → client): `GET /files/{name}` from the same directory, resolved and checked to stay inside it (same pattern as static serving).
- Chat attachments: the upload returns an id; `chat_message {kind:"file"}` broadcasts it, so every device can download it - this is how devices share files with each other (through the host).

**Sub-phase C - group call (later, needs A+B + HTTPS):**
- WebRTC mesh with the WS server as signaling (`call_join`/`call_leave`/`call_signal`), mic with browser echo cancellation.
- Needs a secure context (see the HTTPS plan), mic permission, and TURN for strict NATs - fallback: server-relayed PCM like host audio.
- Cap participants (e.g. 4 in mesh), audio first; video optional later.

**Files:** `server/server_chat.py`, `server/server_files.py`, `static/chat/*.js`, `static/files/*.js`, client panel HTML/CSS, tests.

**Steps:** A1 server relay + permission → A2 client UI + tests → B1 upload → B2 download → B3 chat attachments → docs → C when A+B are verified.

**Acceptance:** two browser clients see each other's messages; a file sent from a phone lands in the receive dir and is downloadable from another device; oversized files and invalid names are rejected; a token without the permission is refused; suite green.

#### Plan: Self-signed HTTPS for LAN

**Goal:** a secure context on a plain LAN IP so clipboard, wake lock and (later) mic/Web Bluetooth work without a tunnel.

**Design:**
- Generate a self-signed cert on first `--https` run: `cryptography` if installed (new optional extra `[tls]`), else `openssl`; SANs: `localhost`, `127.0.0.1`, hostname, all local IPv4s and the configured `--host` if it is an IP. Store in the config dir with 0600.
- `--https` flag / `server.https` config; the aiohttp app gets an SSL context on the same port (`wss://` automatically).
- Document the browser-warning flow and how to trust the cert on Android/iOS/desktop for the full experience.

**Risk:** self-signed means no CA validation - a LAN MITM could impersonate the server. Opt-in only; a tunnel stays the recommended remote path. Noted in `SECURITY.md`.

**Steps:** cert util → CLI/config → server wiring → docs → tests.

**Acceptance:** `anywhereinput --https` serves `https://<lan-ip>:8008`; after accepting the warning the browser has a secure context (clipboard/wake lock work); the cert persists across runs; suite green.

### Phase 5 - Polish & documentation

- [x] README refresh: current feature set, comparison table, stale commands/deps fixed. _(Done 2026-12-15.)_
- [ ] README screenshots/GIF. _(Needs a real browser session on a machine with a display.)_
- [x] Docs: FAQ + troubleshooting matrix (`docs/FAQ.md`), API examples for every endpoint (connection requests and blocked IPs added; access model documented). _(Done 2026-12-15; `ARCHITECTURE.md` already existed.)_
- [x] `CONTRIBUTING.md`: dev setup, pre-commit, how to run tests on each OS, quality gates, PR flow. _(Done 2026-12-15.)_
- [x] Issue/PR templates, `SECURITY.md` reporting policy, Dependabot config. _(Done 2026-12-15.)_
- [ ] i18n scaffolding (optional).

### Phase 6 - Bluetooth connectivity (proposal)

**Goal:** use the phone as a mouse/keyboard over Bluetooth. **Input only** - no video or audio over Bluetooth.

**Feasibility constraints:**

- The client is a browser, so the only Bluetooth API available is **Web Bluetooth** (BLE GATT). It works in Chrome/Edge on Android and desktop, but **not** in iOS Safari or Firefox.
- Web Bluetooth also requires a secure context: the tunnel page (`https://...`) or `localhost`. Plain `http://<lan-ip>` will not offer Bluetooth.
- Video/audio are excluded by design here, which removes the bandwidth problem entirely - input messages are a few dozen bytes.
- Bluetooth HID (phone appears as a keyboard/mouse to the OS) would need a native phone app and bypass this server; out of scope.

**Options:**

| Option | What it is | Verdict |
|---|---|---|
| A. BLE input channel | Server advertises a BLE peripheral; Web Bluetooth client sends input JSON | **Recommended for this goal** |
| B. Bluetooth network link | Pair phone + PC, Bluetooth tethering/PAN, normal browser client on the link IP | Fallback: full feature set but OS setup, and iPhone can't tether to a PC |
| C. Phone as Bluetooth HID | Phone app emulates keyboard/mouse at OS level | Out of scope - requires a phone app |

**Plan for the BLE input channel (option A):**

1. **Server peripheral** (`ble_input.py`, optional extra `ble = ["bless"]`):
   - GATT service `AnywhereInput` with an RX characteristic (write, client → server) and a TX characteristic (notify, server → client status).
   - First message must authenticate with the per-launch token; then reuse the existing `MessageHandler` message types (`move`, `click`, `key`, `hotkey`, `type`, ...) with the same `MouseWorker` injection.
   - Wire into `AnywhereInputServer` behind `--ble` and start/stop it from the server lifecycle.
2. **Client** (`static/ble/BleConnect.js`):
   - `navigator.bluetooth.requestDevice` (must be a user gesture) → GATT connect → subscribe to TX.
   - Route `client.send()` through the BLE transport when active, so touchpad/keyboard handlers work unchanged; hide the screen area in BLE mode.
   - Connection screen gets a "Bluetooth" button, shown only when `navigator.bluetooth` exists.
3. **Pairing**: the printed QR/URL can carry `#ble=<token>` so the token is prefilled; the user still taps "Connect Bluetooth" (browser gesture requirement).
4. **Security**: same token + permission checks as the WebSocket; no IP allowlist over BLE (no IP), but BLE pairing/range is the physical gate.
5. **Testing**: unit tests with a mocked `bless` peripheral and a fake BLE transport in the client; real-device validation needs Bluetooth hardware (not available in this environment).
6. **Risks**: `bless` peripheral support is solid on Linux/macOS but limited on Windows (adapter-dependent); Web Bluetooth is unavailable on iOS.

## 4. Priority summary

| Priority | Item | Effort | Impact |
|----------|------|--------|--------|
| P0 | Drop 3.9 / fix annotations | S | Correctness - claimed support is broken |
| P0 | CI lint + type + coverage gates | S | Prevents regressions |
| P0 | Dead code + duplicate CLI parser | S | Maintainability |
| P1 | WS/broadcast/lifecycle test coverage | M | Reliability of the core paths |
| P1 | Admin polling off the GUI thread | M | UI freezes |
| P1 | HTTP endpoint auth decision | M | Security/doc accuracy |
| P1 | Capture backend dedupe | M | Makes platform fixes one-time |
| P2 | Adaptive quality | S | Perceived stream quality |
| P2 | Opus audio / rate negotiation | M | Bandwidth on tunnels |
| P2 | Tunnel supervision | S | Uptime |
| P2 | JS unit tests + pytest-qt smoke tests | M | Client/GUI regressions |
| P3 | Clipboard sync | M | User value |
| P3 | PWA + wake lock | S | Mobile UX |
| P3 | Docker + mDNS | M | Deployment |
| P3 | File transfer | L | Roadmap feature |
| P3 | Bluetooth input-only (BLE + Web Bluetooth) | M | Phone as mouse/keyboard without a network |
| P4 | Wayland capture | L | Linux coverage |

## 5. Decisions needed

1. ~~**Python floor**: drop 3.9 or keep it?~~ **Decided:** dropped 3.9 (EOL) - `requires-python = ">=3.10"`.
2. ~~**HTTP API auth**: implement token checks or declare them public?~~ **Decided:** token required for remote clients; loopback stays trusted for the admin app.
3. **Audio default**: keep 48 kHz stereo by default, or auto-downgrade to mono 24 kHz on tunnels?
4. ~~**Next feature to build** after the hardening phases?~~ **Decided (2026-12-15):** implement in this order - Prometheus `/metrics`, Docker image + compose, file transfer + device chat (+ group call), self-signed HTTPS; Wayland last. Saved server profiles were dropped from the plan.

## 6. Progress log

- **2026-12-09 - Phase 0 complete.**
  - Dead code removed (~255 lines): `_engine_status.py`, `_tunnel_status.py`, `ClientManager.get_active_clients`, `logging_config.init_audit_logging`, unused request lock.
  - Python 3.9 dropped (requires 3.10+); CI matrix, classifiers and docs updated.
  - CLI flags consolidated into `cli.py`, shared by `anywhereinput` and `anywhereinput-server`.
  - `requirements.txt` now derives from `pyproject.toml` (`-e .[dev,app,audio]`).
  - Pre-commit hooks added (black, flake8, hygiene hooks).
  - Bonus fix: `anywhereinput --help` crashed on CP1252 Windows consoles (box-drawing separators) - now ASCII, with a regression test.
  - Verification: 372 passed, 12 skipped; flake8 0; black clean; mypy only pre-existing platform/stub errors.
- **2026-12-09 - Phase 2 (evidence-backed subset) complete.**
  - HTTP API auth: remote clients need a valid token for screen/engine/monitor endpoints (loopback exempt); client JS sends the bearer token.
  - Token files written with 0600 permissions.
  - Tunnel watchdog: restarts the tunnel process once if it dies mid-session.
  - `docs/ARCHITECTURE.md` added.
  - Deferred with reasons: admin polling off the GUI thread, capture-backend dedupe, structured error codes.
  - Verification: 382 passed, 12 skipped; flake8 0; black clean; JS syntax checks pass; mypy only pre-existing errors.
- **2026-12-09 - Phase 1 complete.**
  - CI now has `quality` (black + flake8 + blocking mypy), `js` (node --check), `coverage` (XML artifact, fail-under 40) and a macOS test job alongside the Linux/Windows matrices.
  - mypy brought to zero errors across all 66 source files.
  - New test files: `test_ws_integration.py`, `test_broadcast_loop.py`, `test_mouse_worker_exec.py`, `test_lifecycle.py`, `test_tunnel_starts.py`, `test_launcher_flow.py` (+ client/IP tests in `test_hardening.py`); conftest pyautogui mock gained `moveRel`/`write`.
  - Coverage 35% → 44% (server_broadcast 27→68, server_ws 38→74, server_lifecycle 42→64, server_messages 55→70, mouse_worker 31→73, tunnel_manager 38→53, launcher 27→49).
  - The broadcast tests also caught a missed `_pong_timestamps` cleanup in the capture loop.
  - Verification: 420 passed, 12 skipped; flake8 0; mypy clean; black clean on all touched files; JS 16/16.
- **2026-12-09 - Phase 2 remaining items complete.**
  - Capture backends unified into `base.py` (platform files are now tiny hook overrides); also fixed the asymmetric cursor bounds check.
  - Stable `code` field on every WebSocket error message; client prefers codes over string matching.
  - Admin auto-refresh moved to a background `QThread` worker with queued signals; GUI thread no longer does polling HTTP.
  - Verification: 427 passed, 12 skipped, 46% coverage; flake8 0; mypy clean (67 files); black clean.
- **2026-12-09 - Phase 3 complete (Opus deferred).**
  - Benchmark added and numbers published (`benchmarks/bench_capture.py`, `docs/PERFORMANCE.md`).
  - Adaptive JPEG quality (quality first, then FPS) with recovery; quality shown in `/api/engine`.
  - Tunnel-aware audio defaults (24 kHz mono on tunnels/low-bandwidth unless configured).
  - Per-frame allocation reduction in the black-frame check; `mss.MSS` factory.
  - Opus / per-client rate negotiation deferred (needs a native Opus encoder; WebCodecs decode is not universal).
  - Verification: 432 passed, 12 skipped; flake8 0; mypy clean; black clean.
- **2026-12-10 - Remaining key weaknesses pass.**
  - Added a JS unit-test suite (`node --test`, 17 tests) for URL normalization, the permission mirror and the engine monitor; the CI `js` job now runs it.
  - Added a Python parity test so the JS permission tables cannot drift from `_permissions.py`.
  - Added an elevated-privileges warning at server start plus "never run elevated" guidance in SECURITY/WINDOWS docs.
  - Still open: overall Python coverage 67%, operational packaging (Docker/service).
- **2026-12-10 - First browser-first features implemented.**
  - PWA: `manifest.webmanifest` + icons (generated from the favicon), root-scoped service worker (`/sw.js`) caching only the app shell (never API/WS or token-bearing URLs), wake lock keeping the phone screen on while connected.
  - Token expiry: optional `expires_at` enforced by `TokenManager.validate` (all endpoints), settable via `expires_in`/`expires_at` on the token API and the admin token dialog; `purge_expired()` for cleanup; shared ISO parser accepts `Z` and fails closed on malformed values.
  - Docs updated (README, USAGE, API, CHANGELOG); `.gitignore` covers coverage/Node/runtime artifacts.
  - Verification: pending - the shell session became unstable and the suite could not be re-run after these changes.
- **2026-12-11 - Clipboard sync implemented; verification restored.**
  - `clipboard_set` / `clipboard_get` WS messages (text only, 64 KiB cap, `clipboard` permission), host clipboard via pyperclip, client UI in the settings panel (send / fetch / copy), admin dialogs updated.
  - Docs updated (README, USAGE, API, SECURITY, CHANGELOG).
  - Verification: 486 Python tests + 32 JS tests pass; flake8 0; mypy clean; black clean.
- **2026-12-15 - Self-signed HTTPS implemented.**
  - `--https` serves HTTPS/WSS on the same port; cert covers localhost, hostname and all local IPs, stored in `config/certs` (`ANYWHEREINPUT_DATA_DIR` override), generated with `cryptography` (`[tls]` extra) or `openssl`.
  - Printed/QR URLs use `https://`; docs cover trusting the cert and the trusted-LAN caveat.
  - Admin app: asks HTTPS or HTTP when starting in Local mode, passes `--https` to the server and switches every admin API call to the same scheme (`server_url` helper; loopback-only unverified TLS context).
  - Tests: `tests/test_tls.py`, `--https` parse test.
  - Verification: pending in the user's environment.
- **2026-12-15 - File sharing (sub-phase B) implemented.**
  - `POST /files/upload` (multipart, any file type, multiple files, streamed to disk, 100 MB cap with `ANYWHEREINPUT_MAX_FILE_MB` override, Unicode-safe names, no overwrite) and `GET /files/{name}` (path confined to the receive dir), both gated by a new `files` permission; files land in `~/Downloads/AnywhereInput` (`ANYWHEREINPUT_RECEIVE_DIR` override).
  - `chat_file` announces an uploaded file in the chat; clients render a Download button.
  - PC → phone: the admin Chat tab can send any local file (`POST /api/chat {"file_path": ...}` copies it into the receive dir and announces it) and open the receive folder.
  - Tests: `tests/test_files.py`, file cases in `test_chat.py` and `tests/js/`.
  - Verification: pending in the user's environment.
- **2026-12-15 - Device chat (sub-phase A of file transfer + chat) implemented.**
  - `chat_send` → `chat_message` relay via a new `ChatHub` (in-memory history, last 200), `chat` permission (default tokens), 8 KiB cap, 10 msg/5 s per client, nothing persisted.
  - Participants must enter a name before sending (remembered in localStorage, sanitized and capped server-side). The name is shown to all devices; the IP is attached server-side and visible only in the admin app.
  - Client chat side panel with unread badge, capped transcript, textContent-only rendering; admin Chat tab (`/api/chat` GET/POST, loopback only) showing name + IP and letting the PC join; shared `utf8ByteLength` helper; admin dialogs/badges updated.
  - Tests: `tests/test_chat.py` (Python), `tests/js/chat.test.js` (JS), chat cases in `test_admin_gui.py`.
  - Verification: pending in the user's environment.
- **2026-12-15 - Docker deployment files added.**
  - `Dockerfile` (python:3.12-slim, X11 runtime libs + xclip, non-root user matching the host UID/GID, healthcheck, `anywhereinput-server --host 0.0.0.0 --tunnel local`), `.dockerignore`, `docker-compose.yml` (host networking, X11 socket, `/data` volume, optional audio) and `docs/DOCKER.md` (setup, audio, tunnels, security notes, troubleshooting).
  - New `ANYWHEREINPUT_DATA_DIR` env override so the token file is writable when the package dir is read-only (container runs as non-root); default behavior unchanged.
  - Verification: pending - needs a Docker host (none in this environment).
- **2026-12-15 - Prometheus `/metrics` implemented.**
  - `GET /metrics` (text exposition format) with uptime, clients, tokens, screen state/enabled, FPS + target, JPEG quality, adaptive skip ratio, bandwidth, captured/failed frame counters and audio availability.
  - Same access rule as the other info endpoints (loopback trusted, token otherwise); no secrets, IPs or clipboard content in the output.
  - New `server_metrics.py` + route in `server_http.py`; docs in API/USAGE/README; tests in `tests/test_metrics.py`.
- **2026-12-15 - Phase 4 re-planned.**
  - Saved server profiles removed from the plan (user decision).
  - Detailed plans written for Prometheus `/metrics`, Docker + compose, file transfer + device chat (+ group call later), and self-signed HTTPS for LAN; Wayland capture stays last.
  - Implementation order fixed; each step is verified in the user's environment before the next starts.
- **2026-12-15 - High-FPS streaming pass.**
  - Verified the 120 FPS promise end to end: CLI, admin spinbox and the capture engine all allow 1-120 (no hidden cap); the client renders at most every 8 ms (~125 FPS) and drops excess frames instead of queueing them; the server captures in an executor with a lean encode path (NEAREST resize, no JPEG optimize).
  - Fixed the pacing: sleeps are now deadline-based on `perf_counter`, so an overshooting OS sleep (Windows timer granularity) no longer caps the loop - a late frame runs the next one immediately.
  - Memory-bounded the bandwidth window (grew forever if `/api/engine` was never polled) and removed `optimize=True` from the fallback capture path.
  - The practical ceiling remains hardware-bound (the benchmark shows the mss grab dominates); below 120 FPS is expected and honest.
- **2026-12-15 - Launcher scripts cleaned up.**
  - Removed the duplicated half of `setup.bat`; fixed `python -m anywhereinput.server` (module does not exist) to `python -m anywhereinput` everywhere; `launch_*.bat` now delegate to `run.bat`.
  - Version banners read `pyproject.toml`; Python 3.10+ messages; "Local only" actually runs locally; fixed stale launcher/folder references in `zrok2_repair.bat` and `setup.sh`; fixed the unreferenced `launch_with_tunnel.py`.
- **2026-12-15 - Phase 5 docs polish (screenshots + i18n remaining).**
  - New `docs/FAQ.md` (FAQ + troubleshooting matrix), rewritten `CONTRIBUTING.md` (per-OS setup/tests, gates, PR flow), issue/PR templates and Dependabot config in `.github/`, vulnerability-reporting policy in `docs/SECURITY.md`.
  - `docs/API.md` now documents the access model and the missing endpoints (connection requests, global blocked IPs).
  - README refreshed: dependencies, test commands, endpoint auth note, clipboard messages, roadmap, comparison table.
  - Verification: docs-only change - 486 Python tests + 12 skipped, 35 JS tests pass.
- **2026-12-15 - Hardening pass on existing capabilities (before new features).**
  - `pyperclip` declared as a dependency (clipboard sync failed silently on clean installs).
  - Client no longer closes the WebSocket on non-fatal errors (clipboard/permission/capture errors used to drop the session; only auth failures are fatal).
  - Clipboard size check aligned to UTF-8 bytes on the client; clipboard actions refuse while disconnected.
  - Wake-lock acquisition race fixed (lock could outlive a disconnect); service worker no longer caches non-OK responses.
  - `purge_expired` wired into the admin token listing (expired tokens no longer accumulate); `list_tokens` exposes `expires_at` and tolerates sparse entries.
  - Test-suite hardening: the admin GUI dialog test is hermetic, and `faulthandler_timeout = 60` makes any future hang print its stack.
  - Verification: 486 Python tests + 12 skipped, 35 JS tests pass; flake8 0; mypy clean; black clean.
- **2026-12-10 - Admin GUI coverage pass.**
  - 32 offscreen PyQt6 tests against the real `MainWindow`: token/request/client tabs, logs, dashboard, server control, settings persistence, capture modes and dialogs.
  - Overall coverage 46% → 67%; CI coverage threshold raised 40 → 65.
- **2026-12-09 - Phase 6 (Bluetooth) scoped, not implemented.** Plan refined to the input-only BLE design (Web Bluetooth client + `bless` peripheral on the server). Blocked on real Bluetooth hardware for end-to-end validation; unit-testable parts can be built in advance.
