import json
import struct
import tempfile
import unittest
from pathlib import Path

from riven_pipeline.photorealism.validate_candidate import BODY_REGIONS, VISEMES, EXPRESSIONS, inspect
from riven_pipeline.photorealism.viseme_meshes import (\n    activate_viseme, collect_viseme_meshes, missing_visemes, reset_visemes,\n)\n
def make_glb(path: Path, *, omit_joint=None):
    nodes=[]
    joints=[]
    for region, aliases in BODY_REGIONS.items():
        name=aliases[0]
        if region == omit_joint:
            continue
        joints.append(len(nodes))
        nodes.append({"name": name})
    for side, suffix in (("left","_L"),("right","_R")):
        for digit in ("thumb","index","middle","ring","pinky"):
            joints.append(len(nodes))
            nodes.append({"name": f"mixamorig:{side.title()}Hand{digit.title()}1"})
    # Pad to the minimum humanoid joint count without inventing extra semantic regions.
    while len(nodes)<40:
        joints.append(len(nodes))
        nodes.append({"name": f"extra_joint_{len(nodes)}"})
    targets=sorted(VISEMES | EXPRESSIONS)
    doc={
        "asset":{"version":"2.0"},
        "nodes":nodes,
        "skins":[{"joints":joints}],
        "meshes":[{"extras":{"targetNames":targets},"primitives":[
            {"attributes":{"POSITION":0,"JOINTS_0":2,"WEIGHTS_0":3},"indices":1}
        ]}],
        "accessors":[{"count":80001,"min":[-0.4,-0.3,0.0],"max":[0.4,0.3,1.8]},{"count":240000},{"count":80001},{"count":80001}],
        "images":[{"uri":"skin.png"},{"uri":"hair.png"},{"uri":"fabric.png"}],
        "animations":[{"name":"idle"},{"name":"walk"},{"name":"run"}]
    }
    payload=json.dumps(doc,separators=(",",":")).encode("utf-8")
    payload += b" " * ((4-len(payload)%4)%4)
    total=12+8+len(payload)
    path.write_bytes(struct.pack("<III",0x46546C67,2,total)+struct.pack("<II",len(payload),0x4E4F534A)+payload)

class CandidateValidationTests(unittest.TestCase):
    def test_full_body_rig_and_face_data_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"candidate.glb"
            make_glb(path)
            report=inspect(path)
            self.assertEqual(report["status"],"PASS",report["errors"])
            self.assertEqual(report["missing_full_body_rig_regions"],[])
            self.assertEqual(len(report["speech_visemes_found"]),14)

    def test_missing_vertex_skinning_attributes_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"candidate.glb"
            make_glb(path)
            data=path.read_bytes()
            doc_start=20
            doc_end=struct.unpack_from("<I",data,12)[0]+20
            doc=json.loads(data[doc_start:doc_end].decode().rstrip(" "))
            doc["meshes"][0]["primitives"][0]["attributes"].pop("WEIGHTS_0")
            payload=json.dumps(doc,separators=(",",":")).encode()
            payload+=b" " * ((4-len(payload)%4)%4)
            path.write_bytes(struct.pack("<III",0x46546C67,2,12+8+len(payload))+struct.pack("<II",len(payload),0x4E4F534A)+payload)
            report=inspect(path)
            self.assertEqual(report["status"],"FAIL")
            self.assertTrue(any("missing JOINTS_0/WEIGHTS_0" in issue for issue in report["skinning_issues"]))

    def test_missing_left_foot_fails_full_body_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"candidate.glb"
            make_glb(path,omit_joint="left_foot")
            report=inspect(path)
            self.assertEqual(report["status"],"FAIL")
            self.assertIn("left_foot",report["missing_full_body_rig_regions"])
            self.assertTrue(any("Full-body rig missing semantic regions" in error for error in report["errors"]))

    def test_degenerate_mesh_bounds_fail_full_body_geometry_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"candidate.glb"
            make_glb(path)
            data=path.read_bytes()
            doc_start=20
            doc_end=struct.unpack_from("<I",data,12)[0]+20
            doc=json.loads(data[doc_start:doc_end].decode().rstrip(" "))
            doc["accessors"][0]["min"]=[0.0,0.0,0.0]
            doc["accessors"][0]["max"]=[0.01,0.01,0.01]
            payload=json.dumps(doc,separators=(",",":")).encode()
            payload+=b" " * ((4-len(payload)%4)%4)
            path.write_bytes(struct.pack("<III",0x46546C67,2,12+8+len(payload))+struct.pack("<II",len(payload),0x4E4F534A)+payload)
            report=inspect(path)
            self.assertEqual(report["status"],"FAIL")
            self.assertTrue(any("Mesh bounds are degenerate" in error for error in report["errors"]))

    def test_missing_left_index_finger_fails_hand_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"candidate.glb"
            make_glb(path)
            doc_bytes=path.read_bytes()
            # Rebuild the tiny fixture with the left index joint omitted.
            nodes=[]
            joints=[]
            for region, aliases in BODY_REGIONS.items():
                joints.append(len(nodes)); nodes.append({"name":aliases[0]})
            for side in ("left","right"):
                for digit in ("thumb","index","middle","ring","pinky"):
                    if side=="left" and digit=="index":
                        continue
                    joints.append(len(nodes)); nodes.append({"name":f"{side}_{digit}_{'L' if side=='left' else 'R'}"})
            while len(nodes)<40:
                joints.append(len(nodes)); nodes.append({"name":f"extra_joint_{len(nodes)}"})
            targets=sorted(VISEMES | EXPRESSIONS)
            doc={"asset":{"version":"2.0"},"nodes":nodes,"skins":[{"joints":joints}],
                 "meshes":[{"extras":{"targetNames":targets},"primitives":[{"attributes":{"POSITION":0},"indices":1}]}],
                 "accessors":[{"count":80001,"min":[-0.3,-0.2,0.0],"max":[0.3,0.2,1.8]},{"count":240000}],
                 "images":[{"uri":"skin.png"},{"uri":"hair.png"},{"uri":"fabric.png"}],
                 "animations":[{"name":"idle"},{"name":"walk"},{"name":"run"}]}
            payload=json.dumps(doc,separators=(",",":")).encode()
            payload+=b" " * ((4-len(payload)%4)%4)
            path.write_bytes(struct.pack("<III",0x46546C67,2,12+8+len(payload))+struct.pack("<II",len(payload),0x4E4F534A)+payload)
            report=inspect(path)
            self.assertEqual(report["status"],"FAIL")
            self.assertIn("left_index_finger",report["missing_finger_joint_regions"])

    def test_missing_toes_fails_full_body_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"candidate.glb"
            make_glb(path,omit_joint="right_toes")
            report=inspect(path)
            self.assertEqual(report["status"],"FAIL")
            self.assertIn("right_toes",report["missing_full_body_rig_regions"])


class _FakeKeyBlock:
    def __init__(self, name, value=0.0):
        self.name = name
        self.value = value


class _FakeMesh:
    def __init__(self, name, *key_names):
        from types import SimpleNamespace
        self.name = name
        self.data = SimpleNamespace(
            shape_keys=SimpleNamespace(
                key_blocks=[_FakeKeyBlock(key_name) for key_name in key_names]
            )
        )


class VisemeMeshOwnershipTests(unittest.TestCase):
    VISEMES = ("viseme_A", "viseme_B", "viseme_C")

    def test_visemes_can_be_distributed_across_multiple_meshes(self):
        face = _FakeMesh("Face", "Basis", "viseme_A", "viseme_B")
        teeth = _FakeMesh("Teeth", "Basis", "viseme_C")
        owners = collect_viseme_meshes([face, teeth], self.VISEMES)
        self.assertEqual(owners["viseme_A"], [face])
        self.assertEqual(owners["viseme_B"], [face])
        self.assertEqual(owners["viseme_C"], [teeth])
        self.assertEqual(missing_visemes(owners), [])

    def test_same_viseme_is_activated_on_every_owning_mesh(self):
        face = _FakeMesh("Face", "viseme_A")
        teeth = _FakeMesh("Teeth", "viseme_A")
        owner_names = activate_viseme([face, teeth], "viseme_A", self.VISEMES)
        self.assertEqual(owner_names, ["Face", "Teeth"])
        self.assertEqual(face.data.shape_keys.key_blocks[0].value, 1.0)
        self.assertEqual(teeth.data.shape_keys.key_blocks[0].value, 1.0)

    def test_activation_resets_previous_visemes_across_all_meshes(self):
        face = _FakeMesh("Face", "viseme_A", "viseme_B")
        teeth = _FakeMesh("Teeth", "viseme_B", "viseme_C")
        face.data.shape_keys.key_blocks[0].value = 0.75
        face.data.shape_keys.key_blocks[1].value = 0.25
        teeth.data.shape_keys.key_blocks[0].value = 0.5
        teeth.data.shape_keys.key_blocks[1].value = 0.9

        activate_viseme([face, teeth], "viseme_C", self.VISEMES)

        self.assertEqual(
            [key.value for key in face.data.shape_keys.key_blocks],
            [0.0, 0.0],
        )
        self.assertEqual(
            [key.value for key in teeth.data.shape_keys.key_blocks],
            [0.0, 1.0],
        )

    def test_missing_visemes_are_reported_exactly(self):
        face = _FakeMesh("Face", "viseme_A")
        owners = collect_viseme_meshes([face], self.VISEMES)
        self.assertEqual(missing_visemes(owners), ["viseme_B", "viseme_C"])

    def test_activation_of_missing_viseme_fails_clearly(self):
        face = _FakeMesh("Face", "viseme_A")
        with self.assertRaisesRegex(ValueError, "viseme_B.*Missing canonical visemes"):
            activate_viseme([face], "viseme_B", self.VISEMES)

    def test_reset_neutralizes_all_canonical_keys_on_every_mesh(self):
        face = _FakeMesh("Face", "viseme_A", "smile", "viseme_B")
        teeth = _FakeMesh("Teeth", "viseme_B")
        face.data.shape_keys.key_blocks[0].value = 0.8
        face.data.shape_keys.key_blocks[2].value = 0.6
        teeth.data.shape_keys.key_blocks[0].value = 1.0
        reset_visemes([face, teeth], self.VISEMES)
        self.assertEqual(face.data.shape_keys.key_blocks[0].value, 0.0)
        self.assertEqual(face.data.shape_keys.key_blocks[2].value, 0.0)
        self.assertEqual(teeth.data.shape_keys.key_blocks[0].value, 0.0)

if __name__ == "__main__":
    unittest.main()
