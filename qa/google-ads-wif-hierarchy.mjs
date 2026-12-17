import { createHash } from 'node:crypto';
import { pathToFileURL } from 'node:url';

// Pin the approved service account and exact hierarchy without exposing customer
// identifiers in this public repository or accepting arbitrary dispatch values.
const STAGING_IDENTITY = '5d61aea7d38735e01847571ba288f20f009d2cb0963d65e24ca2a96a5089882b';
const STAGING_HIERARCHY = 'ec4bc8013a2d4362e676bea4fd279a6bb45b558ca640cd10714aff0849c92945';
const CUSTOMER_ID = /^\d{10}$/;
const PROVIDER_PATH = /^projects\/[1-9]\d*\/locations\/global\/workloadIdentityPools\/[a-z][a-z0-9-]{2,30}[a-z0-9]\/providers\/[a-z][a-z0-9-]{2,30}[a-z0-9]$/;
const API_ENDPOINT = 'https://googleads.googleapis.com/v26/customers/';
const GAQL = 'SELECT customer_client.id, customer_client.level '
  + 'FROM customer_client WHERE customer_client.level = 1';

class ProbeFailure extends Error {}
const digest = (value) => createHash('sha256').update(value).digest('hex');

export function readConfig(env, pins = {
  identity: STAGING_IDENTITY,
  hierarchy: STAGING_HIERARCHY,
}) {
  const {
    WIF_PROVIDER: provider,
    ADS_SERVICE_ACCOUNT: identity,
    ADS_DEVELOPER_TOKEN: developerToken,
    ADS_MCC_ID: manager,
    ADS_EXPECTED_CLIENT_IDS: expectedIds,
  } = env;
  const clients = (expectedIds ?? '').split(',').sort();

  if (!PROVIDER_PATH.test(provider ?? '')) throw new ProbeFailure('invalid provider path');
  if (!identity || digest(identity) !== pins.identity) throw new ProbeFailure('unexpected service account');
  if (!developerToken || !/^[\x21-\x7e]+$/.test(developerToken)) {
    throw new ProbeFailure('missing or invalid developer token');
  }
  if (!CUSTOMER_ID.test(manager ?? '') || clients.length !== 2
      || clients.some((id) => !CUSTOMER_ID.test(id) || id === manager)
      || new Set(clients).size !== 2
      || digest([manager, clients.join(',')].join(':')) !== pins.hierarchy) {
    throw new ProbeFailure('unexpected hierarchy configuration');
  }
  return { manager, clients, developerToken };
}

export async function verifyAdsHierarchy(config, accessToken, fetchImpl = fetch) {
  if (!accessToken || !/^[\x21-\x7e]+$/.test(accessToken)) {
    throw new ProbeFailure('missing or invalid access token');
  }

  // Search uses POST for a fixed read query; no mutation endpoints are reachable.
  let response;
  try {
    response = await fetchImpl(API_ENDPOINT + config.manager + '/googleAds:search', {
      method: 'POST',
      redirect: 'error',
      signal: AbortSignal.timeout(20_000),
      headers: {
        authorization: 'Bearer ' + accessToken,
        'developer-token': config.developerToken,
        'login-customer-id': config.manager,
        'content-type': 'application/json',
      },
      body: JSON.stringify({ query: GAQL }),
    });
  } catch {
    throw new ProbeFailure('Ads request failed or timed out');
  }

  if (response.status !== 200) {
    // Never log Google response bodies, headers, OAuth tokens or account details.
    const status = Number.isInteger(response.status) && response.status >= 100
      && response.status <= 599 ? response.status : 'unknown';
    throw new ProbeFailure('Ads read rejected (HTTP ' + status + ')');
  }

  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new ProbeFailure('Ads returned invalid JSON');
  }

  const rows = payload?.results;
  if (!Array.isArray(rows) || rows.length !== 2
      || (payload.nextPageToken !== undefined && payload.nextPageToken !== '')) {
    throw new ProbeFailure('Ads did not return exactly two direct clients in one page');
  }

  const observed = rows.map(({ customerClient } = {}) => {
    if (!customerClient || ![1, '1'].includes(customerClient.level)
        || typeof customerClient.id !== 'string' || !CUSTOMER_ID.test(customerClient.id)) {
      throw new ProbeFailure('Ads returned an invalid or non-direct client');
    }
    return customerClient.id;
  }).sort();

  if (!config.clients.every((id, index) => id === observed[index])) {
    throw new ProbeFailure('Ads direct clients do not match the approved pair');
  }
}

async function main() {
  const mode = process.argv[2];
  if (!['--preflight', '--live'].includes(mode) || process.argv.length !== 3) {
    throw new ProbeFailure('invalid invocation');
  }

  const config = readConfig(process.env);
  if (mode === '--preflight') {
    console.log('PASS: staging configuration matches pinned values; no request sent.');
  } else {
    await verifyAdsHierarchy(config, process.env.ADS_ACCESS_TOKEN);
    console.log('PASS: the MCC has exactly the two approved direct client accounts.');
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((error) => {
    console.error('FAIL: ' + (error instanceof ProbeFailure ? error.message : 'unexpected probe error'));
    process.exitCode = 1;
  });
}
