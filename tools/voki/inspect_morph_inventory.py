#!/usr/bin/env python3
"""Measure real POSITION deformation for morph targets in desktop VOKKI GLB assets.

This is a numeric geometry audit, not a substitute for visual/anatomical review.
"""
from __future__ import annotations

import argparse
import json
import math
import struct
from pathlib import Path
from typing import Any

MAGIC = 0x46546C67
JSON_CHUNK = 0x4E4F534A
BIN_CHUNK = 0x004E4942
CHARACTERS = {"RIVEN": "riven/RIVEN.glb", "NYRA": "nyra/NYRA.glb", "ALTHEA": "althea/ALTHEA.glb"}
GROUP_TERMS = {
    "mouth_jaw_lip": ("mouth", "jaw", "lip", "viseme", "phoneme", "tongue"),
    "eyes_blink_gaze": ("eye", "blink", "gaze", "look", "lid", "pupil"),
    "brows_forehead": ("brow", "forehead"),
    "cheeks_nose": ("cheek", "nose", "sneer"),
    "expression_other": ("smile", "frown", "anger", "sad", "happy", "surprise", "fear"),
    "facial_customization": ("face_",),
}

FACIAL_CUSTOMIZATION_SUFFIXES = ("_decr", "_incr")


def is_facial_customization_slider(name: str) -> bool:
    """Identify face-shape adjustment sliders, not runtime expressions."""
    lower = name.lower()
    return lower.startswith("face_") and lower.endswith(FACIAL_CUSTOMIZATION_SUFFIXES)
VISEMES = ("viseme_PP", "viseme_FF", "viseme_TH", "viseme_DD", "viseme_kk",
           "viseme_CH", "viseme_SS", "viseme_nn", "viseme_RR", "viseme_aa",
           "viseme_E", "viseme_I", "viseme_O", "viseme_U")
COMPONENTS = {
    5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2),
    5125: ("I", 4), 5126: ("f", 4),
}
TYPE_WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4,
              "MAT2": 4, "MAT3": 9, "MAT4": 16}


def parse_glb(path: Path) -> tuple[dict[str, Any], bytes]:
    data = path.read_bytes()
    if len(data) < 20:
        raise ValueError(f"{path}: GLB is truncated")
    magic, version, declared = struct.unpack_from("<III", data, 0)
    if magic != MAGIC or version != 2 or declared != len(data):
        raise ValueError(f"{path}: invalid GLB 2.0 header or declared length")
    offset, document, binary = 12, None, b""
    while offset + 8 <= len(data):
        length, kind = struct.unpack_from("<II", data, offset)
        offset += 8
        chunk = data[offset:offset + length]
        if len(chunk) != length:
            raise ValueError(f"{path}: truncated GLB chunk")
        if kind == JSON_CHUNK:
            document = json.loads(chunk.decode("utf-8").rstrip(" \0\t\r\n"))
        elif kind == BIN_CHUNK:
            binary = chunk
        offset += length
    if document is None:
        raise ValueError(f"{path}: JSON chunk missing")
    return document, binary


def _read_element(buffer: bytes, offset: int, component_type: int, width: int,
                  normalized: bool = False) -> tuple[float, ...]:
    if component_type not in COMPONENTS:
        raise ValueError(f"Unsupported glTF accessor componentType: {component_type}")
    fmt, size = COMPONENTS[component_type]
    end = offset + size * width
    if offset < 0 or end > len(buffer):
        raise ValueError("Accessor reads outside the embedded GLB binary buffer")
    raw = struct.unpack_from("<" + fmt * width, buffer, offset)
    if not normalized:
        return tuple(float(value) for value in raw)
    # glTF 2.0 normalized integer attributes are converted to [-1, 1] or [0, 1].
    # Morph POSITION deltas in the current CharacterCreator exports are normalized int16;
    # reading their raw integers would inflate displacement magnitudes by ~32767x.
    if component_type == 5120:
        return tuple(max(value / 127.0, -1.0) for value in raw)
    if component_type == 5121:
        return tuple(value / 255.0 for value in raw)
    if component_type == 5122:
        return tuple(max(value / 32767.0, -1.0) for value in raw)
    if component_type == 5123:
        return tuple(value / 65535.0 for value in raw)
    raise ValueError("normalized=true is only valid for integer glTF accessors")


def read_accessor(gltf: dict[str, Any], binary: bytes, accessor_index: int) -> list[tuple[float, ...]]:
    accessors = gltf.get("accessors", [])
    if not isinstance(accessor_index, int) or not 0 <= accessor_index < len(accessors):
        raise ValueError(f"Invalid accessor index: {accessor_index}")
    accessor = accessors[accessor_index]
    component_type = accessor.get("componentType")
    if component_type not in COMPONENTS:
        raise ValueError(f"Unsupported accessor componentType: {component_type}")
    width = TYPE_WIDTH.get(accessor.get("type"))
    if width is None:
        raise ValueError(f"Unsupported accessor type: {accessor.get('type')}")
    count = accessor.get("count")
    if not isinstance(count, int) or count < 0:
        raise ValueError("Accessor count must be a non-negative integer")
    fmt, component_size = COMPONENTS[component_type]
    normalized = bool(accessor.get("normalized", False))
    if normalized and component_type not in (5120, 5121, 5122, 5123):
        raise ValueError("normalized=true is only valid for integer glTF accessors")
    packed_size = component_size * width
    values = [(0.0,) * width for _ in range(count)]

    if "bufferView" in accessor:
        view_index = accessor["bufferView"]
        views = gltf.get("bufferViews", [])
        if not isinstance(view_index, int) or not 0 <= view_index < len(views):
            raise ValueError(f"Invalid bufferView index: {view_index}")
        view = views[view_index]
        if view.get("buffer", 0) != 0:
            raise ValueError("Only the embedded GLB buffer 0 is supported")
        view_start = int(view.get("byteOffset", 0))
        view_length = int(view["byteLength"])
        stride = int(view.get("byteStride", packed_size))
        if stride < packed_size:
            raise ValueError("bufferView byteStride is smaller than accessor element")
        accessor_start = view_start + int(accessor.get("byteOffset", 0))
        if accessor_start < view_start or accessor_start + max(0, count - 1) * stride + packed_size > view_start + view_length:
            raise ValueError("Accessor range exceeds its bufferView")
        for index in range(count):
            values[index] = _read_element(binary, accessor_start + index * stride, component_type, width, normalized)

    sparse = accessor.get("sparse")
    if sparse:
        sparse_count = int(sparse.get("count", 0))
        if sparse_count < 0 or sparse_count > count:
            raise ValueError("Sparse accessor count must be between zero and accessor count")
        indices_info = sparse["indices"]
        values_info = sparse["values"]
        index_type = indices_info["componentType"]
        if index_type not in (5121, 5123, 5125):
            raise ValueError("Sparse accessor indices must use an unsigned integer component type")
        views = gltf.get("bufferViews", [])
        for info in (indices_info, values_info):
            vi = info["bufferView"]
            if not isinstance(vi, int) or not 0 <= vi < len(views):
                raise ValueError(f"Invalid sparse bufferView index: {vi}")
            if views[vi].get("buffer", 0) != 0:
                raise ValueError("Only embedded GLB sparse buffers are supported")
        index_view = views[indices_info["bufferView"]]
        index_size = COMPONENTS[index_type][1]
        index_relative = int(indices_info.get("byteOffset", 0))
        index_view_length = int(index_view["byteLength"])
        if index_relative < 0 or index_relative + sparse_count * index_size > index_view_length:
            raise ValueError("Sparse indices exceed their bufferView")
        index_offset = int(index_view.get("byteOffset", 0)) + index_relative
        index_fmt = COMPONENTS[index_type][0]
        value_view = views[values_info["bufferView"]]
        value_relative = int(values_info.get("byteOffset", 0))
        value_view_length = int(value_view["byteLength"])
        if value_relative < 0 or value_relative + sparse_count * packed_size > value_view_length:
            raise ValueError("Sparse values exceed their bufferView")
        value_offset = int(value_view.get("byteOffset", 0)) + value_relative
        for sparse_index in range(sparse_count):
            target_index = int(struct.unpack_from("<" + index_fmt, binary, index_offset + sparse_index * index_size)[0])
            if not 0 <= target_index < count:
                raise ValueError("Sparse accessor index is outside accessor count")
            values[target_index] = _read_element(binary, value_offset + sparse_index * packed_size,
                                                 component_type, width, normalized)
    return values


def measure_position_delta(gltf: dict[str, Any], binary: bytes, position_accessor: int,
                           delta_accessor: int, epsilon: float = 1e-8) -> dict[str, Any]:
    base = read_accessor(gltf, binary, position_accessor)
    delta = read_accessor(gltf, binary, delta_accessor)
    if len(base) != len(delta) or any(len(v) != 3 for v in base + delta):
        raise ValueError("POSITION and morph POSITION accessors must have matching VEC3 counts")
    magnitudes = [math.sqrt(sum(component * component for component in vector)) for vector in delta]
    affected = [magnitude for magnitude in magnitudes if magnitude > epsilon]
    total = len(magnitudes)
    max_delta = max(magnitudes, default=0.0)
    mean_affected = sum(affected) / len(affected) if affected else 0.0
    rms = math.sqrt(sum(value * value for value in magnitudes) / total) if total else 0.0
    return {
        "vertex_count": total,
        "affected_vertex_count": len(affected),
        "affected_vertex_ratio": (len(affected) / total) if total else 0.0,
        "max_delta": max_delta,
        "mean_affected_delta": mean_affected,
        "rms_delta": rms,
        "has_nonzero_deformation": bool(affected),
        "epsilon": epsilon,
    }



def summarize_viseme_deformation(visemes: tuple[str, ...],
                                 deformation_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Require measured non-zero POSITION deformation for every named speech viseme."""
    by_name: dict[str, list[dict[str, Any]]] = {}
    for row in deformation_rows:
        by_name.setdefault(row["name"], []).append(row)
    verified, missing, unmeasured, zero = [], [], [], []
    for viseme in visemes:
        rows = by_name.get(viseme, [])
        if not rows:
            missing.append(viseme)
            continue
        measured = [row["measurement"] for row in rows if row.get("measurement") is not None]
        if any(item["has_nonzero_deformation"] for item in measured):
            verified.append(viseme)
        elif not measured:
            unmeasured.append(viseme)
        else:
            zero.append(viseme)
    return {
        "speech_visemes_verified_nonzero": verified,
        "speech_visemes_missing": missing,
        "speech_visemes_unmeasured": unmeasured,
        "speech_visemes_zero_deformation": zero,
        "verified_speech_viseme_count": len(verified),
        "required_speech_viseme_count": len(visemes),
        "silence_behavior": "neutral face with all viseme weights zero; no separate morph required",
        "complete_14_speech_viseme_set": len(verified) == len(visemes),
    }


def inventory_character(character: str, path: Path, epsilon: float = 1e-8) -> dict[str, Any]:
    gltf, binary = parse_glb(path)
    meshes = gltf.get("meshes", [])
    nodes = gltf.get("nodes", [])
    all_names: set[str] = set()
    mesh_rows = []
    deformation_rows = []
    for mesh_index, mesh in enumerate(meshes):
        mesh_names = list(mesh.get("extras", {}).get("targetNames", []))
        primitive_rows = []
        for primitive_index, primitive in enumerate(mesh.get("primitives", [])):
            targets = primitive.get("targets", [])
            primitive_names = list(primitive.get("extras", {}).get("targetNames", []))
            names = primitive_names or mesh_names
            if len(names) < len(targets):
                names = names + [f"unnamed_target_{i}" for i in range(len(names), len(targets))]
            all_names.update(names[:len(targets)])
            position_accessor = primitive.get("attributes", {}).get("POSITION")
            target_rows = []
            for target_index, target in enumerate(targets):
                name = names[target_index]
                position_delta_accessor = target.get("POSITION")
                measurement = None
                error = None
                if position_delta_accessor is not None and position_accessor is not None:
                    try:
                        measurement = measure_position_delta(
                            gltf, binary, position_accessor, position_delta_accessor, epsilon)
                    except (KeyError, TypeError, ValueError, struct.error) as exc:
                        error = str(exc)
                else:
                    error = "POSITION morph target or base POSITION attribute missing"
                row = {
                    "target_index": target_index,
                    "name": name,
                    "position_accessor": position_accessor,
                    "position_delta_accessor": position_delta_accessor,
                    "measurement": measurement,
                    "measurement_error": error,
                }
                target_rows.append(row)
                deformation_rows.append({
                    "mesh_index": mesh_index,
                    "mesh_name": mesh.get("name", f"mesh_{mesh_index}"),
                    "primitive_index": primitive_index,
                    **row,
                })
            primitive_rows.append({
                "primitive_index": primitive_index,
                "morph_target_slots": len(targets),
                "named_target_count": min(len(primitive_names or mesh_names), len(targets)),
                "unnamed_target_slots": max(0, len(targets) - len(primitive_names or mesh_names)),
                "target_names": names[:len(targets)],
                "targets": target_rows,
            })
        all_names.update(mesh_names)
        mesh_rows.append({
            "mesh_index": mesh_index,
            "mesh_name": mesh.get("name", f"mesh_{mesh_index}"),
            "target_names": mesh_names,
            "primitives": primitive_rows,
        })

    groups = {}
    lower_names = {name: name.lower() for name in all_names}
    for group, terms in GROUP_TERMS.items():
        groups[group] = sorted(name for name, lower in lower_names.items()
                               if any(term in lower for term in terms))
    found_visemes = sorted(set(all_names).intersection(VISEMES))
    viseme_evidence = summarize_viseme_deformation(VISEMES, deformation_rows)
    facial_geometry = {}
    for group, terms in GROUP_TERMS.items():
        candidates = []
        for name in groups[group]:
            if group != "facial_customization" and is_facial_customization_slider(name):
                continue
            instances = [row for row in deformation_rows if row["name"] == name]
            measured_instances = [row for row in instances if row["measurement"] is not None]
            nonzero_instances = [row for row in measured_instances
                                 if row["measurement"]["has_nonzero_deformation"]]
            candidates.append({
                "name": name,
                "instance_count": len(instances),
                "measured_instance_count": len(measured_instances),
                "nonzero_instance_count": len(nonzero_instances),
                "geometry_verified": bool(nonzero_instances),
            })
        facial_geometry[group] = {
            "named_candidate_count": len(candidates),
            "geometry_verified_candidate_count": sum(1 for row in candidates if row["geometry_verified"]),
            "candidates": candidates,
            "note": "Name classification plus measured nonzero POSITION deformation; not proof of anatomically correct movement.",
        }
    measurable = [row["measurement"] for row in deformation_rows if row["measurement"] is not None]
    nonzero = [row for row in deformation_rows
               if row["measurement"] and row["measurement"]["has_nonzero_deformation"]]
    unmeasured = [row for row in deformation_rows if row["measurement"] is None]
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
        "morph_target_instance_count": len(deformation_rows),
        "measured_target_instance_count": len(measurable),
        "nonzero_deformation_instance_count": len(nonzero),
        "zero_deformation_instance_count": sum(
            1 for row in deformation_rows
            if row["measurement"] and not row["measurement"]["has_nonzero_deformation"]),
        "unmeasured_target_instance_count": len(unmeasured),
        "morph_targets_by_mesh": mesh_rows,
        "morph_deformation_measurements": deformation_rows,
        "facial_morph_candidates_by_group": groups,
        "facial_morph_geometry_by_group": facial_geometry,
        "speech_visemes_found_by_name": found_visemes,
        **viseme_evidence,
        "note": ("Numeric POSITION-delta measurements only. They do not prove the intended anatomy, "
                 "direction, facial quality, or speech synchronization; visual review remains required."),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--assets-root", type=Path, default=Path("PARMAR/interface/static/assets/voki"))
    parser.add_argument("--out", type=Path, default=Path("dist/voki_morph_inventory.json"))
    parser.add_argument("--epsilon", type=float, default=1e-8)
    args = parser.parse_args()
    if not math.isfinite(args.epsilon) or args.epsilon < 0:
        raise SystemExit("--epsilon must be a finite non-negative number")
    reports = {}
    for character, relative in CHARACTERS.items():
        path = args.assets_root / relative
        if not path.is_file() or path.stat().st_size == 0:
            raise SystemExit(f"Required character GLB missing or empty: {path}")
        reports[character] = inventory_character(character, path, args.epsilon)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    result = {"schema_version": 2, "measurement_method": "glTF POSITION morph delta Euclidean magnitude",
              "epsilon": args.epsilon, "characters": reports}
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    lines = ["# VOKKI facial morph deformation audit", "",
             "Numeric POSITION-delta measurements for the three desktop GLB assets.",
             "Measurements do not establish anatomical correctness or visual quality.", ""]
    for character, report in reports.items():
        lines += [f"## {character}", "",
                  f"- Meshes: {report['mesh_count']}",
                  f"- Named morph targets: {report['morph_target_name_count']}",
                  f"- Morph target instances measured: {report['measured_target_instance_count']}/{report['morph_target_instance_count']}",
                  f"- Nonzero POSITION deformations: {report['nonzero_deformation_instance_count']}",
                  f"- Zero POSITION deformations: {report['zero_deformation_instance_count']}",
                  f"- Unmeasured targets: {report['unmeasured_target_instance_count']}",
                  f"- Speech visemes verified with nonzero POSITION deformation: {report['verified_speech_viseme_count']}/14",
                  f"- Silence behavior: {report['silence_behavior']}",
                  f"- Missing visemes: {', '.join(report['speech_visemes_missing']) or 'none'}",
                  f"- Unmeasured visemes: {', '.join(report['speech_visemes_unmeasured']) or 'none'}",
                  f"- Zero-deformation visemes: {', '.join(report['speech_visemes_zero_deformation']) or 'none'}", ""]
        for group, evidence in report["facial_morph_geometry_by_group"].items():
            lines.append(f"- {group}: {evidence['geometry_verified_candidate_count']}/{evidence['named_candidate_count']} named candidates have measured nonzero POSITION deformation")
        lines.append("")
        for row in report["morph_deformation_measurements"]:
            measure = row["measurement"]
            if measure is None:
                lines.append(f"- {row['mesh_name']} / {row['name']}: UNMEASURED ({row['measurement_error']})")
            else:
                lines.append(
                    f"- {row['mesh_name']} / {row['name']}: "
                    f"{measure['affected_vertex_count']}/{measure['vertex_count']} vertices; "
                    f"max {measure['max_delta']:.8g}; mean affected {measure['mean_affected_delta']:.8g}")
        lines.append("")
    args.out.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
