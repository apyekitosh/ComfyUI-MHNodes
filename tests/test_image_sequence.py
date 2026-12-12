"""Real image codec round trips. Run from ComfyUI with its existing environment."""

import importlib
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

import av
import numpy as np
import torch
from PIL import Image


# Load the save modules without starting the custom-node pack's server integrations.
package = ModuleType("mh_image_sequence_tests")
package.__path__ = [str(Path(__file__).resolve().parents[1] / "nodes")]
sys.modules[package.__name__] = package
utils = importlib.import_module(package.__name__ + ".utils")
formats = importlib.import_module(package.__name__ + ".image_formats")
node = importlib.import_module(package.__name__ + ".image_io").SaveImageSequence


def exr_attributes(data):
    attributes = {}
    offset = 8
    while data[offset]:
        end = data.index(b"\0", offset)
        name = data[offset:end].decode()
        offset = data.index(b"\0", end + 1) + 1
        size, = struct.unpack_from("<I", data, offset)
        offset += 4
        attributes[name] = data[offset:offset + size]
        offset += size
    return attributes


class ImageSequenceTests(unittest.TestCase):
    def test_png_16bit_precision_channels_and_metadata(self):
        for channels in (1, 3, 4):
            with self.subTest(channels=channels), tempfile.TemporaryDirectory() as folder:
                # Values intentionally not representable in 8-bit output.
                image = torch.linspace(0, 1, 8 * 8 * channels).reshape(8, 8, channels)
                path = Path(folder) / "test.png"
                utils.save_image_to_path(image, path, prompt={"test": 1},
                                         extra_pnginfo={"workflow": {"nodes": []}}, bit_depth="16-bit")
                data = path.read_bytes()
                self.assertEqual(data[24], 16)  # PNG IHDR bits per channel
                frame = av.CodecContext.create("png", "r").decode(av.Packet(data))[0]
                pixel_format = {1: "gray16le", 3: "rgb48le", 4: "rgba64le"}[channels]
                decoded = frame.to_ndarray(format=pixel_format)
                if channels == 1:
                    decoded = decoded[..., None]
                # Match native PNG's integer quantization.
                np.testing.assert_array_equal(decoded, (image.numpy() * 65535).astype(np.uint16))
                with Image.open(path) as png:
                    self.assertEqual(json.loads(png.info["prompt"]), {"test": 1})
                    self.assertEqual(json.loads(png.info["workflow"]), {"nodes": []})

    def test_exr_precision_range_alpha_and_metadata(self):
        for channels in (1, 3, 4):
            for bits, channel_type in (("16-bit", 1), ("32-bit float", 2)):
                with self.subTest(channels=channels, bits=bits):
                    image = torch.linspace(-0.25, 3, 8 * 8 * channels).reshape(8, 8, channels)
                    data = formats.encode_high_depth(image, "exr", bits, "linear", {"test": 1})
                    attributes = exr_attributes(data)
                    self.assertEqual(json.loads(attributes["prompt"]), {"test": 1})
                    chlist = attributes["channels"]
                    first_channel_end = chlist.index(b"\0")
                    self.assertEqual(struct.unpack_from("<I", chlist, first_channel_end + 1)[0], channel_type)
                    frame = av.CodecContext.create("exr", "r").decode(av.Packet(data))[0]
                    if bits == "16-bit":
                        # swscale's f16 -> f32 reformat clips HDR/negative values in this build.
                        # Read decoded float16 planes directly, respecting per-row alignment.
                        planes = [np.frombuffer(bytes(p), dtype="<f2")
                                  .reshape(frame.height, p.line_size // 2)[:, :frame.width]
                                  for p in frame.planes]
                        order = [0] if channels == 1 else [2, 0, 1] + ([3] if channels == 4 else [])
                        decoded = np.stack([planes[i] for i in order], axis=-1).astype(np.float32)
                    else:
                        decoded = frame.to_ndarray()
                        if channels == 1:
                            decoded = decoded[..., None]
                    expected = image.half().float().numpy() if bits == "16-bit" else image.numpy()
                    np.testing.assert_allclose(decoded, expected, rtol=0, atol=0)

    def test_exr_srgb_conversion_preserves_alpha(self):
        image = torch.full((8, 8, 4), 0.5)
        data = formats.encode_high_depth(image, "exr", "32-bit float", "sRGB")
        frame = av.CodecContext.create("exr", "r").decode(av.Packet(data))[0]
        decoded = frame.to_ndarray(format="gbrapf32le")
        np.testing.assert_allclose(decoded[..., :3], ((0.5 + 0.055) / 1.055) ** 2.4, atol=1e-7)
        np.testing.assert_array_equal(decoded[..., 3], 0.5)

    def test_tiff_integer_and_float_round_trips(self):
        for channels in (1, 3, 4):
            for bits in ("16-bit", "32-bit float"):
                with self.subTest(channels=channels, bits=bits):
                    image = torch.linspace(-0.25, 3, 8 * 8 * channels).reshape(8, 8, channels)
                    data = formats.encode_high_depth(image, "tiff", bits, "sRGB")
                    if channels == 1 and bits == "32-bit float":
                        # FFmpeg's TIFF decoder lacks grayscale float in this build; Pillow reads it.
                        with Image.open(io.BytesIO(data)) as tiff:
                            decoded = np.array(tiff)
                    else:
                        frame = av.CodecContext.create("tiff", "r").decode(av.Packet(data))[0]
                        decoded = frame.to_ndarray()
                    if channels == 1:
                        decoded = decoded[..., None]
                    expected = (image.clamp(0, 1).mul(65535).round().numpy().astype(np.uint16)
                                if bits == "16-bit" else image.numpy())
                    np.testing.assert_array_equal(decoded, expected)

    def test_new_settings_are_optional_for_older_prompts(self):
        # API prompts made before bit depth and EXR colorspace existed lack them.
        types = node.INPUT_TYPES()
        self.assertEqual(
            list(types["required"]),
            ["image", "path", "filetype", "start_index", "index_padding", "overwrite"],
        )
        self.assertEqual(list(types["optional"]), ["bit_depth", "exr_colorspace"])

    def test_legacy_naming_skip_and_validation(self):
        hidden = SimpleNamespace(prompt={"test": 1}, extra_pnginfo=None)
        images = torch.rand(2, 8, 8, 3)
        with tempfile.TemporaryDirectory() as folder, patch.object(node, "hidden", hidden):
            path = str(Path(folder) / "nested" / "render.jpg")
            first = node.execute(images, path, "png", 7, 3, True)
            paths = [Path(p) for p in first.result[0].splitlines()]
            self.assertEqual([p.name for p in paths], ["render-007.png", "render-008.png"])
            self.assertTrue(all(p.read_bytes()[24] == 8 for p in paths))
            before = paths[0].read_bytes()
            skipped = node.execute(images, path, "png", 7, 3, False, "16-bit")
            self.assertEqual(skipped.result[0], "")
            self.assertEqual(paths[0].read_bytes(), before)
            with self.assertRaisesRegex(ValueError, "does not support"):
                node.execute(images, str(Path(folder) / "invalid" / "image"), "jpg", 0, 5, True, "16-bit")
            self.assertFalse((Path(folder) / "invalid").exists())


if __name__ == "__main__":
    unittest.main()
