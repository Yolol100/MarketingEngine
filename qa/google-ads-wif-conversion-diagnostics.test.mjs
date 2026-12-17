import { test } from 'node:test';
import assert from 'node:assert/strict';
import { constants, createDecipheriv, generateKeyPairSync, privateDecrypt } from 'node:crypto';
import { diagnose, reportWindow, seal } from './google-ads-wif-conversion-diagnostics.mjs';

const manager = '9000000000';
const clients = ['1000000001', '1000000002'];
const now = new Date('2026-12-17T23:30:00Z');
const eventFor = (index) => ['thank_you_quote', 'tcr_reservation_success'][index];
const config = { manager, clients };
const resource = (client) => 'customers/' + client + '/conversionActions/1001';
const good = (body) => new Response(JSON.stringify(body));

function responseFactory({ foreign = false, empty = false, reject = false, paginate = false } = {}) {
  const calls = [];
  const fetchImpl = async (url, options) => {
    assert.equal(options.method, 'POST');
    assert.equal(options.headers['login-customer-id'], manager);
    assert.equal(options.headers.authorization, 'Bearer demo-test-token');
    assert.equal(options.redirect, 'error');
    const match = /^https:\/\/googleads\.googleapis\.com\/v26\/customers\/(100000000[12])\/googleAds:search$/.exec(url);
    assert.ok(match);
    const client = match[1];
    const event = eventFor(clients.indexOf(client));
    const { query } = JSON.parse(options.body);
    calls.push([client, query]);
    if (query.startsWith('SELECT customer.time_zone')) {
      return good({ results: [{ customer: { timeZone: 'Europe/Amsterdam' } }] });
    }
    if (query.includes(' FROM conversion_action ')) {
      assert.ok(query.endsWith("event_name = '" + event + "' AND conversion_action.status != REMOVED LIMIT 9"));
      if (reject && client === clients[0]) {
        return new Response(JSON.stringify({ error: {
          status: 'PERMISSION_DENIED',
          message: 'private information',
          details: [{ errors: [{ errorCode: { authorizationError: 'USER_PERMISSION_DENIED' } }] }],
        } }), { status: 403 });
      }
      if (empty) return good({});
      return good({ results: [{ conversionAction: {
        resourceName: resource(foreign ? '9111111111' : client), status: 'ENABLED',
        type: 'GOOGLE_ANALYTICS_4_CUSTOM', primaryForGoal: true, countingType: 'ONE_PER_CLICK',
        googleAnalytics4Settings: { eventName: event, propertyId: '888888888' },
      } }] });
    }
    assert.ok(query.includes('FROM customer WHERE segments.date BETWEEN'));
    assert.ok(query.includes("BETWEEN '2026-11-18' AND '2026-12-17'"));
    assert.ok(query.endsWith("IN ('" + resource(client) + "')"));
    return good({
      nextPageToken: paginate ? 'another-page' : undefined,
      results: [{ segments: { conversionAction: resource(client), date: '2026-12-10' },
        metrics: { conversionsByConversionDate: 0.5, allConversionsByConversionDate: 1 } }],
    });
  };
  return { fetchImpl, calls };
}

test('window uses the account-local current date and excludes partial today', () => {
  assert.deepEqual(reportWindow(now, 'Europe/Amsterdam'), {
    start: '2026-11-18', end: '2026-12-17', timeZone: 'Europe/Amsterdam',
  });
  assert.equal(reportWindow(now, 'UTC').end, '2026-12-16');
});

test('only two approved clients are read and only the two expected events are queried', async () => {
  const { fetchImpl, calls } = responseFactory();
  const rows = await diagnose(config, 'demo-test-token', { now, fetchImpl });
  assert.equal(calls.length, 6);
  assert.deepEqual(rows.map((row) => row.event), ['thank_you_quote', 'tcr_reservation_success']);
  assert.deepEqual(rows[0].actions[0].days, [{ date: '2026-12-10', conversions: 0.5, all: 1 }]);
  assert.equal(rows[1].actions[0].primary, true);
  assert.equal(rows[0].actions[0].resourceName, undefined);
});

test('no matching action is distinct from an action with zero conversions', async () => {
  const { fetchImpl, calls } = responseFactory({ empty: true });
  const rows = await diagnose(config, 'demo-test-token', { now, fetchImpl });
  assert.equal(calls.length, 4);
  assert.deepEqual(rows.map((row) => row.actions), [[], []]);
});

test('a resource outside the exact manager/client and extra pages fail closed', async () => {
  const foreign = responseFactory({ foreign: true });
  const result = await diagnose(config, 'demo-test-token', { now, fetchImpl: foreign.fetchImpl });
  assert.equal(foreign.calls.length, 4);
  assert.ok(result.every((row) => row.step === 'actions' && row.error));
  const paged = responseFactory({ paginate: true });
  const incomplete = await diagnose(config, 'demo-test-token', { now, fetchImpl: paged.fetchImpl });
  assert.ok(incomplete.every((row) => row.step === 'by-conversion-date' && row.error));
});

test('only status and error enums are returned and failure of one client cannot hide the other', async () => {
  const { fetchImpl } = responseFactory({ reject: true });
  const rows = await diagnose(config, 'demo-test-token', { now, fetchImpl });
  assert.equal(rows[0].error, 'Ads read rejected (HTTP 403; PERMISSION_DENIED, USER_PERMISSION_DENIED)');
  assert.ok(rows[1].actions.length === 1);
  assert.ok(!JSON.stringify(rows).includes('private information'));
});

test('report is readable only with the matching one-use private key', () => {
  const { publicKey, privateKey } = generateKeyPairSync('rsa', { modulusLength: 2048 });
  const data = [{ client: clients[0], event: 'thank_you_quote', all: 2 }];
  const encoded = seal(data, publicKey);
  const [wrapped, nonce, tag, ciphertext] = encoded.split('.').map((part) => Buffer.from(part, 'base64'));
  const key = privateDecrypt({
    key: privateKey, padding: constants.RSA_PKCS1_OAEP_PADDING, oaepHash: 'sha256',
  }, wrapped);
  const decipher = createDecipheriv('aes-256-gcm', key, nonce);
  decipher.setAuthTag(tag);
  assert.ok(!encoded.includes('thank_you_quote'));
  assert.deepEqual(JSON.parse(Buffer.concat([decipher.update(ciphertext), decipher.final()])), data);
});
