import test from 'node:test';
import assert from 'node:assert/strict';

import {
  PERMISSIONS,
  MESSAGE_PERMISSION_MAP,
  DEFAULT_PERMISSIONS,
  getPermissionForMessage,
  getDefaultPermissions,
} from '../../src/anywhereinput/static/utils/Permissions.js';

test('canonical permission list', () => {
  assert.deepEqual(PERMISSIONS, [
    'move',
    'click',
    'scroll',
    'keyboard',
    'screen_toggle',
    'audio',
    'clipboard',
    'chat',
    'files',
    'ping',
  ]);
});

test('message permission map', () => {
  assert.equal(MESSAGE_PERMISSION_MAP.move, 'move');
  assert.equal(getPermissionForMessage('click'), 'click');
  assert.equal(getPermissionForMessage('double_click'), 'click');
  assert.equal(getPermissionForMessage('chat_send'), 'chat');
  assert.equal(getPermissionForMessage('clipboard_set'), 'clipboard');
  assert.equal(getPermissionForMessage('chat_file'), 'files');
  assert.equal(getPermissionForMessage('ping'), null);
  assert.equal(getPermissionForMessage('unknown_type'), null);
});

test('default permissions are a fresh copy', () => {
  assert.deepEqual(DEFAULT_PERMISSIONS, PERMISSIONS);
  const copy = getDefaultPermissions();
  copy.push('bogus');
  assert.deepEqual(getDefaultPermissions(), PERMISSIONS);
});
