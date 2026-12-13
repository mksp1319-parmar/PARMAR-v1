import json
import struct
import tempfile
import unittest
from pathlib import Path

from riven_pipeline.photorealism.validate_candidate import BODY_REGIONS, VISEMES, EXPRESSIONS, inspect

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

if __name__ == "__main__":
    unittest.main()
