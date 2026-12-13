import json
import tempfile
import unittest
from pathlib import Path

from riven_pipeline.photorealism.validate_identity_profiles import validate

ROOT = Path(__file__).resolve().parents[1] / "riven_pipeline" / "photorealism"

class IdentityProfileTests(unittest.TestCase):
    def test_repository_profiles_are_complete_and_distinct(self):
        report = validate(ROOT)
        self.assertEqual(report["status"], "PASS", report["errors"])
        self.assertEqual(report["character_count"], 3)
        self.assertEqual({item["character"] for item in report["characters"]},
                         {"RIVEN", "NYRA", "ALTHEA"})

    def test_duplicate_eye_identity_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "characters").mkdir()
            profiles = json.loads((ROOT / "identity_profiles.json").read_text())
            profiles["characters"]["NYRA"]["eyes"] = profiles["characters"]["RIVEN"]["eyes"]
            (root / "identity_profiles.json").write_text(json.dumps(profiles))
            for name in ("RIVEN", "NYRA", "ALTHEA"):
                config = json.loads((ROOT / "characters" / f"{name.lower()}.json").read_text())
                (root / "characters" / f"{name.lower()}.json").write_text(json.dumps(config))
            report = validate(root)
            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(any("eyes duplicates" in error for error in report["errors"]))

if __name__ == "__main__":
    unittest.main()
