import test from 'node:test';
import assert from 'node:assert/strict';
import { AUTH_TOKEN, authCookie, authorized, sameOrigin } from './auth.mjs';

test('startup token has 256 bits of lowercase hexadecimal entropy', () => {
  assert.match(AUTH_TOKEN, /^[0-9a-f]{64}$/);
});

test('authorization accepts only exact bearer tokens and matching cookies', () => {
  assert.equal(authorized({headers:{authorization:'Bearer '+AUTH_TOKEN}}), true);
  assert.equal(authorized({headers:{cookie:'other=x; ai_live_auth='+AUTH_TOKEN}}), true);
  assert.equal(authorized({headers:{authorization:'Bearer '+AUTH_TOKEN.toUpperCase()}}), false);
  assert.equal(authorized({headers:{authorization:'Bearer '+AUTH_TOKEN.slice(1)}}), false);
  assert.equal(authorized({headers:{authorization:'Bearer '+AUTH_TOKEN+'x'}}), false);
  assert.match(authCookie(), /HttpOnly/);
  assert.match(authCookie(), /SameSite=Strict/);
});

test('same origin requires matching local HTTP origin', () => {
  assert.equal(sameOrigin({headers:{origin:'http://127.0.0.1:8788',host:'127.0.0.1:8788'}}), true);
  assert.equal(sameOrigin({headers:{origin:'http://evil.example',host:'127.0.0.1:8788'}}), false);
  assert.equal(sameOrigin({headers:{origin:'https://127.0.0.1:8788',host:'127.0.0.1:8788'}}), false);
  assert.equal(sameOrigin({headers:{host:'127.0.0.1:8788'}}), false);
});
