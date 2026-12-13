import struct
import unittest

from riven_pipeline.photorealism.skinning_validation import validate_skinning


def fixture(weights=(1.0, 0.0, 0.0, 0.0), joints=(0, 0, 0, 0)):
    binary = struct.pack("<3f", 0.0, 0.0, 0.0)
    pos_offset = 0
    binary += struct.pack("<4B", *joints)
    joints_offset = 12
    binary += struct.pack("<4f", *weights)
    weights_offset = 16
    doc = {
        "nodes": [{"name": "Head", "mesh": 0, "skin": 0}],
        "skins": [{"joints": [0]}],
        "meshes": [{"primitives": [{"attributes": {
            "POSITION": 0, "JOINTS_0": 1, "WEIGHTS_0": 2
        }}]}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": pos_offset, "byteLength": 12},
            {"buffer": 0, "byteOffset": joints_offset, "byteLength": 4},
            {"buffer": 0, "byteOffset": weights_offset, "byteLength": 16},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 1, "type": "VEC3"},
            {"bufferView": 1, "componentType": 5121, "count": 1, "type": "VEC4"},
            {"bufferView": 2, "componentType": 5126, "count": 1, "type": "VEC4"},
        ],
    }
    return doc, binary


class SkinningValidationTests(unittest.TestCase):
    def test_valid_vertex_weights_are_decoded_and_reported(self):
        doc, binary = fixture()
        report = validate_skinning(doc, binary)
        self.assertEqual(report["status"], "PASS", report["issues"])
        self.assertEqual(report["primitives"][0]["weighted_vertex_count_by_region"]["head"], 1)
        self.assertEqual(report["primitives"][0]["zero_weight_vertex_count"], 0)

    def test_named_limb_joint_without_vertex_weights_fails(self):
        doc, binary = fixture()
        doc["nodes"].append({"name": "LeftUpperArm"})
        doc["skins"][0]["joints"].append(1)
        report = validate_skinning(doc, binary)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("left_upper_arm", report["issues"][0])


    def test_body_region_coverage_can_be_distributed_across_primitives(self):
        doc, binary = fixture()
        doc["nodes"].append({"name": "LeftUpperArm"})
        doc["skins"][0]["joints"].append(1)
        doc["meshes"][0]["primitives"].append({"attributes": {
            "POSITION": 3, "JOINTS_0": 4, "WEIGHTS_0": 5
        }})
        binary += struct.pack("<3f", 1.0, 0.0, 0.0)
        binary += struct.pack("<4B", 1, 0, 0, 0)
        binary += struct.pack("<4f", 1.0, 0.0, 0.0, 0.0)
        doc["bufferViews"].extend([
            {"buffer": 0, "byteOffset": 32, "byteLength": 12},
            {"buffer": 0, "byteOffset": 44, "byteLength": 4},
            {"buffer": 0, "byteOffset": 48, "byteLength": 16},
        ])
        doc["accessors"].extend([
            {"bufferView": 3, "componentType": 5126, "count": 1, "type": "VEC3"},
            {"bufferView": 4, "componentType": 5121, "count": 1, "type": "VEC4"},
            {"bufferView": 5, "componentType": 5126, "count": 1, "type": "VEC4"},
        ])
        report = validate_skinning(doc, binary)
        self.assertEqual(report["status"], "PASS", report["issues"])
        self.assertEqual(len(report["primitives"]), 2)

    def test_invalid_joint_slot_fails(self):
        doc, binary = fixture(joints=(1, 0, 0, 0))
        report = validate_skinning(doc, binary)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("invalid skin joint slot", report["issues"][0])

    def test_weights_must_sum_to_one(self):
        doc, binary = fixture(weights=(0.4, 0.1, 0.0, 0.0))
        report = validate_skinning(doc, binary)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("weights sum", report["issues"][0])

    def test_zero_weight_vertices_are_rejected(self):
        doc, binary = fixture(weights=(0.0, 0.0, 0.0, 0.0))
        report = validate_skinning(doc, binary)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("no effective skin weights", report["issues"][0])

    def test_accessor_outside_binary_is_rejected(self):
        doc, binary = fixture()
        doc["bufferViews"][2]["byteLength"] = 4
        report = validate_skinning(doc, binary)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("outside its bufferView", report["issues"][0])

    def test_non_finite_weights_are_rejected(self):
        doc, binary = fixture(weights=(float("nan"), 0.0, 0.0, 0.0))
        report = validate_skinning(doc, binary)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("non-finite", report["issues"][0])

    def test_each_mesh_is_checked_against_its_attached_skin(self):
        doc, binary = fixture()
        doc["nodes"].append({"name": "OtherHead", "mesh": 1, "skin": 1})
        doc["skins"].append({"joints": [1]})
        doc["meshes"].append(doc["meshes"][0])
        doc["nodes"][1]["name"] = "OtherHead"
        report = validate_skinning(doc, binary)
        self.assertEqual(report["status"], "PASS", report["issues"])
        self.assertEqual(len(report["primitives"]), 2)


if __name__ == "__main__":
    unittest.main()
