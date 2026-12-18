/**
 * WebSocket connection lifecycle: connect, auth, disconnect, reconnect, send, message routing.
 */

export class ConnectionManager {
    constructor(client) {
        this.client = client;
        this.ws = null;
        this.connected = false;
        this.pingInterval = null;
        this.reconnectAttempts = 0;
        this.maxReconnectAttempts = 5;
        this.reconnectTimer = null;
        this.baseReconnectDelay = 1000;
        this.maxReconnectDelay = 30000;
        this._intentionalClose = false;
    }

    connect() {
        const url = this.client.els.serverUrl.value.trim();
        const token = this.client.els.accessToken.value.trim();
        if (!url || !token) {
            this.client.showStatus('Please enter both URL and token', 'error');
            return;
        }

        const wsUrl = ConnectionManager.normalizeWsUrl(url);

        // Tear down any previous socket / pending reconnect first. Otherwise
        // the old socket's close handler races the new connection and can
        // schedule a reconnect on top of it (two live sockets).
        if (this.reconnectTimer) {
            clearTimeout(this.reconnectTimer);
            this.reconnectTimer = null;
        }
        if (this.ws) {
            const old = this.ws;
            this.ws = null;
            old.onopen = old.onmessage = old.onclose = old.onerror = null;
            try { old.close(1000, 'Reconnecting'); } catch (e) { /* already closed */ }
        }
        if (this.pingInterval) {
            clearInterval(this.pingInterval);
            this.pingInterval = null;
        }
        this.reconnectAttempts = 0;
        this._intentionalClose = false;
        this._wsUrl = wsUrl;
        this._token = token;
        this.client.showStatus('Connecting...', 'info');
        this._openSocket(wsUrl, token);
    }

    /**
     * Normalize a user-entered server address into a WebSocket URL.
     * Accepts bare hosts, http(s)://, ws(s):// and full paths.
     */
    static normalizeWsUrl(url) {
        let wsUrl = url.trim().replace(/\/+$/, '');
        if (wsUrl.startsWith('https://')) wsUrl = 'wss://' + wsUrl.slice('https://'.length);
        else if (wsUrl.startsWith('http://')) wsUrl = 'ws://' + wsUrl.slice('http://'.length);
        else if (!wsUrl.startsWith('ws://') && !wsUrl.startsWith('wss://')) wsUrl = 'ws://' + wsUrl;

        const schemeEnd = wsUrl.indexOf('://') + 3;
        const slashIdx = wsUrl.indexOf('/', schemeEnd);
        const authority = slashIdx === -1 ? wsUrl.slice(schemeEnd) : wsUrl.slice(schemeEnd, slashIdx);
        const portPart = authority.slice(authority.lastIndexOf(':') + 1);
        const hasPort = authority.includes(':') && /^\d+$/.test(portPart);

        // Default port only for ws:// - wss tunnel domains use 443.
        if (!hasPort && !wsUrl.startsWith('wss://')) {
            wsUrl = wsUrl.slice(0, schemeEnd) + authority + ':8008'
                + (slashIdx === -1 ? '' : wsUrl.slice(slashIdx));
        }
        // Only append the endpoint when the user pasted a plain base URL.
        if (wsUrl.indexOf('/', schemeEnd) === -1) wsUrl += '/ws';
        return wsUrl;
    }

    _openSocket(wsUrl, token) {
        let ws;
        try {
            ws = new WebSocket(wsUrl);
        } catch (err) {
            this.client.showStatus('Invalid URL', 'error');
            return;
        }
        this.ws = ws;
        ws.binaryType = 'arraybuffer';  // Accept binary JPEG frames

        // Every handler checks it still belongs to the current socket, so a
        // stale socket can never mutate connection state.
        const isCurrent = () => ws === this.ws;

        ws.onopen = () => {
            if (!isCurrent()) return;
            try {
                ws.send(JSON.stringify({ type: 'auth', token: token }));
            } catch (err) {
                this.client.showStatus('Failed to send auth: ' + err.message, 'error');
            }
        };

        ws.onmessage = (event) => {
            if (!isCurrent()) return;
            if (event.data instanceof ArrayBuffer) {
                // Binary frame — raw JPEG image
                this.client.screenManager.onScreenFrame(new Uint8Array(event.data));
            } else if (event.data) {
                // Text frame — JSON messages, base64 frames, etc.
                let parsed;
                try {
                    parsed = JSON.parse(event.data);
                } catch (err) {
                    return;  // Ignore malformed frames instead of breaking the handler
                }
                if (parsed.type === 'screen' && typeof parsed.data === 'string') {
                    this.client.screenManager.onScreenFrame(parsed.data);
                } else {
                    this.client.handleMessage(parsed);
                }
            }
        };
        ws.onclose = (event) => {
            if (!isCurrent()) return;
            this.ws = null;
            this._handleClose(event);
        };
        ws.onerror = () => {
            if (!isCurrent()) return;
            const state = ws.readyState;
            const states = { 0: 'CONNECTING', 1: 'OPEN', 2: 'CLOSING', 3: 'CLOSED' };
            this.client.showStatus(`WebSocket error (readyState=${states[state]})`, 'error');
        };
    }

    _handleClose(event) {
        const { code, reason, wasClean } = event;
        const reasonText = reason || 'unknown';

        if (this.pingInterval) { clearInterval(this.pingInterval); this.pingInterval = null; }

        // Don't reconnect for intentional closes
        if (this._intentionalClose) {
            this._showDisconnected(true);
            return;
        }

        // Don't reconnect for auth/kick/policy close codes
        const noReconnectCodes = [4001, 4003, 4004, 1008];
        if (noReconnectCodes.includes(code)) {
            const messages = {
                4001: 'Authentication failed — check your token',
                4003: 'Connection rejected by server',
                4004: 'Disconnected by administrator',
                1008: 'Connection policy violation',
            };
            this.client.showStatus(messages[code] || `Disconnected (${code}): ${reasonText}`, 'error');
            this._showLoginScreen();
            return;
        }

        // Server restarting (1012) — always reconnect with longer delay
        if (code === 1012) {
            this.client.showStatus('Server is restarting — reconnecting in 3s...', 'info');
            this.reconnectTimer = setTimeout(() => {
                if (!this._intentionalClose && this._wsUrl && this._token) {
                    this._openSocket(this._wsUrl, this._token);
                }
            }, 3000);
            return;
        }

        // Clean close (normal closure) — don't reconnect
        if (wasClean && code === 1000) {
            this._showDisconnected();
            return;
        }

        // Abnormal close — attempt reconnection with exponential backoff
        if (this.reconnectAttempts < this.maxReconnectAttempts) {
            this.reconnectAttempts++;
            const delay = Math.min(
                this.baseReconnectDelay * Math.pow(2, this.reconnectAttempts - 1),
                this.maxReconnectDelay
            );
            const jitter = delay * 0.1 * Math.random();
            const totalDelay = Math.round(delay + jitter);

            this.client.showStatus(
                `Connection lost (${code}: ${reasonText}). Reconnecting in ${Math.round(totalDelay / 1000)}s... (${this.reconnectAttempts}/${this.maxReconnectAttempts})`,
                'info'
            );

            this.reconnectTimer = setTimeout(() => {
                if (!this._intentionalClose && this._wsUrl && this._token) {
                    this._openSocket(this._wsUrl, this._token);
                }
            }, totalDelay);
        } else {
            this.client.showStatus(
                `Connection lost (${code}: ${reasonText}). Max reconnection attempts reached.`,
                'error'
            );
            this._showLoginScreen();
        }
    }

    _showLoginScreen() {
        this.client.els.loginScreen.classList.add('active');
        this.client.els.controlScreen.classList.remove('active');
        this.connected = false;
        this.reconnectAttempts = 0;
    }

    _showDisconnected(intentional = false) {
        if (!intentional) {
            const state = this.ws ? this.ws.readyState : 3;
            const states = { 0: 'CONNECTING', 1: 'OPEN', 2: 'CLOSING', 3: 'CLOSED' };
            this.client.showStatus(`WebSocket closed (readyState=${states[state]})`, 'error');
        }
        this.connected = false;
        this._showLoginScreen();
        this.reconnectAttempts = 0;
    }

    disconnect() {
        this._intentionalClose = true;
        this.connected = false;
        if (this.reconnectTimer) { clearTimeout(this.reconnectTimer); this.reconnectTimer = null; }
        if (this.ws) {
            const ws = this.ws;
            this.ws = null;
            ws.onopen = ws.onmessage = ws.onclose = ws.onerror = null;
            try { ws.close(1000, 'Client disconnect'); } catch (e) { /* already closed */ }
        }
        if (this.pingInterval) { clearInterval(this.pingInterval); this.pingInterval = null; }

        this.client.els.controlScreen.classList.remove('active');
        this.client.els.loginScreen.classList.add('active');
        this.client.els.statusDot.classList.remove('connected');
        this.client.els.statusText.textContent = 'Disconnected';
        this.client.els.screenStream.classList.remove('active');
        if (this.client.screenManager) this.client.screenManager.releaseFrameUrl();
        this.client.els.screenStream.src = '';
        this.client.els.streamOverlay.style.display = 'block';
        this.client.els.monitorSetting.style.display = 'none';
        if (this.client.screenStatusOverlay) this.client.screenStatusOverlay.hide();
        if (this.client.els.screenContainer) this.client.els.screenContainer.style.opacity = '1';
        this.client.setEngineState('healthy');
    }

    send(data) {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.ws.send(JSON.stringify(data));
        }
    }

    onConnected() {
        this.connected = true;
        this.reconnectAttempts = 0;
        this.client.els.loginScreen.classList.remove('active');
        this.client.els.controlScreen.classList.add('active');
        this.client.els.statusDot.classList.add('connected');
        this.client.els.statusText.textContent = 'Connected';
        this.client.els.screenStream.classList.add('active');
        this.client.els.streamOverlay.style.display = 'none';
        if (this.pingInterval) clearInterval(this.pingInterval);
        this.pingInterval = setInterval(() => { this.send({ type: 'ping' }); }, 30000);
        this.client.showStatus('Connected successfully!', 'success');
    }
}
