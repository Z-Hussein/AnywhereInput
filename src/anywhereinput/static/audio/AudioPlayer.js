/**
 * System-audio playback over a dedicated WebSocket (/ws/audio).
 * Receives raw s16le PCM chunks and schedules them on the Web Audio API.
 */

import { ConnectionManager } from '../core/ConnectionManager.js';

export class AudioPlayer {
    constructor(client) {
        this.client = client;
        this.ws = null;
        this.ctx = null;
        this.enabled = true;      // user preference (persisted)
        this.playing = false;     // server acknowledged the audio stream
        this._sampleRate = 48000;
        this._channels = 2;
        this._nextTime = 0;        // scheduled playback head (AudioContext time)
    }

    get supported() {
        return !!(window.AudioContext || window.webkitAudioContext);
    }

    /** Create/resume the AudioContext - call from a user gesture. */
    unlock() {
        if (!this.supported) return;
        if (!this.ctx) {
            const Ctor = window.AudioContext || window.webkitAudioContext;
            this.ctx = new Ctor();
        }
        if (this.ctx.state === 'suspended') {
            this.ctx.resume().catch(() => {});
        }
    }

    setEnabled(enabled) {
        this.enabled = enabled;
        if (enabled) {
            this.unlock();
            this.connect();
        } else {
            this.disconnect();
        }
        this._updateButton();
    }

    connect() {
        if (!this.enabled || !this.supported || !this.client.connected) return;
        const token = this.client.els.accessToken.value.trim();
        const base = this.client.els.serverUrl.value.trim();
        if (!token || !base) return;

        this.disconnect(false);  // never keep two audio sockets

        let wsUrl;
        try {
            wsUrl = ConnectionManager.normalizeWsUrl(base).replace(/\/ws$/, '/ws/audio');
        } catch (e) {
            return;
        }

        let ws;
        try {
            ws = new WebSocket(wsUrl);
        } catch (e) {
            return;
        }
        ws.binaryType = 'arraybuffer';
        this.ws = ws;
        const isCurrent = () => ws === this.ws;

        ws.onopen = () => {
            if (!isCurrent()) return;
            try {
                ws.send(JSON.stringify({ type: 'auth', token }));
            } catch (e) {
                // Socket went away - onclose handles it.
            }
        };
        ws.onmessage = (event) => {
            if (!isCurrent()) return;
            if (event.data instanceof ArrayBuffer) {
                this._playChunk(event.data);
                return;
            }
            if (typeof event.data !== 'string') return;
            let msg;
            try {
                msg = JSON.parse(event.data);
            } catch (e) {
                return;
            }
            if (msg.type === 'audio_ok') {
                this._sampleRate = msg.sample_rate || 48000;
                this._channels = msg.channels || 2;
                this._nextTime = 0;
                this.playing = true;
                this._updateButton();
            } else if (msg.type === 'audio_error') {
                console.warn('[Audio]', msg.message);
                this.playing = false;
                this._updateButton();
            }
        };
        ws.onclose = () => {
            if (!isCurrent()) return;
            this.ws = null;
            this.playing = false;
            this._updateButton();
        };
        ws.onerror = () => {};
    }

    _playChunk(data) {
        if (!this.ctx) return;
        const int16 = new Int16Array(data);
        const channels = this._channels;
        const frames = Math.floor(int16.length / channels);
        if (frames <= 0) return;

        const buffer = this.ctx.createBuffer(channels, frames, this._sampleRate);
        for (let ch = 0; ch < channels; ch++) {
            const out = buffer.getChannelData(ch);
            for (let i = 0; i < frames; i++) {
                out[i] = int16[i * channels + ch] / 32768;
            }
        }

        const src = this.ctx.createBufferSource();
        src.buffer = buffer;
        src.connect(this.ctx.destination);

        const now = this.ctx.currentTime;
        // Jitter buffer: keep ~150 ms queued; resync on underrun or big drift.
        if (this._nextTime < now + 0.02 || this._nextTime > now + 1.0) {
            this._nextTime = now + 0.15;
        }
        src.start(this._nextTime);
        this._nextTime += buffer.duration;
    }

    disconnect(updateButton = true) {
        if (this.ws) {
            const ws = this.ws;
            this.ws = null;
            ws.onopen = ws.onmessage = ws.onclose = ws.onerror = null;
            try { ws.close(1000, 'Client disconnect'); } catch (e) { /* ignore */ }
        }
        this.playing = false;
        this._nextTime = 0;
        if (updateButton) this._updateButton();
    }

    _updateButton() {
        const btn = this.client.els.audioBtn;
        if (!btn) return;
        btn.textContent = this.playing ? '🔊' : '🔇';
        btn.title = this.enabled ? 'Mute audio' : 'Unmute audio';
    }
}
