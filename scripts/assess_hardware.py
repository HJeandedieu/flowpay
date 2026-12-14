"""Evaluate manually recorded hardware/client measurements without inventing results."""

import argparse
import json
import sys
from pathlib import Path


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    from common.acceptance import assess_hardware

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source = args.input.resolve(strict=True)
    target = args.output.resolve()
    if source == target or target.exists():
        parser.error("Choose a new output file; source evidence cannot be overwritten.")
    data = json.loads(source.read_text(encoding="utf-8"))
    result = assess_hardware(data)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
    print(
        "Measurements meet all targets."
        if result["accepted"]
        else "Acceptance pending or failed; inspect checks."
    )
    return 0 if result["accepted"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
