# Zero-cost action additions (offline candidate)

Additive candidate pinned to a8f27fd3482eee07608c06a0c118c12fe9704d2f and matrix Git blob 4220df9aaa6e47fb1435c33d029771771901ab73.
The contract adds 40 explicit action records; three local URL builders, 37 blocked external candidates. It does not replace the 269 requirements or the existing method matrix. Some records refine existing routes and are not new unique requirements.

## Run offline

```sh
python -B -m unittest discover -s tests -p test_zero_cost_additions.py -v
python -B -m marketing_engine.zero_cost_additions registry
python -B -m marketing_engine.zero_cost_additions audit contracts/marketing-method-matrix.v1.json
python -B -m marketing_engine.zero_cost_additions classify workspace.mcp.gmail.create_draft
python -B -m marketing_engine.zero_cost_additions utm https://example.com/ --source newsletter --medium email --campaign winter-2026
python -B -m marketing_engine.zero_cost_additions maps-search 'Public museum'
python -B -m marketing_engine.zero_cost_additions maps-directions 'Public museum' --origin 'Public station' --travelmode walking
```

Only approved public destinations and non-sensitive inputs. The URL parser rejects malformed host labels, ambiguous numeric IP spellings, invalid percent escapes, encoded controls and obvious credential parameters in the query or fragment. Registry metadata is validated fail-closed. These checks are not a DNS or exhaustive secret-detection mechanism. URL builders construct strings and never navigate; hostname syntax is not a DNS or trust check. The classifier grants no provider permission. The audit refuses a different matrix Git blob; CRLF-to-LF normalization is accepted only if the normalized bytes match the original reviewed Git blob exactly. The matrix read is size bounded.

## Release gates

- Preserve the current private working tree and verified local installation. Reconcile separately; do not overwrite current work or the installed cache. The source integration uses the newer tested master-register commit ff57aed4ed6c9882c9a0d842aadd5eaf03cb1075, preserving its recorded-data handoff and unchanged pinned matrix.
- Keep STOP_ALL_READS.flag active and live_reads_enabled=false. No changes to the existing catalog, plugin, transport or runtime authorization.
- No Cloud Billing, Scaled Tier, paid or unknown-cost fallback, ad spend, BigQuery, KMS/HSM or paid Maps routes. The Standard Tier 5,000-request ceiling is not proof of project-specific quota.
- For each external action verify exact supported method, target identity, role, least scope, billing status, quota, cost, privacy, approval, tests, readback and rollback before provider release. People API, Developer Knowledge MCP, Trends Alpha and Forms watches require separate cost and entitlement checks.
- No customer data, credentials or private runtime receipts in Git. Integration tests and actual provider acceptance are separate from the candidate's offline tests.

Sources: the contract records per-action official reference URLs. docs/base-matrix-audit.json records the public committed matrix's static coverage only.

## Review boundary

The Standard Tier documentation covers Gmail, Drive, Docs, Sheets, Slides, Calendar, Chat and Tasks only. Other products and Preview tool availability are separate gates. The source review date records group-level public documentation only; it is not provider authorization, project quota evidence, or exact-method acceptance. Slides and Forms REST APIs have documented no-additional-cost pricing; Forms watches may involve separate Pub/Sub costs. No automatic quota upgrades. See https://developers.google.com/workspace/guides/quota-usage-tiers and https://developers.google.com/workspace/forms/api/limits.
