/**
 * Screen Wake Lock - keeps the phone display on while connected.
 * Unsupported browsers simply do nothing.
 */

export class WakeLockManager {
    constructor(
        client,
        nav = typeof navigator !== 'undefined' ? navigator : null,
        doc = typeof document !== 'undefined' ? document : null
    ) {
        this.client = client;
        this._nav = nav;
        this._doc = doc;
        this._sentinel = null;
        this._wanted = false;
        if (this._doc && this._doc.addEventListener) {
            this._doc.addEventListener('visibilitychange', () => {
                // The browser auto-releases the lock when the page is hidden.
                if (this._wanted && this._doc.visibilityState === 'visible') {
                    this._request();
                }
            });
        }
    }

    get supported() {
        return !!(this._nav && 'wakeLock' in this._nav);
    }

    async request() {
        this._wanted = true;
        await this._request();
    }

    async _request() {
        if (!this.supported || this._sentinel) return;
        try {
            const sentinel = await this._nav.wakeLock.request('screen');
            // release() may have been called while the request was in flight.
            if (!this._wanted) {
                try {
                    await sentinel.release();
                } catch (e) {
                    // Browser already dropped it.
                }
                return;
            }
            this._sentinel = sentinel;
            if (sentinel && sentinel.addEventListener) {
                sentinel.addEventListener('release', () => {
                    if (this._sentinel === sentinel) this._sentinel = null;
                });
            }
        } catch (e) {
            this._sentinel = null;
        }
    }

    async release() {
        this._wanted = false;
        if (!this._sentinel) return;
        try {
            await this._sentinel.release();
        } catch (e) {
            // Already released by the browser.
        }
        this._sentinel = null;
    }
}
