#!/usr/bin/env python3
"""Inventory facial and other morph targets in the three desktop VOKKI GLB assets."""
from __future__ import annotations
import argparse
import json
import struct
from pathlib import Path

MAGIC = 0x46546C67
JSON_CHUNK = 0x4E4F534A
CHARACTERS = {"RIVEN": "riven/RIVEN.glb", "NYRA": "nyra/NYRA.glb", "ALTHEA": "althea/ALTHEA.glb"}
GROUP_TERMS = {
    "mouth_jaw_lip": ("mouth", "jaw", "lip", "viseme", "phoneme", "tongue"),
    "eyes_blink_gaze": ("eye", "blink", "gaze", "look", "lid", "pupil"),
    "brows_forehead": ("brow", "forehead"),
    "cheeks_nose": ("cheek", "nose", "sneer"),
    "expression_other": ("smile", "frown", "anger", "sad", "happy", "surprise", "fear"),
}
VISEMES = ("viseme_sil", "viseme_PP", "viseme_FF", "viseme_TH", "viseme_DD",
           "viseme_kk", "viseme_CH", "viseme_SS", "viseme_nn", "viseme_RR",
           "viseme_aa", "viseme_E", "viseme_I", "viseme_O", "viseme_U")

def parse_glb(path: Path) -> dict:
    data = path.read_bytes()
    if len(data) < 20:
        raise ValueError(f"{path}: GLB is truncated")
    magic, version, declared = struct.unpack_from("<III", data, 0)
    if magic != MAGIC or version != 2 or declared != len(data):
        raise ValueError(f"{path}: invalid GLB 2.0 header or declared length")
    offset, document = 12, None
    while offset + 8 <= len(data):
        length, kind = struct.unpack_from("<II", data, offset)
        offset += 8
        chunk = data[offset:offset + length]
        if len(chunk) != length:
            raise ValueError(f"{path}: truncated GLB chunk")
        if kind == JSON_CHUNK:
            document = json.loads(chunk.decode("utf-8").rstrip(" \\0\\t\\r\\n"))
        offset += length
    if document is None:
        raise ValueError(f"{path}: JSON chunk missing")
    return document

def inventory_character(character: str, path: Path) -> dict:
    gltf = parse_glb(path)
    meshes = gltf.get("meshes", [])
    nodes = gltf.get("nodes", [])
    all_names = set()
    mesh_rows = []
    for index, mesh in enumerate(meshes):
        mesh_names = list(mesh.get("extras", {}).get("targetNames", []))
        primitive_rows = []
        for primitive_index, primitive in enumerate(mesh.get("primitives", [])):
            primitive_names = list(primitive.get("extras", {}).get("targetNames", []))
            target_count = len(primitive.get("targets", []))
            names = primitive_names or mesh_names[:target_count]
            all_names.update(names)
            primitive_rows.append({
                "primitive_index": primitive_index,
                "morph_target_slots": target_count,
                "named_target_count": len(names),
                "unnamed_target_slots": max(0, target_count - len(names)),
                "target_names": names,
            })
        all_names.update(mesh_names)
        mesh_rows.append({
            "mesh_index": index,
            "mesh_name": mesh.get("name", f"mesh_{index}"),
            "target_names": mesh_names,
            "primitives": primitive_rows,
        })
    groups = {}
    lower_names = {name: name.lower() for name in all_names}
    for group, terms in GROUP_TERMS.items():
        groups[group] = sorted(name for name, lower in lower_names.items()
                               if any(term in lower for term in terms))
    found_visemes = sorted(set(all_names).intersection(VISEMES))
    return {
        "character": character,
        "file": str(path),
        "file_size_bytes": path.stat().st_size,
        "mesh_count": len(meshes),
        "node_count": len(nodes),
        "skin_count": len(gltf.get("skins", [])),
        "animation_count": len(gltf.get("animations", [])),
        "morph_target_name_count": len(all_names),
        "morph_target_names": sorted(all_names),
        "morph_targets_by_mesh": mesh_rows,
        "facial_morph_candidates_by_group": groups,
        "speech_visemes_found": found_visemes,
        "speech_visemes_missing": sorted(set(VISEMES) - set(found_visemes)),
        "complete_15_viseme_set": len(found_visemes) == len(VISEMES),
        "note": "Name-based inventory only; it does not prove that a morph deforms the intended anatomy correctly.",
    }

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--assets-root", type=Path,
                        default=Path("PARMAR/interface/static/assets/voki"))
    parser.add_argument("--out", type=Path, default=Path("dist/voki_morph_inventory.json"))
    args = parser.parse_args()
    reports = {}
    for character, relative in CHARACTERS.items():
        path = args.assets_root / relative
        if not path.is_file() or path.stat().st_size == 0:
            raise SystemExit(f"Required character GLB missing or empty: {path}")
        reports[character] = inventory_character(character, path)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    result = {"schema_version": 1, "characters": reports}
    args.out.write_text(json.dumps(result, indent=2) + "\\n", encoding="utf-8")
    lines = ["# VOKKI facial morph inventory", "",
             "Name-based inspection of the three checked-in desktop GLB assets.",
             "This is not visual deformation QA or a lip-sync acceptance result.", ""]
    for character, report in reports.items():
        lines += [f"## {character}", "",
                  f"- Meshes: {report['mesh_count']}",
                  f"- Named morph targets: {report['morph_target_name_count']}",
                  f"- Speech visemes found: {len(report['speech_visemes_found'])}/15",
                  f"- Speech visemes missing: {', '.join(report['speech_visemes_missing']) or 'None'}", ""]
        for group, names in report["facial_morph_candidates_by_group"].items():
            lines += [f"### {group}", *([f"- {name}" for name in names] or ["- No name match"]), ""]
    md_path = args.out.with_suffix(".md")
    md_path.write_text("\\n".join(lines) + "\\n", encoding="utf-8")
    print(json.dumps(result, indent=2))

if __name__ == "__main__":
    main()
