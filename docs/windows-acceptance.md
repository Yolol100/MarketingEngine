# RC13: owner-operated synthetic Windows acceptance

Use a fresh, reviewed code-only checkout on Windows x64 CPython 3.11 under a
non-elevated user. The new runner combines previously separate checks into one
sanitized status receipt. It does not fetch code, create users or directories,
install software, register a scheduler, change permissions or call Google.
The tests and fresh synthetic browser use temporary files as usual. Use a
trusted checkout, PATH, Python interpreter and local account; this runner is
not an isolated or tamper-proof security boundary.

## Owner preparation (separate explicit actions)

Check the exact commit to be tested against main. Use a fresh project-local
venv. The pinned wheels are for synthetic acceptance only, including the
known OpenSSL limitation in [crypto-acceptance.md](crypto-acceptance.md).
These pip commands download the exact hashed wheels, not Google account data.
Never install globally or use an operational environment:

    python -m venv .venv
    .venv\Scripts\python.exe -m pip --isolated install --disable-pip-version-check --no-cache-dir --no-index --only-binary=:all: --require-hashes --no-deps -r requirements-crypto-x64.lock -r requirements-browser-win-py311.lock
    .venv\Scripts\python.exe -m pip check

Use installed Chrome; no browser binaries are installed by the runner.
Audit the current-user profile using the existing script (no Prepare flag):

    powershell -NoProfile -File .\scripts\windows-current-profile.ps1

If it is NOT_PREPARED, the owner may separately choose the create-only
synthetic profile preparation documented in [owner-setup.md](owner-setup.md).
Do not overwrite an existing profile or remove its stop marker. The runner
accepts only the existing script's exact synthetic configuration, not a real
customer profile.

## Run

Pass the full, independently reviewed 40-character commit SHA:

    .venv\Scripts\python.exe -m scripts.windows_acceptance --expected-commit <sha>

Checks: non-elevated Windows x64 CPython 3.11 venv, disabled transports, clean
checkout and exact HEAD before and after, pinned dependencies, current-profile
root ACL and synthetic config/stop marker, full regression suite (all five
non-elevated ACL and seven approval tests mandatory), 31 synthetic Chrome
checks, and read-only watchdog. Only the elevated-only ACL test and a locally
unavailable symlink fixture can be skipped. Other skips block acceptance.
The receipt reports statuses, counts and the code SHA, not paths, account IDs,
raw diagnostics or credentials. On exit 2, inspect the named blocked step
locally; do not reset audit state or relax the stop gates to obtain a pass.

Even exit 0 proves only this current-user synthetic workflow. The separately
isolated identity, effective ACLs on operational files, external approver,
real provider permissions, OS egress, alert delivery, scheduler heartbeat and
production acceptance are NOT_RUN or BLOCKED. No independent security review
is claimed. Actual monitoring requires a separately authorized and tested
scheduler and alert receiver; the existing watchdog remains one-shot.
