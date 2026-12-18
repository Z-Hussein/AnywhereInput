import test from 'node:test';
import assert from 'node:assert/strict';

import { EngineMonitor } from '../../src/anywhereinput/static/core/EngineMonitor.js';

function makeMonitor() {
  const client = {
    engineState: 'healthy',
    els: {
      streamRestartBtn: null,
      engineStateBadge: null,
      touchpad: null,
      actionsPanel: null,
      screenContainer: null,
    },
    screenStatusOverlay: null,
  };
  return new EngineMonitor(client);
}

test('capture_error marks the engine recovering', () => {
  const monitor = makeMonitor();
  assert.equal(
    monitor.handleMessage({ code: 'capture_error', recovering: true }),
    true
  );
  assert.equal(monitor.client.engineState, 'recovering');
});

test('capture_engine_offline marks the engine offline', () => {
  const monitor = makeMonitor();
  assert.equal(monitor.handleMessage({ code: 'capture_engine_offline' }), true);
  assert.equal(monitor.client.engineState, 'offline');
});

test('legacy error field still works', () => {
  const monitor = makeMonitor();
  assert.equal(monitor.handleMessage({ error: 'capture_engine_offline' }), true);
  assert.equal(monitor.client.engineState, 'offline');
});

test('unrelated messages are ignored', () => {
  const monitor = makeMonitor();
  assert.equal(monitor.handleMessage({ type: 'screen_status' }), false);
  assert.equal(monitor.handleMessage(null), false);
  assert.equal(monitor.client.engineState, 'healthy');
});

test('unknown state falls back to healthy', () => {
  const monitor = makeMonitor();
  monitor.setEngineState('bogus');
  assert.equal(monitor.client.engineState, 'healthy');
});
