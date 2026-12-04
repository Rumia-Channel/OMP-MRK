#!/usr/bin/env python3
"""Install MRK and synchronize explicit model grants using the OMP CLI."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
FILES = {
    "extensions/mrk.js": "extensions/mrk.js",
    "mrk/engine.mjs": "mrk/engine.mjs",
    "mrk/config.example.json": "mrk/config.json",
    "agents/mrk-worker.md": "agents/mrk-worker.md",
    "agents/mrk-reviewer.md": "agents/mrk-reviewer.md",
    "agents/mrk-advisor.md": "agents/mrk-advisor.md",
}
PREFIX = "mrk_grant_"
AGENTS = {"mrk-worker", "mrk-reviewer", "mrk-advisor"}


def grant_key(model):
    return PREFIX + hashlib.sha256(model.encode("utf-8")).hexdigest()[:20]


def configured_models(config):
    if config.get("schemaVersion") != 1 or type(config.get("enabled")) is not bool:
        raise ValueError("Unsupported or invalid MRK configuration")
    roles = config["models"]
    routes = config["routes"]
    disabled = config["disabledRoles"]
    if not isinstance(roles, dict) or not isinstance(routes, dict) or not isinstance(disabled, list):
        raise ValueError("Invalid MRK roles/routes")
    if any(not isinstance(v, list) or not v or any(not isinstance(m, str) or not re.fullmatch(r"[^/\s*?,]+/[^\s*?,]+", m) for m in v) for v in roles.values()):
        raise ValueError("Use exact provider/model IDs, not globs or selector lists")
    if any(not isinstance(v, list) or not v or any(r not in roles for r in v) for v in routes.values()):
        raise ValueError("Invalid MRK route")
    if any(r not in roles for r in disabled):
        raise ValueError("Unknown disabled role")
    selected = {r for route in routes.values() for r in route}
    advisor = config.get("advisors", {})
    if advisor.get("enabled"):
        selected.update(advisor["profiles"].values())
    if not selected <= roles.keys():
        raise ValueError("Unknown advisor role")
    if not config["enabled"]:
        return []
    return sorted({m for r in selected - set(disabled) for m in roles[r]})


def plan_settings(config, old):
    """old contains explicitly persisted global values, not effective project values."""
    ids = configured_models(config)
    roles = old.get("modelRoles", {})
    if not isinstance(roles, dict):
        raise ValueError("Global modelRoles is not a record")
    overrides = old.get("task.agentModelOverrides", {})
    if not isinstance(overrides, dict):
        raise ValueError("Invalid task.agentModelOverrides")
    conflicts = AGENTS.intersection(overrides)
    if ids and conflicts:
        raise ValueError("Remove conflicting MRK agentModelOverrides first: " + ", ".join(sorted(conflicts)))
    # Reserved namespace: only remove entries that still match our deterministic key.
    merged = {k: v for k, v in roles.items()
              if not (isinstance(v, str) and k == grant_key(v))}
    for model in ids:
        key = grant_key(model)
        if key in merged and merged[key] != model:
            raise ValueError("Reserved MRK role collision: " + key)
        merged[key] = model
    changes = {}
    if merged != roles:
        changes["modelRoles"] = merged
    if ids:
        if old.get("task.perCallModel") != "on":
            changes["task.perCallModel"] = "on"
        # Required by the current native task + outputSchema integration.
        if old.get("task.structured") is not True:
            changes["task.structured"] = True
        # An unset allowlist means no additional narrowing. Preserve that behavior.
        # An explicit empty list means deny all, so adding exact MRK IDs is intentional.
        allowed = old.get("task.perCallModelAllow")
        if allowed is not None:
            if not isinstance(allowed, list) or any(not isinstance(x, str) for x in allowed):
                raise ValueError("Invalid task.perCallModelAllow")
            extended = list(dict.fromkeys(allowed + ids))
            if extended != allowed:
                changes["task.perCallModelAllow"] = extended
    return changes


class Omp:
    def __init__(self, binary):
        self.binary = binary

    def call(self, *args):
        p = subprocess.run([self.binary, "config", *args], capture_output=True,
                           text=True, check=True, timeout=60)
        return p.stdout.strip()

    def path(self):
        return Path(self.call("path")).expanduser().resolve()

    def global_values(self):
        data = json.loads(self.call("list", "--scope", "global", "--json"))
        if not isinstance(data, dict):
            raise ValueError("Unexpected OMP settings response")
        keys = {"modelRoles", "task.perCallModel", "task.perCallModelAllow",
                "task.structured", "task.agentModelOverrides"}
        return {k: v["value"] for k, v in data.items()
                if k in keys and isinstance(v, dict) and "value" in v}

    def preflight(self, changes):
        for key in changes:
            self.call("get", key, "--json")

    def set(self, key, value):
        self.call("set", key, json.dumps(value, ensure_ascii=False), "--json")

    def reset(self, key):
        self.call("reset", key, "--json")


def backup_settings(dest):
    sources = [dest / n for n in ("config.yml", "config.yaml", "settings.json")]
    existing = [p for p in sources if p.is_file()]
    if not existing:
        return None
    folder = Path(tempfile.mkdtemp(prefix="mrk-settings-backup-", dir=dest))
    for source in existing:
        target = folder / source.name
        shutil.copyfile(source, target)
        target.chmod(0o600)
    return folder


def apply_settings(omp, dest, old, changes):
    if not changes:
        return
    if omp.global_values() != old:
        raise RuntimeError("OMP settings changed since planning; rerun the installer")
    backup = backup_settings(dest)
    if backup:
        print("Settings backup:", backup)
    attempted = []
    try:
        for key, value in changes.items():
            attempted.append(key)
            omp.set(key, value)
            if omp.global_values().get(key) != value:
                raise RuntimeError("OMP did not persist expected value for " + key)
    except BaseException:
        # Restore only touched settings via the official CLI; avoid overwriting
        # unrelated YAML changes. A backup remains for manual recovery.
        for key in reversed(attempted):
            try:
                current = omp.global_values()
                if current.get(key) != changes[key]:
                    continue
                if key in old:
                    omp.set(key, old[key])
                else:
                    omp.reset(key)
            except Exception as exc:
                print("Rollback failed for", key, ":", exc)
        raise


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--apply", action="store_true", help="Perform the displayed changes")
    p.add_argument("--sync-models", action="store_true", help="Synchronize only OMP settings from installed MRK config")
    p.add_argument("--no-omp-config", action="store_true", help="Install files without changing OMP settings")
    p.add_argument("--agent-dir", type=Path)
    p.add_argument("--omp", default="omp", help="OMP executable")
    a = p.parse_args()
    if a.sync_models and a.no_omp_config:
        p.error("--sync-models conflicts with --no-omp-config")
    omp = None if a.no_omp_config else Omp(a.omp)
    dest = (a.agent_dir or (omp.path() if omp else Path(os.environ.get("PI_CODING_AGENT_DIR", Path.home()/".omp"/"agent")))).expanduser().resolve()
    if omp and omp.path() != dest:
        p.error("--agent-dir does not match active OMP profile; select the profile first")
    if not a.sync_models:
        collisions = [dest/y for y in FILES.values() if (dest/y).exists() or (dest/y).is_symlink()]
        for x, y in FILES.items():
            print(f"{ROOT/x} -> {dest/y}")
        if collisions:
            p.error("Existing files; use --sync-models for settings only: "+", ".join(map(str, collisions)))
    config_path = dest / "mrk/config.json" if a.sync_models else ROOT / "mrk/config.example.json"
    old, changes = {}, {}
    if omp:
        config = json.loads(config_path.read_text(encoding="utf-8"))
        old = omp.global_values()
        changes = plan_settings(config, old)
        omp.preflight(changes)
        print("OMP settings changes (explicit operator grants, not auth):")
        for key, value in changes.items():
            if key == "modelRoles":
                previous = old.get(key, {})
                added = {k: v for k, v in value.items() if previous.get(k) != v}
                removed = sorted(set(previous) - set(value))
                print("  modelRoles: add/update", json.dumps(added), "remove", json.dumps(removed))
            elif key == "task.perCallModelAllow":
                print("  task.perCallModelAllow: add", json.dumps([v for v in value if v not in old.get(key, [])]))
            else:
                print(" ", key, "=", json.dumps(value))
        if not changes:
            print("  No changes needed")
    if not a.apply:
        print("Dry run only; add --apply to perform these changes.")
        return
    created = []
    try:
        if not a.sync_models:
            for x, y in FILES.items():
                target = dest/y
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.resolve().is_relative_to(dest):
                    raise ValueError("Target escapes agent directory")
                with target.open("xb") as out:
                    created.append(target)
                    with (ROOT/x).open("rb") as inp:
                        shutil.copyfileobj(inp, out)
        if omp:
            apply_settings(omp, dest, old, changes)
    except BaseException:
        for target in reversed(created):
            target.unlink(missing_ok=True)
        raise
    print("MRK settings synchronized." if a.sync_models else "MRK installed.")
    if omp:
        print("Restart OMP and use /mrk-models and /mrk-status; authenticate providers separately.")
    else:
        print("OMP settings not changed. Run --sync-models --apply to configure them later.")


if __name__ == "__main__":
    main()
