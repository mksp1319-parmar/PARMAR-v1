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

    def test_facial_candidate_group_separates_names_from_measured_geometry(self):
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
            "meshes": [{"name": "Face", "extras": {"targetNames": ["smile", "frown"]},
                        "primitives": [{"attributes": {"POSITION": 0},
                                        "targets": [{"POSITION": 1}, {}]}]}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tiny.glb"
            path.write_bytes(make_glb(gltf, binary))
            report = MODULE.inventory_character("ALTHEA", path)
        group = report["facial_morph_geometry_by_group"]["expression_other"]
        self.assertEqual(group["named_candidate_count"], 2)
        candidates = {item["name"]: item for item in group["candidates"]}
        self.assertTrue(candidates["smile"]["geometry_verified"])
        self.assertEqual(candidates["smile"]["nonzero_instance_count"], 1)
        self.assertFalse(candidates["frown"]["geometry_verified"])
        self.assertEqual(candidates["frown"]["measured_instance_count"], 0)

    def test_contract_uses_fourteen_speech_visemes_and_neutral_silence(self):
        self.assertEqual(len(MODULE.VISEMES), 14)
        self.assertNotIn('viseme_sil', MODULE.VISEMES)
        result = MODULE.summarize_viseme_deformation(MODULE.VISEMES, [])
        self.assertEqual(result['required_speech_viseme_count'], 14)
        self.assertEqual(result['speech_visemes_missing'], list(MODULE.VISEMES))
    def test_viseme_requires_measured_nonzero_position_deformation(self):
        visemes = ("viseme_A", "viseme_B", "viseme_C", "viseme_D")
        rows = [
            {"name": "viseme_A", "measurement": {"has_nonzero_deformation": True}},
            {"name": "viseme_B", "measurement": {"has_nonzero_deformation": False}},
            {"name": "viseme_C", "measurement": None},
        ]
        result = MODULE.summarize_viseme_deformation(visemes, rows)
        self.assertEqual(result["speech_visemes_verified_nonzero"], ["viseme_A"])
        self.assertEqual(result["speech_visemes_zero_deformation"], ["viseme_B"])
        self.assertEqual(result["speech_visemes_unmeasured"], ["viseme_C"])
        self.assertEqual(result["speech_visemes_missing"], ["viseme_D"])
        self.assertFalse(result["complete_14_speech_viseme_set"])
        self.assertEqual(result["verified_speech_viseme_count"], 1)

    def test_duplicate_viseme_instances_pass_only_if_one_has_real_deformation(self):
        visemes = ("viseme_A",)
        rows = [
            {"name": "viseme_A", "measurement": {"has_nonzero_deformation": False}},
            {"name": "viseme_A", "measurement": {"has_nonzero_deformation": True}},
        ]
        result = MODULE.summarize_viseme_deformation(visemes, rows)
        self.assertEqual(result["speech_visemes_verified_nonzero"], ["viseme_A"])
        self.assertTrue(result["complete_14_speech_viseme_set"])

    def test_rejects_sparse_indices_outside_buffer_view(self):
        gltf = {
            'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': 0},
                            {'buffer': 0, 'byteOffset': 4, 'byteLength': 12}],
            'accessors': [{'componentType': 5126, 'count': 1, 'type': 'VEC3',
                           'sparse': {'count': 1,
                                      'indices': {'bufferView': 0, 'componentType': 5121},
                                      'values': {'bufferView': 1}}}],
        }
        with self.assertRaisesRegex(ValueError, 'Sparse indices exceed their bufferView'):
            MODULE.read_accessor(gltf, b'\\0' * 16, 0)

    def test_rejects_sparse_values_outside_buffer_view(self):
        gltf = {
            'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': 1},
                            {'buffer': 0, 'byteOffset': 4, 'byteLength': 8}],
            'accessors': [{'componentType': 5126, 'count': 1, 'type': 'VEC3',
                           'sparse': {'count': 1,
                                      'indices': {'bufferView': 0, 'componentType': 5121},
                                      'values': {'bufferView': 1}}}],
        }
        with self.assertRaisesRegex(ValueError, 'Sparse values exceed their bufferView'):
            MODULE.read_accessor(gltf, b'\\0' * 16, 0)
    def test_rejects_out_of_bounds_accessor(self):
        gltf = {
            "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 4}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 2, "type": "VEC3"}],
        }
        with self.assertRaisesRegex(ValueError, "exceeds its bufferView"):
            MODULE.read_accessor(gltf, b"\0" * 8, 0)


    def test_face_shape_sliders_are_not_runtime_expression_candidates(self):
        binary = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
        gltf = {
            "asset": {"version": "2.0"},
            "buffers": [{"byteLength": len(binary)}],
            "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(binary)}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}],
            "meshes": [{
                "name": "Face",
                "extras": {"targetNames": ["face_lips_decr", "face_eye_size_incr", "blink_left", "smile"]},
                "primitives": [{
                    "attributes": {"POSITION": 0},
                    "targets": [{}, {}, {}, {}],
                }],
            }],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "customization.glb"
            path.write_bytes(make_glb(gltf, binary))
            report = MODULE.inventory_character("ALTHEA", path)

        groups = report["facial_morph_geometry_by_group"]
        self.assertEqual(groups["facial_customization"]["named_candidate_count"], 2)
        self.assertEqual(
            {item["name"] for item in groups["facial_customization"]["candidates"]},
            {"face_lips_decr", "face_eye_size_incr"},
        )
        runtime_names = {
            item["name"]
            for group, evidence in groups.items()
            if group != "facial_customization"
            for item in evidence["candidates"]
        }
        self.assertNotIn("face_lips_decr", runtime_names)
        self.assertNotIn("face_eye_size_incr", runtime_names)
        self.assertIn("blink_left", runtime_names)
        self.assertIn("smile", runtime_names)


if __name__ == "__main__":
    unittest.main()
