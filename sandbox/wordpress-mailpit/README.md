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

## Browser replay acceptance

An additional offline browser run used the original Elementor Pro 4.4.3 browser bundle and read-only HTML snapshots of two forms. Chromium ran inside the disposable pod. It did not have network access; document and JavaScript requests were served from the snapshots, and each form's real AJAX POST was intercepted and forwarded only to the lab WordPress adapter.

- The browser received the same nested success-envelope shape that Elementor's client expects. Return both the success message and the nested data object; a missing nested object can stop the native success handlers before the data-layer push.
- For each of the two forms: one saved row, two local mails, one event after storage, no extra event on replay, and zero events on opening or refreshing the thank-you page. Exactly two rows and four local mails across both form cases.
- Real items tested: Elementor's JavaScript/AJAX request, WordPress, MariaDB, Mailpit, the Chromium runtime, and the existing client-side data-layer handler. The Elementor Pro **PHP** handler and actual Google receipt were not tested; the server-side Elementor handoff was simulated locally. Do not treat this result as permission to change a live GTM trigger.
- The included smoke-test command does not run this extended browser scenario. To extend it for another project, fetch only public HTML and approved same-origin JavaScript, run Chromium without external network access, route its AJAX request to a disposable local handler, verify the native success event, and compare storage, mail and event counts. Do not commit customer snapshots, premium code, or credentials.

## Sources

- [WordPress testing handbook: Email testing with Mailpit](https://make.wordpress.org/test/handbook/get-setup-for-testing/email-testing/)
- [Mailpit installation and container images](https://mailpit.axllent.org/docs/install/docker/)
- [Podman pod network modes](https://docs.podman.io/en/latest/markdown/podman-pod-create.1.html)
- [Playwright network interception](https://playwright.dev/docs/network)
