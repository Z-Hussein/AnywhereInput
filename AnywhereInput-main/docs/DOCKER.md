# Running AnywhereInput in Docker

The container runs the **server** (screen capture + input). The browser client
is served by it as usual - open the printed URL from your phone or laptop.

## Requirements

- A **Linux** host with Docker (or Podman). Screen capture and input injection
  need the host's display, so this cannot work on Docker Desktop for
  Windows/macOS.
- An **X11 display** (Wayland desktops work through XWayland).
- The user running `docker` must own the X11 session (`echo $DISPLAY`,
  `ls /tmp/.X11-unix`).

## Quick start (compose)

```bash
docker compose up -d --build
docker compose logs -f        # shows the URL + token
```

Then open the URL in a browser on another device (or `http://127.0.0.1:8008` on
the host).

What the compose file does:

| Setting | Why |
|---|---|
| `network_mode: host` | simplest way to reach X11, audio and your LAN |
| `/tmp/.X11-unix` volume | the display socket |
| `DISPLAY` env | which display to capture |
| `./data:/data` | writable dir for the token file (`ANYWHEREINPUT_DATA_DIR`) |
| `UID`/`GID` build args | match your host user so the X11 socket is accessible |

## Manual run

```bash
docker build -t anywhereinput .
docker run --rm --network host \
    -e DISPLAY \
    -v /tmp/.X11-unix:/tmp/.X11-unix:ro \
    -v "$PWD/data:/data" \
    anywhereinput
```

## Configuration

The image starts with `--host 0.0.0.0 --tunnel local`. Override the command to
change anything (flags are in `anywhereinput-server --help`):

```yaml
command: ["--host", "0.0.0.0", "--tunnel", "cloudflare", "--fps", "60"]
```

Config files are read from the project `config/` directory, which is not baked
into the image - use CLI flags, or mount a config directory and pass
`--config`. `ANYWHEREINPUT_DATA_DIR` (default `/data`) relocates the token file
when the package directory is read-only.

## Audio (optional)

System-audio capture needs the host's PulseAudio/PipeWire socket. Uncomment the
audio lines in `docker-compose.yml` (`PULSE_SERVER` + the `/run/user/<uid>/pulse`
volume) and install the `[audio]` extra inside the image, e.g. add
`RUN pip install '.[audio]'` after `pip install .`.

## Tunnels

- **Cloudflare / Pinggy / Zrok2**: run inside the container - just change the
  command (`--tunnel cloudflare`); the binaries are downloaded by the app.
- **Tailscale**: easiest with the host running Tailscale and `--tunnel
  tailscale` (host networking lets the container see it).
- **Local only**: default - the LAN URL works from other devices on the same
  network.

## Security notes

- The server listens on `0.0.0.0` inside host networking; every client still
  needs the per-launch token. Keep the host firewall on for untrusted networks,
  or use a tunnel (HTTPS) for remote access.
- Tokens are per-launch (zero-trust): the `/data` volume only provides a
  writable location, it does not keep tokens across restarts.
- Do not add `--privileged`; it is not needed.

## Troubleshooting

| Problem | Cause / fix |
|---|---|
| `could not connect to display` | `DISPLAY` not passed or no X socket - check `-e DISPLAY` and the `/tmp/.X11-unix` volume |
| `Xlib.error.DisplayConnectionError` / permission denied | UID mismatch - rebuild with your `UID`/`GID` (`UID=$(id -u) GID=$(id -g) docker compose build`), or `xhost +SI:localuser:$(id -un)` on the host |
| Black screen | XWayland/GPU drivers - verify capture works natively first (`python -m anywhereinput` on the host) |
| No audio | PulseAudio socket not mounted or `[audio]` extra missing |
| Container exits immediately | `docker compose logs` - usually the display connection |
| Can't reach it from another device | firewall blocks port 8008, or you used `network_mode: host` on a machine with a different subnet |
