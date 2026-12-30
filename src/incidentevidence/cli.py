"""Local JSON-in, JSON-out CLI."""
import argparse
import json
import sys
from pathlib import Path

from .core import MAX_BYTES, RegisterError, loads_register


def main(argv=None):
    parser = argparse.ArgumentParser(description="Review a local incident evidence register.")
    parser.add_argument("register", metavar="FILE", help="UTF-8 JSON file, or - for stdin")
    parser.add_argument("--require-supported", action="store_true",
                        help="exit 1 for an empty register or any claim not marked supported")
    args = parser.parse_args(argv)
    try:
        if args.register == "-":
            data = sys.stdin.buffer.read(MAX_BYTES + 1)
        else:
            with Path(args.register).open("rb") as stream:
                data = stream.read(MAX_BYTES + 1)
        report = loads_register(data)
    except OSError:
        print("incident-evidence: input could not be read", file=sys.stderr)
        return 2
    except RegisterError as exc:
        print(f"incident-evidence: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    if args.require_supported and (not report["claims"] or
                                    report["counts"]["supported"] != report["claim_count"]):
        return 1
    return 0
