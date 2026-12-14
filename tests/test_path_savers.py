"""Native saver integration and overwrite protection. Run from the ComfyUI folder."""

from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
import importlib
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

import av
import folder_paths
import numpy as np
from PIL import Image
import safetensors.torch
import torch
from comfy.nested_tensor import NestedTensor
from comfy_api.latest import InputImpl, Types
from comfy.cli_args import args
from server import PromptServer


package = ModuleType("mh_path_saver_tests")
package.__path__ = [str(Path(__file__).resolve().parents[1] / "nodes")]
sys.modules[package.__name__] = package
m = importlib.import_module(package.__name__ + ".path_savers")
WRAPPERS = (m.SaveImageToPath, m.SaveVideoToPath, m.SaveAudioToPath,
            m.Save3DToPath, m.SaveSplatToPath, m.SaveLatentToPath)
PNG = {"format": "png", "bit_depth": "8-bit", "input_color_space": "sRGB", "channels": "auto"}


class PathSaverTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.output = self.root / "output"
        self.temp = self.root / "temp"
        self.external = self.root / "external"
        self.output.mkdir()
        self.temp.mkdir()
        self.patches = [
            patch.object(folder_paths, "get_output_directory", return_value=str(self.output)),
            patch.object(folder_paths, "get_temp_directory", return_value=str(self.temp)),
            patch.object(PromptServer, "instance", SimpleNamespace(asset_manager=SimpleNamespace(enabled=False)), create=True),
        ]
        hidden = SimpleNamespace(prompt={"node": "test"}, extra_pnginfo={"workflow": {"nodes": []}})
        self.patches += [patch.object(cls, "hidden", hidden) for cls in WRAPPERS]
        for item in self.patches:
            item.start()
        self.images = torch.rand(1, 16, 16, 3)

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.folder.cleanup()

    def save_image(self, name="image", images=None, **kwargs):
        return m.SaveImageToPath.execute(self.images if images is None else images,
                                        str(self.external / name), PNG, **kwargs)

    def test_native_schemas_and_outputs_are_preserved(self):
        pairs = ((m.SaveImageAdvanced, m.SaveImageToPath), (m.SaveVideo, m.SaveVideoToPath),
                 (m.SaveAudioAdvanced, m.SaveAudioToPath), (m.Save3DAdvanced, m.Save3DToPath),
                 (m.SaveGaussianSplat, m.SaveSplatToPath))
        for native, wrapper in pairs:
            with self.subTest(node=wrapper.__name__):
                expected = native.INPUT_TYPES()
                actual = wrapper.INPUT_TYPES()
                actual["required"].pop("exact_name")
                actual["required"].pop("overwrite")
                actual["required"]["filename_prefix"] = expected["required"]["filename_prefix"]
                self.assertEqual(actual, expected)
                self.assertEqual([x.get_io_type() for x in wrapper.define_schema().outputs],
                                 [x.get_io_type() for x in native.define_schema().outputs])

    def test_auto_numbering_batch_and_overwrite_toggle_is_ignored(self):
        images = self.images.repeat(2, 1, 1, 1)
        first = self.save_image(images=images)
        second = self.save_image(images=images, overwrite=True)
        paths = first.ui["mh_saved_paths"] + second.ui["mh_saved_paths"]
        self.assertEqual([Path(p).name for p in paths],
                         ["image_00001.png", "image_00002.png", "image_00003.png", "image_00004.png"])
        self.assertTrue(all(Path(p).exists() for p in paths))
        self.assertIs(first.result[0], images)
        for result in (first, second):
            for entry in result.ui["images"]:
                self.assertEqual(entry["type"], "temp")
                self.assertTrue((self.temp / entry["subfolder"] / entry["filename"]).exists())
        self.assertFalse(any(self.output.iterdir()))

    def test_exact_collision_redirects_entire_batch_to_temp(self):
        first = self.save_image(exact_name=True)
        target = Path(first.ui["mh_saved_paths"][0])
        original = target.read_bytes()
        with self.assertLogs("MHNodes.PathSavers", level="WARNING"):
            result = self.save_image(images=self.images.repeat(2, 1, 1, 1), exact_name=True)
        self.assertEqual(target.read_bytes(), original)
        self.assertTrue(result.ui["mh_saved_to_temp"][0])
        self.assertFalse((self.external / "image_batch_00001.png").exists())
        for name in result.ui["mh_saved_paths"]:
            self.assertTrue(Path(name).is_relative_to(self.temp))
            self.assertTrue(Path(name).exists())

    def test_exact_overwrite_requires_both_switches(self):
        result = self.save_image(name="image.png", exact_name=True)
        target = Path(result.ui["mh_saved_paths"][0])
        self.assertEqual(target.name, "image.png")
        before = target.read_bytes()
        result = self.save_image(name="image.png", images=torch.zeros_like(self.images),
                                 exact_name=True, overwrite=True)
        self.assertEqual(result.ui["mh_saved_paths"], [str(target)])
        self.assertNotEqual(target.read_bytes(), before)
        with Image.open(target) as image:
            self.assertEqual(json.loads(image.info["prompt"]), {"node": "test"})
            self.assertEqual(np.array(image).max(), 0)

    def test_exact_batch_token_and_native_size_tokens(self):
        result = self.save_image(name="frame_%width%_%batch_num%", images=self.images.repeat(2, 1, 1, 1),
                                 exact_name=True)
        self.assertEqual([Path(p).name for p in result.ui["mh_saved_paths"]],
                         ["frame_16_0.png", "frame_16_1.png"])

    def test_relative_paths_keep_native_output_root(self):
        result = m.SaveImageToPath.execute(self.images, "relative/image", PNG)
        self.assertEqual(Path(result.ui["mh_saved_paths"][0]), self.output / "relative" / "image_00001.png")

    def test_external_destination_never_uses_native_containment_resolver(self):
        original = folder_paths.get_save_image_path

        def staging_only(prefix, output_dir, *dimensions):
            # Regression: the old implementation called this with a drive/UNC root.
            # Only native staging inside ComfyUI output may use the guarded resolver.
            if Path(output_dir) != self.output or not str(prefix).startswith(".mh_path_"):
                raise AssertionError("External destination reached native containment resolver")
            return original(prefix, output_dir, *dimensions)

        with patch.object(folder_paths, "get_save_image_path", side_effect=staging_only):
            image = self.save_image()
            latent = m.SaveLatentToPath.execute({"samples": torch.ones(1, 4, 2, 3)},
                                               str(self.external / "latent"))
        self.assertTrue(Path(image.ui["mh_saved_paths"][0]).exists())
        self.assertTrue(Path(latent.ui["mh_saved_paths"][0]).exists())

    def test_destination_tokens_and_counter_match_native_convention(self):
        fixed = m.time.struct_time((2026, 12, 14, 9, 8, 7, 0, 348, -1))
        with patch.object(m.time, "localtime", return_value=fixed):
            parent, name, counter = m._destination(
                str(self.external / "%year%-%month%-%day%" / "frame_%width%_%height%_%hour%%minute%%second%"),
                {"images": self.images})
            self.assertEqual(parent, self.external / "2026-12-14")
            self.assertEqual(name, "frame_16_16_090807")
            self.assertEqual(counter, 1)
            (parent / f"{name}_00012_.mp4").write_bytes(b"existing video")
            (parent / f"{name}_00003.png").write_bytes(b"existing image")
            (parent / f"{name}_unrelated.png").write_bytes(b"not numbered")
            self.assertEqual(m._destination(str(parent / name), {})[2], 13)

    def test_image_exr_and_animated_avif_use_native_formats(self):
        for format in (
            {"format": "exr", "bit_depth": "16-bit float", "input_color_space": "linear ACEScg"},
            {"format": "avif", "bit_depth": "auto", "input_color_space": "sRGB", "crf": 30,
             "save_mode": {"save_mode": "animated", "fps": 6.0, "loop_count": 0}},
        ):
            with self.subTest(format=format["format"]):
                result = m.SaveImageToPath.execute(self.images.repeat(2, 1, 1, 1),
                                                  str(self.external / format["format"]), format)
                self.assertTrue(all(Path(p).suffix == "." + format["format"] for p in result.ui["mh_saved_paths"]))
                if format["format"] == "avif":
                    self.assertEqual(len(result.ui["mh_saved_paths"]), 1)
                    self.assertTrue(result.ui["animated"])

    def test_audio_formats_and_passthrough(self):
        audio = {"waveform": torch.zeros(1, 2, 3200), "sample_rate": 32000}
        for format in ({"format": "flac"}, {"format": "mp3", "quality": "V0"},
                       {"format": "opus", "quality": "96k"}):
            with self.subTest(format=format):
                result = m.SaveAudioToPath.execute(audio, str(self.external / "audio"), format, exact_name=True)
                self.assertIs(result.result[0], audio)
                with av.open(result.ui["mh_saved_paths"][0]) as saved:
                    self.assertEqual(len(saved.streams.audio), 1)
                    self.assertGreater(len(list(saved.decode(audio=0))), 0)
                    if format["format"] == "opus":
                        self.assertEqual(saved.streams.audio[0].sample_rate, 48000)

    def test_video_auto_container_codec_and_passthrough(self):
        video = InputImpl.VideoFromComponents(Types.VideoComponents(
            images=self.images.repeat(3, 1, 1, 1), frame_rate=Fraction(24)))
        result = m.SaveVideoToPath.execute(video, str(self.external / "clip.mp4"),
                                          {"format": "auto", "codec": {"codec": "h264"}}, exact_name=True)
        self.assertIs(result.result[0], video)
        self.assertEqual(Path(result.ui["mh_saved_paths"][0]).name, "clip.mp4")
        with av.open(result.ui["mh_saved_paths"][0]) as saved:
            self.assertEqual(saved.streams.video[0].codec_context.name, "h264")
            self.assertEqual(len(list(saved.decode(video=0))), 3)

    def test_3d_and_splat_preserve_bytes_and_viewport_outputs(self):
        camera = {"position": [1, 2, 3]}
        placement = [{"position": [0, 0, 0]}]
        for cls, format, data in ((m.Save3DToPath, "glb", b"glTF upstream bytes"),
                                  (m.SaveSplatToPath, "ply", b"ply\nformat ascii 1.0\nend_header\n")):
            with self.subTest(node=cls.__name__):
                model = Types.File3D(BytesIO(data), format)
                result = cls.execute(model, {"camera_info": camera, "model_3d_info": placement},
                                     640, 480, str(self.external / "model"), exact_name=True)
                self.assertEqual(Path(result.ui["mh_saved_paths"][0]).read_bytes(), data)
                self.assertEqual(result.result, (model, placement, camera, 640, 480))
                self.assertEqual(result.ui["3d"][0]["type"], "temp")

    def test_plain_and_av_latents_round_trip_without_preview(self):
        video = torch.randn(1, 24, 7, 2, 3)
        audio = torch.randn(1, 32, 2, 37)
        for tensor in (video, NestedTensor((video, audio))):
            with self.subTest(av=getattr(tensor, "is_nested", False)):
                samples = {"samples": tensor}
                result = m.SaveLatentToPath.execute(samples, str(self.external / "latent"))
                self.assertIs(result.result[0], samples)
                data = safetensors.torch.load_file(result.ui["mh_saved_paths"][0])
                torch.testing.assert_close(data["latent_tensor"], video)
                self.assertIn("latent_format_version_0", data)
                if getattr(tensor, "is_nested", False):
                    torch.testing.assert_close(data["latent_tensor_part_1"], audio)
                self.assertNotIn("images", result.ui)
                self.assertFalse(any(self.temp.iterdir()))

    def test_disabled_metadata_and_failed_encoding_do_not_overwrite(self):
        with patch.object(args, "disable_metadata", True):
            result = self.save_image(exact_name=True)
        target = Path(result.ui["mh_saved_paths"][0])
        with Image.open(target) as image:
            self.assertNotIn("prompt", image.info)
        original = target.read_bytes()
        with self.assertRaises(ValueError):
            self.save_image(images=torch.zeros(1, 16, 16, 5), exact_name=True, overwrite=True)
        self.assertEqual(target.read_bytes(), original)
        self.assertFalse(any(self.output.iterdir()))

    def test_latent_collision_keeps_both_generations_without_preview(self):
        original = {"samples": torch.ones(1, 4, 2, 3)}
        changed = {"samples": torch.zeros(1, 4, 2, 3)}
        prefix = str(self.external / "latent.latent")
        first = m.SaveLatentToPath.execute(original, prefix, exact_name=True)
        with self.assertLogs("MHNodes.PathSavers", level="WARNING"):
            second = m.SaveLatentToPath.execute(changed, prefix, exact_name=True)
        first_path, second_path = (Path(result.ui["mh_saved_paths"][0]) for result in (first, second))
        self.assertEqual(first_path.name, "latent.latent")
        self.assertTrue(second_path.is_relative_to(self.temp))
        torch.testing.assert_close(safetensors.torch.load_file(str(first_path))["latent_tensor"], original["samples"])
        torch.testing.assert_close(safetensors.torch.load_file(str(second_path))["latent_tensor"], changed["samples"])
        self.assertNotIn("images", second.ui)

    def test_invalid_prefix_does_not_write(self):
        for prefix in ("", ".", "..", str(self.external) + "/"):
            with self.subTest(prefix=prefix), self.assertRaisesRegex(ValueError, "filename"):
                m.SaveImageToPath.execute(self.images, prefix, PNG)
        self.assertFalse(any(self.output.iterdir()))

    def test_concurrent_auto_numbering_never_reuses_a_destination(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.save_image(), range(4)))
        paths = [r.ui["mh_saved_paths"][0] for r in results]
        self.assertEqual(len(set(paths)), 4)
        self.assertTrue(all(Path(p).exists() for p in paths))


if __name__ == "__main__":
    unittest.main()
