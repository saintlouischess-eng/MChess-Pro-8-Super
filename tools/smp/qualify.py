"""Exercise native SMP through UCI; python-chess independently referees all moves."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import time

import chess
import chess.pgn
import psutil
from parity import PipeEngine, ROOT, positions, result

MID="r1bq1rk1/pp2bppp/2n1pn2/2pp4/2PP4/2N1PN2/PP2BPPP/R1BQ1RK1 w - - 2 9"
DIAG=re.compile(r"info string SMP workers (\d+)/(\d+) helper_nodes (\d+) hash_bytes (\d+) high_slot (\d+) leader_peer_hits (\d+)")

def configure(e,threads,mb):
    e.send(f"setoption name Threads value {threads}")
    e.send(f"setoption name Hash value {mb}")
    e.send("setoption name Move Overhead value 0")
    e.send("isready")
    lines=e.until("readyok",40)
    assert not any("error:" in line for line in lines),lines

def parse(lines,board):
    for line in lines:
        assert "info string error:" not in line,line
        if line.startswith("info depth") and " pv " in line:
            b=board.copy()
            for mv in line.split(" pv ",1)[1].split():b.push_uci(mv)
    move=chess.Move.from_uci(lines[-1].split()[1])
    assert move in board.legal_moves or (not any(board.legal_moves) and not move),(board,move)
    return move

def measure(e,board,go,timeout=20):
    e.position(board)
    proc=psutil.Process(e.proc.pid)
    before=proc.cpu_times();start=time.perf_counter()
    e.send("go "+go)
    lines=e.until("bestmove",timeout)
    elapsed=time.perf_counter()-start;after=proc.cpu_times()
    move=parse(lines,board)
    last=next((l.split() for l in reversed(lines) if l.startswith("info depth") and " score " in l and " pv " in l),[])
    m=next((DIAG.fullmatch(l) for l in lines if DIAG.fullmatch(l)),None)
    r=dict(move=move.uci(),wall=round(elapsed,4),cpu=round(after.user+after.system-before.user-before.system,3),
           ram_mib=round(proc.memory_info().private/2**20,1))
    if last:
        r.update({k:int(last[last.index(k)+1]) for k in ("depth","nodes","nps","time") if k in last})
    if m:r.update(zip(("active","configured","helper_nodes","hash_bytes","high_slot","leader_peer_hits"),map(int,m.groups())))
    return r

def full_games(e,stock):
    pgn=[]
    for game_no in range(2):
        a,b=(e,stock) if game_no==0 else (stock,e)
        for instance in (a,b):
            instance.send("ucinewgame")
            instance.send("setoption name OwnBook value false")
            instance.send("setoption name Move Overhead value 30")
        board=chess.Board()
        game=chess.pgn.Game()
        game.headers.update(Event="MChess Pro 8.0 SMP local clock test",Round=str(game_no+1),TimeControl="12+0.1",
                            White=a.identification[0][8:],Black=b.identification[0][8:])
        node=game
        for san in ("d4","Nf6","c4","e6","Nc3","Bb4","e3","O-O"):
            m=board.parse_san(san);board.push(m);node=node.add_variation(m)
        clocks=[12.,12.]
        for _ in range(600):
            if board.is_game_over(claim_draw=True):break
            engine=a if board.turn else b
            idx=int(board.turn)
            go=f"wtime {int(1000*clocks[1])} btime {int(1000*clocks[0])} winc 100 binc 100"
            engine.position(board)
            t=time.perf_counter();engine.send("go "+go)
            rows=engine.until("bestmove",max(2,clocks[idx]+1));used=time.perf_counter()-t
            m=parse(rows,board)
            assert used<clocks[idx],(board.fen(),used,clocks[idx])
            clocks[idx]+=0.1-used
            board.push(m);node=node.add_variation(m)
        assert board.is_game_over(claim_draw=True)
        game.headers["Result"]=board.result(claim_draw=True);pgn.append(str(game))
        print("Clock game",game_no+1,game.headers["Result"],board.ply(),"plies",flush=True)
    return pgn

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("reference",type=Path);ap.add_argument("candidate",type=Path)
    ap.add_argument("--output",type=Path,default=ROOT/"test-results"/"native-qualification")
    args=ap.parse_args()
    out=args.output;out.mkdir(exist_ok=True,parents=True)
    r={"sha256":hashlib.sha256(args.candidate.read_bytes()).hexdigest()}
    with PipeEngine(args.candidate,hash_mb=60) as e, PipeEngine(args.reference,hash_mb=60) as ref:
        assert any("Threads type spin default 1 min 1 max 32" in l for l in e.identification)
        assert any("Hash type spin default 60 min 1 max 4096" in l for l in e.identification)
        n=0
        for board in positions():
            assert result(ref,board,False)==result(e,board,False),board.fen()
            n+=1
        for start in ("","e2e4","d2d4","g1f3"):
            board=chess.Board()
            if start:board.push_uci(start)
            assert result(ref,board,True)==result(e,board,True)
            n+=1
        r["legacy_parity"]=n
        e.send("setoption name OwnBook value false")
        r["thread_sweep"]=[]
        mid=chess.Board(MID)
        for threads in range(1,33):
            configure(e,threads,147)
            sample=measure(e,mid,"movetime 300")
            assert sample["active"]==threads and sample["hash_bytes"]==147*2**20,sample
            r["thread_sweep"].append(sample)
        print("Validated all 32 thread settings",flush=True)
        r["benchmarks"]={}
        for threads in (1,32):
            configure(e,threads,4096);e.send("ucinewgame")
            sample=measure(e,mid,"movetime 5000")
            assert sample["active"]==threads and sample["hash_bytes"]==2**32,sample
            assert (sample["high_slot"]+1)*16>0.99*2**32,sample
            if threads>1:assert sample["leader_peer_hits"]>0 and sample["helper_nodes"]>0 and sample["cpu"]>sample["wall"]*2,sample
            r["benchmarks"][threads]=sample
            print("Benchmark:",threads,sample,flush=True)
        for mode in ("infinite","ponder wtime 5000 btime 5000 winc 50 binc 50"):
            e.position(mid);e.send("go "+mode);time.sleep(.15);e.send("isready")
            e.until("readyok",1)
            t=time.perf_counter();e.send("stop" if mode=="infinite" else "ponderhit")
            reply=e.until("bestmove",3);parse(reply,mid)
            r[mode.split()[0]+"_response_s"]=round(time.perf_counter()-t,3)
        special={"en_passant":"8/8/4p3/3pP3/8/1p6/2k5/K7 w - d6 0 1",
                 "promotion":"8/7P/8/8/8/1p6/2k5/K7 w - - 0 1"}
        for name,fen in special.items():
            board=chess.Board(fen);sample=measure(e,board,"depth 5")
            m=chess.Move.from_uci(sample["move"])
            assert board.is_en_passant(m) if name=="en_passant" else m.promotion
            r[name]=sample["move"]
        for threads,mb in ((4,1),(1,60),(8,257),(32,1024)):
            configure(e,threads,mb)
            sample=measure(e,mid,"nodes 100000")
            assert sample["nodes"]<=101000,sample
            if mb!=60:assert sample["hash_bytes"]==mb*2**20,sample
        (out/"clock-games.pgn").write_text("\n\n".join(full_games(e,ref))+"\n",encoding="utf8")
    (out/"qualification.json").write_text(json.dumps(r,indent=2)+"\n",encoding="utf8")
    print("PASS",r["sha256"])

if __name__=="__main__":main()
