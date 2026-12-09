"""Aggregate simulator JSONL and extract notable games."""
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

COLORS = ["red", "blue", "green", "yellow", "black", "white"]


def main(path):
    rows = [json.loads(line) for line in Path(path).open()]
    if not rows:
        raise SystemExit("No games found")
    report = {"games": len(rows), "by_players": {}, "overall": summarize(rows)}
    for n in sorted({r["players"] for r in rows}):
        report["by_players"][str(n)] = summarize([r for r in rows if r["players"] == n])
    report["highlights"] = highlights(rows)
    report["notable_games"] = notable_games(rows)
    target = Path(path).with_name(Path(path).stem.replace("-games", "-analysis") + ".json")
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(target)


def summarize(rows):
    games = len(rows)
    turns = sum(r["turns"] for r in rows)
    decisive = np.mean([r["decisive"] for r in rows], axis=0) * 100
    targets = np.sum([r["targets"] for r in rows], axis=0)
    payments = np.sum([r["payments"] for r in rows], axis=0)
    slots = np.sum([r["card_slots"] for r in rows], axis=0)
    max_players = max(r["players"] for r in rows)
    seats = []
    for seat in range(max_players):
        relevant = [r for r in rows if r["players"] > seat]
        seats.append(100 * np.mean([
            int(seat in r["winners"]) / len(r["winners"]) for r in relevant
        ]))
    available_purple = sum(r["players"] * r["purple_initial"] for r in rows)
    tie_pct = 100 * np.mean([len(r["winners"]) > 1 for r in rows])
    return {
        "games": games,
        "mean_turns": turns / games,
        "turns_p10_p50_p90": np.percentile([r["turns"] for r in rows], [10, 50, 90]).tolist(),
        "ending_pct": {k: 100 * v / games for k, v in Counter(r["trigger"] for r in rows).items()},
        "color_decisive_pct": dict(zip(COLORS, decisive.tolist())),
        "operation_targets": dict(zip(COLORS, targets.tolist())),
        "payment_counts": dict(zip(COLORS + ["purple"], payments.tolist())),
        "card_slot_pct": (slots / slots.sum() * 100).tolist(),
        "seat_win_pct": seats,
        "last_turn_leader_change_pct": 100 * np.mean([r["last_changed"] for r in rows]),
        "tie_pct": tie_pct,
        "unique_win_pct": 100 - tie_pct,
        "purple_spent_pct": 100 * payments[6] / available_purple if available_purple else 0,
    }


def highlights(rows):
    def margin(r):
        s = sorted(r["scores"])
        return s[-1] - s[-2]
    return {
        "closest_finish": min(rows, key=margin),
        "highest_score": max(rows, key=lambda r: max(r["scores"])),
        "largest_purple_debt_winner": max(rows, key=lambda r: max(r["purple"][i] for i in r["winners"])),
        "most_market_operations": max(rows, key=lambda r: sum(r["targets"])),
        "blue_decisive_high_score": max((r for r in rows if r["decisive"][1]), key=lambda r: max(r["scores"]), default=None),
    }


def notable_games(rows):
    """Return five distinct games selected for different kinds of drama."""
    def margin(r):
        scores = sorted(r["scores"], reverse=True)
        return scores[0] - scores[1]
    candidates = [
        ("超接戦", min(rows, key=margin)),
        ("大逆転", max(rows, key=lambda r: (r["last_changed"], max(r["scores"])) )),
        ("市場大荒れ", max(rows, key=lambda r: sum(r["targets"]))),
        ("青が決め手", max(rows, key=lambda r: (r["decisive"][1], max(r["scores"])) )),
        ("最高得点", max(rows, key=lambda r: max(r["scores"]))),
    ]
    result, used = [], set()
    for reason, row in candidates:
        key = (row["players"], row["seed"])
        if key not in used:
            result.append({"reason": reason, "players": row["players"], "seed": row["seed"], "scores": row["scores"], "turns": row["turns"]})
            used.add(key)
    for row in sorted(rows, key=lambda r: (margin(r), -sum(r["targets"]))):
        key = (row["players"], row["seed"])
        if key not in used and len(result) < 5:
            result.append({"reason": "注目局", "players": row["players"], "seed": row["seed"], "scores": row["scores"], "turns": row["turns"]})
            used.add(key)
    return result[:5]


if __name__ == "__main__":
    main(sys.argv[1])
