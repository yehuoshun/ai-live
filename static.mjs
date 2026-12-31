import { createReadStream } from 'node:fs';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
let PUBLIC = '';
let TMP = '';
const MIME = {'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8','.json':'application/json; charset=utf-8','.png':'image/png','.svg':'image/svg+xml','.mp3':'audio/mpeg','.wav':'audio/wav'};
function configureStatic(root, tmpDir) { PUBLIC = path.join(root, 'public'); TMP = tmpDir; }
async function serveStatic(res, urlPath) {
  const rel = urlPath === '/' ? '/puppet.html' : urlPath;
  const abs = path.resolve(PUBLIC, decodeURIComponent(rel).replace(/^[/\\\\]+/, ''));
  if (abs !== PUBLIC && !abs.startsWith(PUBLIC + path.sep)) {
    res.writeHead(403).end('forbidden');
    return;
  }
  try {
    const st = await fs.stat(abs);
    if (!st.isFile()) throw new Error('not file');
    res.writeHead(200, {
      'Content-Type': MIME[path.extname(abs).toLowerCase()] || 'application/octet-stream',
      'Content-Length': st.size,
      'Cache-Control': 'no-store'
    });
    createReadStream(abs).pipe(res);
  } catch (e) {
    res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' }).end('404 ' + rel);
  }
}
async function serveAudio(res, urlPath) {
  const name = path.basename(urlPath);
  const abs = path.join(TMP, name);
  try {
    const st = await fs.stat(abs);
    res.writeHead(200, {
      'Content-Type': MIME[path.extname(abs).toLowerCase()] || 'application/octet-stream',
      'Content-Length': st.size,
      'Cache-Control': 'no-store',
      'Accept-Ranges': 'bytes'
    });
    createReadStream(abs).pipe(res);
  } catch (e) {
    res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' }).end('404 audio');
  }
}
export { configureStatic, serveStatic, serveAudio };
