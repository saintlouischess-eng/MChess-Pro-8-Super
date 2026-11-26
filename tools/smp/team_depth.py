"""Pair working builds by position, thread count and time budget; record completed root depth."""
import argparse
import hashlib
import json
import time
from contextlib import ExitStack
from pathlib import Path

import chess
from qualify import DIAG, PipeEngine, configure, parse


def search(engine, board, command):
    engine.send("ucinewgame")
    engine.send("setoption name Seed value 109")
    engine.send("isready")
    engine.until("readyok", 30)
    engine.position(board)
    start = time.perf_counter()
    engine.send("go " + command)
    lines = engine.until("bestmove", 180)
    wall = time.perf_counter() - start
    move = parse(lines, board)
    depth = next(int(l.split()[-1]) for l in lines if l.startswith("info string completed_root_depth "))
    adopted = next((int(l.split()[-1]) for l in lines if l.startswith("info string adopted_full_iterations ")), 0)
    team = next(DIAG.fullmatch(l) for l in lines if DIAG.fullmatch(l))
    info = next(l.split() for l in reversed(lines) if l.startswith("info depth ") and " score " in l and " pv " in l)
    return {"completed": depth, "reported": int(info[info.index("depth")+1]), "wall": round(wall, 4),
            "score": info[info.index("score")+1:info.index("nodes")], "nodes": int(info[info.index("nodes")+1]),
            "move": move.uci(), "workers": int(team[1]), "hash_bytes": int(team[4]), "adopted": adopted}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("reference", type=Path)
    ap.add_argument("candidate", type=Path)
    ap.add_argument("positions", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--threads", type=int, nargs="+", default=[32])
    ap.add_argument("--ms", type=int, default=3000)
    ap.add_argument("--depth", type=int, default=0)
    ap.add_argument("--repeats", type=int, default=2)
    ap.add_argument("--take", type=int)
    ap.add_argument("--game-times", action="store_true", help="Use the recorded time in field 4 of each position")
    args = ap.parse_args()
    paths = {"R3": args.reference.resolve(), "candidate": args.candidate.resolve()}
    cases = json.loads(args.positions.read_text())[:args.take]
    command = f"depth {args.depth}" if args.depth else f"movetime {args.ms}"
    data = {"sha256": {k: hashlib.sha256(p.read_bytes()).hexdigest() for k,p in paths.items()},
            "cases": cases, "hash_mib": 1024, "command": "recorded move times" if args.game_times else command, "pairs": []}
    for threads in args.threads:
        with ExitStack() as stack:
            engines = {k: stack.enter_context(PipeEngine(p, hash_mb=1024)) for k,p in paths.items()}
            for engine in engines.values():
                configure(engine, threads, 1024)
                engine.send("setoption name OwnBook value false")
            for repeat in range(args.repeats):
                for i in (range(len(cases)) if repeat % 2 == 0 else reversed(range(len(cases)))):
                    game, ply, fen = cases[i][:3]
                    ms = cases[i][3] if args.game_times else args.ms
                    run_command = f"movetime {ms}" if args.game_times else command
                    board = chess.Board(fen)
                    assert board.is_valid()
                    pair = {"threads": threads, "trial": repeat+1, "game": game, "ply": ply, "command": run_command}
                    for label in (list(paths) if (i + repeat) % 2 == 0 else reversed(paths)):
                        res = search(engines[label], board, run_command)
                        assert res["workers"] == threads and res["hash_bytes"] == 1024**3, (pair, label, res)
                        if args.depth:
                            assert res["completed"] == args.depth, (pair, label, res)
                        else:
                            assert abs(res["wall"]*1000 - ms) <= max(150, ms*.05), (pair, label, res)
                        pair[label] = res
                    data["pairs"].append(pair)
                    tmp = args.output.with_suffix(".partial")
                    tmp.write_text(json.dumps(data, indent=2))
                    tmp.replace(args.output)
        sub = [p for p in data["pairs"] if p["threads"] == threads]
        print(threads, "mean completed depth",
              {k: round(sum(p[k]["completed"] for p in sub)/len(sub), 3) for k in paths},
              "adopted",sum(p["candidate"]["adopted"] for p in sub),flush=True)


if __name__ == "__main__":
    main()
