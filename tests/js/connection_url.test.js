import test from 'node:test';
import assert from 'node:assert/strict';

import { ConnectionManager } from '../../src/anywhereinput/static/core/ConnectionManager.js';

// [input, expected ws URL]
const CASES = [
  ['192.168.1.5', 'ws://192.168.1.5:8008/ws'],
  ['192.168.1.5:9000', 'ws://192.168.1.5:9000/ws'],
  ['https://abc.trycloudflare.com', 'wss://abc.trycloudflare.com/ws'],
  ['http://myhost', 'ws://myhost:8008/ws'],
  ['ws://myhost:1234', 'ws://myhost:1234/ws'],
  ['wss://myhost', 'wss://myhost/ws'],
  ['myhost/ws', 'ws://myhost:8008/ws'],
  ['myhost/', 'ws://myhost:8008/ws'],
  ['[::1]:8008', 'ws://[::1]:8008/ws'],
];

for (const [input, expected] of CASES) {
  test(`normalizeWsUrl(${JSON.stringify(input)})`, () => {
    assert.equal(ConnectionManager.normalizeWsUrl(input), expected);
  });
}
