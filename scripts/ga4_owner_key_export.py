"""Export only the public P-256 point from a Cloud KMS public-key PEM."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from marketing_engine.ga4_owner_acceptance import public_key_bytes_from_pem
from marketing_engine.core import Blocked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("public_pem", type=Path)
    args = parser.parse_args()
    try:
        raw = public_key_bytes_from_pem(args.public_pem.read_bytes())
    except (OSError, Blocked):
        print("OWNER_PUBLIC_KEY_EXPORT_FAILED", file=sys.stderr)
        return 1
    print(raw.hex())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
