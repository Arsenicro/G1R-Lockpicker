# G1R Lockpick Helper

A desktop helper for the lockpicking minigame in **Gothic 1 Remake**. Enter the pins you see, and it finds the lock in a local database, works out the solution with the fewest key presses, and on Windows can press the keys for you.

This project was fully vibe-coded.

## Run

Requires Python 3.10+. The first run needs internet to install the packages.

**Windows:** run `run.bat`, or:

```powershell
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r app\requirements.txt
.venv\Scripts\python.exe app\main.py
```

**Linux:** needs `tkinter` and `venv` (e.g. `sudo apt install python3-tk python3-venv`). Run `bash run.sh`, or:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r app/requirements.txt
.venv/bin/python app/main.py
```

If the setup breaks, delete `.venv` and run it again.

## Use

1. Pick your lockpicking skill and the number of gates.
2. Click the pins you see. Gate 1 is the bottom plate; `0` is the centre, `-` is left, `+` is right.
3. Press **Find & Solve**, then **Focus Game & Execute** (hold Esc to stop), or press the listed keys yourself.

- Missing or wrong locks can be added and edited in the **Lock Database** tab. A lock can have different links per skill; the app warns you if yours are not known.
- **⚠** marks locks that sources disagree on, **≈** possible duplicates.
- Use **Skip Reset** only on an untouched lock with Gate 1 selected.
- If the game misses keys, raise the delays in **Keys & Delays**. If the game runs as administrator, run the app as administrator too.

## Files

| Path | Purpose |
| --- | --- |
| `locks_db.json` | Lock database, including your own changes |
| `settings.json` | Keys and delays, created automatically |
| `app/` | Source code |

In `locks_db.json`, `start_positions` are holes 1-7 (4 is the centre), Gate 1 first. In `interactions`, the row is the gate you slide and the column is how each gate reacts: `1` same direction, `-1` opposite, `0` none. `null` means the links for that skill are not known.

## Sources

The lock database was filled using [Demetri0/gothic-lockpick](https://github.com/Demetri0/gothic-lockpick) and the LockPickHelper mod, plus corrections added while playing.

The original idea and puzzle model come from [Tiarin-Hino/gothic-lockpicking-tool](https://github.com/Tiarin-Hino/gothic-lockpicking-tool).

This is an unofficial fan tool, not affiliated with the makers of Gothic 1 Remake.

## Licence

The program code is free for any use, see [LICENSE](LICENSE).
