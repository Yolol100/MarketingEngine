import { createCipheriv, createDecipheriv, createHash, randomBytes } from 'node:crypto';
import { createServer } from 'node:http';
import { DatabaseSync } from 'node:sqlite';

const READ_SCOPE = 'https://www.googleapis.com/auth/webmasters.readonly';
const EMAIL_SCOPE = 'https://www.googleapis.com/auth/userinfo.email';
const NONCE = /^[A-Za-z0-9_-]{43}$/;
const random = () => randomBytes(32).toString('base64url');
const hash = value => createHash('sha256').update(value).digest('hex');

function openStore(path, key) {
  if (key.length !== 32) throw new Error('Invalid storage key');
  const database = new DatabaseSync(path);
  database.exec(`
    CREATE TABLE IF NOT EXISTS pending (
      state TEXT PRIMARY KEY, browser TEXT NOT NULL, expires INTEGER NOT NULL, data BLOB NOT NULL
    );
    CREATE TABLE IF NOT EXISTS grants (binding TEXT PRIMARY KEY, data BLOB NOT NULL);
  `);
  function seal(binding, value) {
    const iv = randomBytes(12);
    const cipher = createCipheriv('aes-256-gcm', key, iv);
    cipher.setAAD(Buffer.from(binding));
    return Buffer.concat([iv, cipher.update(JSON.stringify(value)), cipher.final(), cipher.getAuthTag()]);
  }
  function unseal(binding, value) {
    const bytes = Buffer.from(value);
    const cipher = createDecipheriv('aes-256-gcm', key, bytes.subarray(0, 12));
    cipher.setAAD(Buffer.from(binding));
    cipher.setAuthTag(bytes.subarray(-16));
    return JSON.parse(Buffer.concat([cipher.update(bytes.subarray(12, -16)), cipher.final()]));
  }
  return {
    issue(state, browser, context) {
      const now = Date.now();
      database.prepare('DELETE FROM pending WHERE expires <= ?').run(now);
      database.prepare('INSERT INTO pending VALUES (?, ?, ?, ?)').run(
        state, browser, now + 5 * 60_000, seal(state, context),
      );
    },
    consume(state, browser) {
      const row = database.prepare(
        'DELETE FROM pending WHERE state = ? AND browser = ? AND expires > ? RETURNING data',
      ).get(state, browser, Date.now());
      return row && unseal(state, row.data);
    },
    write(binding, token) {
      database.prepare('INSERT OR REPLACE INTO grants VALUES (?, ?)').run(binding, seal(binding, token));
    },
    read(binding) {
      const row = database.prepare('SELECT data FROM grants WHERE binding = ?').get(binding);
      return row && unseal(binding, row.data);
    },
    close: () => database.close(),
  };
}

export function googleOAuth({ redirectUri, clientId, customers, key, databasePath, oauthClient, startPage = false }) {
  const callback = new URL(redirectUri);
  if (callback.protocol !== 'https:' || callback.username || callback.password ||
      callback.search || callback.hash || !callback.pathname.endsWith('/callback')) {
    throw new Error('Expected an exact HTTPS callback URL');
  }
  const prefix = callback.pathname.slice(0, -'/callback'.length);
  const store = openStore(databasePath, key);
  const bindings = new Map(customers.map(customer => {
    const { id, operator, subject, email, property } = customer;
    if (Boolean(subject) === Boolean(email)) throw new Error('Expected exactly one Google identity');
    if (![id, operator, subject ?? email, property].every(value => typeof value === 'string' && value.length)) {
      throw new Error('Incomplete customer binding');
    }
    return [id, Object.freeze({ ...customer })];
  }));
  if (bindings.size !== customers.length) throw new Error('Duplicate customer binding');
  const bindingKey = customer => JSON.stringify([clientId, customer.id, customer.subject ?? customer.email, customer.property]);
  const cookieName = '__Secure-marketing-google';
  const cookie = (value, age) =>
    `${cookieName}=${value}; Path=${callback.pathname}; Secure; HttpOnly; SameSite=Lax; Max-Age=${age}`;

  async function handle(req, res) {
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('Referrer-Policy', 'no-referrer');
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('Content-Security-Policy', "default-src 'none'; frame-ancestors 'none'");
    function reply(status, result) {
      res.writeHead(status, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify(result));
    }

    if (!req.url.startsWith('/') || req.url.startsWith('//')) return reply(400, { error: 'invalid_request' });
    const url = new URL(req.url, callback);
    if (url.origin !== callback.origin) return reply(400, { error: 'invalid_request' });
    const params = url.searchParams;
    if (url.pathname === callback.pathname) {
      if (req.method !== 'GET') return reply(405, { error: 'method_not_allowed' });
      const state = params.get('state') ?? '';
      const browser = (req.headers.cookie ?? '').split(/; */)
        .filter(value => value.startsWith(cookieName + '=')).map(value => value.slice(cookieName.length + 1));
      if (params.getAll('state').length !== 1 || !NONCE.test(state) ||
          browser.length !== 1 || !NONCE.test(browser[0])) {
        return reply(400, { error: 'invalid_callback' });
      }
      const context = store.consume(hash(state), hash(browser[0]));
      if (!context) return reply(400, { error: 'invalid_callback' });
      res.setHeader('Set-Cookie', cookie('', 0));
      if (params.has('error') || params.getAll('code').length !== 1 || !params.get('code')) {
        return reply(400, { error: 'authorization_incomplete' });
      }
      const customer = bindings.get(context.id);
      if (!customer || context.binding !== bindingKey(customer) || context.operator !== customer.operator) {
        return reply(403, { error: 'customer_denied' });
      }
      const auth = oauthClient();
      const { tokens } = await auth.getToken({
        code: params.get('code'), codeVerifier: context.verifier, redirect_uri: redirectUri,
      });
      const scopes = new Set(tokens.scope?.split(/\s+/).map(scope => scope === 'email' ? EMAIL_SCOPE : scope));
      const expectedScopes = ['openid', READ_SCOPE];
      if (customer.email) expectedScopes.push(EMAIL_SCOPE);
      if (!tokens.id_token || !tokens.refresh_token || scopes.size !== expectedScopes.length ||
          expectedScopes.some(scope => !scopes.has(scope))) {
        return reply(403, { error: 'grant_denied' });
      }
      const payload = (await auth.verifyIdToken({ idToken: tokens.id_token, audience: clientId })).getPayload();
      const identityMatches = customer.email
        ? payload?.email_verified === true && typeof payload.email === 'string' && payload.email.toLowerCase() === customer.email.toLowerCase()
        : payload?.sub === customer.subject;
      if (!payload?.sub || !identityMatches || payload.nonce !== context.nonce) {
        return reply(403, { error: 'identity_denied' });
      }
      store.write(context.binding, tokens.refresh_token);
      res.writeHead(303, { Location: `${prefix}/result` });
      return res.end();
    }
    if (url.pathname === `${prefix}/result` && req.method === 'GET') {
      return reply(200, { status: 'authorization_received' });
    }
    const start = url.pathname === `${prefix}/start` && req.method === 'POST';
    const probe = url.pathname === `${prefix}/search-console` && req.method === 'GET';
    if (!start && !probe) return reply(404, { error: 'not_found' });

    // Only the authenticated ingress can write to the private socket. It must
    // discard any incoming principal header and supply its own verified subject.
    const customer = bindings.get(params.get('customer'));
    if (params.getAll('customer').length !== 1 || !customer ||
        req.headers['x-marketing-operator'] !== customer.operator) {
      return reply(403, { error: 'customer_denied' });
    }
    const binding = bindingKey(customer);
    if (start) {
      if (req.headers.origin !== callback.origin) return reply(403, { error: 'origin_denied' });
      const auth = oauthClient();
      const { codeVerifier, codeChallenge } = await auth.generateCodeVerifierAsync();
      const state = random();
      const browser = random();
      const nonce = random();
      const google = new URL(auth.generateAuthUrl({
        redirect_uri: redirectUri, access_type: 'offline', prompt: 'consent',
        scope: customer.email ? ['openid', EMAIL_SCOPE, READ_SCOPE] : ['openid', READ_SCOPE],
        login_hint: customer.email, state, code_challenge: codeChallenge, code_challenge_method: 'S256',
      }));
      google.searchParams.set('nonce', nonce);
      store.issue(hash(state), hash(browser), { id: customer.id, binding, operator: customer.operator, verifier: codeVerifier, nonce });
      res.setHeader('Set-Cookie', cookie(browser, 300));
      if (startPage) {
        if (google.origin !== 'https://accounts.google.com') return reply(502, { error: 'google_request_failed' });
        const href = google.href.replaceAll('&', '&amp;').replaceAll('"', '&quot;');
        res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
        return res.end('<!doctype html><html lang="nl"><meta charset="utf-8"><title>Google-toestemming</title><h1>Search Console alleen lezen</h1><a rel="noreferrer" href="' + href + '">Google-toestemming openen</a>');
      }
      res.writeHead(303, { Location: google.href });
      return res.end();
    }
    if (params.getAll('property').length !== 1 || params.get('property') !== customer.property) {
      return reply(403, { error: 'property_denied' });
    }
    const refreshToken = store.read(binding);
    if (!refreshToken) return reply(409, { error: 'authorization_required' });
    const auth = oauthClient();
    auth.setCredentials({ refresh_token: refreshToken });
    const result = await auth.request({
      url: `https://www.googleapis.com/webmasters/v3/sites/${encodeURIComponent(customer.property)}`,
      method: 'GET', maxRedirects: 0, timeout: 10_000, retry: false,
    });
    const { siteUrl, permissionLevel } = result.data ?? {};
    if (result.status !== 200 || siteUrl !== customer.property ||
        !['siteOwner', 'siteFullUser', 'siteRestrictedUser'].includes(permissionLevel)) {
      return reply(502, { error: 'property_unverified' });
    }
    return reply(200, { customer: customer.id, property: siteUrl, permissionLevel, source: 'search_console' });
  }

  const server = createServer((req, res) => {
    handle(req, res).catch(() => {
      // OAuth errors can include credentials and callback URLs.
      res.writeHead(502, { 'Content-Type': 'application/json' });
      res.end('{"error":"google_request_failed"}');
    });
  });
  server.on('close', store.close);
  return server;
}
