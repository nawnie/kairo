"""Render the Windows resource figure from the seven per-case benchmark samples."""
import json
import statistics
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "benchmarks" / "resources-windows.json"
CASES = [
    ("python_startup", "Python startup"),
    ("source_lookup", "Source · 9 files"),
    ("checkout_lookup", "Source · 780 files"),
    ("learn_switch", "Learn two-state switch"),
]


def main():
    samples = json.loads(DATA.read_text(encoding="utf-8"))["samples"]
    fig, (time_axis, memory_axis) = plt.subplots(
        1, 2, figsize=(9.8, 3.65), layout="constrained"
    )
    panels = [
        (time_axis, "wall_ms", "Elapsed time (seconds)", 1000, "#3e668c", 2.35),
        (memory_axis, "cli_peak_working_set_mib_observed",
         "CLI peak resident memory (MiB)", 1, "#11635b", 31),
    ]
    for axis, metric, title, divisor, color, xmax in panels:
        for i, (key, _) in enumerate(CASES):
            series = [sample[metric] / divisor for sample in samples[key]]
            median = statistics.median(series)
            axis.hlines(i, min(series), max(series), color=color, linewidth=2)
            axis.scatter([median], [i], color=color, s=48, zorder=3)
            label = f"{median:.3f}" if divisor == 1000 else f"{median:.1f}"
            axis.annotate(label, (median, i), (0, 7), textcoords="offset points",
                          ha="center", fontsize=9)
        axis.set_title(title, loc="left", fontweight="bold", fontsize=12)
        axis.set_ylim(3.45, -0.75)
        axis.set_xlim(0, xmax)
        axis.set_yticks(range(len(CASES)))
        axis.set_yticklabels([label for _, label in CASES] if axis is time_axis else [])
        axis.tick_params(length=0, labelsize=9)
        axis.grid(axis="x", alpha=.17)
        axis.set_axisbelow(True)
        axis.spines[:].set_visible(False)
    fig.suptitle("R24 on one Windows workstation", fontsize=16, fontweight="bold")
    fig.supxlabel("Dot = median   ·   Line = observed range across seven fresh launches",
                  fontsize=10)
    fig.savefig(HERE / "resources-windows.png", dpi=168, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    main()
