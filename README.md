# MChess Pro 8 Super

MChess Pro 8 Super is a native UCI chess engine for Windows x64. This fork adds parallel search and an expanded hash table to Steve Maughan’s Zig port of Marty Hirsch’s MChess Professional 8. The engine supports **1–32 search threads** and **1–4,096 MiB of hash**. Version 1.0 is the first full Super release.

## Windows download

Open the [Super 1.0 release](https://github.com/saintlouischess-eng/MChess-Pro-8-Super/releases/tag/super-v1.0) for the Windows package, checksums, and the annotated match.

| Executable | Target |
| --- | --- |
| `MChess-Pro-8-Super-Win64.exe` | Generic x86-64, built for the baseline instruction set. The default choice for Windows x64. |
| `MChess-Pro-8-Super-Win64-Zen4.exe` | Tuned for AMD Zen 4. This exact executable played the published match on a Threadripper 7970X. |

Unzip the package and add one executable to your GUI as a UCI engine. The engine runs without an installer. Set `Threads` and `Hash` in the GUI. Both builds default to one thread and 60 MiB. That configuration selects the original hash implementation. When running several games at once, each engine instance has its own hash allocation.

## Four-core match

Super scored **59½–40½** against the original MCP8 v1.0, with **36 wins, 47 draws and 17 losses**. That score corresponds to **+66.8 head-to-head Elo**, with an approximate 95% interval of **+22.7 to +113.2** using the 50 completed opening pairs and the sample variance of pair scores.

| Setting | Match conditions |
| --- | --- |
| Machine | AMD Ryzen Threadripper 7970X |
| Super | Zen 4 executable, 4 threads, 1,024 MiB hash |
| Original MCP8 | Official Windows x64 v1.0, 1 thread, 60 MiB hash |
| Time control | 3 minutes plus 2 seconds per move |
| Openings | 50 paired openings, colors reversed, 8 moves per side from the Balanced GM book |
| Scheduling | 8 games at once, 32-thread budget, pondering off |
| Tablebases and book | Built-in tablebases enabled for both, external tablebases unused, engine opening books off |

All 100 games finished on the first attempt. The recorded results comprised 53 checkmates, 31 threefold repetitions, 13 insufficient-material draws and 3 fifty-move draws. All **15,840 plies** in the annotated PGN were replayed legally and the final positions checked against their recorded terminations. The Elo comparison covers the combined effect of the Super changes, four threads and larger hash at these settings. [Annotated PGN](results/MChess-Pro-8-Super-vs-original-100-games.pgn) · [Match audit and opening-pair statistics](results/Four-core-match.json)

## Search changes

Workers explore groups of legal root moves at the same depth and share a transposition table. The principal worker can accept a completed full-root search, or combine results once every move is covered and an exact winner is established. A helper that stops partway through its search cannot publish a finished group. An additional UCI diagnostic reports the last fully completed root depth.

The shipped UCI options also include pondering, an opening-book selector and the original built-in endgame tablebases. The installed tablebase option probes candidate moves at the root. [Original project documentation](UPSTREAM.md)

## Verification

The two release binaries and original MCP8 matched at one thread and 60 MiB in **36 standard checks and eight depth-8 checks from the published match**. The comparisons covered moves, evaluation, principal variation and node counts where the engine searched. The generic build also answered UCI controls, passed tactical checks at **4, 8, 12, 16, 20, 24, 28 and 32 threads**, finished two short clock games and exercised 32 workers with a 4 GiB hash. Both executables were tested on the 7970X. The published 100-game match used the Zen 4 build. [Release verification](results/win64-release-validation.json) · [Generic controls](results/generic-super-controls.json) · [Zen 4 benchmarks](results/super-final-summary.json)

## Building and running the checks

Use Zig **0.17.1** and Python 3. The repository contains the fork’s source. Building also requires the original evaluation data, book and tablebases. The preparation script accepts the checksum-pinned [upstream v1.0 Windows x64 executable](https://github.com/stevemaughan/MChess-Pro-8.0-UCI-Compatible/releases/tag/v1.0) and creates local inputs under the Git-ignored `reference/` directory.

```powershell
python tools/smp/release_data.py C:/chess/mchess-windows-x64.exe
zig build -Doptimize=ReleaseFast -Dtarget=x86_64-windows-gnu -Dcpu=baseline --prefix zig-out-generic
zig build -Doptimize=ReleaseFast -Dtarget=x86_64-windows-gnu -Dcpu=znver4 --prefix zig-out-zen4
```

For the Python UCI tests, install `python-chess` and `psutil` in a virtual environment. These commands use the two files in the Windows release package. The three-binary test requires a computer that can run the Zen 4 executable.

```powershell
python tools/smp/parity.py C:/chess/mchess-windows-x64.exe C:/chess/MChess-Pro-8-Super-Win64.exe
python tools/smp/team_controls.py C:/chess/MChess-Pro-8-Super-Win64.exe C:/chess/mchess-windows-x64.exe test-results/generic
python tools/smp/release_check.py C:/chess/mchess-windows-x64.exe C:/chess/MChess-Pro-8-Super-Win64.exe C:/chess/MChess-Pro-8-Super-Win64-Zen4.exe results/MChess-Pro-8-Super-vs-original-100-games.pgn test-results/validation.json
```

The original project's emulator recordings for its historical golden-vector suite are separate from these release checks.

## Credits and license

Marty Hirsch created MChess Professional 8. Sandro Necchi created its opening book. Steve Maughan wrote the native UCI port. The Engine Arena project added shared-memory search, expanded hash, completed-depth reporting and the Super test program.

Required Notice: Copyright (c) 2026 Steve Maughan (this rewrite).
Required Notice: MChess Professional 8, on which this rewrite is based, is copyright (c) 1998 Marty Hirsch.

The rewrite is distributed under the PolyForm Noncommercial License 1.0.0. Its scope expressly excludes the original MChess program, evaluation tables, opening book and tablebases. See the [full license and scope](LICENSE).
