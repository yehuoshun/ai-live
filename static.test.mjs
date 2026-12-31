import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, mkdir, writeFile, rm } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { configureStatic, serveStatic } from './static.mjs';

function response() {
  return {
    headers: {},
    writeHead(status, headers = {}) { this.status = status; this.headers = headers; return this; },
    end(body) { this.body = body; return this; }
  };
}

test('static serving rejects sibling paths sharing the public prefix', async () => {
  const root = await mkdtemp(path.join(os.tmpdir(), 'ai-live-static-'));
  try {
    const publicDir = path.join(root, 'public');
    const sibling = path.join(root, 'public-secret');
    await mkdir(publicDir);
    await mkdir(sibling);
    await writeFile(path.join(sibling, 'secret.txt'), 'secret');
    configureStatic(root, root);
    const res = response();
    await serveStatic(res, '/../public-secret/secret.txt');
    assert.equal(res.status, 403);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
