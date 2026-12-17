import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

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
        with self.assertRaises(ValueError):
            module.pixel_difference([0.0], [0.0, 1.0])

    def test_empty_buffers_are_rejected(self):
        with self.assertRaises(ValueError):
            module.pixel_difference([], [])


class RenderReadbackTests(unittest.TestCase):
    def _fake_bpy(self, path, pixels=(0.1, 0.2, 0.3, 1.0)):
        image = SimpleNamespace(size=(1, 1), pixels=list(pixels))
        images = SimpleNamespace(
            load=Mock(return_value=image),
            remove=Mock(),
        )
        render = Mock(side_effect=lambda write_still: path.write_bytes(b"png"))
        bpy = SimpleNamespace(
            ops=SimpleNamespace(render=SimpleNamespace(render=render)),
            data=SimpleNamespace(images=images),
        )
        return bpy, image

    def test_render_reads_saved_png_when_render_result_is_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "frame.png"
            bpy, image = self._fake_bpy(path)
            scene = SimpleNamespace(render=SimpleNamespace(filepath=""))
            pixels = module._render(bpy, scene, path)
            self.assertEqual(len(pixels), 4)
            for actual, expected in zip(pixels, (0.1, 0.2, 0.3, 1.0)):
                self.assertAlmostEqual(actual, expected, places=6)
            bpy.data.images.load.assert_called_once_with(str(path), check_existing=False)
            bpy.data.images.remove.assert_called_once_with(image)

    def test_render_rejects_incomplete_pixel_buffer(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "short.png"
            bpy, image = self._fake_bpy(path, pixels=(0.1, 0.2))
            scene = SimpleNamespace(render=SimpleNamespace(filepath=""))
            with self.assertRaisesRegex(RuntimeError, "expected 4"):
                module._render(bpy, scene, path)
            bpy.data.images.remove.assert_called_once_with(image)

    def test_render_rejects_non_finite_pixel_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "invalid.png"
            bpy, image = self._fake_bpy(path, pixels=(0.1, float("nan"), 0.3, 1.0))
            scene = SimpleNamespace(render=SimpleNamespace(filepath=""))
            with self.assertRaisesRegex(RuntimeError, "non-finite"):
                module._render(bpy, scene, path)
            bpy.data.images.remove.assert_called_once_with(image)

    def test_render_fails_clearly_when_png_was_not_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "missing.png"
            bpy = SimpleNamespace(
                ops=SimpleNamespace(render=SimpleNamespace(render=Mock())),
                data=SimpleNamespace(images=SimpleNamespace(load=Mock(), remove=Mock())),
            )
            scene = SimpleNamespace(render=SimpleNamespace(filepath=""))
            with self.assertRaisesRegex(RuntimeError, "did not produce an image file"):
                module._render(bpy, scene, path)
            bpy.data.images.load.assert_not_called()


if __name__ == "__main__":
    unittest.main()
