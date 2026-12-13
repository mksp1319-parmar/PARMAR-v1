#!/usr/bin/env python3
"""Strict structural validation for generated VOKKI character GLBs (standard library only)."""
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
    off, doc = 12, None
    while off < len(data):
        size, kind = struct.unpack_from("<II", data, off); off += 8
        chunk = data[off:off+size]
        if len(chunk) != size: raise ValueError("Truncated GLB chunk")
        if kind == JSON_CHUNK: doc = json.loads(chunk.decode("utf-8").rstrip(" \0\t\r\n"))
        off += size
    if doc is None: raise ValueError("GLB JSON chunk missing")
    return doc, data

def main():
    p = argparse.ArgumentParser()
    p.add_argument("glb", type=Path); p.add_argument("--out", type=Path, default=Path("RIVEN_validation.json"))
    a = p.parse_args()
    gltf, raw = parse_glb(a.glb)
    meshes, skins, anims = gltf.get("meshes", []), gltf.get("skins", []), gltf.get("animations", [])
    names = set()
    for mesh in meshes: names.update(mesh.get("extras", {}).get("targetNames", []))
    target_slots = max((len(prim.get("targets", [])) for mesh in meshes for prim in mesh.get("primitives", [])), default=0)
    clip_names = {x.get("name", "") for x in anims}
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
      "speech_viseme_names_found": sorted(names & SPEECH_VISEMES),
      "speech_viseme_names_missing": sorted(SPEECH_VISEMES - names),
      "speech_viseme_count": len(names & SPEECH_VISEMES),
    }
    if not meshes: errors.append("No meshes exported")
    if not skins or joint_count < 40: errors.append(f"Expected humanoid skin with >=40 joints; found {joint_count}")
    if not has_skin_attrs: errors.append("No JOINTS_0 + WEIGHTS_0 attributes found")
    if target_slots < 70 or len(names) < 70: errors.append(f"Expected >=70 morph targets; slots={target_slots}, named={len(names)}")
    if REQUIRED_CLIPS - clip_names: errors.append("Missing expected CharacterCreator animation clips")
    if SPEECH_VISEMES - names: errors.append("Missing required speech-viseme morph targets: " + ", ".join(sorted(SPEECH_VISEMES - names)))
    report["status"], report["errors"] = ("PASS" if not errors else "FAIL"), errors
    report["limitations"] = [
      "Speech-viseme morph targets are procedurally authored on the Body mesh; visual quality still requires rendered review.",
      "Morph targets provide mouth shapes, not phoneme recognition or precise audio-to-viseme timing.",
      "Upstream documents generated outputs as CC0-1.0 when derived only from CC0 sources; upstream generator code is GPL-3.0-or-later."
    ]
    a.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    viseme_count = report["speech_viseme_count"]
    md = [
      f"# {a.glb.stem} GLB validation", "",
      f"**Status: {report['status']}**", "",
      f"- File: {a.glb.name} ({len(raw):,} bytes)",
      f"- Meshes: {len(meshes)}", f"- Skins: {len(skins)}",
      f"- Joints: {joint_count}", f"- Named morph targets: {len(names)}",
      f"- Max morph slots: {target_slots}", f"- Animations: {len(anims)}", "",
      "## Animation clips", *[f"- {x}" for x in sorted(clip_names)], "",
      "## Speech visemes", f"- Found: {viseme_count}/15", "",
      "## Limitations", *[f"- {x}" for x in report["limitations"]], "",
      "## Errors", *([f"- {x}" for x in errors] or ["- None"])
    ]
    a.out.with_suffix(".md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if errors: raise SystemExit(2)

if __name__ == "__main__": main()
