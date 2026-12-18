<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:667eea,100:764ba2&height=150&section=header&text=Usage%20Guide&fontSize=50&fontColor=ffffff&animation=fadeIn" alt="Usage Guide" />

</div>

# Usage Guide ⚙️

## 🖱️ Touchpad Controls

| Action | How |
|--------|-----|
| Move cursor | Drag on touchpad area |
| Left click | Tap touchpad (if enabled) or Left Click button |
| Right click | Long-press touchpad (600ms) or Right Click button |
| Double click | Double Click button |
| Scroll | Two-finger drag on touchpad, or Scroll buttons |
| Center mouse | Center button |

## 📺 Screen Overlay

Tap anywhere on the live screen stream to move the cursor to that location and click. (Only functional on the main display for now.)

## ⌨️ Keyboard

- Tap **Keyboard** button to open text input
- Type text and tap **Send**
- Use **Enter**, **Esc**, **Tab**, **Backspace** buttons
- Use hotkey buttons for common shortcuts

## 🔊 Audio Streaming

System audio is streamed to the client **by default** (all tunnels: Cloudflare, Pinggy, Tailscale, Zrok2, local). Install the audio extra to enable capture:

```bash
pip install anywhereinput[audio]
anywhereinput                              # speaker loopback, 48 kHz stereo
anywhereinput --no-audio                   # video only
anywhereinput --audio-channels 1            # mono halves the bandwidth
anywhereinput --audio-rate 24000            # lower rate for slow tunnels
anywhereinput --audio-device "BlackHole 2ch"   # macOS / custom device
```

Without the extra the server still streams video and simply reports audio as unavailable. A speaker button appears in the client's top bar; tap it to mute/unmute.

- Capture uses WASAPI loopback on Windows and the PulseAudio/PipeWire monitor on Linux.
  macOS has no built-in loopback - install a virtual device (e.g. BlackHole) and select it with `--audio-device`.
- Audio adds `sample_rate × channels × 2` bytes/s per client (48 kHz stereo ≈ 192 KB/s),
  so lower the rate or use mono on slow tunnels.
- The `audio` permission controls which tokens may receive the stream.

## 📋 Clipboard

Text only, and only when you ask for it - nothing is transferred automatically:

- **📤 Phone → PC** (Settings panel): reads your phone clipboard and puts it on the PC clipboard.
- **📥 PC → Phone** (Settings panel): fetches the PC clipboard; the text appears in the box.
- **📋 Copy**: copies the received text to your phone clipboard.

Requires the `clipboard` token permission and a secure context (HTTPS tunnel or localhost) for clipboard access on the phone. On the host, the OS clipboard is used (Linux needs `xclip`/`xsel` or `wl-clipboard`).

## 💬 Device Chat

Tap 💬 in the top bar to chat with every connected device (phone, tablet, laptop) at once:

- **Enter a name first** - it is required and shown to every other device. It is remembered on your device.
- Messages are relayed by the server and **never stored on disk** (last 200 kept in memory only).
- Each message shows the sender's name and time. **IP addresses are never sent to the devices** - they are visible only in the admin app's Chat tab, which also lets you send messages as "PC".
- Requires the `chat` token permission (included in default tokens).
- Caps: 8 KiB per message, 10 messages per 5 seconds per device.
- The unread counter on the 💬 button shows messages that arrived while the panel was closed.

## 📎 File Sharing

Inside the chat panel, tap 📎 to send files to every connected device - any file type (documents, videos, archives, APKs, ...), and several at once if you select multiple:

- **Phone → PC**: files are uploaded to the PC and saved in `~/Downloads/AnywhereInput` (`ANYWHEREINPUT_RECEIVE_DIR` overrides it).
- **PC → phone**: the admin app's Chat tab has 📎 too - pick any file on the PC and it is copied to the same folder and shared.
- Everyone in the chat sees a message with the file name and size plus a **Download** button.
- Limits: 100 MB per file by default (`ANYWHEREINPUT_MAX_FILE_MB` changes it), requires the `files` permission (included in default tokens).
- Stored names keep their letters (including non-Latin ones), drop path/invalid characters, and existing files are never overwritten (`-1`, `-2`, ... is appended).
- Downloads are restricted to that directory - the endpoint can never read other files from your PC.
- Note: some browsers refuse to save certain types (e.g. `.apk` on Android Chrome) - that is a browser policy, not the server.

## ⚙️ Settings Panel

Tap the gear icon to access:

- **Screen Capture**: Toggle live stream
- **Mouse Sensitivity**: 0.3x to 3.0x
- **Show FPS Counter**: Display stream performance
- **Tap to Click**: Enable/disable tap-to-click
- **Long Press = Right Click**: Enable/disable long-press gesture

## 📲 Install as an App (PWA)

The client is a Progressive Web App - the same web page, installable without an app store:

1. Open the client (tunnel URL or `http://<pc-ip>:8008` on Chrome/Edge).
2. Use the browser menu → **Install app** / **Add to Home screen**.
3. It opens fullscreen like a native app; while connected it also holds a **wake lock**, so your phone screen won't sleep mid-session.

No separate app is required or planned - it is always the same browser client. Installation needs a secure context (`https://` tunnel or `localhost`); plain LAN `http://` still works in the browser, just without install/wake-lock.

## 📈 Monitoring

`GET /metrics` exposes Prometheus-format metrics (clients, FPS, quality, bandwidth, capture state, frame counters, audio availability). Loopback clients can scrape it without a token; remote scrapers need a token:

```bash
curl http://127.0.0.1:8008/metrics
curl -H "Authorization: Bearer <token>" http://192.168.1.20:8008/metrics
```

Open `http://127.0.0.1:8008/metrics` in a browser for a live, auto-refreshing dashboard (grouped values with units), or point Prometheus/Grafana (or any compatible agent) at the same URL - scrapers get the plain text format. Token values, client IPs and clipboard content are never included. Full metric list: [API.md](API.md).

## 🔐 HTTPS on Your Local Network (self-signed)

Clipboard, wake lock and microphone access need a **secure context**. `localhost` counts as one, but `http://192.168.x.x` does not - so on a plain LAN you would lose those features. Start the server with `--https` to serve the client over `https://` without a tunnel:

```bash
anywhereinput --https --tunnel local
```

- A self-signed certificate is generated on first use and covers `localhost`, your hostname and all local IPs - open `https://<pc-ip>:8008` from the phone.
- Your browser will warn about the certificate. Accept it once (**Advanced → Proceed**); to remove the warning, trust `config/certs/server.crt` on the device.
- The certificate lives in `config/certs/` (or `$ANYWHEREINPUT_DATA_DIR/certs`) - delete it to regenerate.
- Generation uses `cryptography` if installed (`pip install anywhereinput[tls]`), otherwise the `openssl` binary.
- **Only on a trusted LAN**: a self-signed certificate is not validated against a CA, so a LAN attacker could impersonate the server. A tunnel remains the recommended remote path.
- From the admin app: when you start the server with **Local** selected, it asks whether to serve HTTPS - the app then talks to the server over the same scheme (it accepts the self-signed certificate for loopback only).

## 🔑 Token Permissions (Admin App)

When managing tokens via `anywhereinput --app` or the token API, you can restrict what each token is allowed to do:

| Permission | Allows |
|-----------|--------|
| `move` | Mouse movement (relative + absolute) |
| `click` | Click, double-click, mouse_down, mouse_up |
| `scroll` | Scroll wheel input |
| `keyboard` | Key press, text typing, hotkeys |
| `screen_toggle` | Enable/disable screen capture stream |
| `audio` | Receive the system audio stream |
| `chat` | Chat with other connected devices |
| `files` | Upload and download shared files |
| `clipboard` | Read/write the host clipboard on request |
| `ping` | Health check pings (always allowed) |

### IP Allowlist

In the admin app's token editor, set an IP allowlist to restrict which network addresses can use a token:

- Leave empty = allow all IPs
- Single host: `192.x.x.x`
- CIDR range: `192.x.x.x/24`

### Token Expiry

Tokens can expire automatically (useful for guest access). In the admin app's token editor set **Expiry** in minutes (0 = never), or via the API:

```json
POST /api/tokens      {"name": "guest", "expires_in": 3600}
PATCH /api/tokens/{t}  {"expires_in": 1800}
PATCH /api/tokens/{t}  {"expires_at": null}   // never expires
```

Expired tokens are rejected by every endpoint (WebSocket, audio, HTTP).

---

## 📝 Configuration File Management

AnywhereInput includes a `config` command to create, view, and edit configuration files. These config files **are loaded at startup** and become the server defaults. CLI flags override YAML values.

### Config load order (highest wins)

1. **CLI flags** — `--fps`, `--quality`, etc. override everything
2. **`config/local_settings.yaml`** — user overrides (gitignored)
3. **`config/settings.yaml`** — project defaults

### Commands

```bash
# List available config files
anywhereinput config list

# Generate default config files from examples
anywhereinput config init

# Also generate recovery.yaml (capture engine settings)
anywhereinput config init --recovery

# View a config file in the terminal
anywhereinput config view            # shows both settings and recovery
anywhereinput config view --settings   # show settings only
anywhereinput config view --recovery   # show recovery only

# Edit a config file in your default editor ($EDITOR)
anywhereinput config edit
```

### Example: change a setting via YAML

```bash
# 1. Generate config files
anywhereinput config init

# 2. Edit settings.yaml
anywhereinput config edit --settings
# Change: fps: 120 → fps: 60

# 3. Start server - reads from YAML automatically
anywhereinput --tunnel local
# FPS is now 60 (from YAML), not 120 (default)
```

### Example: user-specific overrides

```bash
# Create local overrides (not committed to git)
cat > config/local_settings.yaml << 'EOF'
server:
  port: 9000
screen_capture:
  fps: 30
  quality: 50
EOF

# Start server - uses local_settings.yaml values
anywhereinput --tunnel local
# Port is 9000, FPS is 30
```

> 💡 `config/local_settings.yaml` is gitignored — perfect for machine-specific settings.

---

## 🔄 Graceful Restart

The server supports graceful restart via SIGHUP. Connected clients are notified before shutdown and automatically reconnect.

### Trigger a restart

```bash
# Find the server PID
pgrep -f server_core

# Send SIGHUP
kill -HUP <PID>

# Or if running as a service
systemctl restart anywhereinput
```

### What happens

1. Server broadcasts `{"type": "server_restarting"}` to all connected clients
2. Clients display "Server is restarting - reconnecting in 3s..."
3. Server closes all WebSocket connections with close code 1012
4. Process re-execs with the same CLI arguments
5. Config files are re-read from disk (picks up changes to `settings.yaml`)
6. Clients automatically reconnect to the new server

### Config changes on restart

```bash
# 1. Edit settings while server is running
anywhereinput config edit --settings
# Change: fps: 60 → fps: 30

# 2. Send SIGHUP to apply changes
kill -HUP $(pgrep -f server_core)

# 3. Server restarts with new config - no manual restart needed
```
