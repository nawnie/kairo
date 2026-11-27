"""Render the README evaluation figure from the published audit records.

From the repository root: uv run --with matplotlib docs/figures/plot_evaluations.py
Matplotlib is needed only to regenerate the figure.
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

HERE = Path(__file__).resolve().parent
RECEIPTS = HERE.parents[1] / "verification"


def read(round_id):
    return json.loads((RECEIPTS / f"{round_id}_AUDIT.json").read_text(encoding="utf-8-sig"))


def outcomes(rows, exact):
    return sum(row[exact] for row in rows), len(rows), sum(row["queries"] for row in rows)


def main():
    sqlite = read("R41")["lanes"]
    results = []
    for label in ("r40_depth1", "r40_depth2"):
        tasks = [task for policy in sqlite[label].values() for task in policy["tasks"]]
        results.append(outcomes(tasks, "final_equivalent"))
    for round_id in ("R45", "R48"):
        results.append(outcomes(read(round_id)["tasks"], "exact"))

    labels = ["SQLite · depth 1", "SQLite · depth 2",
              "JSON · depth 1", "JSON · adaptive 1 → 2"]
    fig, (left, right) = plt.subplots(1, 2, figsize=(9.8, 3.45), layout="constrained",
                                      gridspec_kw={"width_ratios": [1, 1.15]})
    for axis in (left, right):
        axis.set_ylim(3.55, -0.65)
        axis.set_yticks(range(4))
        axis.grid(axis="x", alpha=.17)
        axis.set_axisbelow(True)
        axis.tick_params(axis="both", length=0, labelsize=9)
        axis.spines[:].set_visible(False)
        axis.axhline(1.5, color="#c8d2db", linewidth=.8)
    left.set_yticklabels(labels)
    right.set_yticklabels([])
    left.set_title("Exact learned models", loc="left", fontweight="bold")
    right.set_title("Total learner queries", loc="left", fontweight="bold")
    left.set_xlim(0, 125)
    left.set_xticks([0, 50, 100], labels=["0%", "50%", "100%"])
    right.set_xlim(0, 30500)
    right.set_xticks([0, 10000, 20000])
    right.xaxis.set_major_formatter(FuncFormatter(lambda x, _: f"{x:,.0f}"))
    for i, (exact, total, queries) in enumerate(results):
        pct = 100 * exact / total
        left.barh(i, pct, height=.46, color="#11635b")
        left.text(pct + 2, i, f"{exact}/{total}", va="center", fontsize=9)
        right.barh(i, queries, height=.46, color="#3e668c")
        right.text(queries + 400, i, f"{queries:,}", va="center", fontsize=9)
    fig.suptitle("Deeper probes recovered the missing program states",
                 fontsize=16, fontweight="bold")
    fig.savefig(HERE / "evaluation-depth.png", dpi=168, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    main()
