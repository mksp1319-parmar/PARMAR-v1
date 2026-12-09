import json
import struct
import tempfile
import unittest
from pathlib import Path

from inspect_voki_morphs import (
    CANONICAL_VISEMES,
    GLB_MAGIC,
    JSON_CHUNK,
    inventory_morphs,
    read_glb_json,
)


def make_glb(document):
    payload = json.dumps(document).encode("utf-8")
    payload += b" " * ((4 - len(payload) % 4) % 4)
    total = 12 + 8 + len(payload)
    return GLB_MAGIC + struct.pack("<II", 2, total) + struct.pack("<II", len(payload), JSON_CHUNK) + payload


class VokiMorphAuditTests(unittest.TestCase):
    def test_reports_exact_canonical_visemes_without_guessing(self):
        names = ["blink", "mouthSmileLeft", "viseme_PP", "viseme_aa"]
        doc = {
            "meshes": [{
                "extras": {"targetNames": names},
                "primitives": [{"targets": [{}, {}, {}, {}]}],
            }]
        }
        report = inventory_morphs(doc)
        self.assertEqual(report["morph_target_name_count"], 4)
        self.assertEqual(report["speech_visemes"]["found"], ["viseme_PP", "viseme_aa"])
        self.assertEqual(
            report["speech_visemes"]["missing"],
            [f"viseme_{name}" for name in CANONICAL_VISEMES if f"viseme_{name}" not in names],
        )
        self.assertIn("blink", report["face_morph_candidates"]["blink"])
        self.assertIn("mouthSmileLeft", report["face_morph_candidates"]["smile"])
        self.assertFalse(report["speech_visemes"]["complete"])

    def test_counts_unnamed_targets_instead_of_inventing_names(self):
        report = inventory_morphs({
            "meshes": [{"primitives": [{"targets": [{}, {}, {}]}]}]
        })
        self.assertEqual(report["morph_target_name_count"], 0)
        self.assertEqual(report["unnamed_morph_target_count"], 3)
        self.assertEqual(report["speech_visemes"]["found_count"], 0)

    def test_reads_glb_json_chunk(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.glb"
            path.write_bytes(make_glb({"meshes": []}))
            self.assertEqual(read_glb_json(path), {"meshes": []})

    def test_rejects_invalid_glb_header(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.glb"
            path.write_bytes(b"not-a-glb")
            with self.assertRaises(ValueError):
                read_glb_json(path)


if __name__ == "__main__":
    unittest.main()
