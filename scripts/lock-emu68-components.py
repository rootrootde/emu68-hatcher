#!/usr/bin/env python3
"""Write data/reference/emu68_components.json from the Emu68 component packages, or check it."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/main/python"))

from emu68hatcher.data.emu68_components import (  # noqa: E402
    LOCK_PATH,
    check_components_lock,
    lock_components,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check", action="store_true", help="fail when the lock is stale; no download"
    )
    args = parser.parse_args()
    try:
        if not args.check:
            content = json.dumps(lock_components(), indent=2, sort_keys=True) + "\n"
            LOCK_PATH.write_text(content, encoding="utf-8", newline="\n")
        check_components_lock()
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
