import json
import tempfile
import unittest
from pathlib import Path
from installer_lifecycle import CONFIG, STATE, plan_files, apply_files, restore_files, doctor_files
from install import uninstall_settings, grant_key

class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name).resolve()
        self.root = base/"source"
        self.dest = base/"agent"
        self.root.mkdir()
        self.dest.mkdir()
        self.files = {"code.js":"extensions/mrk.js", "example.json":CONFIG}
        (self.root/"code.js").write_bytes(b"one\n")
        (self.root/"example.json").write_bytes(b'{"model":"example"}')
    def apply(self, version="1", mode="install", force=False):
        changes = plan_files(self.root, self.dest, self.files, version, mode, force)
        apply_files(self.dest, changes)
        return changes
    def test_new_install_and_idempotence(self):
        self.apply()
        self.assertTrue((self.dest/STATE).is_file())
        self.assertEqual(self.apply(), {})
        self.assertEqual(doctor_files(self.root,self.dest,self.files,"1"), [])
    def test_legacy_windows_adoption_preserves_config(self):
        path = self.dest/"extensions/mrk.js"
        path.parent.mkdir()
        path.write_bytes(b"one\r\n")
        cfg = self.dest/CONFIG
        cfg.parent.mkdir()
        cfg.write_bytes(b'{"model":"custom"}')
        self.apply()
        self.assertEqual(cfg.read_bytes(), b'{"model":"custom"}')
        self.assertEqual(path.read_bytes(), b"one\r\n")
    def test_update_preserves_config_and_backs_up(self):
        self.apply()
        cfg = self.dest/CONFIG
        cfg.write_bytes(b'{"model":"custom"}')
        (self.root/"code.js").write_bytes(b"two\n")
        self.apply("2", "update")
        self.assertEqual(cfg.read_bytes(), b'{"model":"custom"}')
        self.assertEqual((self.dest/"extensions/mrk.js").read_bytes(),b"two\n")
        self.assertEqual(doctor_files(self.root,self.dest,self.files,"2"), [])
        backups = list(self.dest.glob("mrk-files-backup-*"))
        self.assertTrue(any((b/"extensions/mrk.js").exists() and (b/"extensions/mrk.js").read_bytes()==b"one\n" for b in backups))
    def test_unknown_file_requires_force(self):
        self.apply()
        code=self.dest/"extensions/mrk.js"
        code.write_bytes(b"custom")
        with self.assertRaises(ValueError):
            self.apply("2","update")
        self.apply("2","update",True)
        self.assertEqual(code.read_bytes(), b"one\n")
        self.assertTrue(any((b/"extensions/mrk.js").exists() and (b/"extensions/mrk.js").read_bytes()==b"custom" for b in self.dest.glob("mrk-files-backup-*")))
    def test_uninstall_retains_config_and_unrelated_files(self):
        self.apply()
        other=self.dest/"extensions/other.js"
        other.write_bytes(b"other")
        self.apply(mode="uninstall")
        self.assertFalse((self.dest/"extensions/mrk.js").exists())
        self.assertFalse((self.dest/STATE).exists())
        self.assertTrue((self.dest/CONFIG).exists())
        self.assertEqual(other.read_bytes(), b"other")
        self.apply()
        self.assertTrue((self.dest/"extensions/mrk.js").exists())
    def test_rollback_update(self):
        self.apply()
        (self.root/"code.js").write_bytes(b"two\n")
        changes=plan_files(self.root,self.dest,self.files,"2")
        applied=apply_files(self.dest,changes)
        restore_files(self.dest,changes,applied)
        self.assertEqual((self.dest/"extensions/mrk.js").read_bytes(),b"one\n")
        self.assertEqual(json.loads((self.dest/STATE).read_bytes())["version"],"1")
    def test_concurrent_change(self):
        self.apply()
        (self.root/"code.js").write_bytes(b"two\n")
        changes=plan_files(self.root,self.dest,self.files,"2")
        (self.dest/"extensions/mrk.js").write_bytes(b"changed")
        with self.assertRaises(RuntimeError):
            apply_files(self.dest,changes)
        self.assertEqual((self.dest/"extensions/mrk.js").read_bytes(),b"changed")
    def test_update_requires_install(self):
        with self.assertRaises(ValueError):
            plan_files(self.root,self.dest,self.files,"2","update")
    def test_uninstall_only_own_roles(self):
        old={"modelRoles":{"keep":"x/y",grant_key("a/b"):"a/b"},"task.perCallModel":"on"}
        self.assertEqual(uninstall_settings(old),{"modelRoles":{"keep":"x/y"}})
