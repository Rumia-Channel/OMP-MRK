"""Manage only MRK-owned files. User config is never overwritten."""
import hashlib
import json
import os
from pathlib import Path
import tempfile

CONFIG = "mrk/config.json"
STATE = "mrk/install-state.json"


def checked_path(dest, rel):
    path = dest / rel
    # Reject symlinks/junctions and non-file targets, including links within dest.
    if not path.resolve().is_relative_to(dest):
        raise ValueError("Target escapes agent directory: " + str(path))
    for part in [path, *path.parents]:
        if part == dest:
            break
        if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
            raise ValueError("Linked MRK path: " + str(part))
    if path.exists() and not path.is_file():
        raise ValueError("Expected a regular file: " + str(path))
    return path


def fingerprint(data):
    # Windows Git may check out text using CRLF.
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def read_optional(path):
    return path.read_bytes() if path.exists() else None


def load_state(dest, managed):
    raw = read_optional(checked_path(dest, STATE))
    if raw is None:
        return {}, raw
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("schema") != 1 or not isinstance(data.get("files"), dict):
        raise ValueError("Invalid MRK install-state.json; inspect before proceeding")
    hashes = data["files"]
    if any(k not in managed or not isinstance(v, str) or len(v) != 64 or any(c not in "0123456789abcdef" for c in v) for k, v in hashes.items()):
        raise ValueError("Invalid MRK file ownership manifest")
    return hashes, raw


def plan_files(root, dest, files, version, mode="install", force=False):
    """Return {relative path: (before bytes or None, after bytes or None)}."""
    managed = {y: x for x, y in files.items() if y != CONFIG}
    state, old_state = load_state(dest, managed)
    changes = {}
    installed = False
    new_state = {}
    for rel, source in managed.items():
        old = read_optional(checked_path(dest, rel))
        new = (root/source).read_bytes()
        if old is not None:
            installed = True
            known = fingerprint(old) in (fingerprint(new), state.get(rel))
            if not known and not force:
                raise ValueError("Unrecognized or locally modified MRK file: " + rel
                                 + ". Inspect it, or use --force to back up and replace/remove it.")
        if mode == "uninstall":
            if old is not None:
                changes[rel] = (old, None)
        else:
            new_state[rel] = fingerprint(new)
            if old is None or fingerprint(old) != fingerprint(new):
                changes[rel] = (old, new)
    config = read_optional(checked_path(dest, CONFIG))
    if mode == "update" and not installed and old_state is None:
        raise ValueError("MRK is not installed; use --apply to install")
    if mode == "uninstall":
        # Retain the user's model configuration for reinstall.
        if old_state is not None:
            changes[STATE] = (old_state, None)
    else:
        if config is None:
            template = next(x for x,y in files.items() if y == CONFIG)
            changes[CONFIG] = (None, (root/template).read_bytes())
        manifest = (json.dumps({"schema": 1, "version": version, "files": new_state},
                               indent=2, sort_keys=True) + "\n").encode("utf-8")
        if old_state != manifest:
            changes[STATE] = (old_state, manifest)
    return changes


def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".mrk-write-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def backup_files(dest, changes):
    existing = {rel: old for rel, (old, _) in changes.items() if old is not None}
    config = read_optional(checked_path(dest, CONFIG))
    if config is not None and existing:
        existing[CONFIG] = config
    if not existing:
        return None
    dest.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="mrk-files-backup-", dir=dest))
    for rel, data in existing.items():
        write_atomic(folder/rel, data)
    return folder


def apply_files(dest, changes):
    """Apply a plan with optimistic conflict checks; roll back on failure."""
    for rel, (old, _) in changes.items():
        if read_optional(checked_path(dest, rel)) != old:
            raise RuntimeError("MRK file changed since planning: " + rel)
    backup = backup_files(dest, changes)
    if backup:
        print("MRK files backup:", backup)
    applied = []
    try:
        for rel, (old, new) in changes.items():
            path = checked_path(dest, rel)
            if read_optional(path) != old:
                raise RuntimeError("MRK file changed during update: " + rel)
            if new is None:
                path.unlink()
            elif old is None:
                path.parent.mkdir(parents=True, exist_ok=True)
                # Exclusive creation avoids overwriting a concurrently created file.
                with path.open("xb") as out:
                    applied.append(rel)
                    out.write(new)
                continue
            else:
                write_atomic(path, new)
            applied.append(rel)
    except BaseException:
        restore_files(dest, changes, applied)
        raise
    return applied


def restore_files(dest, changes, applied):
    for rel in reversed(applied):
        old, new = changes[rel]
        try:
            path = checked_path(dest, rel)
            current = read_optional(path)
            if current != new:
                print("Rollback skipped (file changed):", path)
                continue
            if old is None:
                path.unlink(missing_ok=True)
            else:
                write_atomic(path, old)
        except Exception as exc:
            print("File rollback failed:", rel, exc)


def doctor_files(root, dest, files, version):
    problems = []
    try:
        state, raw = load_state(dest, {y:x for x,y in files.items() if y != CONFIG})
        if raw is None:
            problems.append("No ownership manifest; run --apply to adopt an existing installation")
        elif json.loads(raw).get("version") != version:
            problems.append("Installed version differs from checkout")
    except (ValueError, OSError) as exc:
        problems.append(str(exc))
        state = {}
    for source, rel in files.items():
        try:
            old = read_optional(checked_path(dest, rel))
            if old is None:
                problems.append("Missing: " + rel)
            elif rel != CONFIG and fingerprint(old) != fingerprint((root/source).read_bytes()):
                problems.append("Outdated or locally modified: " + rel)
        except (ValueError, OSError) as exc:
            problems.append(str(exc))
    return problems
