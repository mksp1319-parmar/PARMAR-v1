#!/usr/bin/env python3
"""Strict structural validation for the generated RIVEN GLB (standard library only)."""
from __future__ import annotations
import argparse, json, struct
from pathlib import Path

MAGIC, JSON_CHUNK = 0x46546C67, 0x4E4F534A
REQUIRED_CLIPS = {"idle", "walk", "run", "walk_back", "strafe_left", "idle_look", "idle_breathe", "idle_fidget", "jump", "fall", "land"}
SPEECH_VISEMES = {"viseme_sil", "viseme_PP", "viseme_FF", "viseme_TH", "viseme_DD", "viseme_kk", "viseme_CH", "viseme_SS", "viseme_nn", "viseme_RR", "viseme_aa", "viseme_E", "viseme_I", "viseme_O", "viseme_U"}

def parse_glb(path: Path):
    data = path.read_bytes()
    if len(data) < 20: raise ValueError("GLB truncated")
    magic, version, total = struct.unpack_from("<III", data)
    if magic != MAGIC or version != 2 or total != len(data): raise ValueError("Invalid GLB 2.0 header/length")
    off, doc, binary = 12, None, None
    while off < len(data):
        size, kind = struct.unpack_from("<II", data, off); off += 8
        chunk = data[off:off+size]
        if len(chunk) != size: raise ValueError("Truncated GLB chunk")
        if kind == JSON_CHUNK: doc = json.loads(chunk.decode("utf-8").rstrip(" \0\t\r\n"))
        elif kind == 0x004E4942: binary = chunk
        off += size
    if doc is None or binary is None: raise ValueError("GLB JSON or BIN chunk missing")
    return doc, data, binary

def accessor_has_nonzero_vec3(gltf, binary, accessor_index):
    accessors = gltf.get("accessors", [])
    views = gltf.get("bufferViews", [])
    if not isinstance(accessor_index, int) or accessor_index < 0 or accessor_index >= len(accessors):
        return False
    accessor = accessors[accessor_index]
    if accessor.get("componentType") != 5126 or accessor.get("type") != "VEC3":
        return False
    view_index = accessor.get("bufferView")
    if not isinstance(view_index, int) or view_index < 0 or view_index >= len(views):
        return False
    view = views[view_index]
    stride = view.get("byteStride", 12)
    if stride < 12:
        return False
    start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    for vertex in range(accessor.get("count", 0)):
        offset = start + vertex * stride
        if offset + 12 > len(binary):
            return False
        if any(abs(value) > 1e-9 for value in struct.unpack_from("<3f", binary, offset)):
            return True
    return False


def main():
    p = argparse.ArgumentParser()
    p.add_argument("glb", type=Path); p.add_argument("--out", type=Path, default=Path("RIVEN_validation.json"))
    p.add_argument("--require-speech-visemes", action="store_true", help="Fail unless all 15 speech-viseme morph targets are present and backed by POSITION accessors.")
    a = p.parse_args()
    gltf, raw, binary = parse_glb(a.glb)
    meshes, skins, anims = gltf.get("meshes", []), gltf.get("skins", []), gltf.get("animations", [])
    names = set()
    for mesh in meshes: names.update(mesh.get("extras", {}).get("targetNames", []))
    target_slots = max((len(prim.get("targets", [])) for mesh in meshes for prim in mesh.get("primitives", [])), default=0)
    clip_names = {x.get("name", "") for x in anims}
    body_mesh = next((mesh for mesh in meshes if mesh.get("name", "").lower() == "body"), None)
    body_primitive = (body_mesh or {}).get("primitives", [{}])[0]
    body_names = (body_mesh or {}).get("extras", {}).get("targetNames", [])
    body_targets = body_primitive.get("targets", [])
    body_position_count = gltf.get("accessors", [])[body_primitive.get("attributes", {}).get("POSITION", 0)].get("count", 0) if body_mesh else 0
    viseme_accessor_errors = []
    viseme_deformation_errors = []
    for viseme in SPEECH_VISEMES:
        if viseme not in body_names:
            continue
        index = body_names.index(viseme)
        target = body_targets[index] if index < len(body_targets) else {}
        accessor_index = target.get("POSITION")
        accessors = gltf.get("accessors", [])
        if not isinstance(accessor_index, int) or accessor_index >= len(accessors):
            viseme_accessor_errors.append(f"{viseme}: missing POSITION accessor")
        elif accessors[accessor_index].get("count") != body_position_count:
            viseme_accessor_errors.append(f"{viseme}: POSITION vertex count mismatch")
        elif not accessor_has_nonzero_vec3(gltf, binary, accessor_index):
            viseme_deformation_errors.append(f"{viseme}: POSITION deltas are all zero or invalid")
    joint_count = max((len(x.get("joints", [])) for x in skins), default=0)
    attrs = [prim.get("attributes", {}) for mesh in meshes for prim in mesh.get("primitives", [])]
    has_skin_attrs = any("JOINTS_0" in x and "WEIGHTS_0" in x for x in attrs)
    errors = []
    report = {
      "file": str(a.glb), "file_size_bytes": len(raw), "mesh_count": len(meshes),
      "skin_count": len(skins), "joint_count": joint_count, "has_joint_weight_attributes": has_skin_attrs,
      "morph_target_name_count": len(names), "max_morph_targets_per_primitive": target_slots,
      "animation_count": len(anims), "animation_names": sorted(clip_names),
      "missing_required_clips": sorted(REQUIRED_CLIPS - clip_names),
      "speech_viseme_names_found": sorted(set(body_names) & SPEECH_VISEMES),
      "speech_viseme_names_missing": sorted(SPEECH_VISEMES - set(body_names)),
      "speech_viseme_morph_count": len(set(body_names) & SPEECH_VISEMES),
      "speech_viseme_accessor_errors": viseme_accessor_errors,
      "speech_viseme_deformation_errors": viseme_deformation_errors,
      "speech_viseme_complete": SPEECH_VISEMES.issubset(set(body_names)) and not viseme_accessor_errors and not viseme_deformation_errors,
    }
    if not meshes: errors.append("No meshes exported")
    if not skins or joint_count < 40: errors.append(f"Expected humanoid skin with >=40 joints; found {joint_count}")
    if not has_skin_attrs: errors.append("No JOINTS_0 + WEIGHTS_0 attributes found")
    if target_slots < 70 or len(names) < 70: errors.append(f"Expected >=70 morph targets; slots={target_slots}, named={len(names)}")
    if REQUIRED_CLIPS - clip_names: errors.append("Missing expected CharacterCreator animation clips")
    if a.require_speech_visemes and not report["speech_viseme_complete"]:
      errors.append("Required 15 speech-viseme morph targets are missing, have invalid POSITION accessors, or contain no vertex deformation")
    report["status"], report["errors"] = ("PASS" if not errors else "FAIL"), errors
    report["limitations"] = [
      "The 15 speech-viseme targets are procedurally authored localized mouth deformations; they are structural and visual-preview candidates, not artist-approved facial performances.",
      "This validation confirms morph-target presence and accessor integrity, not phoneme timing, audio synchronization, or natural-language lip-sync quality.",
      "Upstream documents generated outputs as CC0-1.0 when derived only from CC0 sources; upstream generator code is GPL-3.0-or-later."
    ]
    a.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md = ["# RIVEN GLB validation", "", f"**Status: {report['status']}**", "", f"- File: {a.glb.name} ({len(raw):,} bytes)", f"- Meshes: {len(meshes)}", f"- Skins: {len(skins)}", f"- Joints: {joint_count}", f"- Named morph targets: {len(names)}", f"- Max morph slots: {target_slots}", f"- Animations: {len(anims)}", "", "## Animation clips", *[f"- {x}" for x in sorted(clip_names)], "", "## Limitations", *[f"- {x}" for x in report["limitations"]], "", "## Errors", *([f"- {x}" for x in errors] or ["- None"])]
    a.out.with_suffix(".md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if errors: raise SystemExit(2)
if __name__ == "__main__": main()
