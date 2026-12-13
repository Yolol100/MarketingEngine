"""Offline fixed-report plan census; never requests credentials or contacts Google."""
import json
from collections import Counter
from datetime import datetime, timezone
from marketing_engine import core, report_plans, report_collect, transport
from marketing_engine.ads_report_plans import ADS_REPORTS

STATUSES = frozenset({'LIVE_PASS','OFFLINE_PASS','SIMULATED_PASS','EMPTY_UNCONFIRMED',
                      'BLOCKED_AUTH','BLOCKED_PERMISSION','FAILED','NOT_RUN','NOT_APPLICABLE'})
FIXTURE = {'clients': {'example': {'ads_customer_id': '0000000000', 'ga4_property_id': '0',
    'gtm_container_path': 'accounts/0/containers/0', 'gsc_property': 'sc-domain:example.com',
    'public_origin': 'https://example.com'}}, 'live_reads_enabled': False}


def census():
    results = []
    ops = {op for op in set(core.OPERATIONS) | set(report_plans.REPORTS)
           if op.split('.')[0] in {'ads','ga4','gsc','gtm'}}
    for op in sorted(ops):
        try:
            if op in report_plans.REPORTS:
                dated = (ADS_REPORTS[op][3] if op in ADS_REPORTS else
                         op in report_plans.GA4 or op in report_plans.GSC)
                builder = report_plans.report_plan
            else:
                dated = core.OPERATIONS[op][2]
                builder = core.build_plan
            start, end = ('2026-01-01','2026-01-02') if dated else (None,None)
            plan = builder(FIXTURE,'example',op,start,end)
            if plan.client != 'example' or plan.operation != op or plan.provider != op.split('.')[0]:
                raise ValueError('PLAN_SCOPE_MISMATCH')
            if builder is report_plans.report_plan:
                report_collect.verify_base(plan)
            status, reason = 'OFFLINE_PASS', 'FIXED_PLAN_VALIDATED'
        except Exception:
            status, reason = 'FAILED', 'OFFLINE_PLAN_FAILED'
        results.append({'operation':op,'status':status,'reason':reason,'live_status':'NOT_RUN'})
    return {'mode':'OFFLINE_ONLY','observed_at':datetime.now(timezone.utc).isoformat(),
            'real_transport_released':transport.REAL_TRANSPORT_RELEASED,
            'counts':dict(Counter(r['status'] for r in results)), 'results':results}


if __name__ == '__main__':
    result = census()
    print(json.dumps(result,sort_keys=True))
    raise SystemExit(1 if result['counts'].get('FAILED') else 0)
