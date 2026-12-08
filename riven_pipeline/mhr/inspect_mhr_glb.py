#!/usr/bin/env python3
"""Inspect an imported MHR GLB without claiming it is a finished VOKKI character.

This is a fail-closed intake report: structural geometry may pass while the
production-readiness gates remain explicitly blocked.
"""
from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

GLB_MAGIC = 0x46546C67
JSON_CHUNK = 0x4E4F534A
COMPONENT_BYTES = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
TYPE_COMPONENTS = {
    "SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4,
    "MAT2": 4, "MAT3": 9, "MAT4": 16,
}


def read_glb(path: Path) -> tuple[dict, int]:
    data = path.read_bytes()
    if len(data) < 20:
        raise ValueError("GLB is truncated")
    magic, version, declared_length = struct.unpack_from("<III", data, 0)
    if magic != GLB_MAGIC or version != 2 or declared_length != len(data):
        raise ValueError("Invalid GLB 2.0 header or declared file length")
    offset = 12
    document = None
    while offset + 8 <= len(data):
        chunk_length, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        chunk = data[offset:offset + chunk_length]
        if len(chunk) != chunk_length:
            raise ValueError("Truncated GLB chunk")
        if chunk_type == JSON_CHUNK:
            document = json.loads(chunk.decode("utf-8").rstrip(" \t\r\n\0"))
        offset += chunk_length
    if document is None:
        raise ValueError("GLB JSON chunk missing")
    return document, len(data)


def inspect(document: dict, file_size: int) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    meshes = document.get("meshes", [])
    nodes = document.get("nodes", [])
    skins = document.get("skins", [])
    animations = document.get("animations", [])
    accessors = document.get("accessors", [])
    buffer_views = document.get("bufferViews", [])
    buffers = document.get("buffers", [])

    for i, accessor in enumerate(accessors):
        component = accessor.get("componentType")
        kind = accessor.get("type")
        if component not in COMPONENT_BYTES or kind not in TYPE_COMPONENTS:
            errors.append(f"accessor[{i}] has unsupported componentType/type")
            continue
        if not isinstance(accessor.get("count"), int) or accessor["count"] <= 0:
            errors.append(f"accessor[{i}] has invalid count")
        view_index = accessor.get("bufferView")
        if view_index is not None and (
            not isinstance(view_index, int) or view_index < 0 or view_index >= len(buffer_views)
        ):
            errors.append(f"accessor[{i}] references an invalid bufferView")

    for i, view in enumerate(buffer_views):
        buffer_index = view.get("buffer", 0)
        if not isinstance(buffer_index, int) or buffer_index < 0 or buffer_index >= len(buffers):
            errors.append(f"bufferView[{i}] references an invalid buffer")
        if not isinstance(view.get("byteLength"), int) or view["byteLength"] <= 0:
            errors.append(f"bufferView[{i}] has invalid byteLength")

    primitive_count = 0
    position_primitive_count = 0
    skinned_primitive_count = 0
    morph_target_slots = 0
    morph_names: set[str] = set()
    for mi, mesh in enumerate(meshes):
        extras_names = mesh.get("extras", {}).get("targetNames", [])
        morph_names.update(n for n in extras_names if isinstance(n, str))
        for pi, primitive in enumerate(mesh.get("primitives", [])):
            primitive_count += 1
            attrs = primitive.get("attributes", {})
            if "POSITION" in attrs:
                position_primitive_count += 1
                index = attrs["POSITION"]
                if not isinstance(index, int) or index < 0 or index >= len(accessors):
                    errors.append(f"mesh[{mi}].primitive[{pi}] has invalid POSITION accessor")
            if "JOINTS_0" in attrs and "WEIGHTS_0" in attrs:
                skinned_primitive_count += 1
            targets = primitive.get("targets", [])
            morph_target_slots = max(morph_target_slots, len(targets))
            if targets and not extras_names:
                warnings.append(f"mesh[{mi}] has morph targets but no named target list in extras")

    for ni, node in enumerate(nodes):
        mesh_ref = node.get("mesh")
        skin_ref = node.get("skin")
        if mesh_ref is not None and (
            not isinstance(mesh_ref, int) or mesh_ref < 0 or mesh_ref >= len(meshes)
        ):
            errors.append(f"node[{ni}] references an invalid mesh")
        if skin_ref is not None and (
            not isinstance(skin_ref, int) or skin_ref < 0 or skin_ref >= len(skins)
        ):
            errors.append(f"node[{ni}] references an invalid skin")

    joint_count = max((len(skin.get("joints", [])) for skin in skins), default=0)
    viseme_prefixes = ("viseme_",)
    visemes = sorted(name for name in morph_names if name.startswith(viseme_prefixes))
    has_skinning = bool(skins and joint_count and skinned_primitive_count)
    has_facial_shapes = morph_target_slots > 0 and bool(morph_names)

    if not meshes:
        errors.append("No mesh objects found")
    if primitive_count == 0 or position_primitive_count == 0:
        errors.append("No mesh primitive with a POSITION attribute found")
    if not skins:
        warnings.append("No skin/joint hierarchy found; body rigging remains pending")
    if not has_skinning and skins:
        warnings.append("Skin exists but no primitive has both JOINTS_0 and WEIGHTS_0")
    if not has_facial_shapes:
        warnings.append("No named facial morph targets found")
    if not animations:
        warnings.append("No embedded animation clips found")

    gates = {
        "glb_geometry_structure": not errors,
        "body_skinning": has_skinning,
        "facial_morph_targets": has_facial_shapes,
        "speech_visemes": len(visemes) >= 15,
        "authored_character_animations": len(animations) >= 12,
        "visual_qa_front_side_three_quarter": False,
        "materials_hair_clothing_review": False,
        "runtime_integration_qa": False,
    }
    production_ready = all(gates.values())
    return {
        "status": "STRUCTURAL_FAIL" if errors else "STRUCTURAL_BASE_PASS",
        "production_ready": production_ready,
        "file_size_bytes": file_size,
        "mesh_count": len(meshes),
        "primitive_count": primitive_count,
        "position_primitive_count": position_primitive_count,
        "skin_count": len(skins),
        "joint_count": joint_count,
        "skinned_primitive_count": skinned_primitive_count,
        "morph_target_slots": morph_target_slots,
        "named_morph_target_count": len(morph_names),
        "speech_visemes_found": visemes,
        "animation_count": len(animations),
        "animation_names": [clip.get("name", "") for clip in animations],
        "gates": gates,
        "errors": errors,
        "warnings": sorted(set(warnings)),
        "decision": (
            "ACCEPT_AS_PRODUCTION_CHARACTER"
            if production_ready
            else "TECHNICAL_BASE_ONLY_NOT_A_FINISHED_VOKKI_CHARACTER"
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("glb", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    document, size = read_glb(args.glb)
    report = inspect(document, size)
    output = args.out or args.glb.with_suffix(".mhr-intake.json")
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if report["status"] == "STRUCTURAL_FAIL":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
