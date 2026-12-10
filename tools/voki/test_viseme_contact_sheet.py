#!/usr/bin/env python3
"""Regression tests for the VOKKI 14-viseme contact-sheet gate."""
from __future__ import annotations
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from PIL import Image

SCRIPT=Path(__file__).with_name("build_viseme_contact_sheet.py")
VISEMES=["viseme_CH","viseme_DD","viseme_E","viseme_FF","viseme_I","viseme_O","viseme_PP","viseme_RR","viseme_SS","viseme_TH","viseme_U","viseme_aa","viseme_kk","viseme_nn"]

class VisemeContactSheetTests(unittest.TestCase):
    def create_renders(self,directory:Path,missing:str|None=None):
        for i,name in enumerate(VISEMES):
            if name==missing: continue
            Image.new("RGB",(32,32),(30+i,40+i,50+i)).save(directory/f"RIVEN_viseme_{name}.png")

    def run_script(self,directory):
        return subprocess.run([sys.executable,str(SCRIPT),"--directory",str(directory),"--name","RIVEN"],capture_output=True,text=True,check=False)

    def test_all_fourteen_frames_create_contact_sheet(self):
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp)
            self.create_renders(directory)
            result=self.run_script(directory)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            sheet=directory/"RIVEN_viseme_contact_sheet.png"
            self.assertTrue(sheet.is_file())
            with Image.open(sheet) as image:
                self.assertEqual(image.size,(4*384+5*14,68+4*(384+46+14)+14))
            report=(directory/"RIVEN_viseme_contact_sheet_validation.json").read_text()
            self.assertIn('"status": "PASS"',report)
            self.assertIn('"audio_sync_approval": "NOT_GRANTED"',report)

    def test_missing_viseme_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp)
            self.create_renders(directory,missing="viseme_nn")
            result=self.run_script(directory)
            self.assertNotEqual(result.returncode,0)
            report=(directory/"RIVEN_viseme_contact_sheet_validation.json").read_text()
            self.assertIn('"status": "FAIL"',report)
            self.assertIn("viseme_nn",report)

if __name__=="__main__":
    unittest.main(verbosity=2)
