# Hosted Google authorization for MarketingEngine

The existing combined image includes this optional entry point at
`/opt/marketing/hosted_google/run.cjs`. The normal MCP command is unchanged.
Run the optional entry point as the isolated runtime user and supply its
configuration path as `MARKETING_GOOGLE_CONFIG`:

```json
{
  "redirectUri": "https://marketing.example.test/oauth/google/callback",
  "socket": "/run/marketing-google/http.sock",
  "databasePath": "/var/lib/marketing-google/grants.sqlite",
  "customers": [
    {
      "id": "customer-a",
      "operator": "verified-ingress-subject",
      "subject": "verified-google-subject",
      "property": "sc-domain:customer.example.test"
    }
  ]
}
```

The example contains placeholders. Register the exact HTTPS callback URL
only after verifying it through the actual staging ingress. Bind the verified
Google subject and the approved property in trusted deployment configuration
before beginning consent. The web-client JSON and a base64-encoded 32-byte
encryption key arrive via the existing service credential mechanism
(`CREDENTIALS_DIRECTORY/marketing-google-web` and
`CREDENTIALS_DIRECTORY/marketing-google-storage-key`). Maintain runtime-only
access to the state directory and restrict the socket to the runtime and the
trusted ingress. Preserve the encryption key alongside protected backups.

At the staging ingress, follow the existing NovaCloud OAuth proxy pattern
for the exact callback path: HTTPS, no request logging with the callback
query, and no upstream retries. Forward the browser cookie. For the start
and probe routes, replace any external `X-Marketing-Operator` with the
subject from the verified operator session. Strip that header for callback
and result requests. Only expose the callback and result without operator
authentication. The same-origin UI submits a POST to
`/oauth/google/start?customer=customer-a`. After consent, the authenticated
probe uses GET `/oauth/google/search-console?customer=customer-a&property=sc-domain%3Acustomer.example.test`.

The probe performs one Search Console sites.get on the exact configured
property. The only requested scopes are `openid` for identity and
`webmasters.readonly` for property access. A different operator, Google
subject or property is rejected. The OAuth grants are separate from the
desktop credential files. No other service profile is reachable through
this entry point.

Run the focused offline regression with `node qa/hosted_google.mjs` in the
existing isolated image. The provider responses in that test are synthetic.
