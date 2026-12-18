import test from 'node:test';
import assert from 'node:assert/strict';

import {
  FileTransfer,
  MAX_FILE_BYTES,
} from '../../src/anywhereinput/static/files/FileTransfer.js';

function makeClient({ connected = true } = {}) {
  const status = [];
  return {
    status,
    connection: { connected },
    httpBaseUrl: () => 'http://pc:8008',
    authHeaders: () => ({ Authorization: 'Bearer tok' }),
    showStatus(message, type) { status.push([message, type]); },
  };
}

function makeFile(name = 'x.txt', size = 5) {
  const file = new Blob(['hello'], { type: 'text/plain' });
  Object.defineProperty(file, 'name', { value: name });
  if (size !== file.size) Object.defineProperty(file, 'size', { value: size });
  return file;
}

function withFetch(fn, impl) {
  const original = globalThis.fetch;
  globalThis.fetch = impl;
  return Promise.resolve(fn()).finally(() => {
    globalThis.fetch = original;
  });
}

test('upload posts the file and returns the stored name', async () => {
  const calls = [];
  const client = makeClient();
  await withFetch(
    async () => {
      const saved = await new FileTransfer(client, null).upload(makeFile());
      assert.deepEqual(saved, { name: 'x.txt', size: 5 });
    },
    async (url, opts) => {
      calls.push([url, opts]);
      return { ok: true, json: async () => ({ file: { name: 'x.txt', size: 5 } }) };
    }
  );
  assert.equal(calls.length, 1);
  assert.equal(calls[0][0], 'http://pc:8008/files/upload');
  assert.equal(calls[0][1].method, 'POST');
  assert.equal(calls[0][1].headers.Authorization, 'Bearer tok');
});

test('upload refuses oversized files without touching the network', async () => {
  const client = makeClient();
  const transfer = new FileTransfer(client, null);
  const big = makeFile('big.bin', MAX_FILE_BYTES + 1);
  await withFetch(
    async () => assert.equal(await transfer.upload(big), null),
    async () => {
      throw new Error('fetch must not be called');
    }
  );
});

test('upload honors the cap announced by the server', async () => {
  const client = makeClient();
  client.maxFileBytes = 10;
  await withFetch(
    async () =>
      assert.equal(await new FileTransfer(client, null).upload(makeFile('x.bin', 11)), null),
    async () => {
      throw new Error('fetch must not be called');
    }
  );
});

test('upload refuses while disconnected', async () => {
  const client = makeClient({ connected: false });
  await withFetch(
    async () => assert.equal(await new FileTransfer(client, null).upload(makeFile()), null),
    async () => {
      throw new Error('fetch must not be called');
    }
  );
});

test('upload reports a server error', async () => {
  const client = makeClient();
  await withFetch(
    async () => {
      const saved = await new FileTransfer(client, null).upload(makeFile());
      assert.equal(saved, null);
      assert.equal(client.status.at(-1)[1], 'error');
    },
    async () => ({
      ok: false,
      json: async () => ({ error: 'file too large' }),
    })
  );
});

function fakeDoc() {
  const link = {
    href: '',
    download: '',
    style: {},
    clicked: false,
    click() { this.clicked = true; },
    remove() {},
  };
  return {
    link,
    createElement: () => link,
    body: { appendChild() {} },
  };
}

test('download saves the file through a temporary link', async () => {
  if (!URL.createObjectURL) {
    URL.createObjectURL = () => 'blob:fake';
    URL.revokeObjectURL = () => {};
  }
  const doc = fakeDoc();
  const client = makeClient();
  const transfer = new FileTransfer(client, doc);
  transfer.revokeDelayMs = 0;

  const urls = [];
  await withFetch(
    async () => {
      const ok = await transfer.download('my doc.pdf');
      assert.equal(ok, true);
      assert.equal(doc.link.download, 'my doc.pdf');
      assert.equal(doc.link.clicked, true);
    },
    async (url) => {
      urls.push(url);
      return { ok: true, blob: async () => new Blob(['data']) };
    }
  );
  assert.equal(urls[0], 'http://pc:8008/files/my%20doc.pdf');
});

test('download reports a failed request', async () => {
  const client = makeClient();
  await withFetch(
    async () => {
      assert.equal(await new FileTransfer(client, fakeDoc()).download('x.txt'), false);
      assert.equal(client.status.at(-1)[1], 'error');
    },
    async () => ({ ok: false })
  );
});
