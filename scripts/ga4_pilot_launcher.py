"""Run only using the independently verified absolute Python 3.11 venv path.

The reviewer must verify interpreter, this file and source snapshot BEFORE
starting Python. In-process checks cannot protect against a compromised
interpreter or malicious processes running as the same Windows identity.
"""
import sys
from pathlib import Path

if (sys.platform != "win32" or not sys.flags.isolated or not sys.flags.no_site
        or not sys.flags.dont_write_bytecode):
    raise SystemExit("GA4_EXACT_LAUNCHER_REQUIRED")
root = Path(__file__).absolute().parents[1]
base = Path(sys.base_prefix).absolute()
site = Path(sys.executable).absolute().parent.parent / "Lib" / "site-packages"
expected = [str(base / "python311.zip"), str(base / "DLLs"), str(base / "Lib"), str(base)]
if sys.path != expected:
    raise SystemExit("GA4_UNEXPECTED_IMPORT_PATH")
# Do not execute .pth files or ambient sitecustomize/usercustomize.
sys.path.extend([str(root), str(site)])

from marketing_engine.current_profile_ga4 import main

if __name__ == "__main__":
    sys.exit(main())
