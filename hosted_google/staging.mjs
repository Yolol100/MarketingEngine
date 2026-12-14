import { createHash, timingSafeEqual } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:https';
import { createRequire } from 'node:module';
import { join } from 'node:path';
import { googleOAuth } from './oauth.mjs';

const credentials = process.env.CREDENTIALS_DIRECTORY;
const load = name => readFileSync(join(credentials, name));
const config = JSON.parse(load('staging-config'));
const { OAuth2Client } = createRequire(import.meta.url)('google-auth-library');
const web = JSON.parse(load('marketing-google-web')).web;
const callback = new URL(config.redirectUri);
const prefix = callback.pathname.slice(0, -'/callback'.length);
const start = prefix + '/start';
const probe = prefix + '/search-console';
const expected = Buffer.from(config.launchDigest, 'hex');
const expires = config.launchExpires;
let used = false;

if (web.project_id !== 'single-crowbar-142209' || web.redirect_uris?.length !== 1 ||
    web.redirect_uris[0] !== callback.href || !web.client_id || !web.client_secret ||
    expected.length !== 32) throw new Error('Staging credential configuration does not match');

const app = googleOAuth({
  redirectUri: callback.href,
  startPage: true,
  clientId: web.client_id,
  customers: [config.customer],
  key: Buffer.from(load('marketing-google-storage-key').toString().trim(), 'base64'),
  databasePath: join(process.env.STATE_DIRECTORY, 'grants.sqlite'),
  oauthClient: () => new OAuth2Client({
    clientId: web.client_id, clientSecret: web.client_secret, redirectUri: callback.href,
  }),
});
const [handle] = app.listeners('request');
const authorized = key => typeof key === 'string' && /^[A-Za-z0-9_-]{43}$/.test(key) &&
  timingSafeEqual(createHash('sha256').update(key).digest(), expected);

const server = createServer({
  key: load('tls-key'), cert: load('tls-chain'), minVersion: 'TLSv1.2',
}, async (req, res) => {
  res.setHeader('Cache-Control', 'no-store');
  res.setHeader('Referrer-Policy', 'no-referrer');
  res.setHeader('Content-Security-Policy', "default-src 'none'; form-action 'self'; frame-ancestors 'none'");
  res.setHeader('X-Content-Type-Options', 'nosniff');
  const reject = status => { res.writeHead(status); res.end(); };
  try {
    const url = new URL(req.url, callback);
    if (url.origin !== callback.origin) return reject(400);
    if (url.pathname === callback.pathname) return handle(req, res);
    if (url.pathname === probe && req.method === 'GET' && authorized(req.headers['x-staging-proof'])) {
      req.headers['x-marketing-operator'] = config.customer.operator;
      return handle(req, res);
    }
    if (url.pathname !== start) return reject(404);
    if (req.method === 'GET') {
      res.setHeader('Referrer-Policy', 'same-origin');
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
      return res.end('<!doctype html><html lang="nl"><meta charset="utf-8"><title>MarketingEngine staging</title><h1>Search Console koppelen</h1><form method="post"><label>Eenmalige testcode <input name="launch" type="password" maxlength="43" autocomplete="off" required></label><button>Verder naar Google</button></form>');
    }
    if (req.method !== 'POST') return reject(405);
    if (req.headers.origin && req.headers.origin !== 'null' && req.headers.origin !== callback.origin) {
      return reject(403);
    }
    if (used || Date.now() > expires) return reject(403);
    let body = '';
    for await (const chunk of req) {
      body += chunk;
      if (body.length > 512) return reject(413);
    }
    const params = new URLSearchParams(body);
    if (used || Date.now() > expires || params.getAll('launch').length !== 1 ||
        !authorized(params.get('launch'))) return reject(403);
    used = true;
    req.headers.origin = callback.origin;
    req.url = start + '?customer=' + encodeURIComponent(config.customer.id);
    req.headers['x-marketing-operator'] = config.customer.operator;
    return handle(req, res);
  } catch {
    return reject(400);
  }
});
server.requestTimeout = 15000;
server.headersTimeout = 10000;
server.listen(18443, '127.0.0.1');
