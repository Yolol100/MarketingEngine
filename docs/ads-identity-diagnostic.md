# Ads identity diagnostic (offline candidate)

Separate from the existing owner connectivity diagnostic and twelve-operation
audit plan. No network implementation, credentials, scopes, account changes or
transport release are introduced.

The planned first call uses GoogleAdsService.Search with a fixed metadata query
for one exact advertiser account. It selects customer ID, resource name, test
account, manager and status. No reports, campaign metrics or user details.
The response must contain exactly one matching enabled non-manager customer
with an explicit expected account type. Missing fields and pagination block.

Before a real one-shot test, independently confirm the exact customer, direct
effective READ_ONLY identity, Cloud access level (Test for test accounts;
Explorer or higher for production), supported API version, reviewed execution
adapter and owner consent. A declaration is not proof. An administrator
invitation or broad adwords OAuth scope is not read-only authorization.
No manager-header fallback or change to STOP_ALL_READS.flag. All provider
checks remain NOT_RUN. A supplied response may be synthetic or fabricated;
matching payloads do not prove Google access or independent QA.

Official references reviewed 2026-11-26:
- https://developers.google.com/google-ads/api/docs/api-policy/access-levels
- https://developers.google.com/google-ads/api/docs/oauth/access-model
- https://developers.google.com/google-ads/api/reference/rpc/v26/GoogleAdsService/Search?transport=rest
- https://developers.google.com/google-ads/api/fields/v26/customer

Run the existing offline regression suite:
    python -m unittest discover -s tests -q

Only synthetic fixtures and generic code belong in the public repository.
