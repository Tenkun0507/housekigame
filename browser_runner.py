"""Small bridge used by Pyodide in the GitHub Pages version."""
import json
from analyze import summarize, highlights
from simulate import simulate_batch


def run_batch(config_json, players, start, count):
    config = json.loads(config_json)
    return json.dumps(simulate_batch((config, int(players), int(start), int(count))), separators=(",", ":"))


def build_report(rows_json):
    rows = json.loads(rows_json)
    report = {"games": len(rows), "by_players": {}, "overall": summarize(rows)}
    for players in sorted({row["players"] for row in rows}):
        report["by_players"][str(players)] = summarize([row for row in rows if row["players"] == players])
    report["highlights"] = highlights(rows)
    return json.dumps(report, ensure_ascii=False, separators=(",", ":"))
