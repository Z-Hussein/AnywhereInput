import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { WakeLockManager } from '../../src/anywhereinput/static/utils/WakeLock.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const STATIC = path.join(ROOT, 'src/anywhereinput/static');

test('manifest is valid and references existing icons', () => {
  const manifest = JSON.parse(
    fs.readFileSync(path.join(STATIC, 'manifest.webmanifest'), 'utf8')
  );
  assert.equal(manifest.display, 'standalone');
  assert.equal(manifest.start_url, '/');
  assert.equal(manifest.scope, '/');
  assert.ok(manifest.icons.length >= 2);
  for (const icon of manifest.icons) {
    const file = path.join(STATIC, icon.src.replace('/static/', ''));
    assert.ok(fs.existsSync(file), `missing icon file: ${icon.src}`);
  }
});

test('service worker never caches dynamic endpoints or token URLs', () => {
  const sw = fs.readFileSync(path.join(STATIC, 'service-worker.js'), 'utf8');
  assert.match(sw, /\/api\//);
  assert.match(sw, /\/ws/);
  // Navigations are stored under a token-free key.
  assert.match(sw, /cache\.put\('\/'/);
});

test('wake lock requests and releases', async () => {
  const sentinel = {
    released: false,
    addEventListener() {},
    release() {
      this.released = true;
      return Promise.resolve();
    },
  };
  const nav = { wakeLock: { request: async () => sentinel } };
  const doc = { addEventListener() {}, visibilityState: 'visible' };

  const mgr = new WakeLockManager({}, nav, doc);
  assert.equal(mgr.supported, true);
  await mgr.request();
  assert.equal(mgr._sentinel, sentinel);
  await mgr.release();
  assert.equal(sentinel.released, true);
  assert.equal(mgr._sentinel, null);
});

test('wake lock is a no-op when unsupported', async () => {
  const mgr = new WakeLockManager({}, {}, {});
  assert.equal(mgr.supported, false);
  await mgr.request();
  assert.equal(mgr._sentinel, null);
  await mgr.release();
});

test('wake lock acquired after release is immediately released', async () => {
  let resolveRequest;
  const sentinel = {
    released: false,
    addEventListener() {},
    release() {
      this.released = true;
      return Promise.resolve();
    },
  };
  const nav = {
    wakeLock: {
      request: () =>
        new Promise((resolve) => {
          resolveRequest = resolve;
        }),
    },
  };
  const doc = { addEventListener() {}, visibilityState: 'visible' };
  const mgr = new WakeLockManager({}, nav, doc);
  const pending = mgr.request();
  await mgr.release(); // disconnect while the request is still in flight
  resolveRequest(sentinel);
  await pending;
  assert.equal(sentinel.released, true);
  assert.equal(mgr._sentinel, null);
});

test('wake lock reacquires after the page becomes visible again', async () => {
  let calls = 0;
  let listener = null;
  const sentinel = { addEventListener() {}, release: async () => {} };
  const nav = {
    wakeLock: {
      request: async () => {
        calls++;
        return sentinel;
      },
    },
  };
  const doc = {
    visibilityState: 'visible',
    addEventListener(_evt, cb) {
      listener = cb;
    },
  };

  const mgr = new WakeLockManager({}, nav, doc);
  await mgr.request();
  assert.equal(calls, 1);

  // The browser auto-releases on hide; coming back must re-request.
  mgr._sentinel = null;
  listener();
  assert.equal(calls, 2);
});
