import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "tools" / "voki" / "render_morph_diagnostics.py"
spec = importlib.util.spec_from_file_location("render_morph_diagnostics", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class PixelDifferenceTests(unittest.TestCase):
    def test_identical_buffers_have_no_change(self):
        result = module.pixel_difference([0.0, 0.5, 1.0], [0.0, 0.5, 1.0])
        self.assertEqual(result["changed_channels"], 0)
        self.assertEqual(result["mean_absolute_difference"], 0.0)
    def test_changed_buffer_is_detected(self):
        result = module.pixel_difference([0.0, 0.5, 1.0], [0.0, 0.6, 0.8])
        self.assertEqual(result["changed_channels"], 2)
        self.assertGreater(result["changed_channel_ratio"], 0.0)
    def test_tiny_noise_is_ignored(self):
        self.assertEqual(module.pixel_difference([0.5], [0.500001], 1e-5)["changed_channels"], 0)
    def test_mismatched_buffers_are_rejected(self):
        with self.assertRaises(ValueError): module.pixel_difference([0.0], [0.0, 1.0])
    def test_empty_buffers_are_rejected(self):
        with self.assertRaises(ValueError): module.pixel_difference([], [])

if __name__ == "__main__": unittest.main()
