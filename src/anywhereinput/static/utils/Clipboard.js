/**
 * Explicit clipboard sync between the browser and the host.
 *
 * Nothing is transferred automatically: every transfer is a user tap, and
 * the host clipboard is only read when the user asks for it.
 */

import { utf8ByteLength } from './text.js';

export const MAX_CLIPBOARD_BYTES = 64 * 1024;

export class ClipboardSync {
    constructor(
        client,
        nav = typeof navigator !== 'undefined' ? navigator : null
    ) {
        this.client = client;
        this._nav = nav;
    }

    get _clipboard() {
        return this._nav && this._nav.clipboard ? this._nav.clipboard : null;
    }

    get _connected() {
        return !!(this.client.connection && this.client.connection.connected);
    }

    get canRead() {
        const cb = this._clipboard;
        return !!(cb && cb.readText);
    }

    get canWrite() {
        const cb = this._clipboard;
        return !!(cb && cb.writeText);
    }

    /** Phone -> PC: read the phone clipboard and send it to the host. */
    async sendToHost() {
        if (!this.canRead) {
            this.client.showStatus(
                'Clipboard read not available (needs HTTPS or localhost)',
                'error'
            );
            return false;
        }
        let text;
        try {
            text = await this._clipboard.readText();
        } catch (e) {
            this.client.showStatus(
                'Clipboard read blocked - allow it or tap again',
                'error'
            );
            return false;
        }
        if (!text) {
            this.client.showStatus('Phone clipboard is empty', 'info');
            return false;
        }
        if (utf8ByteLength(text) > MAX_CLIPBOARD_BYTES) {
            this.client.showStatus('Clipboard text is too large', 'error');
            return false;
        }
        if (!this._connected) {
            this.client.showStatus('Not connected to the PC', 'error');
            return false;
        }
        this.client.send({ type: 'clipboard_set', text });
        this.client.showStatus('Sent to PC clipboard', 'success');
        return true;
    }

    /** PC -> phone: ask the server for its clipboard (explicit request only). */
    requestFromHost() {
        if (!this._connected) {
            this.client.showStatus('Not connected to the PC', 'error');
            return;
        }
        this.client.send({ type: 'clipboard_get' });
    }

    /** Handle the host clipboard payload received from the server. */
    handleHostClipboard(text) {
        const area = this.client.els.clipboardText;
        if (area) area.value = typeof text === 'string' ? text : '';
        this.client.showStatus('Received PC clipboard - tap Copy', 'success');
    }

    /** Copy the received text to the phone clipboard. */
    async copyToPhone() {
        const area = this.client.els.clipboardText;
        const text = area ? area.value : '';
        if (!text) {
            this.client.showStatus('Nothing to copy', 'info');
            return false;
        }
        if (this.canWrite) {
            try {
                await this._clipboard.writeText(text);
                this.client.showStatus('Copied to phone clipboard', 'success');
                return true;
            } catch (e) {
                // Fall through to manual copy.
            }
        }
        if (area) {
            area.select();
            this.client.showStatus('Select the text and copy it', 'info');
        }
        return false;
    }
}
