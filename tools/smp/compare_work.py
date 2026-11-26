"""Compare binaries on identical single-thread search trees on one available CPU."""
import argparse
import hashlib
import json
import time
from contextlib import ExitStack
from pathlib import Path
from statistics import median

import chess
from compare_depth import CASES, BLACK_CASES
from qualify import PipeEngine, parse


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("builds", type=Path, nargs="+", help="Reference binary first")
    parser.add_argument("--core", type=int, required=True)
    args = parser.parse_args()
    cases = CASES[::2] + BLACK_CASES[1::2]
    paths = [p.resolve() for p in args.builds]
    evidence = {"builds": [{"path": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                           for p in paths], "nodes_requested": 2000000, "trials": []}
    # Keep initialization costs outside the timed searches. Reuse each binary to
    # the same extent and alternate which goes first on the second pass.
    with ExitStack() as stack:
        engines = [stack.enter_context(PipeEngine(p, core=args.core, hash_mb=1024)) for p in paths]
        for engine in engines:
            engine.send("setoption name OwnBook value false")
            engine.send("setoption name Seed value 109")
        for trial in range(2):
            for i, (_, _, fen) in enumerate(cases):
                board = chess.Board(fen)
                order = list(range(len(engines)))
                start = i % len(engines)
                order = order[start:] + order[:start]
                if trial:
                    order.reverse()
                samples = [None] * len(engines)
                for j in order:
                    engine = engines[j]
                    engine.send("ucinewgame")
                    engine.send("isready")
                    engine.until("readyok", 15)
                    engine.position(board)
                    started = time.perf_counter()
                    engine.send("go nodes 2000000")
                    lines = engine.until("bestmove", 30)
                    wall = time.perf_counter() - started
                    move = parse(lines, board)
                    info = next(line.split() for line in reversed(lines)
                                if line.startswith("info depth") and " score " in line and " pv " in line)
                    values = {k: int(info[info.index(k) + 1]) for k in ("depth", "nodes", "seldepth", "time", "nps")}
                    values.update(move=move.uci(), score=info[info.index("score") + 1:info.index("nodes")],
                                  pv=info[info.index("pv") + 1:], wall=wall)
                    samples[j] = values
                for k in ("depth", "seldepth", "nodes", "score", "pv", "move"):
                    assert all(x[k] == samples[0][k] for x in samples), (fen, k, samples)
                evidence["trials"].append({"fen": fen, "samples": samples})
                args.output.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
            print("Pass", trial + 1, "median wall-time ratios",
                  [round(median(t["samples"][j]["wall"] / t["samples"][0]["wall"]
                                for t in evidence["trials"]), 3) for j in range(len(paths))], flush=True)


if __name__ == "__main__":
    main()
