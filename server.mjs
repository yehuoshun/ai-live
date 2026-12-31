import http from 'node:http';
import { spawn } from 'node:child_process';
import path from 'node:path';
import fs from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { AUTH_TOKEN, authCookie, authorized, readBody, sameOrigin } from './auth.mjs';
import { configureStatic, serveStatic, serveAudio } from './static.mjs';
const ROOT = path.dirname(fileURLToPath(import.meta.url));
const TMP = path.resolve(process.env.AI_LIVE_TMP || path.join(ROOT, '../../tmp/ai-live'));
const PORT = Number(process.env.PORT || 8788);
const SAPI = process.env.AI_LIVE_TTS === 'sapi';
const EXT = SAPI ? '.wav' : '.mp3';
const VOICE = SAPI ? 'Windows SAPI zh-CN' : process.env.TTS_VOICE || 'zh-CN-XiaoxuanNeural';
const RATE = process.env.TTS_RATE || '+0%';
const PYTHON = process.env.PYTHON || 'python';
const MAX_CHARS = Number(process.env.MAX_CHARS || 300);
const TTS_TIMEOUT_MS = Number(process.env.TTS_TIMEOUT_MS || 45000);
const sseClients = new Set();
const danmakuRing = [];
let danmakuSeq = 0;
const playback = new Map();
const queue = [];
let busy = false;
let seq = 0;
let currentChild = null;
function log() {
  const args = Array.prototype.slice.call(arguments);
  console.log.apply(console, [new Date().toISOString()].concat(args));
}
function launchInfo() {
  log('[ai-live] http://127.0.0.1:' + PORT + '/puppet.html  voice=' + VOICE + ' rate=' + RATE);
  log('[ai-live] 本次启动 API Token（供本机程序 Authorization: Bearer 使用）：' + AUTH_TOKEN);
}
function broadcast(obj) {
  const payload = 'data: ' + JSON.stringify(obj) + '\n\n';
  for (const res of sseClients) {
    try {
      res.write(payload);
    } catch (e) {
      sseClients.delete(res);
    }
  }
}
function runTts(textFile, mediaFile) {
  return new Promise(function (resolve, reject) {
    const child = spawn(SAPI ? 'powershell.exe' : PYTHON, SAPI ? ['-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',path.join(ROOT,'bots/sapi.ps1'),textFile,mediaFile] : [
      '-m', 'edge_tts',
      '--file', textFile,
      '--voice', VOICE,
      '--rate', RATE,
      '--write-media', mediaFile
    ], { windowsHide: true, env: Object.assign({}, process.env, { PYTHONUTF8: '1' }) });
    currentChild = child;
    let err = '';
    child.stderr.on('data', function (d) { err += d.toString(); });
    const timer = setTimeout(function () {
      try { child.kill(); } catch (e) {}
      reject(new Error('TTS 超时 ' + TTS_TIMEOUT_MS + 'ms'));
    }, TTS_TIMEOUT_MS);
    child.on('error', function (e) {
      clearTimeout(timer);
      reject(new Error('无法启动 python（检查 PATH）：' + e.message));
    });
    child.on('close', function (code) {
      clearTimeout(timer);
      currentChild = null;
      if (code === 0) resolve();
      else reject(new Error('edge_tts 退出码 ' + code + '：' + err.trim().slice(-400)));
    });
  });
}
async function doSay(job) {
  const id = String(++seq) + '-' + Date.now();
  const base = 'say-' + id;
  const textFile = path.join(TMP, base + '.txt');
  const mediaFile = path.join(TMP, base + EXT);
  await fs.writeFile(textFile, job.text, 'utf8');
  await runTts(textFile, mediaFile);
  const st = await fs.stat(mediaFile);
  playback.set(id, {});
  if (playback.size > 128) playback.delete(playback.keys().next().value);
  broadcast({
    type: 'say',
    id: id,
    text: job.text,
    url: '/audio/' + base + EXT,
    bytes: st.size,
    voice: VOICE,
    at: Date.now()
  });
  log('[say]', id, st.size + 'B', JSON.stringify(job.text.slice(0, 40)));
  return id;
}
async function pump() {
  if (busy) return;
  busy = true;
  while (queue.length) {
    const job = queue.shift();
    try {
      const id = await doSay(job);
      job.resolve({ ok: true, id: id });
    } catch (e) {
      log('[say:error]', e.message);
      job.reject(e);
      broadcast({ type: 'error', message: e.message });
    }
  }
  busy = false;
}
function enqueue(text, voice) {
  return new Promise(function (resolve, reject) {
    queue.push({ text: text, voice: voice, resolve: resolve, reject: reject });
    pump();
  });
}
function json(res, code, obj) {
  const body = JSON.stringify(obj);
  res.writeHead(code, {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(body),
    'Cache-Control': 'no-store'
  });
  res.end(body);
}
await fs.mkdir(TMP, { recursive: true });
configureStatic(ROOT, TMP);
const server = http.createServer(async function (req, res) {
  const u = new URL(req.url, 'http://127.0.0.1');
  const p = u.pathname;
  if (p === '/health') {
    const host = (req.headers.host || '').toLowerCase();
    const localHosts = ['127.0.0.1', 'localhost'].map(name => name + (PORT === 80 ? '' : ':' + PORT));
    if (!localHosts.includes(host)) return json(res, 403, { ok:false, error:'forbidden' });
    return json(res, 200, {
      ok: true,
      port: PORT,
      voice: VOICE,
      rate: RATE,
      queue: queue.length,
      busy: busy,
      sseClients: sseClients.size
    });
  }
  if (p === '/session') {
    if (req.method !== 'GET') return json(res, 405, { ok: false });
    const host = req.headers.host || '';
    const portPart = PORT === 80 ? '' : ':' + PORT;
    const validHost = ['127.0.0.1', 'localhost'].some(name => host.toLowerCase() === name + portPart);
    const origin = req.headers.origin;
    const validOrigin = origin ? sameOrigin(req) : req.headers['sec-fetch-site'] === 'same-origin';
    if (!validOrigin || !validHost) {
      return json(res, 403, { ok: false, error: 'forbidden' });
    }
    res.writeHead(200, {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-store',
      'Set-Cookie': authCookie()
    });
    return res.end(JSON.stringify({ ok: true }));
  }
  if (req.headers.origin && !sameOrigin(req)) return json(res, 403, { ok: false, error: 'forbidden' });
  if (req.headers.cookie && !req.headers.origin && req.headers['sec-fetch-site'] !== 'same-origin') return json(res, 403, { ok: false, error: 'forbidden' });
  if (p === '/events') {
    if (!authorized(req)) return json(res, 401, { ok: false, error: 'unauthorized' });
    if (req.method !== 'GET') return json(res, 405, { ok: false });
    res.writeHead(200, {
      'Content-Type': 'text/event-stream; charset=utf-8',
      'Cache-Control': 'no-cache',
      Connection: 'keep-alive',
      'X-Accel-Buffering': 'no'
    });
    res.write('retry: 2000' + '\n\n');
    res.write('data: ' + JSON.stringify({ type: 'hello', voice: VOICE }) + '\n\n');
    sseClients.add(res);
    const hb = setInterval(function () {
      try { res.write(': ping' + '\n\n'); } catch (e) { clearInterval(hb); }
    }, 15000);
    req.on('close', function () {
      clearInterval(hb);
      sseClients.delete(res);
    });
    return;
  }
  if (p === '/pilot/playback') {
    if (!authorized(req)) return json(res, 401, { ok: false, error: 'unauthorized' });
    if (req.method === 'GET') return json(res, 200, playback.get(u.searchParams.get('id')) || {});
    if (req.method !== 'POST') return json(res, 405, {ok:false});
    try {
      const {id,phase,at} = JSON.parse(await readBody(req, 1024));
      const row = playback.get(id);
      if (!row || !['started','ended'].includes(phase) || !Number.isSafeInteger(at)) return json(res,400,{ok:false});
      row[phase] ??= at;
      return json(res,200,{ok:true});
    } catch { return json(res,400,{ok:false}); }
  }
  if (p === '/pilot/inbox') {
    if (!authorized(req)) return json(res, 401, { ok: false, error: 'unauthorized' });
    if (req.method !== 'GET') return json(res, 405, { ok: false });
    const after = Number(u.searchParams.get('after') || 0);
    return json(res, 200, { cursor: danmakuSeq, items: danmakuRing.filter(x => x.seq > after) });
  }
  if (p === '/say') {
    if (!authorized(req)) return json(res, 401, { ok: false, error: 'unauthorized' });
    let text = '';
    let voice = VOICE;
    if (!['GET', 'POST'].includes(req.method)) return json(res, 405, { ok: false });
    if (req.method === 'POST') {
      try {
        const raw = await readBody(req, 64 * 1024);
        const body = raw ? JSON.parse(raw) : {};
        text = String(body.text || '').trim();
        if (body.voice) voice = String(body.voice);
      } catch (e) {
        return json(res, 400, { ok: false, error: '请求体不是合法 JSON：' + e.message });
      }
    } else {
      text = String(u.searchParams.get('text') || '').trim();
    }
    if (!text) return json(res, 400, { ok: false, error: 'text 不能为空' });
    if (text.length > MAX_CHARS) text = text.slice(0, MAX_CHARS);
    try {
      const r = await enqueue(text, voice);
      return json(res, 200, r);
    } catch (e) {
      return json(res, 500, { ok: false, error: e.message });
    }
  }
  if (p === '/danmaku') {
    if (!authorized(req)) return json(res, 401, { ok: false, error: 'unauthorized' });
    if (req.method !== 'POST') return json(res, 405, { ok: false });
    let user = '';
    let dtext = '';
    try {
      const raw = await readBody(req, 16 * 1024);
      const body = raw ? JSON.parse(raw) : {};
      user = String(body.user || '观众').slice(0, 24);
      dtext = String(body.text || '').trim().slice(0, 120);
    } catch (e) {
      return json(res, 400, { ok: false, error: '请求体不是合法 JSON' });
    }
    if (!dtext) return json(res, 400, { ok: false, error: 'text 不能为空' });
    const item = { type: 'danmaku', seq: ++danmakuSeq, user: user, text: dtext, at: Date.now() };
    danmakuRing.push(item);
    if (danmakuRing.length > 20) danmakuRing.shift();
    broadcast(item);
    log('[danmaku]', user + ': ' + dtext.slice(0, 30));
    return json(res, 200, { ok: true });
  }
  if (p === '/favicon.ico') { res.writeHead(204).end(); return; }
  if (p.startsWith('/audio/')) {
    if (!authorized(req)) return res.writeHead(401).end('unauthorized');
    if (req.method !== 'GET') return res.writeHead(405).end();
    return serveAudio(res, p);
  }
  return serveStatic(res, p);
});
server.listen(PORT, '127.0.0.1', launchInfo);
process.on('SIGINT', function () {
  log('[ai-live] 关闭中');
  if (currentChild) { try { currentChild.kill(); } catch (e) {} }
  for (const res of sseClients) { try { res.end(); } catch (e) {} }
  server.close(function () { process.exit(0); });
  setTimeout(function () { process.exit(0); }, 1500);
});
