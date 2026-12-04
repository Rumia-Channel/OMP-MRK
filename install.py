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
from installer_lifecycle import CONFIG, STATE, checked_path, plan_files, apply_files, restore_files, doctor_files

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


def show_settings(old, changes):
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


def uninstall_settings(old):
    roles = old.get("modelRoles", {})
    if not isinstance(roles, dict):
        raise ValueError("Global modelRoles is not a record")
    remaining = {k: v for k, v in roles.items()
                 if not (isinstance(v, str) and k == grant_key(v))}
    return {"modelRoles": remaining} if remaining != roles else {}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--apply", action="store_true", help="Perform the displayed changes")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--update", action="store_true", help="Update an existing installation")
    group.add_argument("--sync-models", action="store_true", help="Synchronize only OMP settings from installed MRK config")
    group.add_argument("--doctor", action="store_true", help="Check installation and settings without writing")
    group.add_argument("--uninstall", action="store_true", help="Remove MRK managed code and grants, preserving user config")
    p.add_argument("--force", action="store_true", help="Back up and replace/remove unrecognized MRK code files")
    p.add_argument("--no-omp-config", action="store_true", help="Skip OMP settings")
    p.add_argument("--agent-dir", type=Path)
    p.add_argument("--omp", default="omp", help="OMP executable")
    a = p.parse_args()
    if a.sync_models and a.no_omp_config:
        p.error("--sync-models conflicts with --no-omp-config")
    if a.doctor and a.apply:
        p.error("--doctor is read-only")
    if a.force and (a.doctor or a.sync_models):
        p.error("--force applies only to install/update/uninstall")
    omp = None if a.no_omp_config else Omp(a.omp)
    try:
        active = omp.path() if omp else None
        dest = (a.agent_dir or active or Path(os.environ.get("PI_CODING_AGENT_DIR", Path.home()/".omp"/"agent"))).expanduser().resolve()
        if active and active != dest:
            p.error("--agent-dir does not match active OMP profile; select the profile first")
        version = json.loads((ROOT/"package.json").read_text(encoding="utf-8"))["version"]
        print("MRK", version, "at", dest)
        config_path = checked_path(dest, CONFIG)
        if a.doctor:
            problems = doctor_files(ROOT, dest, FILES, version)
            try:
                cfg = json.loads(config_path.read_text(encoding="utf-8-sig"))
                configured_models(cfg)
                if omp:
                    changes = plan_settings(cfg, omp.global_values())
                    if changes:
                        problems.append("OMP settings need synchronization: " + ", ".join(changes))
                    for key in ("task.perCallModel", "task.structured"):
                        item = json.loads(omp.call("get", key, "--json"))
                        expected = "on" if key == "task.perCallModel" else True
                        if configured_models(cfg) and item.get("value") != expected:
                            problems.append("Effective OMP setting differs: " + key)
            except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
                problems.append("Config/CLI: " + str(exc))
            for issue in problems:
                print("WARN:", issue)
            if not omp:
                print("OMP checks skipped (--no-omp-config)")
            print("Doctor:", "issues found" if problems else "file/settings checks passed")
            print("Model authentication, provider quotas and actual task dispatch require /mrk-status and a real OMP session.")
            return 1 if problems else 0

        mode = "uninstall" if a.uninstall else "update" if a.update else "install"
        file_changes = {} if a.sync_models else plan_files(ROOT, dest, FILES, version, mode, a.force)
        for rel, (before, after) in file_changes.items():
            print("REMOVE" if after is None else "CREATE" if before is None else "UPDATE", dest/rel)
        if config_path.exists():
            print("KEEP", config_path)
        if not file_changes:
            print("No MRK file changes needed")

        old, changes = {}, {}
        if omp:
            old = omp.global_values()
            if a.uninstall:
                changes = uninstall_settings(old)
            else:
                config_source = config_path if a.sync_models or config_path.exists() else ROOT/"mrk/config.example.json"
                config = json.loads(config_source.read_text(encoding="utf-8-sig"))
                changes = plan_settings(config, old)
            omp.preflight(changes)
            show_settings(old, changes)
        elif not a.uninstall and not a.sync_models:
            # Validate config even in file-only mode.
            config_source = config_path if config_path.exists() else ROOT/"mrk/config.example.json"
            configured_models(json.loads(config_source.read_text(encoding="utf-8-sig")))

        if not a.apply:
            print("Dry run only; add --apply to perform these changes.")
            return 0
        applied = apply_files(dest, file_changes)
        try:
            if omp:
                apply_settings(omp, dest, old, changes)
        except BaseException:
            restore_files(dest, file_changes, applied)
            raise
        if a.uninstall:
            print("MRK code removed; user config, backups and shared OMP settings retained.")
        elif a.sync_models:
            print("MRK settings synchronized.")
        else:
            print("MRK installed/updated; existing user config preserved.")
        if omp:
            print("Restart OMP; authenticate providers separately.")
        else:
            print("OMP settings not changed.")
        return 0
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        print("MRK:", exc)
        if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
            print(exc.stderr.strip())
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
