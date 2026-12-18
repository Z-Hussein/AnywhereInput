/*
 * AnywhereInput Client - Entry Point
 */

import { AnywhereInputClient } from './core/AnywhereInputClient.js';

const client = new AnywhereInputClient();

// Register the service worker (PWA shell cache). Requires a secure context
// (https or localhost); silently ignored elsewhere.
if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
        navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => {});
    });
}

// Expose to window for debugging (optional, remove in production)
if (typeof window !== 'undefined') {
    window.aiClient = client;
}
