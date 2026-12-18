/**
 * UI state management: settings panel, status messages, mode selector,
 * monitor dropdown, disconnect, and general DOM element binding.
 */

export class UIManager {
    constructor(client) {
        this.client = client;
    }

    bindElements() {
        this.client.els = {
            loginScreen: document.getElementById('login-screen'),
            controlScreen: document.getElementById('control-screen'),
            connectForm: document.getElementById('connect-form'),
            serverUrl: document.getElementById('server-url'),
            accessToken: document.getElementById('access-token'),
            statusDot: document.getElementById('status-dot'),
            statusText: document.getElementById('status-text'),
            screenContainer: document.getElementById('screen-container'),
            screenStream: document.getElementById('screen-stream'),
            fpsCounter: document.getElementById('fps-counter'),
            streamOverlay: document.getElementById('stream-overlay'),
            touchpad: document.getElementById('touchpad'),
            touchpadHint: document.getElementById('touchpad-hint'),
            keyboardModal: document.getElementById('keyboard-modal'),
            keyboardInput: document.getElementById('keyboard-input'),
            settingsPanel: document.getElementById('settings-panel'),
            connectionStatus: document.getElementById('connection-status'),
            monitorSelect: document.getElementById('setting-monitor'),
            monitorSetting: document.getElementById('monitor-setting'),
            modeBadge: document.getElementById('stream-mode'),
            modeSelector: document.getElementById('mode-selector'),
            audioBtn: document.getElementById('btn-audio'),
            engineStateBadge: document.getElementById('engine-state-badge'),
            actionsPanel: document.querySelector('.actions-panel'),
            streamRestartBtn: document.getElementById('btn-settings-restart-stream'),
            clipboardText: document.getElementById('clipboard-text'),
            clipboardSendBtn: document.getElementById('btn-clipboard-send'),
            clipboardGetBtn: document.getElementById('btn-clipboard-get'),
            clipboardCopyBtn: document.getElementById('btn-clipboard-copy'),
            chatPanel: document.getElementById('chat-panel'),
            chatMessages: document.getElementById('chat-messages'),
            chatInput: document.getElementById('chat-input'),
            chatName: document.getElementById('chat-name'),
            chatBadge: document.getElementById('chat-badge'),
            chatFileInput: document.getElementById('chat-file'),
            chatFileBtn: document.getElementById('btn-chat-file'),
            requestForm: document.getElementById('request-form'),
            watchModeBtn: document.getElementById('btn-watch-mode'),
        };
        for (const key in this.client.els) {
            if (!this.client.els[key]) {
                // Element not found, but continue silently
            }
        }
    }

    bindEvents() {
        // Login form
        this.client.els.connectForm.addEventListener('submit', (e) => {
            e.preventDefault();
            this.client.connect();
        });

        // Top actions
        document.getElementById('btn-disconnect').addEventListener('click', () => this.client.disconnect());
        if (this.client.els.audioBtn) {
            this.client.els.audioBtn.addEventListener('click', () => this.client.toggleAudio());
        }
        document.getElementById('btn-settings').addEventListener('click', () => {
            // Only one side panel at a time.
            if (this.client.els.chatPanel) this.client.els.chatPanel.classList.remove('open');
            this.client.els.settingsPanel.classList.add('open');
        });
        document.getElementById('close-settings').addEventListener('click', () =>
            this.client.els.settingsPanel.classList.remove('open'));

        // Mode selector
        this.client.els.modeSelector.addEventListener('change', (e) => this.client.setMode(e.target.value));

        // Settings
        document.getElementById('setting-screen').addEventListener('change', (e) => {
            this.client.screenEnabled = e.target.checked;
            this.client.send({ type: 'screen_toggle', enabled: this.client.screenEnabled });
        });
        this.client.els.monitorSelect.addEventListener('change', (e) => {
            this.client.setMonitor(parseInt(e.target.value));
        });
        document.getElementById('setting-sensitivity').addEventListener('input', (e) => {
            this.client.sensitivity = parseFloat(e.target.value);
            document.getElementById('sensitivity-value').textContent = this.client.sensitivity.toFixed(1) + 'x';
        });
        document.getElementById('setting-fps').addEventListener('change', (e) => {
            this.client.showFps = e.target.checked;
            this.client.els.fpsCounter.classList.toggle('visible', this.client.showFps);
        });
        document.getElementById('setting-tap-click').addEventListener('change', (e) => {
            this.client.tapToClick = e.target.checked;
        });
        document.getElementById('setting-long-press').addEventListener('change', (e) => {
            this.client.longPressRightClick = e.target.checked;
        });
        // Restart stream button (settings panel)
        const restartBtn = document.getElementById('btn-settings-restart-stream');
        if (restartBtn) {
            restartBtn.addEventListener('click', () => this.client.restartStream());
        }

        // Clipboard sync (explicit actions only)
        if (this.client.els.clipboardSendBtn) {
            this.client.els.clipboardSendBtn.addEventListener('click', () =>
                this.client.clipboard.sendToHost());
        }
        if (this.client.els.clipboardGetBtn) {
            this.client.els.clipboardGetBtn.addEventListener('click', () =>
                this.client.clipboard.requestFromHost());
        }
        if (this.client.els.clipboardCopyBtn) {
            this.client.els.clipboardCopyBtn.addEventListener('click', () =>
                this.client.clipboard.copyToPhone());
        }

        // Device chat
        const chatBtn = document.getElementById('btn-chat');
        if (chatBtn) {
            chatBtn.addEventListener('click', () => {
                // Only one side panel at a time.
                this.client.els.settingsPanel.classList.remove('open');
                this.client.chat.toggle();
            });
        }
        const closeChat = document.getElementById('close-chat');
        if (closeChat) {
            closeChat.addEventListener('click', () => this.client.chat.close());
        }
        const chatForm = document.getElementById('chat-form');
        if (chatForm) {
            chatForm.addEventListener('submit', (e) => {
                e.preventDefault();
                this.client.chat.send();
            });
        }
        if (this.client.els.chatFileBtn && this.client.els.chatFileInput) {
            const fileInput = this.client.els.chatFileInput;
            this.client.els.chatFileBtn.addEventListener('click', () => fileInput.click());
            fileInput.addEventListener('change', async () => {
                // "multiple" is allowed - send them one after another so the
                // server's per-client rate limit and size checks still apply.
                const files = Array.from(fileInput.files || []);
                fileInput.value = '';
                for (const file of files) {
                    await this.client.chat.sendFile(file);
                }
            });
        }
    }

    setMode(mode) {
        const hints = {
            mouse: 'Drag to move pointer',
            keyboard: "Type on your device's keyboard",
            paint: 'Drag to paint and draw\nRelease to stop'
        };
        this.client.els.touchpadHint.innerHTML = hints[mode] || hints.mouse;

        // Keep the input mode in sync - handlers check client.touchpadMode
        this.client.touchpadMode = mode;

        const modeLabels = { mouse: 'Mouse', keyboard: 'Keyboard', paint: 'Paint' };
        document.getElementById('stream-mode').textContent = modeLabels[mode] || 'Mouse';
        if (this.client.els.modeSelector) {
            this.client.els.modeSelector.value = mode;
        }

        if (mode === 'keyboard') {
            this.client.openKeyboard();
        }
    }

    showStatus(message, type) {
        const el = this.client.els.connectionStatus;
        if (!el) return;
        // An old auto-hide timer must not hide this newer message early.
        if (this._statusTimer) {
            clearTimeout(this._statusTimer);
            this._statusTimer = null;
        }
        // A previous status may have left display:none inline.
        el.style.display = 'block';
        el.textContent = message;
        el.className = 'connection-status ' + type;
        if (type === 'success' || type === 'error') {
            this._statusTimer = setTimeout(() => {
                el.style.display = 'none';
                this._statusTimer = null;
            }, 3000);
        }
    }

    vibrate() {
        if (navigator.vibrate) navigator.vibrate(50);
    }
}
