import assert from 'node:assert/strict';
import { once } from 'node:events';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { request } from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { googleOAuth } from '../hosted_google/oauth.mjs';

const folder = await mkdtemp(join(tmpdir(), 'marketing-google-qa-'));
const socket = join(folder, 'qa.sock');
const databasePath = join(folder, 'grants.sqlite');
const origin = 'https://marketing.example.test';
const prefix = '/oauth/google';
const scope = 'https://www.googleapis.com/auth/webmasters.readonly';
const emailScope = 'https://www.googleapis.com/auth/userinfo.email';
const property = 'sc-domain:first.example.test';
const config = {
  redirectUri: origin + prefix + '/callback', clientId: 'fixture-web', databasePath,
  customers: [
    { id: 'first', operator: 'operator-1', subject: 'subject-1', property },
    { id: 'second', operator: 'operator-2', email: 'operator@example.test', property: 'sc-domain:second.example.test' },
  ],
  key: Buffer.alloc(32, 1),
};
let authUrl;
let subject = 'subject-1';
let verifiedEmail = true;
let grantScope = 'openid ' + scope;
let exchanges = 0;
let reads = 0;
const oauthClient = () => ({
  generateCodeVerifierAsync: async () => ({ codeVerifier: 'fixture-verifier', codeChallenge: 'fixture-challenge' }),
  generateAuthUrl(options) {
    assert.deepEqual(options.scope, options.login_hint ? ['openid', emailScope, scope] : ['openid', scope]);
    assert.equal(options.include_granted_scopes, undefined);
    assert.equal(options.code_challenge_method, 'S256');
    return 'https://accounts.google.com/o/oauth2/v2/auth?' + new URLSearchParams({ state: options.state });
  },
  async getToken(options) {
    assert.equal(options.redirect_uri, config.redirectUri);
    assert.equal(options.codeVerifier, 'fixture-verifier');
    exchanges++;
    return { tokens: { id_token: 'fixture-id-token', scope: grantScope, refresh_token: 'fixture-refresh-token' } };
  },
  async verifyIdToken({ audience }) {
    assert.equal(audience, config.clientId);
    return { getPayload: () => ({ sub: subject, email: 'operator@example.test', email_verified: verifiedEmail, nonce: authUrl.searchParams.get('nonce') }) };
  },
  setCredentials(credentials) {
    assert.deepEqual(credentials, { refresh_token: 'fixture-refresh-token' });
  },
  async request(options) {
    reads++;
    assert.equal(options.method, 'GET');
    assert.equal(options.url, 'https://www.googleapis.com/webmasters/v3/sites/' + encodeURIComponent(property));
    assert.equal(options.maxRedirects, 0);
    return { status: 200, data: { siteUrl: property, permissionLevel: 'siteOwner' } };
  },
});
const server = googleOAuth({ ...config, oauthClient });
server.listen(socket);
await once(server, 'listening');

function call(path, headers = {}, method = 'GET') {
  return new Promise((resolve, reject) => {
    const req = request({ socketPath: socket, path: prefix + path, headers, method }, res => {
      let body = '';
      res.setEncoding('utf8');
      res.on('data', chunk => { body += chunk; });
      res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, body }));
    });
    req.on('error', reject);
    req.end();
  });
}
const operator = { 'x-marketing-operator': 'operator-1' };
async function start(customer = 'first', identity = operator) {
  const response = await call('/start?customer=' + customer, { ...identity, Origin: origin }, 'POST');
  assert.equal(response.status, 303);
  assert.equal(response.headers['cache-control'], 'no-store');
  assert.match(response.headers['set-cookie'][0], /Secure; HttpOnly; SameSite=Lax/);
  authUrl = new URL(response.headers.location);
  return {
    callback: '/callback?code=fixture-code&state=' + authUrl.searchParams.get('state'),
    headers: { Cookie: response.headers['set-cookie'][0].split(';')[0] },
  };
}

try {
  assert.equal((await call('/start?customer=first', { Origin: origin }, 'POST')).status, 403);
  assert.equal((await call('/start?customer=first', { ...operator, Origin: 'https://other.example.test' }, 'POST')).status, 403);
  let pending = await start();
  assert.equal((await call(pending.callback)).status, 400);
  assert.equal((await call(pending.callback + '&state=duplicate', pending.headers)).status, 400);
  assert.equal(exchanges, 0);
  const results = await Promise.all([call(pending.callback, pending.headers), call(pending.callback, pending.headers)]);
  assert.deepEqual(results.map(x => x.status).sort(), [303, 400]);
  assert.equal(exchanges, 1);
  assert.equal(results.find(x => x.status === 303).headers.location, prefix + '/result');
  assert.ok(!(await readFile(databasePath)).includes('fixture-refresh-token'));

  subject = 'wrong-subject';
  pending = await start();
  assert.equal((await call(pending.callback, pending.headers)).status, 403);
  subject = 'subject-1';
  grantScope += ' https://www.googleapis.com/auth/webmasters';
  pending = await start();
  assert.equal((await call(pending.callback, pending.headers)).status, 403);

  const secondOperator = { 'x-marketing-operator': 'operator-2' };
  grantScope = 'openid email ' + scope;
  verifiedEmail = false;
  pending = await start('second', secondOperator);
  assert.equal((await call(pending.callback, pending.headers)).status, 403);
  verifiedEmail = true;
  pending = await start('second', secondOperator);
  assert.equal((await call(pending.callback, pending.headers)).status, 303);

  const probe = '/search-console?customer=first&property=' + encodeURIComponent(property);
  assert.equal((await call(probe, { 'x-marketing-operator': 'operator-2' })).status, 403);
  assert.equal((await call('/search-console?customer=first&property=sc-domain:other.example.test', operator)).status, 403);
  assert.equal(reads, 0);
  assert.equal((await call(probe, operator, 'POST')).status, 404);
  const evidence = await call(probe, operator);
  assert.equal(evidence.status, 200);
  assert.deepEqual(JSON.parse(evidence.body), {
    customer: 'first', property, permissionLevel: 'siteOwner', source: 'search_console',
  });
  assert.equal(reads, 1);
  console.log('Hosted OAuth callback, one-time state, identity, scope, encrypted grant and read-only property checks passed');
} finally {
  const closed = once(server, 'close');
  server.close();
  await closed;
  await rm(folder, { recursive: true, force: true });
}
