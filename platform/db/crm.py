"""Convert a pre-authorized minimal CRM event to a parameterized PostgreSQL call."""
import datetime
import hmac
import re


def arguments(client, event, secret):
    if not isinstance(secret, bytes) or len(secret) < 32:
        raise ValueError('HMAC_KEY_REQUIRED')
    if not re.fullmatch('[a-z][a-z0-9_-]{0,39}', client) or event.get('client') != client:
        raise ValueError('CLIENT_MISMATCH')
    if set(event) != {'client', 'event_id', 'kind', 'campaign_id', 'occurred_at', 'value_cents'}:
        raise ValueError('FIELD_MISMATCH')
    if event['kind'] not in ('lead', 'form', 'call', 'whatsapp', 'order', 'booking'):
        raise ValueError('INVALID_KIND')
    if not re.fullmatch('[A-Za-z0-9_:-]{1,120}', event['event_id']):
        raise ValueError('INVALID_EVENT_ID')
    campaign = event['campaign_id']
    if campaign is not None and not re.fullmatch('[0-9]{1,24}', campaign):
        raise ValueError('INVALID_CAMPAIGN')
    stamp = datetime.datetime.fromisoformat(event['occurred_at'])
    if stamp.utcoffset() is None:
        raise ValueError('TIMEZONE_REQUIRED')
    amount = event['value_cents']
    if amount is not None and (type(amount) is not int or not 0 <= amount < 2**63):
        raise ValueError('INVALID_AMOUNT')
    key = hmac.digest(secret, (client + '\0' + event['event_id']).encode(), 'sha256').hex()
    return client, key, event['kind'], campaign, stamp, amount


def ingest(connection, client, event, secret):
    params = arguments(client, event, secret)
    with connection.cursor() as cursor:
        cursor.execute('SELECT me.record_event(%s,%s,%s,%s,%s,%s)', params)
        return cursor.fetchone()[0]
