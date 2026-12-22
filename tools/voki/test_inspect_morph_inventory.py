import importlib.util
import json
import struct
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "voki" / "inspect_morph_inventory.py"
SPEC = importlib.util.spec_from_file_location("voki_morph_inventory", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def make_glb(gltf, binary):
    json_chunk = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_chunk += b" " * ((4 - len(json_chunk) % 4) % 4)
    binary += b"\0" * ((4 - len(binary) % 4) % 4)
    chunks = struct.pack("<I4s", len(json_chunk), b"JSON") + json_chunk
    chunks += struct.pack("<I4s", len(binary), b"BIN\0") + binary
    total = 12 + len(chunks)
    return struct.pack("<III", 0x46546C67, 2, total) + chunks


class MorphGeometryAuditTests(unittest.TestCase):
    def test_animation_intent_inventory_matches_runtime_clip_resolution(self):
        clips = [
            "fall", "idle", "idle_breathe", "idle_fidget", "idle_look",
            "jump", "land", "run", "strafe_left", "strafe_right", "walk", "walk_back",
        ]
        report = MODULE.summarize_animation_intents(clips)
        self.assertEqual(
            report["animation_intents_available"],
            ["idle", "walk", "run", "look", "fidget", "jump", "fall", "land"],
        )
        self.assertEqual(
            report["animation_intents_missing"],
            ["greet", "wave", "talk", "listen", "think", "nod", "gesture", "celebrate"],
        )

    def test_neutral_silence_is_counted_as_an_implicit_viseme_state(self):
        found = {name for name in MODULE.VISEMES if name != "viseme_sil"}
        report = MODULE.summarize_visemes(found)
        self.assertEqual(report["speech_viseme_morph_count"], 14)
        self.assertEqual(report["speech_visemes_implicit"], ["viseme_sil"])
        self.assertEqual(report["speech_visemes_unavailable"], [])
        self.assertTrue(report["complete_15_viseme_set"])
        self.assertFalse(report["complete_15_viseme_morph_set"])


    def test_measures_nonzero_and_zero_position_delta(self):
        binary = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
        binary += struct.pack("<9f", 0, 0, 0, 0.1, 0, 0, 0, 0, 0)
        gltf = {
            "asset": {"version": "2.0"},
            "buffers": [{"byteLength": len(binary)}],
            "bufferViews": [
                {"buffer": 0, "byteOffset": 0, "byteLength": 36},
                {"buffer": 0, "byteOffset": 36, "byteLength": 36},
            ],
            "accessors": [
                {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"},
                {"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC3"},
            ],
            "meshes": [{"name": "Face", "extras": {"targetNames": ["smile"]},
                        "primitives": [{"attributes": {"POSITION": 0},
                                        "targets": [{"POSITION": 1}]}]}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tiny.glb"
            path.write_bytes(make_glb(gltf, binary))
            parsed, bin_data = MODULE.parse_glb(path)
            measured = MODULE.measure_position_delta(parsed, bin_data, 0, 1)
            self.assertEqual(measured["vertex_count"], 3)
            self.assertEqual(measured["affected_vertex_count"], 1)
            self.assertAlmostEqual(measured["max_delta"], 0.1, places=6)
            self.assertAlmostEqual(measured["mean_affected_delta"], 0.1, places=6)
            self.assertTrue(measured["has_nonzero_deformation"])

    def test_sparse_accessor_is_decoded(self):
        # Two VEC3 entries, base accessor is sparse and starts as zeros.
        binary = struct.pack("<B", 1) + b"\0\0\0" + struct.pack("<3f", 0.2, 0.0, 0.0)
        gltf = {
            "bufferViews": [
                {"buffer": 0, "byteOffset": 0, "byteLength": 1},
                {"buffer": 0, "byteOffset": 4, "byteLength": 12},
            ],
            "accessors": [{
                "componentType": 5126, "count": 2, "type": "VEC3",
                "sparse": {"count": 1,
                           "indices": {"bufferView": 0, "componentType": 5121},
                           "values": {"bufferView": 1}},
            }],
        }
        decoded = MODULE.read_accessor(gltf, binary, 0)
        self.assertEqual(decoded, [(0.0, 0.0, 0.0), (0.20000000298023224, 0.0, 0.0)])


    def test_normalized_signed_integer_accessor_decodes_real_units(self):
        # CharacterCreator stores morph POSITION deltas as normalized signed int16.
        binary = struct.pack("<6h", 16384, 0, 0, -32768, 32767, 0)
        gltf = {
            "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(binary)}],
            "accessors": [{
                "bufferView": 0, "componentType": 5122, "count": 2,
                "type": "VEC3", "normalized": True,
            }],
        }
        decoded = MODULE.read_accessor(gltf, binary, 0)
        self.assertAlmostEqual(decoded[0][0], 16384 / 32767, places=7)
        self.assertEqual(decoded[1], (-1.0, 1.0, 0.0))

    def test_sparse_normalized_morph_delta_is_measured_in_model_units(self):
        # Base positions are float32. One sparse normalized int16 delta moves one vertex
        # by approximately 0.5 model units, not 16384 raw integer units.
        binary = struct.pack("<6f", 0, 0, 0, 1, 0, 0)
        binary += bytes((1, 0, 0, 0))
        binary += struct.pack("<3h", 16384, 0, 0)
        gltf = {
            "bufferViews": [
                {"buffer": 0, "byteOffset": 0, "byteLength": 24},
                {"buffer": 0, "byteOffset": 24, "byteLength": 1},
                {"buffer": 0, "byteOffset": 28, "byteLength": 6},
            ],
            "accessors": [
                {"bufferView": 0, "componentType": 5126, "count": 2, "type": "VEC3"},
                {
                    "componentType": 5122, "count": 2, "type": "VEC3", "normalized": True,
                    "sparse": {
                        "count": 1,
                        "indices": {"bufferView": 1, "componentType": 5121},
                        "values": {"bufferView": 2},
                    },
                },
            ],
        }
        measured = MODULE.measure_position_delta(gltf, binary, 0, 1)
        self.assertEqual(measured["affected_vertex_count"], 1)
        self.assertAlmostEqual(measured["max_delta"], 16384 / 32767, places=7)
        self.assertLess(measured["max_delta"], 1.0)

    def test_rejects_out_of_bounds_accessor(self):
        gltf = {
            "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 4}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 2, "type": "VEC3"}],
        }
        with self.assertRaisesRegex(ValueError, "exceeds its bufferView"):
            MODULE.read_accessor(gltf, b"\0" * 8, 0)


if __name__ == "__main__":
    unittest.main()
