"""Offline protocol and tactical regression tests for the four-thread increment sweep."""
import argparse
import hashlib
import json
import time
from pathlib import Path

import chess
from qualify import MID, PipeEngine, configure, full_games, measure, parse


def forces_mate(board, move, turns):
    board.push(move)
    try:
        if board.is_checkmate():
            return True
        if turns == 1 or board.is_game_over():
            return False
        for reply in list(board.legal_moves):
            board.push(reply)
            try:
                if not any(forces_mate(board, m, turns-1) for m in list(board.legal_moves)):
                    return False
            finally:
                board.pop()
        return True
    finally:
        board.pop()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("candidate", type=Path)
    ap.add_argument("opponent", type=Path)
    ap.add_argument("evidence", type=Path)
    args = ap.parse_args()
    args.evidence.mkdir(parents=True, exist_ok=True)
    cases = []
    for fen, turns in [
        ("4r1k1/5ppp/8/8/8/8/4RPPP/4K3 w - - 0 1", 1),
        ("4r1k1/5ppp/3nQ3/8/3b4/8/4RPPP/4K3 w - - 0 1", 2),
        ("8/8/4p3/3pP3/8/1p6/2k5/K7 w - d6 0 1", 0),
        ("8/7P/8/8/8/1p6/2k5/K7 w - - 0 1", 0)
    ]:
        for b in (chess.Board(fen), chess.Board(fen).mirror()):
            if turns:
                acceptable = [m for m in list(b.legal_moves) if forces_mate(b, m, turns)]
                assert len(acceptable) == 1
            else:
                acceptable = [m for m in b.legal_moves if b.is_en_passant(m) or m.promotion]
            cases.append((b, acceptable))
    mid = chess.Board(MID)
    output = {"sha256": hashlib.sha256(args.candidate.read_bytes()).hexdigest(), "by_threads": {}}
    with PipeEngine(args.candidate, hash_mb=1024) as e:
        assert "id name MChess Pro 8 Super" in e.identification
        e.send("setoption name OwnBook value false")
        for n in range(4, 33, 4):
            configure(e, n, 1024)
            e.send("ucinewgame")
            timings = {}
            for mode, action in [("infinite","stop"), ("ponder wtime 5000 btime 5000 winc 50 binc 50","ponderhit")]:
                e.position(mid)
                e.send("go "+mode)
                time.sleep(.15)
                e.send("isready")
                e.until("readyok", 2)
                t = time.monotonic()
                e.send(action)
                parse(e.until("bestmove", 4), mid)
                timings[action] = round(time.monotonic()-t, 3)
            bounded = measure(e, mid, "nodes 300000")
            assert 0 < bounded["nodes"] <= 301000 and bounded["configured"] == n
            outcomes = []
            for board, acceptable in cases:
                e.send("ucinewgame")
                m = measure(e, board, "depth 6")["move"]
                assert chess.Move.from_uci(m) in acceptable, (n, board.fen(), m)
                outcomes.append(m)
            output["by_threads"][str(n)] = dict(timings=timings, bounded_nodes=bounded["nodes"], moves=outcomes)
        with PipeEngine(args.opponent, hash_mb=60) as other:
            pgn = full_games(e, other)
        (args.evidence / "super-clock-smoke.pgn").write_text("\n\n".join(pgn)+"\n", encoding="utf-8")
    (args.evidence / "super-controls.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    print("Passed eight thread settings, 64 tactical checks and both clock games.", flush=True)


if __name__ == "__main__":
    main()
