"""Compare two or more analysis JSON files as a compact Markdown table."""
import json
import sys
from pathlib import Path


def fmt(value):
    return f"{value:.2f}"


def main(paths):
    reports = [(Path(path).stem.replace("-analysis", ""), json.loads(Path(path).read_text())) for path in paths]
    colors = ["red", "blue", "green", "yellow", "black", "white"]
    lines = [
        "| rule | games | turns | purple spent % | last-turn flip % | " + " | ".join(f"{c} decisive %" for c in colors) + " |",
        "|---|---:|---:|---:|---:|" + "---:|" * len(colors),
    ]
    for name, report in reports:
        data = report["overall"]
        cells = [name, str(report["games"]), fmt(data["mean_turns"]), fmt(data["purple_spent_pct"]), fmt(data["last_turn_leader_change_pct"])]
        cells += [fmt(data["color_decisive_pct"][color]) for color in colors]
        lines.append("| " + " | ".join(cells) + " |")
    target = Path("results/comparison.md")
    target.parent.mkdir(exist_ok=True)
    target.write_text("\n".join(lines) + "\n")
    print(target)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit("Usage: python compare.py ANALYSIS.json ANALYSIS.json [MORE...] ")
    main(sys.argv[1:])
