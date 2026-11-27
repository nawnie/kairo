from __future__ import annotations

import json
from pathlib import Path


def main():
    path = Path(__file__).resolve().parents[1] / "verification" / "R_NOISY_PARTIAL_AUDIT.json"
    report = json.loads(path.read_text())
    rows = report["rows"]
    assert len(rows) == 42
    assert report["reload_exact"] and report["resource_receipts"]
    assert all(row["r1_reservoir_mae"] == row["r1_reload_mae"] for row in rows)
    assert all(report["summaries"][condition]["r1_beats_fixed"] == 7
               for condition in report["conditions"])
    print(json.dumps({"audit": "R-noisy-partial-observation", "rows": len(rows),
                      "all_conditions_r1_beats_fixed": True,
                      "reload_exact": report["reload_exact"],
                      "resource_receipts": report["resource_receipts"]}, sort_keys=True))


if __name__ == "__main__":
    main()
