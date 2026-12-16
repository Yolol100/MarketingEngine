# Private-at-runtime WordPress and Mailpit lab

This generic Linux/amd64 Podman smoke test complements the existing [MarketingEngine API sandbox](../README.md). Keep reusable code in Git; run services inside a disposable VPS/CI pod. A PC can be used for optional browser inspection. No ChatGPT plugin, tunnel, site publication, production credentials, or Google account is required.

## Run

From the repository root on a Podman host, cache the three official images deliberately (the launcher never makes registry or provider requests):

```sh
podman pull docker.io/library/wordpress@sha256:5514072bf6fadd563e98959724880fbc0afb99455a8644e878d373aabf7706d5
podman pull docker.io/library/mariadb@sha256:725f7c42fe4297b8000f64d24234a0cab701e65865eee61e46ed7a503b726811
podman pull docker.io/axllent/mailpit@sha256:1f1a10999bb1ff72519f4d2693b1e08d878dd90f3beeb6abb5ecf1889f960721
bash sandbox/wordpress-mailpit/run.sh
```

The runner uses a uniquely named pod with **network none**, no published ports, throwaway volumes, random local credentials and only synthetic `.invalid` recipients. The three services communicate over the pod's own loopback. WordPress is non-indexable, external WordPress HTTP is disabled, and Mailpit is not configured to relay. Cleanup is scoped to these resources and runs on success or failure. Do not mount production directories, backups, customer records, or real credentials, and do not add public port mappings.

## Acceptance and limits

- WordPress is actually installed in a disposable MariaDB database. One synthetic storage operation is read back and a duplicate using the same key is rejected.
- Both native `wp_mail()` calls are accepted locally, and the Mailpit API confirms exactly the expected two messages. There is no external mail or production/Google traffic.
- The pod has only its loopback interface and is removed along with its volumes. Images may remain cached for reuse.
- This is an infrastructure smoke test, not an Elementor form submission, browser conversion test, Google account acceptance test, or proof of Google Ads attribution.
- Next integration: use an authorized local copy of the required plugin/version and a sanitized form export; no client submissions. Playwright inside the same isolated pod should verify validation failure, one real local save, two local messages, one storage-confirmed event, and no duplicates. To test actual GA4 receipt, use a separately authorized test property and container; don't open this offline runner to production or alter the existing API sandbox.

## Sources

- [WordPress testing handbook: Email testing with Mailpit](https://make.wordpress.org/test/handbook/get-setup-for-testing/email-testing/)
- [Mailpit installation and container images](https://mailpit.axllent.org/docs/install/docker/)
- [Podman pod network modes](https://docs.podman.io/en/latest/markdown/podman-pod-create.1.html)
- [Playwright network interception](https://playwright.dev/docs/network)
