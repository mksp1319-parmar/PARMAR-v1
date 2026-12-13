import json
import tempfile
import unittest
from pathlib import Path

from riven_pipeline.photorealism.validate_identity_profiles import EXPECTED, validate

ROOT = Path(__file__).resolve().parents[1] / "riven_pipeline" / "photorealism"


class IdentityProfileTests(unittest.TestCase):
    def _copy_fixture(self, root, profiles):
        (root / "characters").mkdir()
        (root / "identity_profiles.json").write_text(json.dumps(profiles))
        for name in EXPECTED:
            source = ROOT / "characters" / f"{name.lower()}.json"
            (root / "characters" / source.name).write_text(source.read_text())

    def _set_generator_gender(self, root, name, gender):
        path = root / "characters" / f"{name.lower()}.json"
        config = json.loads(path.read_text())
        config["gender"] = gender
        path.write_text(json.dumps(config))

    def test_repository_profiles_are_complete_and_distinct(self):
        report = validate(ROOT)
        self.assertEqual(report["status"], "PASS", report["errors"])
        self.assertEqual(report["character_count"], 13)
        self.assertEqual({item["character"] for item in report["characters"]}, EXPECTED)
        self.assertTrue(all(item["fixed_role"] is False for item in report["characters"]))

    def test_arvian_must_use_masculine_generator_setting(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            profiles = json.loads((ROOT / "identity_profiles.json").read_text())
            self._copy_fixture(root, profiles)
            self._set_generator_gender(root, "ARVIAN", 0)
            report = validate(root)
            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(any("ARVIAN: presentation 'masculine' requires generator gender 1" in e
                                for e in report["errors"]))

    def test_nexra_must_use_feminine_generator_setting(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            profiles = json.loads((ROOT / "identity_profiles.json").read_text())
            self._copy_fixture(root, profiles)
            self._set_generator_gender(root, "NEXRA", 1)
            report = validate(root)
            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(any("NEXRA: presentation 'feminine' requires generator gender 0" in e
                                for e in report["errors"]))

    def test_duplicate_eye_identity_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            profiles = json.loads((ROOT / "identity_profiles.json").read_text())
            profiles["characters"]["NYRA"]["eyes"] = profiles["characters"]["RIVEN"]["eyes"]
            self._copy_fixture(root, profiles)
            report = validate(root)
            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(any("eyes duplicates" in error for error in report["errors"]))

    def test_fixed_role_field_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            profiles = json.loads((ROOT / "identity_profiles.json").read_text())
            profiles["characters"]["ALTHEA"]["role"] = "Central Coordinator"
            self._copy_fixture(root, profiles)
            report = validate(root)
            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(any("fixed-role fields are forbidden" in error for error in report["errors"]))


if __name__ == "__main__":
    unittest.main()
