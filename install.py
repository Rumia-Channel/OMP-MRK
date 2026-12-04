#!/usr/bin/env python3
"""Install MRK without overwriting existing user files."""
import argparse
import os
from pathlib import Path
import shutil
p = argparse.ArgumentParser()
p.add_argument("--apply", action="store_true")
p.add_argument("--agent-dir", type=Path, default=Path(os.environ.get("PI_CODING_AGENT_DIR", Path.home()/".omp"/"agent")))
a = p.parse_args()
root = Path(__file__).resolve().parent
files = {"extensions/mrk.js":"extensions/mrk.js", "mrk/engine.mjs":"mrk/engine.mjs", "mrk/config.example.json":"mrk/config.json", "agents/mrk-worker.md":"agents/mrk-worker.md", "agents/mrk-reviewer.md":"agents/mrk-reviewer.md", "agents/mrk-advisor.md":"agents/mrk-advisor.md"}
dest = a.agent_dir.expanduser().resolve()
collisions = [dest/y for y in files.values() if (dest/y).exists() or (dest/y).is_symlink()]
for x,y in files.items(): print(f"{root/x} -> {dest/y}")
if collisions:
    p.exit(1, "Existing files; back up and migrate manually: "+", ".join(map(str,collisions))+"\n")
if a.apply:
    created = []
    try:
        for x,y in files.items():
            target = dest/y
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.resolve().is_relative_to(dest): raise ValueError("Target escapes agent directory")
            with target.open("xb") as out:
                created.append(target)
                with (root/x).open("rb") as inp: shutil.copyfileobj(inp,out)
    except BaseException:
        for target in reversed(created): target.unlink(missing_ok=True)
        raise
    print("Installed. Edit mrk/config.json and configure native OMP model grants before launch.")
else: print("Dry run only; add --apply to install.")
