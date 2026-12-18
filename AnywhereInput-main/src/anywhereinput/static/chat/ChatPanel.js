/**
 * Ephemeral device chat between every connected client.
 *
 * The server relays messages to all connected devices and stores nothing.
 * Message text is inserted with textContent only - a message can never
 * inject HTML.
 */

import { utf8ByteLength } from '../utils/text.js';

export const MAX_CHAT_BYTES = 8 * 1024;
export const MAX_TRANSCRIPT_ITEMS = 200;
export const NAME_STORAGE_KEY = 'ai_chat_name';

export class ChatPanel {
    constructor(
        client,
        doc = typeof document !== 'undefined' ? document : null,
        storage = typeof localStorage !== 'undefined' ? localStorage : null
    ) {
        this.client = client;
        this._doc = doc;
        this._storage = storage;
        this.unread = 0;
    }

    get _connected() {
        return !!(this.client.connection && this.client.connection.connected);
    }

    _el(name) {
        return (this.client.els && this.client.els[name]) || null;
    }

    toggle() {
        const panel = this._el('chatPanel');
        if (panel && panel.classList.contains('open')) {
            this.close();
        } else {
            this.open();
        }
    }

    open() {
        const panel = this._el('chatPanel');
        if (panel) panel.classList.add('open');
        this.unread = 0;
        this._updateBadge();
        this.restoreName();
        const input = this._el('chatInput');
        if (input && input.focus) input.focus();
    }

    /** Load the remembered participant name into the name field. */
    restoreName() {
        const input = this._el('chatName');
        if (!input || !this._storage) return;
        try {
            const saved = this._storage.getItem(NAME_STORAGE_KEY);
            if (saved) input.value = saved;
        } catch (e) {
            // Storage may be unavailable (private mode) - not fatal.
        }
    }

    _saveName(name) {
        if (!this._storage) return;
        try {
            this._storage.setItem(NAME_STORAGE_KEY, name);
        } catch (e) {
            // Ignore quota/security errors.
        }
    }

    close() {
        const panel = this._el('chatPanel');
        if (panel) panel.classList.remove('open');
    }

    /** Send the input box's text to all connected devices. */
    /** The participant name, or "" (with a hint) when it is missing. */
    _requireName() {
        const nameInput = this._el('chatName');
        const name = nameInput ? nameInput.value.trim() : '';
        if (!name) {
            this.client.showStatus('Enter your name before chatting', 'error');
            if (nameInput && nameInput.focus) nameInput.focus();
            return '';
        }
        return name;
    }

    send() {
        const input = this._el('chatInput');
        const text = input ? input.value.trim() : '';
        if (!text) return false;

        const name = this._requireName();
        if (!name) return false;

        if (!this._connected) {
            this.client.showStatus('Not connected to the PC', 'error');
            return false;
        }
        if (utf8ByteLength(text) > MAX_CHAT_BYTES) {
            this.client.showStatus('Message is too long', 'error');
            return false;
        }
        this._saveName(name);
        this.client.send({ type: 'chat_send', name, text });
        input.value = '';
        return true;
    }

    /** Upload a file and announce it to all connected devices. */
    async sendFile(file) {
        if (!file) return false;
        const name = this._requireName();
        if (!name) return false;
        if (!this._connected) {
            this.client.showStatus('Not connected to the PC', 'error');
            return false;
        }
        this.client.showStatus(`Uploading ${file.name}…`, 'info');
        const saved = await this.client.files.upload(file);
        if (!saved) return false;
        this.client.send({ type: 'chat_file', name, file: saved.name });
        this.client.showStatus('File shared', 'success');
        return true;
    }

    /** Append a message relayed by the server. */
    onMessage(data) {
        const list = this._el('chatMessages');
        if (!list || !this._doc) return;

        const bubble = this._doc.createElement('div');
        bubble.className = 'chat-msg';

        const meta = this._doc.createElement('div');
        meta.className = 'chat-meta';
        const from = this._doc.createElement('span');
        from.className = 'chat-from';
        from.textContent =
            typeof data.from === 'string' && data.from ? data.from : 'guest';
        const when = this._doc.createElement('span');
        when.className = 'chat-time';
        when.textContent = formatChatTime(data.timestamp);
        meta.appendChild(from);
        meta.appendChild(when);

        const body = this._doc.createElement('div');
        body.className = 'chat-text';
        if (data.kind === 'file' && data.file) {
            const label = this._doc.createElement('span');
            label.textContent = `📎 ${data.file.name} (${formatFileSize(data.file.size)})`;
            body.appendChild(label);
            const btn = this._doc.createElement('button');
            btn.type = 'button';
            btn.className = 'btn-secondary chat-file-btn';
            btn.textContent = 'Download';
            btn.addEventListener('click', () =>
                this.client.files.download(data.file.name));
            body.appendChild(btn);
        } else {
            body.textContent = typeof data.text === 'string' ? data.text : '';
        }

        bubble.appendChild(meta);
        bubble.appendChild(body);
        list.appendChild(bubble);

        // Keep the transcript light - the server stores nothing either.
        while (list.children.length > MAX_TRANSCRIPT_ITEMS) {
            list.removeChild(list.firstChild);
        }
        list.scrollTop = list.scrollHeight;

        const panel = this._el('chatPanel');
        if (!panel || !panel.classList.contains('open')) {
            this.unread += 1;
            this._updateBadge();
        }
    }

    _updateBadge() {
        const badge = this._el('chatBadge');
        if (!badge) return;
        badge.textContent = this.unread > 99 ? '99+' : String(this.unread);
        if (badge.style) badge.style.display = this.unread > 0 ? '' : 'none';
    }
}

/** Human-readable file size. */
export function formatFileSize(bytes) {
    const n = Number(bytes) || 0;
    if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
    if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${n} B`;
}

/** Short local time for a message; tolerates missing/invalid timestamps. */
export function formatChatTime(timestamp) {
    const date = timestamp ? new Date(timestamp) : new Date();
    if (Number.isNaN(date.getTime())) return '';
    try {
        return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    } catch (e) {
        return '';
    }
}
