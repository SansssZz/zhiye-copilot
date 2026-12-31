"""Compare complete matching diagnostic runs without merging different populations."""

import argparse
import json
from pathlib import Path


def compare(before, after):
    for key in ("suite", "mode", "embedding", "sha256", "clock", "generation", "tools"):
        if before[key] != after[key]:
            raise ValueError(f"Different {key} in reports")

    def outcomes(report):
        labels = {row["id"]: row["result"] for row in report["cases"]}
        if len(labels) != len(report["cases"]):
            raise ValueError("Duplicate task ID")
        return labels

    old = outcomes(before)
    new = outcomes(after)
    if old.keys() != new.keys():
        raise ValueError(
            "Different task IDs. Never substitute a partial retest for a complete run."
        )
    return [(key, old[key], new[key]) for key in sorted(old) if old[key] != new[key]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    changes = compare(
        *(json.loads(p.read_text(encoding="utf-8")) for p in (args.before, args.after))
    )
    for item, prior, current in changes:
        print(f"{item}  {prior} → {current}")
    print(f"变动 {len(changes)} 项")
    return int(any(now != "pass" for _, _, now in changes))


if __name__ == "__main__":
    raise SystemExit(main())
