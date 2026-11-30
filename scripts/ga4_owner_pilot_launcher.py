"""Dedicated Windows 3.14 offline owner-pilot preflight; no OAuth or stop removal."""
import json
import re
import sys
from pathlib import Path

if (sys.platform != "win32" or sys.version_info[:3] != (3, 14, 10)
        or not sys.flags.isolated or not sys.flags.no_site or not sys.flags.dont_write_bytecode
        or sys.argv[1:] != ["--check"]):
    raise SystemExit("OWNER_PILOT_EXACT_LAUNCHER_REQUIRED")
root = Path(__file__).absolute().parents[1]
base = Path(sys.base_prefix).absolute()
site = Path(sys.executable).absolute().parent.parent / "Lib" / "site-packages"
if sys.path != [str(base / "python314.zip"), str(base / "DLLs"), str(base / "Lib"), str(base)]:
    raise SystemExit("OWNER_PILOT_IMPORT_PATH_INVALID")
sys.path.extend([str(root), str(site)])
from marketing_engine import ga4_owner_pilot
from marketing_engine.core import Blocked
try:
    print(json.dumps(ga4_owner_pilot.prepare(), sort_keys=True))
except Blocked as exc:
    print(json.dumps({"status": str(exc) if re.fullmatch(r"[A-Z0-9_]{1,100}", str(exc)) else "OWNER_PILOT_BLOCKED"}))
    raise SystemExit(2)
except Exception:
    print('{"status":"OWNER_PILOT_BLOCKED"}')
    raise SystemExit(2)
