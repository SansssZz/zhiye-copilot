import json
from pathlib import Path

from experiments.warehouse import transform

if __name__ == "__main__":
    rows = [
        {
            "seq": i + 1,
            "mode": "auto" if i % 2 else "dual",
            "outcome": "insufficient" if i % 5 == 0 else "ok",
            "cached": 0,
            "elapsed_ms": i % 500,
            "calls": 1,
            "tokens": 10,
            "created_at": f"2026-12-{1 + i % 3:02} 02:00:00",
        }
        for i in range(10000)
    ]
    report = transform(
        [
            *rows,
            rows[2],
            dict(rows[3], tokens=-1),
            dict(rows[4], created_at="bad"),
            dict(rows[5], cached=1),
        ]
    )
    assert (
        report["input"],
        report["count"],
        report["duplicates"],
        report["invalid"],
        report["refusals"],
        report["tokens"],
    ) == (10004, 10000, 1, 3, 2000, 100000)
    print(report)
    Path("versions/v8-results.json").write_text(json.dumps(report, indent=2))
