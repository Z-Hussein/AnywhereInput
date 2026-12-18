import test from 'node:test';
import assert from 'node:assert/strict';

import {
  ClipboardSync,
  MAX_CLIPBOARD_BYTES,
} from '../../src/anywhereinput/static/utils/Clipboard.js';

function makeClient() {
  const sent = [];
  const status = [];
  return {
    els: {
      clipboardText: {
        value: '',
        select() {},
      },
    },
    sent,
    status,
    connection: { connected: true },
    send(data) {
      sent.push(data);
    },
    showStatus(message, type) {
      status.push([message, type]);
    },
  };
}

test('sendToHost reads the phone clipboard and sends it', async () => {
  const client = makeClient();
  const nav = {
    clipboard: { readText: async () => 'hello', writeText: async () => {} },
  };
  const sync = new ClipboardSync(client, nav);
  assert.equal(await sync.sendToHost(), true);
  assert.deepEqual(client.sent, [{ type: 'clipboard_set', text: 'hello' }]);
});

test('sendToHost refuses an empty clipboard', async () => {
  const client = makeClient();
  const nav = { clipboard: { readText: async () => '' } };
  assert.equal(await new ClipboardSync(client, nav).sendToHost(), false);
  assert.equal(client.sent.length, 0);
});

test('sendToHost refuses oversized text', async () => {
  const client = makeClient();
  const big = 'x'.repeat(MAX_CLIPBOARD_BYTES + 1);
  const nav = { clipboard: { readText: async () => big } };
  assert.equal(await new ClipboardSync(client, nav).sendToHost(), false);
  assert.equal(client.sent.length, 0);
});

test('sendToHost counts UTF-8 bytes, not characters', async () => {
  const client = makeClient();
  // 22k chars, but 3 bytes each = 66k bytes - over the 64 KiB limit.
  const text = '€'.repeat(22_000);
  const nav = { clipboard: { readText: async () => text } };
  assert.equal(await new ClipboardSync(client, nav).sendToHost(), false);
  assert.equal(client.sent.length, 0);
});

test('sendToHost handles a missing clipboard API', async () => {
  const client = makeClient();
  const sync = new ClipboardSync(client, null);
  assert.equal(sync.canRead, false);
  assert.equal(await sync.sendToHost(), false);
});

test('sendToHost handles a rejected read', async () => {
  const client = makeClient();
  const nav = {
    clipboard: {
      readText: async () => {
        throw new Error('denied');
      },
    },
  };
  assert.equal(await new ClipboardSync(client, nav).sendToHost(), false);
  assert.equal(client.status.at(-1)[1], 'error');
});

test('requestFromHost sends clipboard_get only on demand', () => {
  const client = makeClient();
  new ClipboardSync(client, null).requestFromHost();
  assert.deepEqual(client.sent, [{ type: 'clipboard_get' }]);
});

test('clipboard actions refuse to pretend while disconnected', async () => {
  const client = makeClient();
  client.connection.connected = false;
  const nav = { clipboard: { readText: async () => 'hello' } };
  const sync = new ClipboardSync(client, nav);
  assert.equal(await sync.sendToHost(), false);
  sync.requestFromHost();
  assert.equal(client.sent.length, 0);
  assert.ok(client.status.every(([, type]) => type === 'error'));
});

test('handleHostClipboard fills the textarea', () => {
  const client = makeClient();
  new ClipboardSync(client, null).handleHostClipboard('from pc');
  assert.equal(client.els.clipboardText.value, 'from pc');
});

test('copyToPhone writes via the clipboard API', async () => {
  const client = makeClient();
  client.els.clipboardText.value = 'text';
  const written = [];
  const nav = { clipboard: { writeText: async (t) => written.push(t) } };
  assert.equal(await new ClipboardSync(client, nav).copyToPhone(), true);
  assert.deepEqual(written, ['text']);
});

test('copyToPhone falls back when writing fails', async () => {
  const client = makeClient();
  client.els.clipboardText.value = 'text';
  const nav = {
    clipboard: {
      writeText: async () => {
        throw new Error('nope');
      },
    },
  };
  assert.equal(await new ClipboardSync(client, nav).copyToPhone(), false);
});

test('copyToPhone with nothing to copy', async () => {
  const client = makeClient();
  assert.equal(await new ClipboardSync(client, null).copyToPhone(), false);
});
