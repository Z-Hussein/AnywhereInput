# Changelog

Format is loosely based on Keep a Changelog. Sections: Added, Changed, Fixed, Removed, Dependencies.

---

## [Unreleased] - 2026-12-09

### Added
- System-audio streaming, **on by default for all tunnels**: captures the host's speaker output (WASAPI loopback on Windows, PulseAudio/PipeWire monitor on Linux, virtual device on macOS) and plays it in the browser via the Web Audio API. Disable with `--no-audio`. Options: `--audio-device`, `--audio-rate`, `--audio-channels`. New `audio` token permission, `/ws/audio` endpoint, speaker/mute button in the client, and `[audio]` install extra (`soundcard` + `numpy`). PCM is streamed as raw s16le chunks over a dedicated WebSocket; without the extra the server keeps streaming video and reports audio as unavailable.
- Admin app: Audio section in Settings (enable, sample rate, channels, device) wired into the server launch, and the `audio` permission in the token/approval dialogs.
- PWA support: web manifest, icons, service worker (served at `/sw.js` with root scope) caching only the app shell - never API responses or token-bearing URLs - and a screen wake lock that keeps the phone display on while connected.
- Time-limited tokens: optional `expires_at`, set via `expires_in`/`expires_at` on the token API or the admin token dialog; expired tokens are rejected everywhere and can be purged.
- Device chat between all connected clients: `chat_send` / `chat_message` WS messages relayed by the server. Each participant enters a required display name (remembered locally); the name is shown to every device while the sender's IP stays server-side, visible only in the admin app's new Chat tab (which can also post as "PC"). 8 KiB cap, 10 messages/5 s per client, new `chat` permission, `/api/chat` admin endpoints. Nothing is persisted - the server keeps the last 200 messages in memory and the client panel an unread badge.
- Self-signed HTTPS for LAN use (`--https`): a certificate covering localhost, the hostname and all local IPs is generated on first use (`config/certs/`, `ANYWHEREINPUT_DATA_DIR` override) with `cryptography` (`[tls]` extra) or `openssl`, so clipboard/wake lock work on a plain LAN IP. The printed/QR URL uses `https://`. Opt-in and documented as trusted-LAN only (no CA validation). The admin app asks HTTPS or HTTP when starting in Local mode and then talks to the server with the same scheme.
- File sharing between connected devices in both directions: `POST /files/upload` (any file type, several at once, streamed to `~/Downloads/AnywhereInput`, `ANYWHEREINPUT_RECEIVE_DIR` override, 100 MB cap per file with `ANYWHEREINPUT_MAX_FILE_MB` override, cap announced in `auth_ok`) and `GET /files/{name}` (restricted to that directory), both token-gated with a new `files` permission. Files appear in the chat as messages with a Download button (`chat_file`); names keep Unicode letters, drop invalid characters, and existing files are never overwritten. The admin Chat tab shows file messages with their size, has a 📂 button to open the received-files folder (it never auto-opens received files) and a 📎 button to send any PC file to the devices (`POST /api/chat {"file_path": ...}`).
- Docker deployment: `Dockerfile`, `docker-compose.yml` (host networking, X11 socket, data volume, optional audio) and `docs/DOCKER.md`. Linux hosts only - capture/input need the host display. New `ANYWHEREINPUT_DATA_DIR` environment variable relocates the token file when the package directory is read-only (non-root container).
- Prometheus metrics: `GET /metrics` in text exposition format (uptime, clients, tokens, screen state, FPS + target, JPEG quality, adaptive skip ratio, bandwidth, frame counters, audio availability). Browsers get a plain-language status page instead (chosen via the `Accept` header): friendly cards with explanations, and the raw metric names in a collapsed technical section; the text output is grouped with section comments. Loopback is trusted; remote scrapers need a token. Never exposes token values, client IPs or clipboard content.
- Clipboard sync (text, both directions) in the client's settings panel: phone → PC paste, PC → phone fetch and copy. Explicit actions only, capped at 64 KiB, and gated by a new `clipboard` token permission - the host clipboard is never read or streamed automatically.
- `.pre-commit-config.yaml` with black/flake8 and standard hygiene hooks; `pytest-cov` and `pre-commit` added to the dev extras.
- `docs/ARCHITECTURE.md` describing the process/thread model, data flows, state machines and module responsibilities.
- `benchmarks/bench_capture.py` and `docs/PERFORMANCE.md` with measured capture-pipeline numbers.
- Client JS unit tests (`node --test`, 17 tests) for URL normalization, the permissions mirror and the engine monitor, run in CI; plus a Python parity test keeping the JS permission tables in sync with `_permissions.py`.
- Offscreen PyQt6 GUI test suite (32 tests) covering the admin main window, all tabs, logs, dashboard, server control, settings persistence and dialogs; CI coverage threshold raised to 65%.
- CI quality gates: blocking `mypy`/`flake8`/`black` jobs, a client-JS syntax job, a coverage job (XML artifact, `fail-under=40`) and a macOS test job alongside the Linux/Windows matrices. `mypy` is now clean across all 67 source files.

### Fixed
- Admin app: Ctrl+C in the console now closes it cleanly (SIGINT handler + fallback) instead of printing a `KeyboardInterrupt` traceback.
- `--https`: certificate generation now works on macOS's LibreSSL (an OpenSSL config file replaces `-addext`, which LibreSSL rejects), and the SAN list no longer resolves the hostname over DNS - that lookup could hang the server for minutes on CI or offline networks.
- Test suite portability on macOS: tunnel tests no longer hit the network (downloading cloudflared), no longer assume `fcntl` is absent, and stub the process-group lookup; CI installs the `tls` extra so the certificate tests run for real.
- Reversed typing with an RTL keyboard/IME: text fields had no explicit direction, so characters could be composed in reverse order ("hallo" → "ollah"). All typed-text inputs (chat, keyboard modal, clipboard box) and URL/token fields are now `dir="ltr"` - the UI is left-to-right and Arabic text still renders correctly inside - and chat bubbles use `unicode-bidi: plaintext`. The chat input also got a full-width layout with a compact Send button.
- Clipboard sync hardening: `pyperclip` is now a declared dependency (it was installed ad hoc, so clipboard sync failed silently on a clean install); the browser client no longer closes the WebSocket on non-fatal errors (a clipboard failure or permission denial used to drop the whole session - only auth failures are fatal now); the client size check counts UTF-8 bytes like the server (multi-byte text could pass the client and be rejected server-side); clipboard buttons refuse with a message while disconnected instead of pretending to send.
- Wake lock race: a lock request still in flight when the user disconnected could be acquired afterwards and never released; it is now released immediately.
- Launcher scripts: `setup.bat` contained its entire script twice (the second half was dead, older code) - removed. All scripts called the non-existent module `anywhereinput.server` - now `python -m anywhereinput`. The four `launch_*.bat` shortcuts delegate to `run.bat` instead of duplicating it, banners read the version from `pyproject.toml` (they said v1.3.0), setup messages say Python 3.10+, the "Local only" menu option now really runs locally (`--tunnel local` instead of re-prompting), `zrok2_repair.bat` points at the real `launch_zrok2.bat`, `setup.sh` at the real `scripts/unix/run.sh`, and the unreferenced `scripts/common/launch_with_tunnel.py` was fixed (correct module, all providers, flag passthrough).
- Test suite: the admin GUI dialog test is hermetic (mocked HTTP and message boxes for its whole body - a real connection or modal dialog could block the run forever), and pytest now dumps thread stacks after 60s (`faulthandler_timeout`) so any hang is diagnosable instead of silent.
- Service worker cached non-OK responses for static assets, pinning a 404 in the shell cache; only successful responses are cached.
- Absolute moves/clicks from the browser were broken: client sends normalized `x`/`y` but the server read `dx`/`dy` (cursor jumped to 0,0), and absolute clicks never moved first. Server now accepts both shapes, maps them onto the captured monitor (multi-monitor aware), and a click-at-position is dispatched as move + click.
- Tailscale access link/QR was missing the `http://` scheme and was unusable.
- Zrok2 tunnel hardcoded the `zrok2` binary even when only `zrok` is installed (same fix in the zrok repair tool).
- A tunnel provider that fails to initialize (e.g. cloudflared can't be downloaded) crashed server startup instead of falling back to local-only mode.
- `POST /api/blocked-ips` had no localhost check, letting any remote client add entries to the global IP block list.
- `/api/engine` bandwidth was always 0 (read a non-existent `_broadcast_manager` attribute).
- `X-Forwarded-For` was trusted from any peer, allowing IP allow/block-list and rate-limit bypass. It is now only honored from loopback proxies (override with `ANYWHEREINPUT_TRUST_FORWARDED_FOR=1`).
- Bare IPv6 peer addresses (e.g. `::1`) were mis-parsed as `host:port`.
- Token files (`auth.py`, admin token store) were written non-atomically without an encoding - a crash could corrupt them, and non-ASCII names failed on Windows.
- Audit log entries could fail to serialize when a WebSocket exception object was logged as the disconnect reason.
- `/api/engine` FPS polling mutated capture stats, inflating the reported FPS estimate.
- Rate limiter bucket table grew unbounded (spoofable IP keys); expired entries are now swept and the table is capped.
- Connection requests were never expired and their pre-generated tokens lingered forever; pending requests are now bounded, declined/expired tokens revoked, and an approved manual token is propagated to polling clients.
- Screen stream watchdog measured time since server start instead of since the last good frame, triggering spurious rebuilds.
- Manual "restart stream" set a 4s backoff right before rebuilding (so the rebuild could be skipped); it now uses `force_rebuild()` off the event loop.
- X11 relative moves jumped the cursor on first use (local cursor tracking was never initialized).
- Stale WebSocket clients were pruned from tracking without their sockets being closed (leaked connections).
- Malformed WebSocket messages (missing `key`/`text`, non-object JSON) could kill the connection; they are now rejected with an error message.
- `anywhereinput-server` startup errors were re-raised as `RuntimeError: No active exception to reraise`.
- Terminal QR code was frequently unscannable: it used a 1-module quiet zone (spec requires 4) and no blank-line separation from the surrounding text, and on consoles whose codepage can't represent the Unicode block characters it degraded to a field of `?` (now falls back to a plain-ASCII `##` rendering). In local mode the QR also encoded `127.0.0.1`, which points a scanning phone at itself - it now uses the LAN IP when the server listens on all interfaces. `save_qr_image` appends `.png` when the filename has no known image extension. The server now only prints QR art when stdout is a terminal (piped logs mangle it), and the admin app has a QR button next to the URL that opens a scannable QR image dialog (token included when known).
- Admin app: approving/declining a request acted on the **wrong request** when the pending list was filtered (row index from the filtered list was applied to the unfiltered one).
- Admin app: connection notifications never appeared (read `id` instead of `request_id`) and their Approve/Decline buttons called a non-existent endpoint.
- Admin app: the "Copy URL" button was created but never added to any layout.
- Admin app: editing a token always targeted the default port instead of the configured one.
- Admin app: the settings panel overwrote `local_settings.yaml`, silently discarding unrelated user configuration.
- Admin app: the token dialog silently dropped the IP allowlist; the server now also returns and accepts `allowed_ips`.
- Admin app: approving a manually chosen token created an orphan token on the server.
- Admin app: a failed server start left the UI stuck in "Starting" forever.
- Admin app: the log tab re-rendered the entire log for every new line (O(n²)) with an unbounded buffer; it now appends incrementally and caps at 5000 lines.
- Admin app: the client context menu was positioned in the wrong coordinate system.
- Admin app: the server subprocess stdout pipe leaked on natural exit.
- Admin app: stale hard-coded version label.
- `anywhereinput --help` crashed on Windows consoles whose codepage cannot encode the box-drawing separators (now plain ASCII).
- The server now warns at startup when it runs elevated (Administrator/root); the docs no longer suggest running it as Administrator (only the installer step needs it).
- `/api/screen`, `/api/engine`, `/api/monitors` and `/api/monitor/{index}` were unauthenticated despite the docs claiming all HTTP endpoints require a token. Remote clients must now send `Authorization: Bearer <token>` (or `?token=`); loopback clients (local admin app / local browser) stay trusted.
- Token files (`trusted_tokens.json`, admin token store) are now written with owner-only permissions (0600).
- A tunnel process that died mid-session left the app showing a dead URL; a watchdog now logs it and restarts the tunnel once per server run.

### Changed
- Admin app: server worker shutdown is race-free (a stop arriving before the process spawns still wins), the QThread reference is kept until it really finishes (dropping it aborts the process), and auto-refresh stops when the server process exits. Blocking HTTP polling still runs on the GUI thread (known limitation).
- Admin app: token table preserves the active search filter and checkbox selections across auto-refresh; context-menu actions re-resolve the token by value instead of a stale row index.
- Browser client: auth is sent on `onopen` (the old 500 ms retry could miss slow connections), stale sockets can no longer drive reconnect state, screen-frame blob URLs are revoked (memory leak), and repeated timers/listeners (ping, rAF flush loop, approval buttons, status auto-hide) no longer stack up per reconnect.
- Browser client: two independent touch handlers fought over the screen stream; the watch-mode tap handler now only runs in watch mode.
- Browser client: double-tap-to-click state was reset on every touchstart so it could never trigger; paint mode now actually sets the touchpad mode; corrupt saved settings no longer crash startup.
- WebSocket error messages now include a stable `code` field (`invalid_token`, `auth_failed`, `invalid_json`, `invalid_message`, `message_failed`, `permission_denied`, `capture_engine_offline`, `capture_error`, `audio_unavailable`) and the client reacts to codes instead of matching message text.
- Admin app: the periodic refresh (dashboard, tokens, requests, clients) now runs on a background `QThread` worker and applies results via queued signals - the GUI no longer freezes for seconds per tick when the server is slow or hung.
- Screen capture internals: the Windows, X11 and macOS backends now share one implementation in `base.py` (platform files only override cursor/DPI hooks), and the cursor overlay bounds check is symmetric.
- Adaptive streaming now lowers JPEG quality before dropping frames (and restores both when the link recovers); the effective quality is reported by `/api/engine`.
- Streaming pacing is now deadline-based on a monotonic clock: a late frame is followed immediately by the next one instead of another sleep, so OS sleep overshoot (notably Windows timer granularity) can no longer cap high-FPS streams below the configured target. The bandwidth-tracking window is memory-bounded on long sessions, and the fallback capture path no longer uses the slow JPEG `optimize` pass.
- Audio uses lean defaults on tunnels and with `--low-bandwidth` (24 kHz mono) unless a rate/channel count is configured explicitly (local stays 48 kHz stereo).
- Black-frame detection samples the raw capture buffer in place instead of copying 4 KB per frame; the deprecated `mss.mss` factory is only used on old mss versions.
- CLI flags for `anywhereinput` and `anywhereinput-server` are now defined once in `cli.py` and shared by both entry points.
- `requirements.txt` now installs the project with all extras (`-e .[dev,app,audio]`) instead of duplicating pins from `pyproject.toml`.

### Docs
- New `docs/FAQ.md` (FAQ + troubleshooting matrix), refreshed README (feature set, comparison table, corrected commands/dependencies), completed `docs/API.md` (access model, connection requests, global blocked IPs), rewritten `CONTRIBUTING.md`, issue/PR templates, Dependabot config, and a vulnerability-reporting policy in `docs/SECURITY.md`.

### Removed
- Python 3.9 support (EOL) - the project now requires Python 3.10+.
- Dead code: unused admin status widgets (`_engine_status.py`, `_tunnel_status.py`), `ClientManager.get_active_clients`, `logging_config.init_audit_logging`, and an unused connection-request lock.

---

## [1.3.1] - 2026-07-20

### Added
- Rate limiting: per-IP limits on WebSocket auth (10/s), API (30/s), token creation (5/10s). Localhost excluded for admin app.
- Audit logging: JSONL rotating log (`logs/audit.log`) for all security events
- Capture mode presets in admin app: Balanced, Quality, Performance, Low Bandwidth + custom save/delete
- Structured logging with rotating file handler (10MB x 5 files)
- `--low-bandwidth` flag (mobile preset: 15fps, q60, half scale)
- Adaptive streaming: per-client backpressure, auto-FPS adjustment
- Real-time FPS and bandwidth metrics via `/api/engine`
- Global IP blocking endpoint (`POST /api/blocked-ips`)
- 6 new test files, 328 total tests

### Changed
- Default FPS: 120 → 60
- Default quality: 40 → 70
- Default scale: 0.7 → 0.8
- Split `AuditLogger.log` into `audit_log` (security events) + `log` (debug/info)

### Fixed
- Missing imports in tunnel_manager.py, screen_capture/utils.py, screen_capture/base.py
- Admin app logging references (`_main_window.py`, `_token_handlers.py`, `_request_handlers.py`)
- `host_header` UnboundLocalError in server_ws.py
- Wrong entry point path for `anywhereinput-server`
- Tombstone tokens (revoked) bypassing auth validation - now rejected explicitly
- Kick action incorrectly adding client IP to global block list - fixed, kick only revokes the specific token
- Dashboard FPS/bandwidth showing "-" - added moving-average FPS and per-client bandwidth tracking
- Duplicate `self._blocked_ips` on server core - removed stale set attribute
- Global WS connect IP check was redundant with TokenManager.blocked_ips

### Removed
- pyyaml from runtime deps (was listed but never imported)
- PyQt6 moved to optional `[app]` extra

---

## [1.2.7] - 2026-07-16

### Fixed
- Cloudflare binary not found: was saved as `cloudflared-linux-amd64` but code expected `cloudflared`. Renamed on download.
- Cloudflare binary location stored in pipx package dir - moved to platform data directory (`~/.local/share/anywhereinput/`)
- Kick using WebSocket repr instead of proper client ID. Duplicate `/api/clients` route removed.
- IPv6 addresses truncated in IP block list. Now parses both v4 and v6 correctly.
- Connection request always showed `127.0.0.1` for tunneled clients - now uses proper IP extraction from X-Forwarded-For.
- Admin app icon was generic gear - now uses favicon.ico.

---

## [1.2.6] - 2026-07-15

### Added
- Complete IP access control: global block list, per-token allow/block lists with CIDR support
- Blocked IPs management in admin app token editor
- Mobile touch support: tap-to-move, double-tap-to-click, long-press right-click, two-finger scroll
- Admin client dialog: table view of connected clients

### Changed
- FPS: 30 → 120, quality: 95 → 40, scale: 1.0 → 0.7
- JPEG encoding: non-progressive, no optimize pass for faster encode/decode
- Precise frame timing with remainder compensation instead of fixed sleep

### Fixed
- IP allowlist wasn't enforced at WebSocket connect - now checked at auth time
- "Frame delayed" logs spamming (throttled to once per 10 min when >150% target interval)
- Black screen in headless mode - test-pattern fallback added

---

## [1.2.5] - 2026-07-XX

### Added
- Direct-delta mouse (no EMA smoothing, instant response)
- Watch-mode keyboard button always visible in fullscreen
- CSS hardening for watch mode (pointer-events/touch-action)
- Connection request flow: guests can request access, admin approves from desktop app
- Auto-connect from URL (`?token=abc123`)
- Toggle between "request access" and "connect directly" forms

### Fixed
- Screen capture state tearing down/rebuilding every frame - fixed cross-thread verified flag
- Dead WebSockets lingering - added 30s heartbeat + async cleanup
- Tailscale IP detection - now parses `tailscale status --json` directly
- Admin app crash on decline (indentation bug)
- Approve button firing 4× - replaced with explicit QPushButton wiring
- Mouse lag from EMA smoothing at 0.95 (~150ms) → removed

### Removed
- ngrok tunnel provider (four remaining + local cover all use cases)

---

## [1.2.4] - 2026-07-07

### Fixed
- Queue age check killing keyboard input in MouseWorker loop
- Tailscale tunnel always reporting failure - added NO_PROCESS sentinel
- WebSocket double-auth race condition - authSent flag prevents duplicates
- admin_app.py wrong project root path
- Legacy token file format crash on validate() - normalizes non-dict values
- Cloudflare partial file on download failure - atomic write via .tmp
- Token rotation busy-loop in non-TTY mode - added isatty guard
- Separate move+click WebSocket frames → merged into single compound message
- safe_print fallback wrong signature
- Class-level mutable DEFAULT_PERMISSIONS → immutable tuple + classmethod

### Fixed (continued)
- QR code crash on all platforms - replaced broken print_ascii() with StringIO approach
- **Added:** `screen_recovery.py` - self-healing screen capture monitor:
  - Monitors frame health, forces engine teardown/rebuild after failures
  - Guards against infinite stuck states, monitors monitor list staleness
  - Uses call_soon_threadsafe for thread-safe scheduling

### Fixed (continued)
- MouseWorker smoothing 0.95 → 0.0 (eliminated ~150ms input lag)
- Server-side batching too aggressive - reduced from 20 items to 3 per tick, interval from 8ms to 1ms
- Stream frame interval delay - captures immediately instead of sleeping 1/fps between frames
- Broadcast no longer blocks on slow clients → fire-and-forget async sends
- Client mouse moves sent instantly on every pointermove (was buffered)
- JPEG encoding: LANCZOS → NEAREST, disabled optimize pass, enabled progressive for client decode

---

## [1.2.3] - 2026-07-07

### Fixed
- QR code not displaying on Windows OEM codepages - now renders to StringIO first
- Screen capture validation failing with DPI scaling >100% on Windows - uses GetDeviceCaps instead of incorrect ctypes call, removed invalid logical/physical pixel comparison

---

## [1.2.2] - 2026-07-07

### Fixed
- Screen capture engine validation failure on Windows DPI >100% - added `_get_windows_dpi_scale()` for physical→logical conversion
- UnicodeEncodeError on Windows legacy consoles - introduced `safe_print()`/`safe_print_stderr()` with errors='replace' fallback, replaced 70+ print calls across all modules
- Launcher banner box-drawing chars breaking on OEM codepages → clean `===` bordered text

---

## [1.2.1] - 2026-07-07

### Fixed
- Admin app crashes when PyQt6 missing - Qt-dependent classes moved inside `if QT_AVAILABLE:` guard with stubs in else branch

### Added
- Server-side input permission enforcement (was only validated at connect, now per-message)
- Desktop admin app (`anywhereinput --app`) via PyQt6: server lifecycle, tunnel selection, token management, client monitoring
- IP allowlist management with CIDR support
- `[app]` optional dependency group

### Fixed (continued)
- Screen capture silently stopping - fixed thread-affinity tracking for `_sct` handle
- HEALTHY/REBUILDING infinite loop on Linux - ensure `_sct` is nulled in cleanup
- No startup validation for screen capture → added 3-attempt init verification
- Broadcast exceptions silently swallowed → now sets engine state to DEGRADED, sends persistent status notifications
- WebSocket auth failures silent → sends error message before closing
- Malformed JSON handled silently → catches parse errors, replies with message
- Cloudflare tunnel origin validation returning 403 - moved checks before Host header comparison
- Admin app capture settings ignored → forwards all params to CLI subprocess
- Static file serving corrupted binary assets → text as UTF-8, binary as raw bytes
- Token save failures silently lost tokens → added IOError handling

---

## [1.1.6] - 2026-07-04

### Fixed
- Screen-capture state callback deadlock blocking engine-status requests during state transitions
- Shutdown noise on Ctrl+C - drain pending asyncio tasks before loop close
- Tunnel process cleanup handles interrupt timing better during stop

---

## [1.1.5] - 2026-07-04

### Added
- `--help-tunnels` command, explicit `--tunnel local` mode
- Engine status API (`GET /api/engine`)
- Client engine-state badge in stream header (HEALTHY, DEGRADED, RECOVERING, OFFLINE)
- Screen capture status overlay for recovery/error states

### Changed
- `anywhereinput` with no args now behaves like launcher scripts (interactive provider menu in TTY, automatic Cloudflare when non-TTY)
- MouseWorker: input-error classification, exponential backoff, bounded command TTL
- Frontend disables touch/input while engine recovering/offline
- Runtime deps pinned to exact versions

### Fixed
- Command/help mismatches across tunnel providers unified
- `ws_test.py` is now self-contained (no manual server startup needed)

---

## [1.1.4] - 2026-07-01

### Added
- Ubuntu pipx installation guidance

### Changed
- Linux launcher uses `python -m pip` from venv for compatibility
- Linux launcher starts via `python -m anywhereinput.server` instead of broken entrypoint scripts

### Fixed
- Startup failures from launcher-selected executibles triggering ModuleNotFoundError
- Improved self-repair flow when package import checks fail

---

## [1.1.3] - 2026-07-01

### Fixed
- Tunnel startup/address mismatches (localhost vs 0.0.0.0) - provider-aware host handling added

---

## [1.1.2] - 2026-07-01

### Changed
- Single-token storage in `trusted_tokens.json` (no accumulation)
- Auto-purge multi-entry token files on first load

### Fixed
- Token file bloating every session

---

## [1.1.1] - 2026-07-01

### Added
- `--version` flag
- Redesigned `--help` with usage examples, tunnel descriptions, project links

---

## [1.0.0] - 2026-06-28

### Added
- Unified tunnel launcher (Cloudflare, Tailscale, Pinggy, Zrok2)
- Multi-monitor support (`--monitor N`)
- Screen info and token APIs
- Centralized YAML config
- Windows `.bat` launchers per provider
- Linux `run.sh` auto-setup
- ARM architecture detection for Cloudflare binary

### Fixed
- Cloudflare binary path resolution
- Zrok2 URL capture (blocking → non-blocking)
- Ngrok domain matching (`.ngrok-free.dev`)
- Pinggy SSH host (`free.pinggy.io`)
- RuntimeWarning from eager imports in `__init__.py`

---

## [0.4.0] - 2026-06-23

### Added
- Unified tunnel launcher with Cloudflare auto-download, Pinggy via SSH, Zrok2 repair tool
- Path overrides for custom installs
- Windows one-click launchers per provider

---

## [0.3.0] - 2026-06-21

### Added
- Real-time JPEG screen capture + stream
- Screen overlay click (tap-to-move)
- Two-finger scroll, long-press right-click
- Hardware cursor capture + overlay
- Keepalive ping, stream watchdog
- Auto-connect via URL parameters
- Visual feedback on keyboard input

---

## [0.2.0] - 2026-06-18

Initial release: token auth, mouse/keyboard forwarding, ngrok tunneling, cross-platform server, browser client, setup scripts, QR code terminal display.
