# WebSocket API

## Authentication

Connect to `/ws` and send:

```json
{"type": "auth", "token": "your-token-here"}
```

Supported `type` values:
- `"auth"` - authenticate with an existing token
- `"handshake"` - same as auth (alias)
- **Connection requests** - if a pending connection request exists, send `{ "token": "<req_id>::<client_name>" }` to complete it (requires admin approval on the server side).

### Auth Response

On success:

```json
{"type": "auth_ok", "server_os": "linux", "audio": true, "max_file_bytes": 104857600}
```

`audio` is `true` when the server has audio streaming available (`--audio` and the `[audio]` extra installed). `max_file_bytes` is the current per-file upload cap (see File Sharing).

On failure (403 or invalid token): WebSocket is closed with `WS_CLOSE_AUTH_FAILED`.

---

## Commands (Client → Server)

### Mouse Move (Relative)

```json
{"type": "move", "mode": "relative", "dx": 10, "dy": 15}
```

### Mouse Move (Absolute)

```json
{"type": "move", "mode": "absolute", "x": 0.5, "y": 0.5}
```

`x`/`y` are `0.0`–`1.0` fractions of the captured monitor (multi-monitor aware). The legacy `dx`/`dy` field names are still accepted.

### Mouse Click

```json
{"type": "click", "button": "left", "clicks": 1}
```

Buttons: `left`, `right`, `middle`. Clicks: `1` or `2`.

With `{"mode": "absolute", "x": 0.5, "y": 0.5}` the cursor is moved to that position first (atomic move + click).

### Scroll

```json
{"type": "scroll", "amount": 15}
```

Positive = up, negative = down.

### Key Press

```json
{"type": "key", "key": "enter"}
```

### Hotkey Combo

```json
{"type": "hotkey", "keys": ["ctrl", "c"]}
```

### Screen Toggle

```json
{"type": "screen_toggle", "enabled": true}
```

### Clipboard Sync

Text only, explicit actions only (requires the `clipboard` permission):

```json
{"type": "clipboard_set", "text": "text to put on the host clipboard"}
{"type": "clipboard_get"}
```

The host clipboard is read only on `clipboard_get`; the server answers:

```json
{"type": "clipboard", "text": "host clipboard contents"}
```

Errors are reported as `{"error": "clipboard_error" | "clipboard_too_large", "code": "...", "message": "..."}`. Text is capped at 64 KiB.

### Device Chat

Relayed to every connected client (requires the `chat` permission). Each
participant must enter a name first:

```json
{"type": "chat_send", "name": "Phone", "text": "hello everyone"}
```

Every client, including the sender, receives:

```json
{
  "type": "chat_message",
  "id": "a1b2c3d4e5f6",
  "seq": 3,
  "from": "Phone",
  "text": "hello everyone",
  "timestamp": "2026-12-15T10:00:00+00:00",
  "kind": "text"
}
```

- `name` is required (printable, single-spaced, max 32 chars). Without it the
  sender gets `{"code": "chat_name_required", ...}`.
- `from` is the name the participant entered - it is shown to every client.
  The sender's **IP is never sent to clients**; it is visible only in the
  admin app (`/api/chat`).
- Messages are capped at 8 KiB (UTF-8) and 10 per 5 s per client; the sender
  alone gets `{"error": "chat_too_large" | "chat_rate_limited", "code": ..., "message": ...}`.
- Nothing is stored on disk; the server keeps the last 200 messages in memory.

### Chat File Announcement

After uploading a file (`POST /files/upload`), announce it to the chat
(requires the `files` permission):

```json
{"type": "chat_file", "name": "Phone", "file": "holiday.jpg"}
```

The server checks that the file exists in the receive directory and broadcasts
a regular chat message with file metadata:

```json
{
  "type": "chat_message",
  "kind": "file",
  "from": "Phone",
  "text": "holiday.jpg",
  "file": {"name": "holiday.jpg", "size": 123456},
  "timestamp": "2026-12-15T10:00:00+00:00",
  "seq": 4,
  "id": "a1b2c3d4e5f6"
}
```

Unknown or outside-the-directory names are rejected with
`{"code": "file_not_found", ...}`.

### Restart Stream Capture

```json
{"type": "screen_restart"}
```

Forces the capture engine to tear down and rebuild. Use when the stream freezes or shows a black/dead screen.

### Ping

```json
{"type": "ping"}
```

Server responds with `{"type": "pong"}`.

---

## Server Events (Server → Client)

### Screen Frame

```json
{"type": "screen", "data": "<base64-jpeg>"}
```

### Screen Capture Status

```json
{"type": "screen_status", "status": "rebuilding", "message": "Reconnecting to display..."}
```

Status values: `healthy`, `degraded`, `rebuilding`, `failed`, `offline`.

### Engine Recovery / Error Signals

```json
{"error": "capture_error", "message": "Input engine is recovering.", "recovering": true}
{"error": "capture_engine_offline", "message": "Input engine is offline. Retry shortly."}
```

---

## Audio Stream (`/ws/audio`)

Dedicated WebSocket for system audio. Requires the `[audio]` extra on the server and a token with the `audio` permission.

Authenticate like the main socket:

```json
{"type": "auth", "token": "your-token-here"}
```

On success the server replies, then streams binary frames:

```json
{"type": "audio_ok", "sample_rate": 48000, "channels": 2, "format": "s16le"}
```

- Binary messages: raw interleaved signed 16-bit little-endian PCM.
- On error: `{"type": "audio_error", "message": "..."}` and the socket is closed.
- Bandwidth: `sample_rate × channels × 2` bytes/s (48 kHz stereo ≈ 192 KB/s).

---

## HTTP Endpoints

### Access control

| Scope | Endpoints | Who can call them |
|---|---|---|
| Public | `GET /health`, `POST /api/request-connect`, `GET /api/requests/status` | Anyone (probes, connecting clients) |
| Token | `GET /api/screen`, `GET /api/engine`, `GET /api/monitors`, `POST /api/monitor/{index}` | Non-loopback clients need a valid token (`Authorization: Bearer <token>` or `?token=`); loopback is trusted for the admin app |
| Admin | `/api/tokens*`, `/api/requests` (list/approve/decline), `/api/clients*`, `/api/blocked-ips*` | Loopback only, and browser requests must come from a local origin |

Admin endpoints return `403 {"error": "unauthorized"}` otherwise.

### Health Check

#### GET `/health`

Unauthenticated endpoint for load balancers and monitoring probes.

Response:

```json
{
  "status": "ok",
  "uptime_s": 342.7,
  "clients": 2,
  "screen": "healthy",
  "tunnel": "https://abc123.trycloudflare.com"
}
```

### Metrics

#### GET `/metrics`

Prometheus text exposition format (`text/plain; version=0.0.4`). Same access
rule as the screen/engine endpoints: loopback is trusted, remote scrapers need
a token (`Authorization: Bearer` or `?token=`).

Open the URL in a browser and you get a small live dashboard instead
(auto-refreshing, values with units) - the response is chosen by the `Accept`
header, so scrapers still receive the text format:

```
anywhereinput_up 1
anywhereinput_uptime_seconds 342.7
anywhereinput_clients 2
anywhereinput_tokens 1
anywhereinput_screen_state{state="healthy"} 1
anywhereinput_screen_enabled 1
anywhereinput_fps 57
anywhereinput_target_fps 120
anywhereinput_jpeg_quality 32
anywhereinput_adaptive_skip_ratio 0
anywhereinput_bandwidth_bytes_per_second 2048
anywhereinput_frames_captured_total 1234
anywhereinput_frames_failed_total 0
anywhereinput_audio_available 1
```

Token values, client IPs and clipboard/chat content are never exposed.

Example `prometheus.yml` scrape config for a remote host:

```yaml
scrape_configs:
  - job_name: anywhereinput
    static_configs:
      - targets: ["192.168.1.20:8008"]
    authorization:
      credentials: "<token>"   # not needed when scraping 127.0.0.1
```

### Connection Requests

The client can ask the admin for access without a token; the admin approves or
declines in the admin app. Requests expire after an hour and the pending queue
is bounded.

#### POST `/api/request-connect`

```json
{"name": "Phone"}
```

Response (201):

```json
{
  "request_id": "abc123def456",
  "message": "Request sent. Waiting for admin approval...",
  "token_preview": "xYz12..."
}
```

Errors: 400 (missing/too long name), 429 (too many pending requests).

#### GET `/api/requests/status?request_id=...`

The client polls this while waiting:

```json
{"status": "pending", "request_id": "abc123def456"}
```

When approved, the response includes the token: `{"status": "approved", "request_id": "...", "token": "..."}`.
When declined: `{"status": "declined", "message": "Your connection request was declined."}`.
Returns 404 for an unknown request ID.

#### GET `/api/requests` (admin)

List all requests: `request_id`, `client_name`, `ip`, `status`, `created_at`,
`age_seconds`, and `token`/`token_preview` depending on status.

#### PATCH `/api/requests/{request_id}/approve` (admin)

Optional body: `{"token": "<existing token>", "permissions": ["move", "click"]}`.
Without a body the pre-generated token and default permissions are used.
Response: `{"ok": true, "client_name": "Phone", "token": "...", "message": "..."}`.

#### PATCH `/api/requests/{request_id}/decline` (admin)

Marks the request declined and revokes its unused token.
Response: `{"ok": true, "message": "Connection declined for Phone"}`.

### Token Management

#### GET `/api/tokens`

List all active tokens (values are truncated to first 12 chars).

Response:

```json
{
  "tokens": [
    {
      "token": "abc123...",
      "full_token": "<full-value>",
      "name": "manual",
      "created": "2026-07-06T11:00:00+00:00",
      "permissions": ["move", "click", "scroll"],
      "allowed_ips": [],
      "expires_at": null
    }
  ]
}
```

#### POST `/api/tokens`

Create a new token. Send JSON body:

```json
{
  "name": "guest-device",
  "permissions": ["move", "click", "scroll"],
  "allowed_ips": ["192.168.x.x/24"],
  "expires_in": 3600
}
```

- `name` or `label` (alias) - human-readable label
- `permissions` - list of allowed command types; defaults to all if omitted
- `allowed_ips` - optional IP allowlist for the token
- `expires_in` (seconds) or `expires_at` (ISO 8601) - optional expiry; the token is rejected everywhere afterwards

Response (201):

```json
{
  "token": "<new-token>",
  "name": "guest-device",
  "permissions": ["move", "click", "scroll"],
  "expires_at": "2026-12-10T12:00:00+00:00"
}
```

#### PATCH `/api/tokens/{token}`

Update an existing token's name, permissions or IP allowlist. `{token}` is the **full** token value (not the truncated one).

Request body:

```json
{
  "name": "renamed",
  "permissions": ["move", "ping"],
  "allowed_ips": ["192.168.1.0/24"],
  "expires_in": 1800
}
```

`expires_at: null` clears an existing expiry.

Response (200):

```json
{"ok": true, "token": {"name": "renamed", ...}}
```

#### DELETE `/api/tokens/{token}`

Revoke a token. `{token}` is the **full** token value.

Response: `{"ok": true}` or 404 if not found.

### Blocked IPs

#### POST `/api/blocked-ips`

Add an IP to the **global** block list (all tokens reject that IP).

```json
{"ip": "10.0.0.5"}
```

Response: `{"ok": true, "message": "IP 10.0.0.5 blocked"}`.

#### GET `/api/tokens/{token_id}/blocked-ips`

Return the list of blocked IPs for a given token.

Response:

```json
{"blocked_ips": ["10.0.x.x", "192.168.x.x"]}
```

#### DELETE `/api/tokens/{token_id}/blocked-ips/{ip}`

Remove an IP from the block list.

Response:

```json
{"ok": true, "message": "IP 10.0.x.x unblocked"}
```

### Connected Clients

#### GET `/api/clients`

List currently connected WebSocket clients.

Response:

```json
{
  "clients": [
    {
      "id": "<hex-client-id>",
      "ip": "192.168.x.x:54321",
      "token": "abc123...",
      "full_token": "<full-value>",
      "connected": true
    }
  ]
}
```

Note: the response does **not** include a `count` field (the clients array length is the count).

#### POST `/api/clients/{client_id}/kick`

Kick a connected client and add their IP to the token's block list. `{client_id}` is the hex ID returned by `GET /api/clients`.

Response:

```json
{"ok": true, "message": "Client kicked, IP 10.0.x.x added to block list"}
```

### File Sharing

Shared files live in one directory: `~/Downloads/AnywhereInput` by default,
or `ANYWHEREINPUT_RECEIVE_DIR` if set. Non-loopback clients need a token with
the `files` permission.

#### POST `/files/upload`

Multipart form with a `file` part, streamed to disk (max 100 MB by default,
`ANYWHEREINPUT_MAX_FILE_MB` overrides it - larger uploads get a 413 and leave
nothing behind). Any file type is accepted. The stored name is sanitized (no
directories, traversal, control characters or Windows-illegal characters;
Unicode letters are kept) and an existing file is never overwritten (`-1`,
`-2`, ... is appended instead).

```json
{"ok": true, "file": {"name": "holiday.jpg", "size": 123456}}
```

#### GET `/files/{name}`

Downloads a shared file. `404` if unknown, `400` for an invalid name, `403` if
the resolved path would leave the receive directory.

### Chat (admin)

Loopback only, like the other admin endpoints.

#### GET `/api/chat`

Recent messages (last 200, in memory) including the sender IP - for the admin
app only:

```json
{
  "messages": [
    {"seq": 1, "from": "Phone", "ip": "192.168.1.7", "text": "hi",
     "timestamp": "2026-12-15T10:00:00+00:00", "kind": "text", "id": "..."}
  ]
}
```

`?since=<seq>` returns only newer messages.

#### POST `/api/chat`

```json
{"text": "hello from the PC"}
```

Posts as `PC` (8 KiB cap, 400 without text, 413 when too large).

To send a file from the PC instead, pass a local path - it is copied into the
receive directory (safe name, 100 MB cap) and announced as a file message:

```json
{"file_path": "C:/Users/me/Downloads/report.pdf"}
```

Response: `{"ok": true, "message": {...}}`; 404 when the file does not exist.

### Screen & Engine Info

#### GET `/api/screen`

Returns screen dimensions:

```json
{"width": 1920, "height": 1080}
```

#### GET `/api/monitors`

Returns monitor information:

```json
{
  "monitors": [{"index": 1, "left": 0, "top": 0, "width": 1920, "height": 1080, "primary": true}],
  "current": 1,
  "auto_track": true
}
```

#### POST `/api/monitor/{index}`

Switches the capture monitor:

Response:

```json
{"success": true, "monitor": 1, "auto_track": false}
```

Returns 400 if the index is invalid.

#### GET `/api/engine`

Returns input engine state plus screen capture engine state:

```json
{
  "state": "healthy",
  "failure_count": 0,
  "cooldown_seconds": 0.0,
  "last_error": null,
  "screen_engine": {
    "state": "healthy",
    "enabled": true
  }
}
```
