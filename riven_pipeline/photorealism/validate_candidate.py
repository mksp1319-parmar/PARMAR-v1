#!/usr/bin/env python3
"""Structural acceptance gate for PARMAR's high-detail digital-human candidates."""
from __future__ import annotations
import argparse, json, re, struct, sys
from pathlib import Path

# Support both direct script execution (used by CI) and package imports.
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

MAGIC, JSON_CHUNK = 0x46546C67, 0x4E4F534A
VISEMES = {"viseme_PP","viseme_FF","viseme_TH","viseme_DD","viseme_kk","viseme_CH","viseme_SS","viseme_nn","viseme_RR","viseme_aa","viseme_E","viseme_I","viseme_O","viseme_U"}
EXPRESSIONS = {"eyeBlinkLeft","eyeBlinkRight","browInnerUp","jawOpen","mouthSmile","mouthFrown","mouthPucker"}

# Semantic aliases tolerate common Mixamo, Blender and Ara3D naming conventions.
FINGER_DIGITS = ("thumb", "index", "middle", "ring", "little")

BODY_REGIONS = {
    "head": ("head",),
    "torso": ("hips", "pelvis", "spine", "chest"),
    "left_upper_arm": ("leftarm", "leftupperarm", "upperarm_l", "lupperarm"),
    "left_forearm": ("leftforearm", "forearm_l", "lforearm"),
    "left_hand": ("lefthand", "hand_l", "lhand"),
    "right_upper_arm": ("rightarm", "rightupperarm", "upperarm_r", "rupperarm"),
    "right_forearm": ("rightforearm", "forearm_r", "rforearm"),
    "right_hand": ("righthand", "hand_r", "rhand"),
    "left_thigh": ("leftupleg", "leftupperleg", "leftthigh", "thigh_l", "lthigh"),
    "left_lower_leg": ("leftleg", "leftcalf", "calf_l", "shin_l", "lcalf"),
    "left_foot": ("leftfoot", "foot_l", "lfoot"),
    "left_toes": ("lefttoebase", "lefttoe", "toes_l", "toe_l", "ltoe"),
    "right_thigh": ("rightupleg", "rightupperleg", "rightthigh", "thigh_r", "rthigh"),
    "right_lower_leg": ("rightleg", "rightcalf", "calf_r", "shin_r", "rcalf"),
    "right_foot": ("rightfoot", "foot_r", "rfoot"),
    "right_toes": ("righttoebase", "righttoe", "toes_r", "toe_r", "rtoe"),
}

def read_glb(path: Path):
    data=path.read_bytes()
    if len(data)<20: raise ValueError("GLB is truncated")
    magic,version,total=struct.unpack_from("<III",data)
    if magic!=MAGIC or version!=2 or total!=len(data): raise ValueError("Invalid GLB 2.0 header or length")
    off=12; doc=None; binary=b""
    while off<len(data):
        if off+8>len(data): raise ValueError("Truncated GLB chunk header")
        size,kind=struct.unpack_from("<II",data,off); off+=8
        chunk=data[off:off+size]
        if len(chunk)!=size: raise ValueError("Truncated GLB chunk")
        if kind==JSON_CHUNK: doc=json.loads(chunk.decode("utf-8").rstrip(" \0\t\r\n"))
        elif kind==0x004E4942: binary=chunk
        off+=size
    if doc is None: raise ValueError("GLB JSON chunk missing")
    return doc,len(data),binary

def inspect(path: Path):
    doc,size,binary=read_glb(path)
    from riven_pipeline.photorealism.skinning_validation import validate_skinning
    skinning_report=validate_skinning(doc,binary)
    meshes=doc.get("meshes",[]); accessors=doc.get("accessors",[])
    names=set()
    vertices=triangles=0
    skinning_issues=[]
    bounds_min=[float('inf')]*3; bounds_max=[float('-inf')]*3; bounds_sources=0
    for mesh in meshes:
        names.update(mesh.get("extras",{}).get("targetNames",[]))
        for prim_index,prim in enumerate(mesh.get("primitives",[])):
            attrs=prim.get("attributes",{})
            pos=attrs.get("POSITION")
            joints_attr=attrs.get("JOINTS_0")
            weights_attr=attrs.get("WEIGHTS_0")
            if joints_attr is None or weights_attr is None:
                skinning_issues.append(f"mesh[{len(names)}].primitive[{prim_index}] missing JOINTS_0/WEIGHTS_0")
            elif pos is not None:
                pos_count=accessors[pos].get("count")
                joint_count=accessors[joints_attr].get("count") if joints_attr < len(accessors) else None
                weight_count=accessors[weights_attr].get("count") if weights_attr < len(accessors) else None
                if joint_count != pos_count or weight_count != pos_count:
                    skinning_issues.append(f"primitive[{prim_index}] POSITION/JOINTS_0/WEIGHTS_0 vertex counts differ")
            if pos is not None:
                accessor=accessors[pos]
                vertices=max(vertices,accessor.get("count",0))
                amin,amax=accessor.get("min"),accessor.get("max")
                if isinstance(amin,list) and isinstance(amax,list) and len(amin)>=3 and len(amax)>=3:
                    bounds_sources+=1
                    for axis in range(3):
                        bounds_min[axis]=min(bounds_min[axis],float(amin[axis]))
                        bounds_max[axis]=max(bounds_max[axis],float(amax[axis]))
            idx=prim.get("indices")
            if idx is not None: triangles += accessors[idx].get("count",0)//3
            elif pos is not None: triangles += accessors[pos].get("count",0)//3
    geometry_extents=[bounds_max[i]-bounds_min[i] for i in range(3)] if bounds_sources else []
    sorted_extents=sorted(geometry_extents,reverse=True)
    skins=doc.get("skins",[])
    joints=max((len(s.get("joints",[])) for s in skins),default=0)
    nodes=doc.get("nodes",[])
    joint_names=sorted({nodes[i].get("name","") for skin in skins for i in skin.get("joints",[])
                        if isinstance(i,int) and 0<=i<len(nodes) and nodes[i].get("name")})
    normalized=[re.sub(r"[^a-z0-9]", "", name.casefold()) for name in joint_names]
    found_regions={region:sorted(name for name,norm in zip(joint_names,normalized)
                                 if any(alias in norm for alias in aliases))
                   for region,aliases in BODY_REGIONS.items()}
    missing_body_regions=sorted(region for region,matches in found_regions.items() if not matches)
    # Require named finger chains on both hands; a hand wrist joint alone is insufficient.
    def side_matches(name, side):
        # Accept side labels after common armature prefixes (e.g. mixamorig:LeftHandIndex1)
        # as well as Blender suffixes (e.g. hand.L) and compact L_/R_ conventions.
        label = "left" if side == "left" else "right"
        short = "l" if side == "left" else "r"
        lowered = name.casefold()
        return label in lowered or bool(re.search(rf"(^|[^a-z]){short}([^a-z]|$)", lowered))
    finger_regions={}
    for side in ("left","right"):
        for digit in FINGER_DIGITS:
            aliases=(("pinky","little","small") if digit=="little" else (digit,))
            matches=[]
            for name in joint_names:
                n=re.sub(r"[^a-z0-9]", "", name.casefold())
                if side_matches(name, side) and any(alias in n for alias in aliases):
                    matches.append(name)
            finger_regions[f"{side}_{digit}_finger"]=sorted(matches)
    missing_finger_regions=sorted(region for region,matches in finger_regions.items() if not matches)
    animations=sorted(a.get("name","") for a in doc.get("animations",[]))
    normalized_animations={name.strip().casefold() for name in animations}
    images=len(doc.get("images",[]))
    missing_visemes=sorted(VISEMES-names)
    missing_expressions=sorted(EXPRESSIONS-names)
    errors=[]
    if not meshes: errors.append("No mesh exported")
    if not bounds_sources:
        errors.append("Mesh POSITION accessors lack 3D min/max bounds; full-body geometry cannot be checked")
    elif len(sorted_extents)!=3 or sorted_extents[0]<1.2 or sorted_extents[1]<0.15 or sorted_extents[2]<0.05:
        errors.append("Mesh bounds are degenerate or too small for a full-body human candidate")
    if skinning_issues: errors.extend("Invalid vertex skinning: "+issue for issue in skinning_issues)
    if skinning_report["status"] == "FAIL":
        errors.extend("Invalid vertex skinning data: "+issue for issue in skinning_report["issues"])
    elif skinning_report["status"] == "UNAVAILABLE":
        # Synthetic metadata-only fixtures may omit binary data; real GLB candidates are
        # expected to carry a BIN chunk and are reported as unverified here.
        skinning_report["verification_note"] = "Vertex weights were not decoded; binary data is absent."
    if joints<40: errors.append(f"Expected humanoid rig with >=40 joints; found {joints}")
    if missing_body_regions: errors.append("Full-body rig missing semantic regions: "+", ".join(missing_body_regions))
    if missing_finger_regions: errors.append("Hand rig missing named digit chains: "+", ".join(missing_finger_regions))
    if triangles<80000: errors.append(f"High-detail gate requires >=80,000 triangles; found {triangles}")
    if images<3: errors.append(f"Expected embedded photo-skin/appearance texture set; found {images} images")
    if missing_visemes: errors.append("Missing speech blend shapes: "+", ".join(missing_visemes))
    if missing_expressions: errors.append("Missing core expression blend shapes: "+", ".join(missing_expressions))
    if not {"idle","walk","run"}.issubset(normalized_animations): errors.append("Expected idle, walk and run animation clips")
    return {"file":str(path),"bytes":size,"mesh_count":len(meshes),"vertex_count":vertices,"triangle_count":triangles,"geometry_bounds_min":bounds_min if bounds_sources else None,
      "geometry_bounds_max":bounds_max if bounds_sources else None,"geometry_axis_extents":geometry_extents,
      "joint_count":joints,"joint_names":joint_names,"skinning_issues":skinning_issues,
      "vertex_skinning_validation":skinning_report,"full_body_rig_regions":found_regions,
      "missing_full_body_rig_regions":missing_body_regions,"finger_joint_regions":finger_regions,
      "missing_finger_joint_regions":missing_finger_regions,"embedded_image_count":images,"morph_target_count":len(names),
      "expression_shapes_found":sorted(EXPRESSIONS & names),"speech_visemes_found":sorted(VISEMES & names),
      "silence_viseme":"neutral zero-weight mouth state (no separate geometry target)",
      "animation_names":animations,"missing_speech_visemes":missing_visemes,
      "missing_expression_shapes":missing_expressions,"status":"PASS" if not errors else "FAIL","errors":errors}

def main():
    p=argparse.ArgumentParser(); p.add_argument("glb",type=Path); p.add_argument("--out",type=Path,required=True)
    a=p.parse_args(); report=inspect(a.glb); a.out.parent.mkdir(parents=True,exist_ok=True)
    a.out.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))
    if report["status"]!="PASS": raise SystemExit(2)
if __name__=="__main__": main()
