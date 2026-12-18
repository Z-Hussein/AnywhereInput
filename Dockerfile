# AnywhereInput server - Linux containers only.
#
# Screen capture and input injection need the host's X11 display, so the
# container must see the display socket (Wayland desktops work via XWayland).
# See docs/DOCKER.md and docker-compose.yml.
#
#   docker build -t anywhereinput .
#   docker run --rm --network host -e DISPLAY \
#     -v /tmp/.X11-unix:/tmp/.X11-unix:ro -v "$PWD/data:/data" anywhereinput

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    ANYWHEREINPUT_DATA_DIR=/data

# Runtime libraries: X11 for mss/pyautogui, xclip for clipboard sync.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libx11-6 libxext6 libxrandr2 libxtst6 libxinerama1 libxi6 \
        xclip \
    && rm -rf /var/lib/apt/lists/*

# Match the host user so the X11 socket is accessible.
ARG UID=1000
ARG GID=1000
RUN groupadd -g "${GID}" app \
    && useradd -m -u "${UID}" -g app app \
    && mkdir -p /data \
    && chown app:app /data

WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install .

USER app

EXPOSE 8008

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8008/health', timeout=3)"

ENTRYPOINT ["anywhereinput-server"]
CMD ["--host", "0.0.0.0", "--tunnel", "local"]
