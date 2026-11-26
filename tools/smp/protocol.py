"""Plain pipe UCI client for local integration tests; no sockets or network access."""
import queue, subprocess, threading, time
import chess
class PipeEngine:
    def __init__(self,exe,core=None,hash_mb=32):
        from pathlib import Path
        path=Path(exe).resolve()
        self.proc=subprocess.Popen([str(path)],cwd=str(path.parent),stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                   text=True,encoding="utf-8",errors="replace",bufsize=1)
        self.queue=queue.Queue()
        self.thread=threading.Thread(target=self._read,daemon=True);self.thread.start()
        try:
            if core is not None:
                import psutil
                proc=psutil.Process(self.proc.pid);proc.cpu_affinity([core]);proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
            self.send("uci");reply=self.until("uciok",12);self.identification=reply
            for k,v in [("Hash",hash_mb),("Threads",1)]:
                if any(s.lower().startswith("option name "+k.lower()+" type ") for s in reply):self.send(f"setoption name {k} value {v}")
            self.send("ucinewgame");self.send("isready");self.until("readyok",12)
        except BaseException:
            self.close();raise
    def _read(self):
        try:
            for line in self.proc.stdout:self.queue.put(line.strip())
        finally:self.queue.put(None)
    def send(self,s):
        self.proc.stdin.write(s+"\n");self.proc.stdin.flush()
    def until(self,prefix,timeout):
        deadline=time.monotonic()+timeout;lines=[]
        while True:
            try:line=self.queue.get(timeout=max(.001,deadline-time.monotonic()))
            except queue.Empty:raise TimeoutError("waiting for "+prefix)
            if line is None:raise RuntimeError(f"engine exited with {self.proc.poll()} before {prefix}")
            lines.append(line)
            if line==prefix or line.startswith(prefix+" "):return lines
    def position(self,b):
        root=b.root();begin="startpos" if root.fen()==chess.STARTING_FEN else "fen "+root.fen(en_passant="fen")
        moves=" moves "+" ".join(m.uci() for m in b.move_stack) if b.move_stack else ""
        self.send("position "+begin+moves)
    def best(self,b,go,timeout,collect_stats=False):
        self.position(b);self.send("go "+go);reply=self.until("bestmove",timeout);mv=chess.Move.from_uci(reply[-1].split()[1]);score=None
        self.last_search={}
        for l in reversed(reply[:-1]):
            words=l.split()
            if "score" in words:
                i=words.index("score")
                if i+2<len(words) and words[i+1] in ("cp","mate"):
                    score=(words[i+1],int(words[i+2]))
                    if collect_stats:
                        for field in ("depth","nodes","nps","time"):
                            if field in words:
                                j=words.index(field)+1
                                if j<len(words) and words[j].isdigit():
                                    self.last_search[field]=int(words[j])
                    break
        return mv,score
    def close(self):
        try:
            if self.proc.poll() is None:self.send("quit");self.proc.wait(timeout=2)
        except (OSError,BrokenPipeError,subprocess.TimeoutExpired):
            if self.proc.poll() is None:self.proc.kill();self.proc.wait(timeout=3)
        for f in (self.proc.stdin,self.proc.stdout):
            if f:f.close()
    def __enter__(self):return self
    def __exit__(self,*_):self.close()
