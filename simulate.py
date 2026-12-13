"""Config-driven Gem Market simulator.

Usage: python simulate.py configs/condition_e.json [--games 100]
"""
import argparse
import inspect
import itertools
import json
import random
from pathlib import Path

import numpy as np

import market as gm

COLORS = ["red", "blue", "green", "yellow", "black", "white"]
LETTER_ORDER = "RBGYKW"
BASE_POLICIES = dict(gm.POLICIES)


def bonus_function(config):
    white = config["bonuses"]["white_set"]
    rainbow = config["bonuses"]["rainbow_set"]
    indexes = [COLORS.index(c) for c in rainbow["colors"]]

    def bonus_value(h, build=0.0):
        h = np.asarray(h)
        w = h[..., 5]
        counts = h[..., indexes]
        sets = counts.min(axis=-1)
        exact = white["points"] * (w // white["size"]) + rainbow["points"] * sets
        if not build:
            return exact
        white_partial = (white["points"] / white["size"]) * (w % white["size"])
        rainbow_partial = (rainbow["points"] / len(indexes)) * (counts > sets[..., None]).sum(axis=-1)
        return exact + build * (white_partial + rainbow_partial)
    return bonus_value


def configure_market(config):
    gm.setup("far1", "40")
    gm.TRACKS = np.array([config["tracks"][c] for c in COLORS], dtype=int) + int(config.get("base_points", 0))
    if gm.TRACKS.shape[1] % 2 != 1:
        raise ValueError("Every track must have the same odd number of positions")
    gm.FUT = np.zeros_like(gm.TRACKS, dtype=float)
    gm.VOL = np.zeros_like(gm.TRACKS, dtype=float)
    for c in range(6):
        for p in range(gm.TRACKS.shape[1]):
            lo, hi = max(0, p - 2), min(gm.TRACKS.shape[1], p + 3)
            nearby = gm.TRACKS[c, lo:hi]
            gm.FUT[c, p] = .55 * nearby.mean() + .45 * nearby.max()
            gm.VOL[c, p] = np.std(nearby)

    cards = config["cards"]
    if cards.get("preset") != "ver19_40":
        built = []
        for spec in cards["specs"]:
            gems = np.array([spec["gems"].count(c) for c in LETTER_ORDER])
            built.extend([(gems, int(spec.get("dice", 0)), int(spec.get("wild", 0)))] * int(spec.get("count", 1)))
        gm.CARDS = built

    gm.bonus_value = bonus_function(config)
    gm.TIE_WIN_VALUE = float(config.get("ai", {}).get("tie_win_value", 0.05))
    rival_floor = float(config.get("ai", {}).get("rival_weight_floor", 0.9))
    gm.POLICIES = {
        name: (traits[0], max(traits[1], rival_floor), *traits[2:])
        for name, traits in BASE_POLICIES.items()
    }


def operation_arrays(config):
    op = config["market_operation"]
    target_ids = [COLORS.index(c) for c in op["targets"]]
    singles = []
    for target in target_ids:
        for payment in range(6):
            spaces = op["same_color_spaces"] if target == payment else op["different_color_spaces"]
            singles.extend([(target, payment, -spaces), (target, payment, spaces)])
        spaces = config["purple"]["move_spaces"]
        singles.extend([(target, 6, -spaces), (target, 6, spaces)])
    operations = [(x,) for x in singles]
    if op["max_colors_per_action"] >= 2:
        operations += [(a, b) for a, b in itertools.combinations(singles, 2) if a[0] != b[0]]
    costs = np.zeros((len(operations), 6), int)
    purple = np.zeros(len(operations), int)
    moves = np.zeros((len(operations), 6), int)
    for i, operation in enumerate(operations):
        for target, payment, delta in operation:
            moves[i, target] = delta
            if payment == 6:
                purple[i] += 1
            else:
                costs[i, payment] += 1
    return operations, costs, purple, moves


def configurable_play(config):
    source = inspect.getsource(gm.play)
    source = source.replace("adaptive_players=0):", "adaptive_players=0, penalty=0, initial=0):")
    source = source.replace("history=[]; trigger_state=None", "history=[]; trigger_state=None; purple=np.full(n,initial,int); spent=[]")
    source = source.replace(
        "newpos=np.clip(pos+MOVE,0,end)\n        valid=(COST<=current).all(axis=1)&((~TARGS)|(newpos!=pos)).all(axis=1)",
        "newpos=np.clip(pos+PMOVE,0,end)\n        valid=(PCOST<=current).all(axis=1)&(PUR<=purple[player])&((~PTARGS)|(newpos!=pos)).all(axis=1)",
    )
    source = source.replace("current-COST[idx]", "current-PCOST[idx]")
    source = source.replace("scores+=op_bias", "scores+=(-penalty)*PUR[idx]\n            scores+=op_bias")
    source = source.replace(
        "cost=COST[best_op]; op_details=[list(x) for x in OPS[best_op]]",
        "cost=PCOST[best_op]; purple[player]-=PUR[best_op]; spent.extend([(turn+1,player)]*PUR[best_op]); op_details=[list(x) for x in POPS[best_op]]",
    )
    source = source.replace("targets+=TARGS[best_op]", "targets+=PTARGS[best_op]")
    source = source.replace("cost.sum()==2", "cost.sum()+PUR[best_op]==2")
    source = source.replace("hands@TRACKS[np.arange(6),pos]+bonus_value(hands)", "hands@TRACKS[np.arange(6),pos]+bonus_value(hands)+penalty*purple")
    source = source.replace("hands@finalval+bonus_value(hands)", "hands@finalval+bonus_value(hands)+penalty*purple")
    source = source.replace("rivals @ now_prices + bonus_value(rivals)", "rivals @ now_prices + bonus_value(rivals)+penalty*purple")
    source = source.replace("current @ now_prices + before_exact - top_estimate", "current @ now_prices + before_exact + penalty*purple[player] - top_estimate")
    source = source.replace("return dict(adaptive_seats", "return dict(purple=purple,spent=spent,adaptive_seats")

    operations, costs, purple_costs, moves = operation_arrays(config)
    namespace = gm.__dict__.copy()
    namespace.update(
        PCOST=costs, PUR=purple_costs, PMOVE=moves, PTARGS=moves != 0,
        POPS=operations, PSINGLE=np.array([len(x) == 1 for x in operations]),
    )
    source = source.replace("valid &= SINGLE_MASK", "valid &= PSINGLE")
    exec(source, namespace)
    return namespace["play"]


def simulate_batch(args):
    config, n, start, count = args
    configure_market(config)
    play = configurable_play(config)
    supply = np.array(config["supply_by_players"][str(n)], int)
    rows = []
    for index in range(start, start + count):
        seed = int(config["seed"]) + 100000 * n + index
        result = play(
            random.Random(seed), n=n, supply=supply,
            bonus=tuple(config["dice_bonus_first_two"]),
            acq_end=config["ending"]["cards_per_player"] * n,
            empty_end=config["ending"]["empty_market_colors"],
            order=config["ai"]["order"], adaptive_players=n,
            penalty=config["purple"]["points_each"], initial=config["purple"]["initial"],
            two=config["market_operation"]["max_colors_per_action"] >= 2, trace=True,
        )
        hands = np.asarray(result["final_hands"])
        prices = np.asarray(result["final_val"])
        purple = np.asarray(result["purple"])
        scores = hands @ prices + gm.bonus_value(hands) + config["purple"]["points_each"] * purple
        winners = set(np.flatnonzero(scores == scores.max()))
        decisive = []
        for color in range(6):
            altered = hands.copy()
            altered[:, color] = 0
            alternative = altered @ prices + gm.bonus_value(altered) + config["purple"]["points_each"] * purple
            decisive.append(bool(set(np.flatnonzero(alternative == alternative.max())) != winners))

        targets = np.zeros(6, int)
        payments = np.zeros(7, int)
        for turn in result["history"]:
            for target, payment, _ in turn["operation"] or []:
                targets[target] += 1
                payments[payment] += 1
        row = {
            "players": n, "seed": seed, "turns": result["turns"],
            "purple_initial": config["purple"]["initial"],
            "trigger": result["trigger"], "scores": scores.tolist(),
            "winners": [int(x) for x in sorted(winners)], "hands": hands.tolist(),
            "purple": purple.tolist(), "prices": prices.tolist(),
            "decisive": decisive, "targets": targets.tolist(),
            "payments": payments.tolist(), "card_slots": result["picks"].tolist(),
            "last_changed": bool(result["last_changed"]),
        }
        if config.get("_include_history"):
            row["history"] = result["history"]
        rows.append(row)
    return rows


def main():
    # Multiprocessing is available in desktop Python, but intentionally absent
    # from Pyodide. Import it only for the command-line runner so the browser
    # can reuse the exact same simulation engine.
    from concurrent.futures import ProcessPoolExecutor

    parser = argparse.ArgumentParser()
    parser.add_argument("config")
    parser.add_argument("--games", type=int, help="Override games per player count")
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text())
    if args.games is not None:
        config["games_per_player_count"] = args.games
    out = Path("results") / f"{config['name']}-games.jsonl"
    out.parent.mkdir(exist_ok=True)
    games = config["games_per_player_count"]
    jobs = [(config, n, start, min(100, games - start)) for n in config["players"] for start in range(0, games, 100)]
    with ProcessPoolExecutor(max_workers=config["workers"]) as pool, out.open("w") as handle:
        for batch in pool.map(simulate_batch, jobs):
            for row in batch:
                handle.write(json.dumps(row, separators=(",", ":")) + "\n")
    print(out)


if __name__ == "__main__":
    main()
