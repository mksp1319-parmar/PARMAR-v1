#!/usr/bin/env python3
"""Read-only GLB facial morph inventory and canonical VOKKI viseme audit.

This tool never edits a GLB and never infers that a vaguely similar morph is
safe to use as a speech viseme. It reports exact canonical target-name matches.
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path
from typing import Any

GLB_MAGIC = b"glTF"
JSON_CHUNK = 0x4E4F534A
GLB_VERSION = 2
CANONICAL_VISEMES = (
    "sil", "PP", "FF", "TH", "DD", "kk", "CH", "SS",
    "nn", "RR", "aa", "E", "I", "O", "U",
)
FACE_HINTS = {
    "blink": ("blink", "eyeBlink", "eyelid"),
    "gaze": ("look", "gaze", "eyeLook", "eyesLook"),
    "jaw": ("jaw", "mouthOpen"),
    "smile": ("smile", "mouthSmile"),
    "brow": ("brow", "eyebrow"),
    "mouth": ("mouth", "lip", "cheekPuff", "funnel", "pucker"),
}


def read_glb_json(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    if len(data) < 20 or data[:4] != GLB_MAGIC:
        raise ValueError("Input is not a valid GLB container.")
    version, declared_length = struct.unpack_from("<II", data, 4)
    if version != GLB_VERSION:
        raise ValueError(f"Expected GLB version 2, got {version}.")
    if declared_length != len(data):
        raise ValueError(
            f"GLB length header ({declared_length}) does not match file size ({len(data)})."
        )

    offset = 12
    while offset + 8 <= len(data):
        chunk_length, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        end = offset + chunk_length
        if end > len(data):
            raise ValueError("GLB chunk extends beyond the declared file length.")
        if chunk_type == JSON_CHUNK:
            try:
                document = json.loads(data[offset:end].decode("utf-8").rstrip(" \t\r\n\0"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError(f"GLB JSON chunk is invalid: {exc}") from exc
            if not isinstance(document, dict):
                raise ValueError("GLB JSON root must be an object.")
            return document
        offset = end
    raise ValueError("GLB does not contain a JSON chunk.")


def inventory_morphs(document: dict[str, Any]) -> dict[str, Any]:
    names: set[str] = set()
    unnamed_targets = 0
    meshes = document.get("meshes", [])
    if not isinstance(meshes, list):
        raise ValueError("GLB meshes field must be an array.")

    for mesh_index, mesh in enumerate(meshes):
        if not isinstance(mesh, dict):
            continue
        extras = mesh.get("extras") or {}
        target_names = extras.get("targetNames") if isinstance(extras, dict) else None
        primitives = mesh.get("primitives", [])
        target_count = max(
            (len(p.get("targets", [])) for p in primitives if isinstance(p, dict)),
            default=0,
        )
        if isinstance(target_names, list):
            for target_name in target_names:
                if isinstance(target_name, str) and target_name.strip():
                    names.add(target_name.strip())
            unnamed_targets += max(0, target_count - len(target_names))
        else:
            unnamed_targets += target_count

    sorted_names = sorted(names, key=str.casefold)
    required = [f"viseme_{name}" for name in CANONICAL_VISEMES]
    found = [name for name in required if name in names]
    missing = [name for name in required if name not in names]
    hints = {
        category: [
            name for name in sorted_names
            if any(token.casefold() in name.casefold() for token in tokens)
        ]
        for category, tokens in FACE_HINTS.items()
    }
    return {
        "schema_version": 1,
        "morph_target_name_count": len(names),
        "unnamed_morph_target_count": unnamed_targets,
        "morph_target_names": sorted_names,
        "face_morph_candidates": hints,
        "speech_visemes": {
            "required_count": len(required),
            "found_count": len(found),
            "found": found,
            "missing": missing,
            "complete": not missing,
        },
        "mapping_policy": (
            "Exact-name inventory only. Candidate labels are hints, not approved "
            "expression/gaze/viseme mappings. Author and visually validate each "
            "speech shape before adding it to a character manifest."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("glb", type=Path, help="Path to a local .glb file")
    parser.add_argument("--output", type=Path, help="Optional JSON report path")
    args = parser.parse_args(argv)
    try:
        report = inventory_morphs(read_glb_json(args.glb))
    except (OSError, ValueError) as exc:
        print(f"GLB morph audit failed: {exc}", file=sys.stderr)
        return 2

    rendered = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
