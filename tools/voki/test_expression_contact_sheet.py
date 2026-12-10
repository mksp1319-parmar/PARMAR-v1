#!/usr/bin/env python3
"""Regression tests for VOKKI facial-expression contact-sheet generation."""
from __future__ import annotations
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from PIL import Image

SCRIPT = Path(__file__).with_name("build_expression_contact_sheet.py")
EXPRESSIONS = (
    "browInnerUp", "eyeBlinkLeft", "eyeBlinkRight", "jawOpen",
    "mouthFrown", "mouthPucker", "mouthSmile",
)

class ContactSheetTests(unittest.TestCase):
    def create_renders(self, directory: Path, missing: str | None = None) -> None:
        for index, expression in enumerate(EXPRESSIONS):
            if expression == missing:
                continue
            image = Image.new("RGB", (48, 48), (20 + index, 30 + index, 40 + index))
            image.save(directory / f"NYRA_expression_{expression}.png")

    def test_complete_expression_set_creates_contact_sheet(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.create_renders(directory)
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--directory", str(directory), "--name", "NYRA"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            sheet = directory / "NYRA_expression_contact_sheet.png"
            self.assertTrue(sheet.is_file())
            with Image.open(sheet) as image:
                self.assertEqual(image.size, (3 * 512 + 4 * 18, 76 + 3 * (512 + 52 + 18) + 18))
            report = (directory / "NYRA_contact_sheet_validation.json").read_text()
            self.assertIn('"status": "PASS"', report)
            self.assertIn('"human_visual_review": "REQUIRED"', report)

    def test_missing_expression_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.create_renders(directory, missing="mouthSmile")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--directory", str(directory), "--name", "NYRA"],
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            report = (directory / "NYRA_contact_sheet_validation.json").read_text()
            self.assertIn('"status": "FAIL"', report)
            self.assertIn("mouthSmile", report)

if __name__ == "__main__":
    unittest.main(verbosity=2)
