"""Paired depth and time tests on saved positions from the 3m+2s Rebel match."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median

import chess
import psutil
from qualify import PipeEngine, configure, measure


# Game number, plies after the assigned opening, and the resulting position.
CASES = [
    (1, 0, "rnbq1rk1/1p2ppbp/p2p1np1/8/P2NP3/2N5/1PP1BPPP/R1BQ1RK1 w - - 4 9"),
    (2, 14, "2r2rk1/1p1qppb1/pBnp1np1/P6p/4PP2/1NN2b1P/1PP3P1/R2Q1RK1 w - - 0 16"),
    (3, 28, "2rr4/p3kpp1/1q3n1p/2ppN3/8/P3P3/1P1Q1PPP/2RR2K1 w - - 12 23"),
    (4, 50, "5k2/5p2/1p2b2p/3r1p2/1RnP1N1P/4P3/5PP1/6K1 w - - 0 34"),
    (5, 0, "r1bqk1nr/ppp2pbp/2n3p1/8/2N1p3/3P1NP1/PP2PPBP/R1BQK2R w KQkq - 0 8"),
    (6, 22, "r4r1k/p1p2pbp/qnQ1bNp1/8/8/4N1P1/PP3P1P/R1BR2K1 w - - 6 19"),
    (7, 36, "2r5/p3kp1p/4p1p1/pPn5/2P2P2/R7/P4PBP/3rK3 w - - 0 27"),
    (8, 54, "3r2k1/R1R2p2/p3pn1p/1b2N1p1/1P1rP1P1/P2BK2P/8/8 w - - 2 36"),
]

BLACK_CASES = [
    (2, 9, "2rq1rk1/1p1bppb1/p1np1np1/P6p/4PP2/1NN1BB2/1PP3PP/R2Q1RK1 b - - 0 13"),
    (3, 21, "2r2k1r/p4pp1/2q2n1p/2pp4/8/P1Q1PN2/1P3PPP/2RR2K1 b - - 5 19"),
    (4, 41, "r7/5pk1/1p2b2p/n2p1p2/3P1N1P/4P3/4BPP1/R5K1 b - - 3 29"),
    (6, 57, "4r1k1/p2n1p1p/2b3p1/8/2P5/4NqP1/P1Q2PNP/2R3K1 b - - 6 36"),
    (9, 12, "r4rk1/1bqn1ppp/pp2pn2/2p5/P1BPPb2/BPN2N2/2Q2PPP/3RR1K1 b - - 2 14"),
    (10, 24, "r1b2rk1/1p3pp1/p3p2p/P7/1RP1P3/5N2/5PPP/3R2K1 b - - 1 20"),
    (11, 32, "r5k1/1b1nqppp/p2b4/4p3/Pp2n3/1P2P2P/1BQNBPP1/2NR2K1 b - - 5 24"),
    (12, 44, "6k1/1N3p1p/p3p3/B3b1p1/8/6PK/P1rR3P/8 b - - 1 30"),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--baseline-threads", type=int, default=8)
    parser.add_argument("--black", action="store_true")
    parser.add_argument("--include-single", action="store_true")
    parser.add_argument("--positions", type=Path, help="JSON list of [game, ply after opening, FEN] records")
    args = parser.parse_args()
    variants = [("baseline", args.baseline.resolve(), args.baseline_threads),
                ("candidate", args.candidate.resolve(), 8)]
    if args.include_single:
        variants.append(("single", args.candidate.resolve(), 1))
    evidence = {"hash_mib": 1024, "builds": {
        name: {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "threads": threads}
        for name, path, threads in variants}, "pairs": []}
    cases = json.loads(args.positions.read_text(encoding="utf-8")) if args.positions else (BLACK_CASES if args.black else CASES)
    for k in range(args.repeats):
        for idx, (game, ply, fen) in enumerate(cases):
            board = chess.Board(fen)
            assert board.is_valid()
            pair = {"game": game, "ply_after_book": ply, "fen": fen, "trial": k + 1}
            first = (idx + k) % len(variants)
            for name, path, threads in variants[first:] + variants[:first]:
                with PipeEngine(path, hash_mb=1024) as engine:
                    psutil.Process(engine.proc.pid).nice(psutil.IDLE_PRIORITY_CLASS)
                    configure(engine, threads, 1024)
                    engine.send("setoption name Seed value 109")
                    engine.send("setoption name OwnBook value false")
                    for label, command in (("fixed", "depth 9"), ("timed", "movetime 3000")):
                        engine.send("ucinewgame")
                        engine.send("isready")
                        engine.until("readyok", 15)
                        sample = measure(engine, board, command, timeout=90)
                        assert sample["active"] == threads and sample["hash_bytes"] == 1024**3
                        if label == "fixed":
                            assert sample["depth"] == 9, sample
                        pair.setdefault(name, {})[label] = sample
            evidence["pairs"].append(pair)
            args.output.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
            print(game, k + 1, [(pair[n]["fixed"]["time"], pair[n]["timed"]["depth"])
                                for n, _, _ in variants], flush=True)
    pairs = evidence["pairs"]
    print("Median paired time ratio", median(p["candidate"]["fixed"]["wall"] /
        p["baseline"]["fixed"]["wall"] for p in pairs))


if __name__ == "__main__":
    main()
