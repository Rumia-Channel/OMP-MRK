import unittest
from install import configured_models, grant_key, plan_settings

def config():
    return {"schemaVersion":1, "enabled":True, "models":{"routine":["a/flash"],"lead":["b/swe"],"spare":["c/unused"]}, "routes":{"routine":["routine"]}, "disabledRoles":[], "advisors":{"enabled":True,"profiles":{"standard":"lead"}}}

class SettingsTests(unittest.TestCase):
    def test_new_install(self):
        changes = plan_settings(config(), {})
        self.assertEqual(changes["task.perCallModel"], "on")
        self.assertIs(changes["task.structured"], True)
        self.assertEqual(set(changes["modelRoles"].values()), {"a/flash","b/swe"})
        self.assertNotIn("task.perCallModelAllow", changes)

    def test_preserve_existing(self):
        old = {"modelRoles":{"default":"old/model"}, "task.perCallModelAllow":["old/model"]}
        changes = plan_settings(config(), old)
        self.assertEqual(changes["modelRoles"]["default"], "old/model")
        self.assertEqual(changes["task.perCallModelAllow"], ["old/model","a/flash","b/swe"])

    def test_explicit_empty_list(self):
        self.assertEqual(plan_settings(config(), {"task.perCallModelAllow":[]})["task.perCallModelAllow"], ["a/flash","b/swe"])

    def test_sync_after_change(self):
        c = config()
        old = plan_settings(c, {})
        c["models"]["routine"] = ["new/flash"]
        change = plan_settings(c, old)
        self.assertNotIn(grant_key("a/flash"), change["modelRoles"])
        self.assertEqual(change["modelRoles"][grant_key("new/flash")], "new/flash")

    def test_disabled(self):
        c = config()
        c["disabledRoles"] = ["lead"]
        self.assertEqual(configured_models(c), ["a/flash"])

    def test_glob_rejected(self):
        c = config()
        c["models"]["routine"] = ["a/*"]
        with self.assertRaises(ValueError): plan_settings(c, {})

    def test_conflicting_agent_override(self):
        with self.assertRaises(ValueError): plan_settings(config(), {"task.agentModelOverrides":{"mrk-worker":"x/y"}})

    def test_idempotence(self):
        self.assertEqual(plan_settings(config(), plan_settings(config(), {})), {})

    def test_disabled_mrk_removes_own_roles_only(self):
        c = config()
        c["enabled"] = False
        self.assertEqual(plan_settings(c, {"modelRoles":{"default":"x/y", grant_key("a/flash"):"a/flash"}}), {"modelRoles":{"default":"x/y"}})

if __name__ == "__main__":
    unittest.main()
