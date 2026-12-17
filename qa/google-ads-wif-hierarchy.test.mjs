import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { test } from 'node:test';
import { readConfig, verifyAdsHierarchy } from './google-ads-wif-hierarchy.mjs';

const digest = (text) => createHash('sha256').update(text).digest('hex');
const env = {
  WIF_PROVIDER: 'projects/100001/locations/global/workloadIdentityPools/example-pool/providers/example-provider',
  ADS_SERVICE_ACCOUNT: 'example@example-project.iam.gserviceaccount.com',
  ADS_DEVELOPER_TOKEN: 'synthetic-developer-token',
  ADS_MCC_ID: '1234567890',
  ADS_EXPECTED_CLIENT_IDS: '3234567890,2234567890',
};
const pins = {
  identity: digest(env.ADS_SERVICE_ACCOUNT),
  hierarchy: digest('1234567890:2234567890,3234567890'),
};
const config = readConfig(env, pins);
const token = 'synthetic-access-token';
const one = { customerClient: { id: '2234567890', level: '1' } };
const two = { customerClient: { id: '3234567890', level: '1' } };
const response = (json, status = 200) => async () => ({
  status,
  json: async () => json,
});

test('preflight pins the entire sorted ID set, service account, and valid Google provider path', () => {
  assert.deepEqual(config.clients, ['2234567890', '3234567890']);
  assert.throws(() => readConfig({ ...env, ADS_MCC_ID: '4234567890' }, pins), /hierarchy/);
  assert.throws(() => readConfig({ ...env, ADS_EXPECTED_CLIENT_IDS: '2234567890,2234567890' }, pins), /hierarchy/);
  assert.throws(() => readConfig({ ...env, ADS_EXPECTED_CLIENT_IDS: '2234567890,4234567890' }, pins), /hierarchy/);
  assert.throws(() => readConfig({ ...env, ADS_SERVICE_ACCOUNT: 'different@example.test' }, pins), /account/);
  assert.throws(() => readConfig({ ...env, WIF_PROVIDER: 'https://example.test/' }, pins), /provider/);
  assert.throws(() => readConfig({ ...env, ADS_DEVELOPER_TOKEN: '' }, pins), /developer/);
});

test('one fixed read-only request succeeds only for the exact direct pair, irrespective of order', async () => {
  let calls = 0;
  await verifyAdsHierarchy(config, token, async (url, request) => {
    calls += 1;
    assert.equal(url, 'https://googleads.googleapis.com/v26/customers/1234567890/googleAds:search');
    assert.equal(request.method, 'POST');
    assert.equal(request.redirect, 'error');
    assert.equal(request.headers.authorization, 'Bearer ' + token);
    assert.equal(request.headers['login-customer-id'], '1234567890');
    assert.equal(request.headers['developer-token'], env.ADS_DEVELOPER_TOKEN);
    assert.deepEqual(JSON.parse(request.body), {
      query: 'SELECT customer_client.id, customer_client.level FROM customer_client WHERE customer_client.level = 1',
    });
    return response({ results: [two, one] })();
  });
  assert.equal(calls, 1);
});

test('missing, extra, duplicate, indirect, wrong, or truncated results fail', async () => {
  for (const payload of [
    {},
    { results: [one] },
    { results: [one, two, two] },
    { results: [one, one] },
    { results: [one, { customerClient: { id: '3234567890', level: '2' } }] },
    { results: [one, { customerClient: { id: '4234567890', level: '1' } }] },
    { results: [one, two], nextPageToken: 'next' },
  ]) {
    await assert.rejects(verifyAdsHierarchy(config, token, response(payload)), /Ads/);
  }
});

test('HTTP rejection does not read a private error body or retry', async () => {
  let calls = 0;
  await assert.rejects(verifyAdsHierarchy(config, token, async () => {
    calls += 1;
    return { status: 403, json: () => assert.fail('must not read error body') };
  }), { message: 'Ads read rejected (HTTP 403)' });
  assert.equal(calls, 1);
});

test('invalid token, timeout, and JSON parsing errors fail without exposing upstream errors', async () => {
  await assert.rejects(verifyAdsHierarchy(config, '', () => assert.fail('must not fetch')), /access token/);
  await assert.rejects(verifyAdsHierarchy(config, token, async () => {
    throw Error('synthetic-private-error');
  }), { message: 'Ads request failed or timed out' });
  await assert.rejects(verifyAdsHierarchy(config, token, async () => ({
    status: 200,
    json: async () => { throw Error('synthetic-private-json-error'); },
  })), { message: 'Ads returned invalid JSON' });
});
