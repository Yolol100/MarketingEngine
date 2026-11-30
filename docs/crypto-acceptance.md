# RC10: mandatory pinned crypto acceptance (synthetic only)

The ordinary offline suite remains dependency-free. Each of its four hosted
Windows/Linux CPython 3.11/3.14 jobs also provisions a fresh project-local
virtual environment with exact wheels from official PyPI metadata dated
2026-11-30. The lock is x64 only, normal CPython (not free-threaded); Linux
requires glibc >= 2.34. No source builds, package index lookup, implicit
dependencies, credentials, signing service or provider requests. Pip verifies
the SHA-256 of each wheel; `pip check` checks installed dependency consistency.
The strict runner checks target/venv, exact installed versions and required
approval-test IDs, then fails for any skipped, failed or incomplete test.

Pinned synthetic test packages: cryptography 50.0.2, cffi 2.1.1, pycparser 3.12.
Official metadata URLs are recorded in the lock. These pins do not prove
absence of vulnerabilities or authenticity of a compromised upstream build.
Cryptography 50.0.2 wheels embed OpenSSL 4.0.3 per the upstream changelog;
OpenSSL published subsequent November 2026 advisories affecting 4.0.3.
This environment exercises only synthetic Ed25519 sign/verify and approval
context/replay checks; it is not approved for production or general crypto use.
Review advisory applicability and updated wheels before any runtime release.
No dependency or release gate is silently promoted to production status.

References:
- https://github.com/pyca/cryptography/blob/main/CHANGELOG.rst
- https://github.com/pyca/cryptography/security/advisories
- https://openssl-library.org/news/vulnerabilities-4.0/

For an owner-approved Windows x64 synthetic check, from a fresh reviewed
checkout with CPython 3.11 or 3.14, use a new venv (never reuse a live one):

    python -m venv .venv
    .venv\Scripts\python.exe -m pip --isolated install --disable-pip-version-check --no-cache-dir --no-index --only-binary=:all: --require-hashes --no-deps -r requirements-crypto-x64.lock
    .venv\Scripts\python.exe -m pip check
    .venv\Scripts\python.exe -m scripts.crypto_acceptance

Do not install globally. Keep STOP_ALL_READS.flag and both transport flags
unchanged. The result does not verify an external human approver, actual
account authority, baseline, provider validation or production permission.
