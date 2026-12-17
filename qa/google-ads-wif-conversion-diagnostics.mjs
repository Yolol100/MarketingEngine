import {
  constants, createCipheriv, createHash, createPublicKey, publicEncrypt, randomBytes,
} from 'node:crypto';
import { pathToFileURL } from 'node:url';
import { readConfig } from './google-ads-wif-hierarchy.mjs';

const PROVIDER_PIN = '65044f49692b48745487c80692c0f73e5a9f2e10496018a62f547ff2afd82683';
const EXPECTED_EVENTS = ['thank_you_quote', 'tcr_reservation_success'];
const ADS_ENDPOINT = 'https://googleads.googleapis.com/v26/customers/';
const ACTION_FIELDS = [
  'resource_name', 'status', 'category', 'type', 'primary_for_goal', 'counting_type',
  'include_in_conversions_metric', 'click_through_lookback_window_days',
  'google_analytics_4_settings.event_name', 'google_analytics_4_settings.property_id',
].map((field) => 'conversion_action.' + field).join(', ');

class DiagnosticError extends Error {}

export function preflight(env) {
  const config = readConfig(env);
  const pin = createHash('sha256').update(env.WIF_PROVIDER).digest('hex');
  if (pin !== PROVIDER_PIN) throw new DiagnosticError('unexpected WIF provider');
  const key = env.PROOF_RECIPIENT_SPKI;
  if (!/^[A-Za-z0-9+/]{390,745}={0,2}$/.test(key ?? '')) {
    throw new DiagnosticError('invalid recipient public key');
  }
  let recipient;
  try {
    recipient = createPublicKey({ key: Buffer.from(key, 'base64'), type: 'spki', format: 'der' });
  } catch {
    throw new DiagnosticError('invalid recipient public key');
  }
  if (recipient.asymmetricKeyType !== 'rsa'
    || ![2048, 3072, 4096].includes(recipient.asymmetricKeyDetails.modulusLength)
    || recipient.asymmetricKeyDetails.publicExponent !== 65537n) {
    throw new DiagnosticError('unsupported recipient public key');
  }
  return { config, recipient };
}

export function reportWindow(now, timeZone) {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone, day: '2-digit', month: '2-digit', year: 'numeric',
  }).formatToParts(now);
  const lookup = (name) => parts.find(({ type }) => type === name).value;
  const currentDay = Date.UTC(+lookup('year'), +lookup('month') - 1, +lookup('day'));
  const iso = (days) => new Date(currentDay - days * 86_400_000).toISOString().slice(0, 10);
  return { start: iso(30), end: iso(1), timeZone };
}

async function search(fetchImpl, token, manager, client, query) {
  let response;
  try {
    response = await fetchImpl(ADS_ENDPOINT + client + '/googleAds:search', {
      method: 'POST',
      redirect: 'error',
      signal: AbortSignal.timeout(20_000),
      headers: {
        authorization: 'Bearer ' + token,
        'login-customer-id': manager,
        'content-type': 'application/json',
      },
      body: JSON.stringify({ query }),
    });
  } catch {
    throw new DiagnosticError('Ads read failed or timed out');
  }
  if (!response.ok) {
    let payload;
    try { payload = await response.json(); } catch { /* no public response content */ }
    const code = payload?.error?.status;
    const codes = payload?.error?.details?.flatMap?.(
      (detail) => Array.isArray(detail?.errors)
        ? detail.errors.flatMap((error) => Object.values(error?.errorCode ?? {}))
        : [],
    ) ?? [];
    const safeCodes = [...new Set([code, ...codes].filter(
      (value) => typeof value === 'string' && /^[A-Z][A-Z0-9_]{2,63}$/.test(value),
    ))].slice(0, 4);
    throw new DiagnosticError('Ads read rejected (HTTP ' + response.status
      + (safeCodes.length ? '; ' + safeCodes.join(', ') : '') + ')');
  }
  let payload;
  try { payload = await response.json(); } catch { throw new DiagnosticError('invalid Ads JSON'); }
  const rows = payload?.results ?? [];
  if (!payload || !Array.isArray(rows) || payload.nextPageToken) {
    throw new DiagnosticError('invalid or incomplete Ads result');
  }
  return rows;
}

const enumValue = (value) => (typeof value === 'string' && /^[A-Z][A-Z0-9_]{2,59}$/.test(value)
  ? value : null);
const bool = (value) => typeof value === 'boolean' ? value : null;
const metric = (value) => (typeof value === 'number' && Number.isFinite(value) ? value : null);

async function diagnoseOne({ read, manager, client, event, now }) {
  const customer = await read('account', 'SELECT customer.time_zone FROM customer LIMIT 2');
  const timeZone = customer?.[0]?.customer?.timeZone;
  if (customer.length !== 1 || typeof timeZone !== 'string') {
    throw new DiagnosticError('unexpected account time zone result');
  }
  const window = reportWindow(now, timeZone);
  const rows = await read('actions', 'SELECT ' + ACTION_FIELDS + ' FROM conversion_action '
    + "WHERE conversion_action.google_analytics_4_settings.event_name = '" + event + "' "
    + 'AND conversion_action.status != REMOVED LIMIT 9');
  if (rows.length > 8) throw new DiagnosticError('too many matching conversion actions');
  const resources = new Map();
  for (const { conversionAction: action } of rows) {
    const resource = action?.resourceName;
    const match = /^customers\/([0-9]{10})\/conversionActions\/[1-9][0-9]{0,18}$/.exec(resource ?? '');
    if (!match || ![manager, client].includes(match[1]) || resources.has(resource)
        || action.googleAnalytics4Settings?.eventName !== event) {
      throw new DiagnosticError('unexpected conversion action result');
    }
    resources.set(resource, {
      propertyId: /^[1-9]\d{0,15}$/.test(action.googleAnalytics4Settings?.propertyId ?? '')
        ? String(action.googleAnalytics4Settings.propertyId) : null,
      status: enumValue(action.status),
      category: enumValue(action.category),
      type: enumValue(action.type),
      primary: bool(action.primaryForGoal),
      includedInConversions: bool(action.includeInConversionsMetric),
      counting: enumValue(action.countingType),
      clickWindowDays: Number.isInteger(action.clickThroughLookbackWindowDays)
        ? action.clickThroughLookbackWindowDays : null,
      days: [],
    });
  }
  if (resources.size === 0) return { client, event, window, actions: [] };

  const targetClause = [...resources.keys()].map((resource) => "'" + resource + "'").join(', ');
  const metrics = await read('by-conversion-date', 'SELECT segments.date, segments.conversion_action, '
    + 'metrics.conversions_by_conversion_date, metrics.all_conversions_by_conversion_date FROM customer '
    + "WHERE segments.date BETWEEN '" + window.start + "' AND '" + window.end + "' "
    + 'AND segments.conversion_action IN (' + targetClause + ')');
  const seen = new Set();
  for (const { segments, metrics: values } of metrics) {
    const action = resources.get(segments?.conversionAction);
    const date = segments?.date;
    const rowKey = segments?.conversionAction + ' ' + date;
    if (!action || typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)
      || date < window.start || date > window.end || seen.has(rowKey)) {
      throw new DiagnosticError('unexpected conversion date result');
    }
    seen.add(rowKey);
    const conversions = values?.conversionsByConversionDate ?? 0;
    const all = values?.allConversionsByConversionDate ?? 0;
    if (metric(conversions) === null || metric(all) === null) {
      throw new DiagnosticError('unexpected conversion metric');
    }
    action.days.push({ date, conversions, all });
  }
  return { client, event, window, actions: [...resources.values()] };
}

export async function diagnose(config, token, { fetchImpl = fetch, now = new Date() } = {}) {
  if (!token || !/^[\x21-\x7e]+$/.test(token)) throw new DiagnosticError('missing or invalid token');
  return Promise.all(config.clients.map(async (client, index) => {
    const event = EXPECTED_EVENTS[index];
    let step = 'preflight';
    try {
      return await diagnoseOne({
        manager: config.manager, client, event, now,
        read: async (label, query) => {
          step = label;
          return search(fetchImpl, token, config.manager, client, query);
        },
      });
    } catch (error) {
      return { client, event, step, error: error instanceof DiagnosticError
        ? error.message : 'unexpected diagnostics error' };
    }
  }));
}

export function seal(records, recipient) {
  const key = randomBytes(32);
  const nonce = randomBytes(12);
  const cipher = createCipheriv('aes-256-gcm', key, nonce);
  const ciphertext = Buffer.concat([cipher.update(JSON.stringify(records), 'utf8'), cipher.final()]);
  const wrapped = publicEncrypt({
    key: recipient, padding: constants.RSA_PKCS1_OAEP_PADDING, oaepHash: 'sha256',
  }, key);
  return [wrapped, nonce, cipher.getAuthTag(), ciphertext].map((part) => part.toString('base64')).join('.');
}

async function main() {
  const mode = process.argv[2];
  if (!['--preflight', '--live'].includes(mode) || process.argv.length !== 3) {
    throw new DiagnosticError('invalid invocation');
  }
  const { config, recipient } = preflight(process.env);
  if (mode === '--preflight') {
    console.log('PASS: pinned staging scope and recipient public key; no requests sent.');
    return;
  }
  const records = await diagnose(config, process.env.ADS_ACCESS_TOKEN);
  console.log('ADS_DIAGNOSTICS_SEALED_V1=' + seal(records, recipient));
  if (records.some((record) => record.error)) {
    console.error('FAIL: diagnosis incomplete; details are in the encrypted report.');
    process.exitCode = 1;
  } else {
    console.log('PASS: read-only diagnostics completed; aggregates are encrypted.');
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch(() => {
    console.error('FAIL: diagnostics preflight or runtime could not complete.');
    process.exitCode = 1;
  });
}
