#!/usr/bin/env python3
"""Regression tests for procedural 15-shape GLB speech-viseme authoring."""
from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path

from riven_pipeline.author_speech_visemes import VISEMES, accessor_vec3, read_glb, main as author_main
from riven_pipeline.validate_riven_glb import accessor_has_nonzero_vec3


def write_fixture(path: Path) -> None:
    # Four Y-up face vertices around the CharacterCreator mouth region.
    vertices = [
        (-0.020, 1.400, 0.100),
        (0.020, 1.400, 0.100),
        (-0.020, 1.450, 0.100),
        (0.020, 1.450, 0.100),
    ]
    binary = struct.pack("<12f", *(component for vertex in vertices for component in vertex))
    document = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "weights": []}],
        "meshes": [{
            "name": "Body",
            "primitives": [{"attributes": {"POSITION": 0}, "targets": []}],
            "extras": {"targetNames": []},
            "weights": [],
        }],
        "accessors": [{
            "bufferView": 0, "componentType": 5126, "count": 4,
            "type": "VEC3", "min": [-0.02, 1.4, 0.1], "max": [0.02, 1.45, 0.1],
        }],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(binary), "target": 34962}],
        "buffers": [{"byteLength": len(binary)}],
    }
    json_chunk = json.dumps(document, separators=(",", ":")).encode()
    json_chunk += b" " * ((4 - len(json_chunk) % 4) % 4)
    binary += b"\0" * ((4 - len(binary) % 4) % 4)
    total = 12 + 8 + len(json_chunk) + 8 + len(binary)
    with path.open("wb") as stream:
        stream.write(struct.pack("<III", 0x46546C67, 2, total))
        stream.write(struct.pack("<II", len(json_chunk), 0x4E4F534A))
        stream.write(json_chunk)
        stream.write(struct.pack("<II", len(binary), 0x004E4942))
        stream.write(binary)


class SpeechVisemeAuthoringTests(unittest.TestCase):
    def run_author(self, source: Path, output: Path) -> dict:
        import contextlib
        import io
        import sys
        previous = sys.argv
        try:
            sys.argv = ["author_speech_visemes.py", str(source), "--out", str(output)]
            with contextlib.redirect_stdout(io.StringIO()):
                author_main()
        finally:
            sys.argv = previous
        return read_glb(output)[0]

    def test_authors_all_fifteen_named_shapes_with_valid_accessors(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.glb"
            output = Path(directory) / "output.glb"
            write_fixture(source)
            self.run_author(source, output)
            document, binary, _chunks = read_glb(output)
            body = document["meshes"][0]
            targets = body["primitives"][0]["targets"]
            names = body["extras"]["targetNames"]
            self.assertEqual(names, list(VISEMES))
            self.assertEqual(len(targets), 15)
            self.assertEqual(body["weights"], [0.0] * 15)
            self.assertEqual(document["nodes"][0]["weights"], [0.0] * 15)
            signatures = set()
            for name, target in zip(names, targets):
                accessor = document["accessors"][target["POSITION"]]
                self.assertEqual(accessor["componentType"], 5126)
                self.assertEqual(accessor["type"], "VEC3")
                self.assertEqual(accessor["count"], 4)
                self.assertIn(name, VISEMES)
                delta = accessor_vec3(document, binary, target["POSITION"])
                self.assertTrue(any(any(abs(component) > 1e-9 for component in vertex) for vertex in delta), name)
                self.assertTrue(accessor_has_nonzero_vec3(document, binary, target["POSITION"]), name)
                signatures.add(tuple(round(component, 12) for vertex in delta for component in vertex))
            self.assertEqual(len(signatures), 15, "each viseme must produce a distinct mouth deformation")
            raw = output.read_bytes()
            self.assertEqual(struct.unpack_from("<I", raw, 8)[0], len(raw))

    def test_authoring_is_idempotent_and_does_not_duplicate_targets(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.glb"
            first = Path(directory) / "first.glb"
            second = Path(directory) / "second.glb"
            write_fixture(source)
            self.run_author(source, first)
            document = self.run_author(first, second)
            self.assertEqual(document["meshes"][0]["extras"]["targetNames"], list(VISEMES))
            self.assertEqual(len(document["meshes"][0]["primitives"][0]["targets"]), 15)

    def test_refuses_non_body_or_ambiguous_body_primitive(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.glb"
            write_fixture(source)
            document, binary, chunks = read_glb(source)
            document["meshes"][0]["name"] = "Head"
            json_chunk = json.dumps(document, separators=(",", ":")).encode()
            json_chunk += b" " * ((4 - len(json_chunk) % 4) % 4)
            binary_chunk = next(payload for kind, payload in chunks if kind == 0x004E4942)
            total = 12 + 8 + len(json_chunk) + 8 + len(binary_chunk)
            bad = Path(directory) / "bad.glb"
            with bad.open("wb") as stream:
                stream.write(struct.pack("<III", 0x46546C67, 2, total))
                stream.write(struct.pack("<II", len(json_chunk), 0x4E4F534A))
                stream.write(json_chunk)
                stream.write(struct.pack("<II", len(binary_chunk), 0x004E4942))
                stream.write(binary_chunk)
            import contextlib, io, sys
            previous = sys.argv
            try:
                sys.argv = ["author_speech_visemes.py", str(bad)]
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    author_main()
            finally:
                sys.argv = previous


if __name__ == "__main__":
    unittest.main()
