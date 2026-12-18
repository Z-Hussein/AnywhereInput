/**
 * Upload/download of shared files.
 *
 * Files go through the server (token-gated): uploads land in the host's
 * receive directory, downloads fetch them back. Names are sanitized by the
 * server - never trusted from here.
 */

export const MAX_FILE_BYTES = 100 * 1024 * 1024;

export class FileTransfer {
    constructor(
        client,
        doc = typeof document !== 'undefined' ? document : null
    ) {
        this.client = client;
        this._doc = doc;
        this.revokeDelayMs = 10000;
    }

    get _connected() {
        return !!(this.client.connection && this.client.connection.connected);
    }

    /** Upload a File; returns {name, size} as stored by the server, or null. */
    async upload(file) {
        if (!file) return null;
        if (!this._connected) {
            this.client.showStatus('Not connected to the PC', 'error');
            return null;
        }
        // The server announces its real cap; fall back to the default.
        const limit = this.client.maxFileBytes || MAX_FILE_BYTES;
        if (file.size > limit) {
            const mb = Math.round(limit / (1024 * 1024));
            this.client.showStatus(`File is too large (max ${mb} MB)`, 'error');
            return null;
        }
        const base = this.client.httpBaseUrl();
        if (!base) return null;

        const form = new FormData();
        form.append('file', file, file.name);
        try {
            const resp = await fetch(base + '/files/upload', {
                method: 'POST',
                headers: this.client.authHeaders(),
                body: form,
            });
            const data = await resp.json().catch(() => ({}));
            if (!resp.ok) {
                this.client.showStatus(data.error || 'Upload failed', 'error');
                return null;
            }
            return data.file || null;
        } catch (e) {
            this.client.showStatus('Upload failed', 'error');
            return null;
        }
    }

    /** Download a shared file by name to the device. */
    async download(name) {
        if (!name) return false;
        const base = this.client.httpBaseUrl();
        if (!base) return false;
        try {
            const resp = await fetch(base + '/files/' + encodeURIComponent(name), {
                headers: this.client.authHeaders(),
            });
            if (!resp.ok) {
                this.client.showStatus('Download failed', 'error');
                return false;
            }
            const blob = await resp.blob();
            this._saveBlob(blob, name);
            return true;
        } catch (e) {
            this.client.showStatus('Download failed', 'error');
            return false;
        }
    }

    _saveBlob(blob, name) {
        if (!this._doc) return;
        const url = URL.createObjectURL(blob);
        const a = this._doc.createElement('a');
        a.href = url;
        a.download = name;
        a.style.display = 'none';
        this._doc.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), this.revokeDelayMs);
    }
}
