"""Check both Win64 builds against the original and a complete annotated match."""
import argparse
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path

import chess
import chess.pgn
from parity import PipeEngine, positions, result
from qualify import MID, configure, measure, parse


def fixed_depth(engine, board):
    engine.send("ucinewgame")
    engine.send("setoption name Seed value 109")
    engine.send("setoption name OwnBook value false")
    engine.position(board)
    engine.send("go depth 8")
    lines = engine.until("bestmove", 120)
    parse(lines, board)
    info = next(l.split() for l in reversed(lines) if l.startswith("info depth ")
                and " score " in l and " pv " in l)
    return {"move": lines[-1], "depth": int(info[info.index("depth")+1]),
            "score": info[info.index("score")+1:info.index("nodes")],
            "nodes": int(info[info.index("nodes")+1]), "pv": info[info.index("pv")+1:]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("original", "generic", "zen4", "pgn", "output"):
        parser.add_argument(option, type=Path)
    args = parser.parse_args()
    paths = [args.original, args.generic, args.zen4]
    with args.pgn.open(encoding="utf-8") as f:
        games = list(iter(lambda: chess.pgn.read_game(f), None))
    assert len(games) == 100 and not any(g.errors for g in games)
    samples = []
    with ExitStack() as stack:
        engines = [stack.enter_context(PipeEngine(p, hash_mb=60)) for p in paths]
        cases = [(b, False) for b in positions()]
        for opening in ("", "e2e4", "d2d4", "g1f3"):
            b = chess.Board()
            if opening:
                b.push_uci(opening)
            cases.append((b, True))
        for board, book in cases:
            reference, generic, zen = [result(e, board, book) for e in engines]
            assert reference == generic == zen, board.fen()
        for game, extra in zip(games, [0, 11, 20, 31, 40, 51, 60, 71]):
            ply = int(game.headers["BookPlyCount"]) + extra
            moves = list(game.mainline_moves())
            if ply >= len(moves)-2:
                ply = len(moves)//2
            b = game.board()
            for move in moves[:ply]:
                b.push(move)
            reference, generic, zen = [fixed_depth(e, b) for e in engines]
            assert reference == generic == zen, (b.fen(), reference, generic, zen)
            samples.append({"game": game.headers["GameNumber"], "ply": ply, "fen": b.fen(), **generic})
        configure(engines[1], 32, 4096)
        capacity = measure(engines[1], chess.Board(MID), "movetime 1500")
        assert capacity["active"] == 32 and capacity["hash_bytes"] == 4096 * 2**20
        assert capacity["helper_nodes"] > 0 and capacity["high_slot"] * 16 > .99 * 4096 * 2**20
    evidence = {"sha256": {label: hashlib.sha256(p.read_bytes()).hexdigest()
                           for label,p in zip(("original", "generic", "zen4"), paths)},
                "one_thread_hash_MiB": 60, "standard_checks": len(cases),
                "match_position_checks": samples, "all_three_matched": True,
                "generic_maximum_configuration": capacity}
    args.output.write_text(json.dumps(evidence, indent=2)+"\n", encoding="utf-8")
    print(f"PASS: {len(cases)} standard and {len(samples)} match positions; 32 workers and 4 GiB hash")


if __name__ == "__main__":
    main()
