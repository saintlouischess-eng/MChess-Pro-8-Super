"""Compare this port against the public v1.0 executable at fixed depth and seed."""
from pathlib import Path
import argparse
import json
import random

import chess

ROOT = Path(__file__).resolve().parents[2]
from protocol import PipeEngine

def positions():
    yield chess.Board()
    rng=random.Random(81032)
    for _ in range(5):
        b=chess.Board()
        for i in range(54):
            if b.is_game_over():break
            b.push(rng.choice(list(b.legal_moves)))
            if i in (4,11,20,34,48): yield b.copy()
    for fen in ("8/3p4/5k2/2P1p1p1/4P3/3K2P1/8/8 w - - 0 42",
                "7k/6pp/8/8/8/8/5PPP/4R1K1 w - - 0 1",
                "8/3k4/3P4/3K4/8/8/8/8 w - - 0 1",
                "8/8/7k/1KpP3r/8/8/8/8 w - c6 0 1",
                "4k3/P6p/8/8/8/8/p6P/4K3 w - - 0 1",
                "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"):
        yield chess.Board(fen)

def result(e,b,book):
    e.send("ucinewgame")
    e.send("setoption name Seed value 109")
    e.send("setoption name OwnBook value "+str(book).lower())
    e.position(b)
    e.send("go depth 4")
    rows=e.until("bestmove",25)
    infos=[x.split() for x in rows if x.startswith("info depth ") and " score " in x and " pv " in x]
    last=infos[-1] if infos else []
    pv=last[last.index("pv")+1:] if last else []
    copy=b.copy()
    for mv in pv:copy.push_uci(mv)
    return (rows[-1],pv,last[last.index('score')+1:last.index('score')+3] if last else [],
            int(last[last.index('nodes')+1]) if last else 0)

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("reference");ap.add_argument("candidate");args=ap.parse_args()
    checks=[]
    with PipeEngine(args.reference,hash_mb=60) as original, PipeEngine(args.candidate,hash_mb=60) as candidate:
        for b in positions():
            a=result(original,b,False);c=result(candidate,b,False)
            if a!=c:raise AssertionError((b.fen(),a,c))
            checks.append((b.fen(),a))
        for m in ("", "e2e4","d2d4","g1f3"):
            b=chess.Board()
            if m:b.push_uci(m)
            a=result(original,b,True);c=result(candidate,b,True)
            assert a==c,(b.fen(),a,c)
            checks.append((b.fen(),a))
    print(json.dumps({"positions":len(checks),"matched_moves_scores_nodes_and_pv":len(checks)}))
