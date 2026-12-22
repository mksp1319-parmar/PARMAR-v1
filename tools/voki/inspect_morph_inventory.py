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
CHARACTERS = {
    "RIVEN": "riven/RIVEN.glb",
    "NYRA": "nyra/NYRA.glb",
    "ALTHEA": "althea/ALTHEA.glb",
    "JAVIAN": "javian/JAVIAN.glb",
    "NIKUSH": "nikush/NIKUSH.glb",
    "AVIKA": "avika/AVIKA.glb",
    "SPARK": "spark/SPARK.glb",
    "ARVIAN": "arvian/ARVIAN.glb",
    "ELARA": "elara/ELARA.glb",
    "PRAM": "pram/PRAM.glb",
    "SIENA": "siena/SIENA.glb",
    "NEXRA": "nexra/NEXRA.glb",
    "KIARA": "kiara/KIARA.glb",
}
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
# Keep these patterns aligned with the runtime animation controller.
ANIMATION_INTENTS = {
    "idle": (r"idle|stand|breath|rest",),
    "greet": (r"greet|hello|welcome",),
    "wave": (r"wave|挥手",),
    "talk": (r"talk|speak|conversation",),
    "listen": (r"listen|attentive|hear",),
    "think": (r"think|ponder|consider",),
    "nod": (r"nod|agree|yes",),
    "gesture": (r"gesture|explain|present|point",),
    "walk": (r"^walk$|walk_back|step|locomotion",),
    "run": (r"^run$",),
    "look": (r"idle_look|look_around|look",),
    "fidget": (r"idle_fidget|fidget",),
    "jump": (r"^jump$",),
    "fall": (r"^fall$",),
    "land": (r"^land$",),
    "celebrate": (r"celebrat|cheer|victory|success",),
}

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
        index_offset = int(index_view.get("byteOffset", 0)) + int(indices_info.get("byteOffset", 0))
        index_fmt, index_size = COMPONENTS[index_type]
        value_view = views[values_info["bufferView"]]
        value_offset = int(value_view.get("byteOffset", 0)) + int(values_info.get("byteOffset", 0))
        for sparse_index in range(sparse_count):
            target_index = int(struct.unpack_from("<" + index_fmt, binary, index_offset + sparse_index * index_size)[0])
            if not 0 <= target_index < count:
                raise ValueError("Sparse accessor index is outside accessor count")
            values[target_index] = _read_element(binary, value_offset + sparse_index * packed_size,
                                                 component_type, width, normalized)
    return values


def measure_position_delta(gltf: dict[str, Any], binary: bytes, position_accessor: int,
                           delta_accessor: int, epsilon: float = 1e-8,
                           accessor_cache: dict[int, list[tuple[float, ...]]] | None = None) -> dict[str, Any]:
    # A primitive's base POSITION is shared by every morph target. Decode it once,
    # then reuse the decoded tuples instead of repeatedly unpacking the same buffer.
    cache = accessor_cache if accessor_cache is not None else {}
    if position_accessor not in cache:
        cache[position_accessor] = read_accessor(gltf, binary, position_accessor)
    if delta_accessor not in cache:
        cache[delta_accessor] = read_accessor(gltf, binary, delta_accessor)
    base = cache[position_accessor]
    delta = cache[delta_accessor]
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


def summarize_animation_intents(clip_names: list[str]) -> dict[str, Any]:
    """Report controller-supported intents without claiming that clips were played."""
    import re

    available = [
        intent for intent, patterns in ANIMATION_INTENTS.items()
        if any(re.search(pattern, clip_name, re.IGNORECASE)
               for pattern in patterns for clip_name in clip_names)
    ]
    return {
        "animation_intents_available": available,
        "animation_intents_missing": [
            intent for intent in ANIMATION_INTENTS if intent not in available
        ],
    }

def summarize_visemes(found_names: set[str]) -> dict[str, Any]:
    """Separate authored mouth morphs from the controller's neutral silence state."""
    found = sorted(set(found_names).intersection(VISEMES))
    missing = sorted(set(VISEMES) - set(found))
    # Silence is implemented as zero weights across all mouth morphs; it needs no GLB target.
    implicit = [name for name in missing if name == "viseme_sil"]
    unavailable = sorted(set(missing) - set(implicit))
    return {
        "speech_visemes_found": found,
        "speech_visemes_missing": missing,
        "speech_visemes_implicit": implicit,
        "speech_visemes_unavailable": unavailable,
        "speech_viseme_morph_count": len(found),
        "complete_15_viseme_morph_set": len(found) == len(VISEMES),
        "complete_15_viseme_set": not unavailable,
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
            # Cache only within this primitive to bound memory while sharing its
            # base POSITION accessor across all of its morph targets.
            accessor_cache: dict[int, list[tuple[float, ...]]] = {}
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
                            gltf, binary, position_accessor, position_delta_accessor,
                            epsilon, accessor_cache)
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
    viseme_summary = summarize_visemes(all_names)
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
        "animation_names": [clip.get("name", "") for clip in gltf.get("animations", [])],
        **summarize_animation_intents([clip.get("name", "") for clip in gltf.get("animations", [])]),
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
        **viseme_summary,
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
             "Numeric POSITION-delta measurements for all 13 desktop GLB assets.",
             "Measurements do not establish anatomical correctness or visual quality.", ""]
    for character, report in reports.items():
        lines += [f"## {character}", "",
                  f"- Meshes: {report['mesh_count']}",
                  f"- Named morph targets: {report['morph_target_name_count']}",
                  f"- Morph target instances measured: {report['measured_target_instance_count']}/{report['morph_target_instance_count']}",
                  f"- Nonzero POSITION deformations: {report['nonzero_deformation_instance_count']}",
                  f"- Zero POSITION deformations: {report['zero_deformation_instance_count']}",
                  f"- Unmeasured targets: {report['unmeasured_target_instance_count']}",
                  f"- Animation clips: {', '.join(report['animation_names']) or 'unnamed/none'}",
                  f"- Supported animation intents: {', '.join(report['animation_intents_available']) or 'none'}",
                  f"- Missing animation intents: {', '.join(report['animation_intents_missing']) or 'none'}",
                  f"- Speech viseme morphs found: {report['speech_viseme_morph_count']}/15",
                  f"- Implicit neutral states: {', '.join(report['speech_visemes_implicit']) or 'none'}",
                  f"- Effective speech viseme states: {'15/15' if report['complete_15_viseme_set'] else 'incomplete'}", ""]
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
