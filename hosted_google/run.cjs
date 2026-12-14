const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { createRequire } = require('node:module');

async function main() {
  process.umask(0o077);
  const { googleOAuth } = await import('./oauth.mjs');
  const agent = createRequire('/opt/agent/package.json');
  const { OAuth2Client } = agent('google-auth-library');
  const credential = name => readFileSync(join(process.env.CREDENTIALS_DIRECTORY, name), 'utf8');
  const { client_id, client_secret } = JSON.parse(credential('marketing-google-web')).web;
  if (!client_id || !client_secret) throw new Error('Incomplete web client');
  const config = JSON.parse(readFileSync(process.env.MARKETING_GOOGLE_CONFIG, 'utf8'));
  const server = googleOAuth({
    ...config,
    clientId: client_id,
    key: Buffer.from(credential('marketing-google-storage-key').trim(), 'base64'),
    oauthClient: () => new OAuth2Client({ clientId: client_id, clientSecret: client_secret, redirectUri: config.redirectUri }),
  });
  // Directory ownership and the socket ACL are part of the trusted ingress boundary.
  server.listen(config.socket);
}

main().catch(() => {
  console.error('Hosted Google OAuth configuration failed');
  process.exitCode = 1;
});
