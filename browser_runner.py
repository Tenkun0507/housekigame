"""Small bridge used by Pyodide in the GitHub Pages version."""
import json
from analyze import summarize, highlights, notable_games
from simulate import simulate_batch


def run_batch(config_json, players, start, count):
    config = json.loads(config_json)
    return json.dumps(simulate_batch((config, int(players), int(start), int(count))), separators=(",", ":"))


def run_seed(config_json, players, seed):
    config = json.loads(config_json)
    players, seed = int(players), int(seed)
    index = seed - int(config["seed"]) - 100000 * players
    if index < 0:
        raise ValueError("この設定から作られたシード値ではありません")
    config["_include_history"] = True
    rows = simulate_batch((config, players, index, 1))
    return json.dumps(rows[0], ensure_ascii=False, separators=(",", ":"), default=lambda x: x.item() if hasattr(x, "item") else x.tolist())


def build_report(rows_json):
    rows = json.loads(rows_json)
    report = {"games": len(rows), "by_players": {}, "overall": summarize(rows)}
    for players in sorted({row["players"] for row in rows}):
        report["by_players"][str(players)] = summarize([row for row in rows if row["players"] == players])
    report["highlights"] = highlights(rows)
    report["notable_games"] = notable_games(rows)
    return json.dumps(report, ensure_ascii=False, separators=(",", ":"))
