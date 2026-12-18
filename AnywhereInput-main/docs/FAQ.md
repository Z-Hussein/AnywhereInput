# FAQ & Troubleshooting

## Frequently asked questions

### Do I need to install anything on the device I control my PC from?
No. The client is the web page served by your PC - any modern browser works.
The optional admin app (PyQt6) runs on the PC itself, never on the client.

### Is the PWA a separate app?
No. "Install to home screen" is the same web page with a manifest and service
worker - it runs fullscreen and reconnects instantly, but it is not a native app.

### Is my traffic encrypted?
Over a tunnel (Cloudflare, Tailscale, Pinggy, Zrok2) the connection is HTTPS/WSS
and encrypted end to end by the tunnel. Plain `http://<lan-ip>` on your local
network is **not** encrypted - use a tunnel or a trusted LAN.

### Why does the token change every time I restart the server?
Zero-trust by design: tokens live for one server run. Reconnect with the fresh
URL/token printed at startup (or create long-lived ones in the admin app).

### Can several people control the PC at once?
Yes - multiple browser clients can connect simultaneously; input from all of
them is applied and the screen is broadcast to all.

### Which permissions can a token have?
`move`, `click`, `scroll`, `keyboard`, `screen_toggle`, `audio`, `clipboard`,
`ping`. A token only gets what the admin grants it.

### Does it work on my phone?
Yes, on any browser with WebSocket + Pointer Events. Some extras need a secure
context (HTTPS tunnel or localhost): clipboard access, wake lock and Web
Bluetooth. Web Bluetooth is unavailable on iOS Safari.

### Is there audio? Clipboard sync?
Audio: yes, with the `[audio]` extra (system audio → browser). Clipboard: text
only, both directions, with explicit buttons and the `clipboard` permission.

### What about Wayland?
Screen capture is X11-only on Linux today; Wayland portal capture is on the
roadmap (`docs/PLAN.md`). Input injection works where pyautogui does.

### Can I run it headless / on a server?
Not yet - a Docker image is on the roadmap. The server needs a real display
(screen capture reads the framebuffer).

## Troubleshooting matrix

| Symptom | Likely cause | Fix |
|---|---|---|
| Page loads, but connection never succeeds | Wrong/expired token, or tunnel URL mismatch | Re-copy the URL printed at startup; tokens are per-launch |
| WebSocket closed immediately (auth) | Token not in the store (server restarted) | Use the current token from the admin app or startup output |
| "Disconnected by administrator" | Admin kicked the client | Reconnect with an allowed token/IP |
| Black screen, status "failed/offline" | No display access, or `mss` missing | Install `mss`; on Linux ensure DISPLAY/WAYLAND setup; check server logs |
| Screen frozen but input works | Capture engine stuck | Press "Restart Stream" in settings (or send `{"type":"screen_restart"}`) |
| Mouse doesn't move | Token lacks `move` permission, or pyautogui can't control the OS | Grant the permission; on macOS allow Accessibility |
| Keyboard types twice | Browser autocorrect/IME | Disable autocorrect; a 50 ms debounce is already active |
| No audio | `[audio]` extra missing, audio disabled, or token lacks `audio` | `pip install anywhereinput[audio]`; check `--audio`; grant permission |
| Clipboard buttons error | Not a secure context, or no `clipboard` permission, or Linux has no clipboard tool | Use the HTTPS tunnel URL; grant permission; install `xclip`/`xsel` (or `wl-clipboard`) |
| Wake lock never engages | Not supported / not a secure context | Expected on some browsers - it degrades gracefully |
| PWA won't install | Needs HTTPS (tunnel) and a supporting browser | Use the tunnel URL in Chrome/Edge/Safari |
| Tunnel URL never appears | No internet, provider binary missing, or blocked | Check logs; try another provider; Cloudflare downloads its binary on first run |
| Zrok2 "not enabled" | Zrok2 account not enabled | `zrok2 enable <TOKEN>` or run `zrok2_repair.py` |
| Port already in use | Another instance is running | `--port 8009` or stop the other process |
| Config changes ignored | CLI flags override YAML; wrong file | CLI > `config/local_settings.yaml` > `config/settings.yaml` |
| Admin app won't start | PyQt6 missing | `pip install anywhereinput[app]` |
| macOS: no screen/input | System permissions missing | Allow Screen Recording + Accessibility for the terminal/Python |
| SSH-style tunnel (Pinggy) drops | Provider session limit | Reconnect; long sessions are better on Cloudflare/Tailscale |

## Collecting a good bug report

1. `anywhereinput --version`
2. Host OS + client browser/device
3. What you did, what happened, what you expected
4. Server output / browser console errors - **remove tokens and tunnel URLs first**

Open issues at <https://github.com/z-hussein/AnywhereInput/issues>.
Security problems go to a private advisory, never a public issue.
