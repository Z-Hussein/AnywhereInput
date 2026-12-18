import test from 'node:test';
import assert from 'node:assert/strict';

import {
  ChatPanel,
  MAX_CHAT_BYTES,
  MAX_TRANSCRIPT_ITEMS,
  formatChatTime,
  formatFileSize,
} from '../../src/anywhereinput/static/chat/ChatPanel.js';

// ─── Minimal fake DOM ────────────────────────────────────────────────────

function makeEl(tag) {
  const el = {
    tag,
    className: '',
    textContent: '',
    children: [],
    scrollTop: 0,
    scrollHeight: 0,
    style: {},
    classList: {
      _set: new Set(),
      add(c) { this._set.add(c); },
      remove(c) { this._set.delete(c); },
      contains(c) { return this._set.has(c); },
      toggle(c, on) { on ? this._set.add(c) : this._set.delete(c); },
    },
    appendChild(c) { this.children.push(c); return c; },
    removeChild(c) { this.children = this.children.filter((x) => x !== c); return c; },
    _listeners: {},
    addEventListener(evt, cb) { this._listeners[evt] = cb; },
    click() {},
    remove() {},
  };
  Object.defineProperty(el, 'firstChild', {
    get() { return this.children[0] || null; },
  });
  return el;
}

const fakeDoc = { createElement: (tag) => makeEl(tag) };

function makeStorage(initial = {}) {
  const data = { ...initial };
  return {
    data,
    getItem(key) { return key in data ? data[key] : null; },
    setItem(key, value) { data[key] = String(value); },
  };
}

function makeClient({ connected = true, name = 'Phone' } = {}) {
  const els = {
    chatPanel: makeEl('div'),
    chatMessages: makeEl('div'),
    chatInput: { value: '' },
    chatName: { value: name },
    chatBadge: makeEl('span'),
  };
  const sent = [];
  const status = [];
  return {
    els,
    sent,
    status,
    connection: { connected },
    send(data) { sent.push(data); },
    showStatus(message, type) { status.push([message, type]); },
  };
}

// ─── Sending ─────────────────────────────────────────────────────────────

test('send relays the name + text and clears the input', () => {
  const client = makeClient();
  const storage = makeStorage();
  client.els.chatInput.value = '  hello  ';
  const chat = new ChatPanel(client, fakeDoc, storage);
  assert.equal(chat.send(), true);
  assert.deepEqual(client.sent, [
    { type: 'chat_send', name: 'Phone', text: 'hello' },
  ]);
  assert.equal(client.els.chatInput.value, '');
  assert.equal(storage.data.ai_chat_name, 'Phone');
});

test('send requires a name', () => {
  const client = makeClient({ name: '  ' });
  client.els.chatInput.value = 'hello';
  assert.equal(new ChatPanel(client, fakeDoc).send(), false);
  assert.equal(client.sent.length, 0);
  assert.equal(client.status.at(-1)[1], 'error');
});

test('restoreName fills the field from storage', () => {
  const client = makeClient({ name: '' });
  const storage = makeStorage({ ai_chat_name: 'Laptop' });
  new ChatPanel(client, fakeDoc, storage).restoreName();
  assert.equal(client.els.chatName.value, 'Laptop');
});

test('send ignores empty input', () => {
  const client = makeClient();
  client.els.chatInput.value = '   ';
  assert.equal(new ChatPanel(client, fakeDoc).send(), false);
  assert.equal(client.sent.length, 0);
});

test('send refuses while disconnected', () => {
  const client = makeClient({ connected: false });
  client.els.chatInput.value = 'hello';
  assert.equal(new ChatPanel(client, fakeDoc).send(), false);
  assert.equal(client.sent.length, 0);
  assert.equal(client.status.at(-1)[1], 'error');
});

test('send refuses oversized messages (UTF-8 bytes)', () => {
  const client = makeClient();
  client.els.chatInput.value = 'x'.repeat(MAX_CHAT_BYTES + 1);
  assert.equal(new ChatPanel(client, fakeDoc).send(), false);
  assert.equal(client.sent.length, 0);
});

// ─── Receiving ───────────────────────────────────────────────────────────

test('onMessage appends a bubble and counts unread while closed', () => {
  const client = makeClient();
  const chat = new ChatPanel(client, fakeDoc);
  chat.onMessage({ from: 'Phone', text: 'hi there', timestamp: '2026-12-15T10:00:00Z' });

  const list = client.els.chatMessages;
  assert.equal(list.children.length, 1);
  const bubble = list.children[0];
  assert.equal(bubble.children[0].children[0].textContent, 'Phone');
  assert.equal(bubble.children[1].textContent, 'hi there');
  assert.equal(chat.unread, 1);
  assert.equal(client.els.chatBadge.textContent, '1');
  assert.equal(client.els.chatBadge.style.display, '');
});

test('onMessage does not count unread while the panel is open', () => {
  const client = makeClient();
  const chat = new ChatPanel(client, fakeDoc);
  chat.open();
  chat.onMessage({ from: 'Phone', text: 'hi' });
  assert.equal(chat.unread, 0);
});

test('open clears the unread badge', () => {
  const client = makeClient();
  const chat = new ChatPanel(client, fakeDoc);
  chat.onMessage({ from: 'Phone', text: 'one' });
  chat.onMessage({ from: 'Phone', text: 'two' });
  assert.equal(client.els.chatBadge.textContent, '2');
  chat.open();
  assert.equal(chat.unread, 0);
  assert.equal(client.els.chatBadge.style.display, 'none');
});

test('missing fields degrade to safe defaults', () => {
  const client = makeClient();
  const chat = new ChatPanel(client, fakeDoc);
  chat.onMessage({});
  const bubble = client.els.chatMessages.children[0];
  assert.equal(bubble.children[0].children[0].textContent, 'guest');
  assert.equal(bubble.children[1].textContent, '');
});

test('the transcript is capped', () => {
  const client = makeClient();
  const chat = new ChatPanel(client, fakeDoc);
  for (let i = 0; i < MAX_TRANSCRIPT_ITEMS + 5; i++) {
    chat.onMessage({ from: 'Phone', text: `m${i}` });
  }
  assert.equal(client.els.chatMessages.children.length, MAX_TRANSCRIPT_ITEMS);
});

test('toggle opens and closes the panel', () => {
  const client = makeClient();
  const chat = new ChatPanel(client, fakeDoc);
  chat.toggle();
  assert.equal(client.els.chatPanel.classList.contains('open'), true);
  chat.toggle();
  assert.equal(client.els.chatPanel.classList.contains('open'), false);
});

// ─── Files ──────────────────────────────────────────────────────────────

test('file messages render a download button', () => {
  const client = makeClient();
  client.files = {
    download(name) { client.downloaded = name; },
  };
  const chat = new ChatPanel(client, fakeDoc);
  chat.onMessage({
    kind: 'file',
    from: 'Phone',
    text: 'doc.pdf',
    file: { name: 'doc.pdf', size: 2048 },
  });
  const body = client.els.chatMessages.children[0].children[1];
  assert.equal(body.children[0].textContent, '📎 doc.pdf (2.0 KB)');
  body.children[1]._listeners.click();
  assert.equal(client.downloaded, 'doc.pdf');
});

test('sendFile uploads then announces the file', async () => {
  const client = makeClient();
  const uploaded = [];
  client.files = {
    async upload(file) { uploaded.push(file); return { name: 'x.txt', size: 5 }; },
  };
  const chat = new ChatPanel(client, fakeDoc);
  const ok = await chat.sendFile({ name: 'x.txt', size: 5 });
  assert.equal(ok, true);
  assert.equal(uploaded.length, 1);
  assert.deepEqual(client.sent, [
    { type: 'chat_file', name: 'Phone', file: 'x.txt' },
  ]);
});

test('sendFile requires a name', async () => {
  const client = makeClient({ name: '' });
  client.files = { upload: async () => ({ name: 'x.txt' }) };
  assert.equal(await new ChatPanel(client, fakeDoc).sendFile({ name: 'x' }), false);
  assert.equal(client.sent.length, 0);
});

test('formatFileSize uses readable units', () => {
  assert.equal(formatFileSize(512), '512 B');
  assert.equal(formatFileSize(2048), '2.0 KB');
  assert.equal(formatFileSize(5 * 1024 * 1024), '5.0 MB');
  assert.equal(formatFileSize(undefined), '0 B');
});

// ─── Time helper ─────────────────────────────────────────────────────────

test('formatChatTime tolerates invalid timestamps', () => {
  assert.equal(formatChatTime('not-a-date'), '');
  assert.notEqual(formatChatTime('2026-12-15T10:00:00Z'), '');
});
