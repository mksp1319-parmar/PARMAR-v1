#!/usr/bin/env python3
"""Structural acceptance gate for PARMAR's high-detail digital-human candidates."""
from __future__ import annotations
import argparse, json, struct
from pathlib import Path

MAGIC, JSON_CHUNK = 0x46546C67, 0x4E4F534A
VISEMES = {"viseme_PP","viseme_FF","viseme_TH","viseme_DD","viseme_kk","viseme_CH","viseme_SS","viseme_nn","viseme_RR","viseme_aa","viseme_E","viseme_I","viseme_O","viseme_U"}
EXPRESSIONS = {"eyeBlinkLeft","eyeBlinkRight","browInnerUp","jawOpen","mouthSmile","mouthFrown","mouthPucker"}

def read_glb(path: Path):
    data=path.read_bytes()
    if len(data)<20: raise ValueError("GLB is truncated")
    magic,version,total=struct.unpack_from("<III",data)
    if magic!=MAGIC or version!=2 or total!=len(data): raise ValueError("Invalid GLB 2.0 header or length")
    off=12; doc=None
    while off<len(data):
        size,kind=struct.unpack_from("<II",data,off); off+=8
        chunk=data[off:off+size]
        if len(chunk)!=size: raise ValueError("Truncated GLB chunk")
        if kind==JSON_CHUNK: doc=json.loads(chunk.decode("utf-8").rstrip(" \0\t\r\n"))
        off+=size
    if doc is None: raise ValueError("GLB JSON chunk missing")
    return doc,len(data)

def image_dimensions(blob: bytes):
    # PNG dimensions are stored in the IHDR header; other formats remain explicitly unknown.
    if len(blob)>=24 and blob[:8]==b"\\x89PNG\\r\\n\\x1a\\n" and blob[12:16]==b"IHDR":
        return {"format":"png","width":int.from_bytes(blob[16:20],"big"),"height":int.from_bytes(blob[20:24],"big")}
    return {"format":"unknown","width":None,"height":None}

def inspect(path: Path):
    doc,size=read_glb(path)
    meshes=doc.get("meshes",[]); accessors=doc.get("accessors",[])
    names=set()
    vertices=triangles=0
    for mesh in meshes:
        names.update(mesh.get("extras",{}).get("targetNames",[]))
        for prim in mesh.get("primitives",[]):
            pos=prim.get("attributes",{}).get("POSITION")
            if pos is not None: vertices=max(vertices,accessors[pos].get("count",0))
            idx=prim.get("indices")
            if idx is not None: triangles += accessors[idx].get("count",0)//3
            elif pos is not None: triangles += accessors[pos].get("count",0)//3
    skins=doc.get("skins",[])
    joints=max((len(s.get("joints",[])) for s in skins),default=0)
    animations=sorted(a.get("name","") for a in doc.get("animations",[]))
    # GLB exporters differ in animation-name capitalization; compare normalized names.
    normalized_animations={name.strip().casefold() for name in animations}
    images=doc.get("images",[])
    raw=path.read_bytes()
    # Locate the GLB binary chunk for image bufferView inspection.
    off=12; binary=b""
    while off<len(raw):
        chunk_size,chunk_type=struct.unpack_from("<II",raw,off); off+=8
        if chunk_type==0x004E4942: binary=raw[off:off+chunk_size]; break
        off+=chunk_size
    image_reports=[]
    for image in images:
        view_index=image.get("bufferView")
        if view_index is not None and view_index<len(doc.get("bufferViews",[])):
            view=doc["bufferViews"][view_index]
            start=view.get("byteOffset",0); end=start+view.get("byteLength",0)
            details=image_dimensions(binary[start:end])
        else:
            details={"format":"external_or_uri","width":None,"height":None}
        image_reports.append(details)
    texture_refs=0
    for material in doc.get("materials",[]):
        pbr=material.get("pbrMetallicRoughness",{})
        texture_refs += sum(1 for key in ("baseColorTexture","metallicRoughnessTexture") if key in pbr)
        texture_refs += sum(1 for key in ("normalTexture","occlusionTexture","emissiveTexture") if key in material)
    missing_visemes=sorted(VISEMES-names)
    missing_expressions=sorted(EXPRESSIONS-names)
    errors=[]
    if not meshes: errors.append("No mesh exported")
    if joints<40: errors.append(f"Expected humanoid rig with >=40 joints; found {joints}")
    if triangles<80000: errors.append(f"High-detail gate requires >=80,000 triangles; found {triangles}")
    if len(images)<3: errors.append(f"Expected embedded photo-skin/appearance texture set; found {len(images)} images")
    if missing_visemes: errors.append("Missing speech blend shapes: "+", ".join(missing_visemes))
    if missing_expressions: errors.append("Missing core expression blend shapes: "+", ".join(missing_expressions))
    if not {"idle","walk","run"}.issubset(normalized_animations): errors.append("Expected idle, walk and run animation clips")
    return {"file":str(path),"bytes":size,"mesh_count":len(meshes),"vertex_count":vertices,"triangle_count":triangles,
      "joint_count":joints,"embedded_image_count":len(images),"image_dimensions":image_reports,"material_count":len(doc.get("materials",[])),"material_texture_reference_count":texture_refs,"morph_target_count":len(names),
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
