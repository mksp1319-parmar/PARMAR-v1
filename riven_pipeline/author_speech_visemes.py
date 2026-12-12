#!/usr/bin/env python3
"""Add localized 15-shape speech-viseme morph targets to a CharacterCreator GLB.

This is a deterministic procedural mouth rig for the current CharacterCreator
Body mesh. It provides usable phoneme shapes, but does not replace artist-
authored facial blendshapes or phoneme-aligned audio timing.
"""
from __future__ import annotations
import argparse
import json
import math
import struct
from pathlib import Path

MAGIC = 0x46546C67
JSON_CHUNK = 0x4E4F534A
BIN_CHUNK = 0x004E4942
VISEMES = {
    "viseme_sil": {"close": 0.35},
    "viseme_PP": {"close": 1.0, "width": 0.94},
    "viseme_FF": {"open": 0.12, "lower_forward": 0.010, "close": 0.10},
    "viseme_TH": {"open": 0.30, "jaw": 0.12},
    "viseme_DD": {"open": 0.36, "jaw": 0.28, "width": 1.04},
    "viseme_kk": {"open": 0.48, "jaw": 0.42, "width": 0.96},
    "viseme_CH": {"open": 0.16, "width": 0.78, "forward": 0.014},
    "viseme_SS": {"open": 0.12, "width": 1.12},
    "viseme_nn": {"close": 0.78, "width": 1.02},
    "viseme_RR": {"open": 0.18, "width": 0.90, "forward": 0.005},
    "viseme_aa": {"open": 0.92, "jaw": 0.92, "width": 0.98},
    "viseme_E": {"open": 0.25, "jaw": 0.14, "width": 1.16},
    "viseme_I": {"open": 0.16, "jaw": 0.08, "width": 1.22},
    "viseme_O": {"open": 0.56, "jaw": 0.42, "width": 0.72, "forward": 0.016},
    "viseme_U": {"open": 0.30, "jaw": 0.20, "width": 0.66, "forward": 0.020},
}


def smoothstep(a: float, b: float, x: float) -> float:
    if a == b:
        return 1.0 if x >= b else 0.0
    t = max(0.0, min(1.0, (x - a) / (b - a)))
    return t * t * (3.0 - 2.0 * t)


def read_glb(path: Path):
    raw = path.read_bytes()
    if len(raw) < 20:
        raise ValueError("GLB is truncated")
    magic, version, total = struct.unpack_from("<III", raw, 0)
    if magic != MAGIC or version != 2 or total != len(raw):
        raise ValueError("Expected a valid GLB 2.0 file")
    offset = 12
    chunks = []
    document = None
    binary = None
    while offset < len(raw):
        length, kind = struct.unpack_from("<II", raw, offset)
        offset += 8
        payload = raw[offset:offset + length]
        if len(payload) != length:
            raise ValueError("GLB chunk is truncated")
        offset += length
        chunks.append((kind, payload))
        if kind == JSON_CHUNK:
            document = json.loads(payload.decode("utf-8").rstrip(" \0\t\r\n"))
        elif kind == BIN_CHUNK:
            binary = payload
    if document is None or binary is None:
        raise ValueError("GLB must contain JSON and BIN chunks")
    return document, binary, chunks


def accessor_vec3(document, binary, accessor_index):
    accessor = document["accessors"][accessor_index]
    if accessor.get("componentType") != 5126 or accessor.get("type") != "VEC3":
        raise ValueError("Body POSITION accessor must be FLOAT VEC3")
    view = document["bufferViews"][accessor["bufferView"]]
    stride = view.get("byteStride", 12)
    if stride != 12:
        raise ValueError(f"Unexpected Body POSITION byte stride: {stride}")
    start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    count = accessor["count"]
    values = struct.unpack_from(f"<{count * 3}f", binary, start)
    return [values[i:i + 3] for i in range(0, len(values), 3)]


def build_delta(vertices, params):
    # CharacterCreator GLBs are Y-up and the face points toward +Z.
    # The localized mask avoids deforming the nose, cheeks, or whole head.
    result = []
    for x, y, z in vertices:
        mouth_x = math.exp(-((x / 0.062) ** 2) * 1.35)
        mouth_y = math.exp(-(((y - 1.425) / 0.040) ** 2) * 1.20)
        front = smoothstep(0.018, 0.078, z)
        mouth = mouth_x * mouth_y * front
        upper = mouth * smoothstep(1.423, 1.455, y)
        lower = mouth * smoothstep(1.430, 1.392, y)
        jaw_x = math.exp(-((x / 0.092) ** 2) * 1.25)
        jaw_y = smoothstep(1.428, 1.345, y)
        jaw = jaw_x * jaw_y * front

        opening = params.get("open", 0.0)
        closing = params.get("close", 0.0)
        width = params.get("width", 1.0)
        jaw_amount = params.get("jaw", 0.0)
        forward = params.get("forward", 0.0)
        lower_forward = params.get("lower_forward", 0.0)

        dx = x * (width - 1.0) * mouth
        dy = (upper * opening * 0.010) - (lower * opening * 0.015)
        dy += (-upper * closing * 0.0055) + (lower * closing * 0.0055)
        dy -= jaw * jaw_amount * 0.012
        dz = mouth * forward + lower * lower_forward + jaw * jaw_amount * 0.0015
        result.append((dx, dy, dz))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    output = args.out or args.input
    doc, binary, chunks = read_glb(args.input)
    meshes = doc.get("meshes", [])
    body_index = next((i for i, mesh in enumerate(meshes) if mesh.get("name", "").lower() == "body"), None)
    if body_index is None:
        raise SystemExit("Cannot author visemes: GLB has no Body mesh")
    body = meshes[body_index]
    primitives = body.get("primitives", [])
    if len(primitives) != 1:
        raise SystemExit(f"Expected one Body primitive, found {len(primitives)}")
    primitive = primitives[0]
    position_accessor = primitive.get("attributes", {}).get("POSITION")
    if position_accessor is None:
        raise SystemExit("Body primitive has no POSITION attribute")
    vertices = accessor_vec3(doc, binary, position_accessor)
    # Fail closed if this export's face is outside the pinned CharacterCreator
    # coordinate envelope. Never publish fifteen named but ineffective shapes.
    mouth_region_vertices = sum(
        1 for x, y, z in vertices
        if math.exp(-((x / 0.062) ** 2) * 1.35)
        * math.exp(-(((y - 1.425) / 0.040) ** 2) * 1.20)
        * smoothstep(0.018, 0.078, z) > 0.05
    )
    if mouth_region_vertices < 4:
        raise SystemExit(
            "Cannot author speech visemes safely: expected at least four vertices "
            f"in the pinned mouth region, found {mouth_region_vertices}"
        )
    extras = body.setdefault("extras", {})
    names = list(extras.get("targetNames", []))
    targets = primitive.setdefault("targets", [])
    if len(names) != len(targets):
        raise SystemExit(f"Body targetNames/targets mismatch: {len(names)} vs {len(targets)}")

    missing = [name for name in VISEMES if name not in names]
    if not missing:
        if output.resolve() != args.input.resolve():
            output.write_bytes(args.input.read_bytes())
        print(json.dumps({"status": "already_complete", "visemes": len(VISEMES), "output": str(output)}))
        return

    binary_out = bytearray(binary)
    views = doc.setdefault("bufferViews", [])
    accessors = doc.setdefault("accessors", [])
    added = []
    for name in missing:
        delta = build_delta(vertices, VISEMES[name])
        flat = [component for vertex in delta for component in vertex]
        payload = struct.pack(f"<{len(flat)}f", *flat)
        while len(binary_out) % 4:
            binary_out.append(0)
        view_index = len(views)
        views.append({"buffer": 0, "byteOffset": len(binary_out), "byteLength": len(payload), "target": 34962})
        binary_out.extend(payload)
        accessor_index = len(accessors)
        mins = [min(vertex[i] for vertex in delta) for i in range(3)]
        maxs = [max(vertex[i] for vertex in delta) for i in range(3)]
        accessors.append({
            "bufferView": view_index,
            "componentType": 5126,
            "count": len(vertices),
            "type": "VEC3",
            "min": mins,
            "max": maxs,
        })
        targets.append({"POSITION": accessor_index})
        names.append(name)
        added.append(name)

    extras["targetNames"] = names
    if isinstance(body.get("weights"), list):
        body["weights"].extend([0.0] * len(added))
    for node in doc.get("nodes", []):
        if node.get("mesh") == body_index and isinstance(node.get("weights"), list):
            node["weights"].extend([0.0] * len(added))
    doc["buffers"][0]["byteLength"] = len(binary_out)

    json_bytes = json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    json_bytes += b" " * ((4 - len(json_bytes) % 4) % 4)
    bin_bytes = bytes(binary_out)
    bin_bytes += b"\0" * ((4 - len(bin_bytes) % 4) % 4)
    rebuilt = bytearray(struct.pack("<III", MAGIC, 2, 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)))
    rebuilt.extend(struct.pack("<II", len(json_bytes), JSON_CHUNK))
    rebuilt.extend(json_bytes)
    rebuilt.extend(struct.pack("<II", len(bin_bytes), BIN_CHUNK))
    rebuilt.extend(bin_bytes)
    for kind, payload in chunks:
        if kind not in {JSON_CHUNK, BIN_CHUNK}:
            rebuilt.extend(struct.pack("<II", len(payload), kind))
            rebuilt.extend(payload)
    struct.pack_into("<I", rebuilt, 8, len(rebuilt))
    output.write_bytes(rebuilt)
    print(json.dumps({
        "status": "authored",
        "character": body.get("name", "Body"),
        "added": added,
        "total_visemes": len(names),
        "body_vertices": len(vertices),
        "output": str(output),
    }, indent=2))


if __name__ == "__main__":
    main()
