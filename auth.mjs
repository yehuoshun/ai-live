import { randomBytes, timingSafeEqual } from 'node:crypto';

export const AUTH_TOKEN = randomBytes(32).toString('hex');

function matches(value) {
  if (typeof value !== 'string' || !/^[0-9a-f]{64}$/.test(value)) return false;
  const supplied = Buffer.from(value, 'hex');
  const expected = Buffer.from(AUTH_TOKEN, 'hex');
  return timingSafeEqual(supplied, expected);
}

export function authorized(req) {
  const bearer = /^Bearer ([0-9a-f]{64})$/.exec(req.headers.authorization || '');
  if (bearer && matches(bearer[1])) return true;
  const cookie = (req.headers.cookie || '').split(';').map(part => part.trim())
    .find(part => part.startsWith('ai_live_auth='));
  return !!cookie && matches(cookie.slice('ai_live_auth='.length));
}

export function authCookie() {
  return 'ai_live_auth=' + AUTH_TOKEN + '; HttpOnly; SameSite=Strict; Path=/';
}

export function sameOrigin(req) {
  const origin = req.headers.origin;
  if (!origin) return false;
  try {
    const parsed = new URL(origin);
    return parsed.protocol === 'http:' && parsed.host === req.headers.host && ['127.0.0.1', 'localhost'].includes(parsed.hostname);
  } catch {
    return false;
  }
}

export function readBody(req, limit) {
  return new Promise(function (resolve, reject) {
    let size = 0;
    const chunks = [];
    req.on('data', function (chunk) {
      size += chunk.length;
      if (size > limit) {
        reject(new Error('body 过大'));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', function () { resolve(Buffer.concat(chunks).toString('utf8')); });
    req.on('error', reject);
  });
}
