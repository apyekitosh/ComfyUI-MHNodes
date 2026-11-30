"""Path loaders against the core loaders on the same files: CPU-only, using the existing
ComfyUI environment (run from the ComfyUI folder)."""

import importlib.util
from pathlib import Path
import tempfile
import unittest

import numpy as np
import torch
from PIL import Image

import folder_paths
import nodes
from comfy_extras.nodes_audio import LoadAudio

spec = importlib.util.spec_from_file_location(
    "mh_path_loaders", Path(__file__).resolve().parents[1] / "nodes" / "path_loaders.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PathLoaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.root = Path(cls.folder.name)
        cls.saved_input = folder_paths.get_input_directory()
        folder_paths.set_input_directory(str(cls.root))  # the core loaders read from here
        rng = np.random.default_rng(1)
        rgba = rng.integers(0, 256, (24, 32, 4), dtype=np.uint8)
        Image.fromarray(rgba, "RGBA").save(cls.root / "alpha.png")
        Image.fromarray(rgba[..., :3], "RGB").save(cls.root / "plain.png")
        rotated = Image.fromarray(rgba[..., :3], "RGB")
        exif = rotated.getexif()
        exif[0x0112] = 6
        rotated.save(cls.root / "rotated.jpg", exif=exif.tobytes(), quality=95)
        Image.fromarray(rgba[..., 0], "L").save(cls.root / "gray.png")

    @classmethod
    def tearDownClass(cls):
        folder_paths.set_input_directory(cls.saved_input)
        cls.folder.cleanup()

    def test_image_and_mask_match_the_core_loaders(self):
        for name in ("alpha.png", "plain.png", "rotated.jpg", "gray.png"):
            path = str(self.root / name)
            core_image, core_mask = nodes.LoadImage().load_image(name)
            image, mask = module.LoadImagePath.execute(f'"{path}"').result
            self.assertTrue(torch.equal(core_image, image), name)
            self.assertTrue(torch.equal(core_mask, mask), name)
            for channel in ("alpha", "red", "green", "blue"):
                (core,) = nodes.LoadImageMask().load_image_mask(name, channel)
                (loaded,) = module.LoadMaskPath.execute(path, channel).result
                self.assertTrue(torch.equal(core, loaded), f"{name} {channel}")

    def test_audio_matches_the_core_loader(self):
        rate, seconds = 16000, 0.25
        wave = (np.sin(np.linspace(0, 440 * 2 * np.pi * seconds, int(rate * seconds))) * 20000).astype(np.int16)
        import wave as wav

        with wav.open(str(self.root / "tone.wav"), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(rate)
            out.writeframes(wave.tobytes())
        core = LoadAudio.execute("tone.wav").result[0]
        loaded = module.LoadAudioPath.execute(str(self.root / "tone.wav")).result[0]
        self.assertEqual(core["sample_rate"], loaded["sample_rate"])
        self.assertTrue(torch.equal(core["waveform"], loaded["waveform"]))

    def test_video_matches_the_core_loader(self):
        import av
        from comfy_extras.nodes_video import LoadVideo

        with av.open(str(self.root / "clip.mp4"), "w") as container:
            stream = container.add_stream("libx264", rate=8)
            stream.width, stream.height, stream.pix_fmt = 32, 16, "yuv420p"
            for index in range(6):
                pixels = np.full((16, 32, 3), index * 40, dtype=np.uint8)
                for packet in stream.encode(av.VideoFrame.from_ndarray(pixels, format="rgb24")):
                    container.mux(packet)
            for packet in stream.encode():
                container.mux(packet)
        core = LoadVideo.execute("clip.mp4").result[0].get_components()
        loaded = module.LoadVideoFilePath.execute(str(self.root / "clip.mp4")).result[0]
        loaded = loaded.get_components()
        self.assertTrue(torch.equal(core.images, loaded.images))
        self.assertEqual(core.frame_rate, loaded.frame_rate)

    def test_mesh_reads_an_obj(self):
        (self.root / "tri.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
        mesh, model = module.LoadMeshPath.execute(str(self.root / "tri.obj")).result
        self.assertEqual(tuple(mesh.vertices.shape), (1, 3, 3))
        self.assertEqual(tuple(mesh.faces.shape), (1, 1, 3))
        self.assertEqual(model.format, "obj")

    def test_paths_are_checked(self):
        self.assertIn("absolute", module.LoadImagePath.validate_inputs("relative/picture.png"))
        self.assertIn("does not exist", module.LoadImagePath.validate_inputs(str(self.root / "none.png")))
        self.assertIn(".glb", module.LoadMeshPath.validate_inputs(str(self.root / "plain.png")))
        self.assertTrue(module.LoadImagePath.validate_inputs(str(self.root / "plain.png")))

    def test_fingerprint_follows_the_file(self):
        path = self.root / "plain.png"
        before = module.LoadImagePath.fingerprint_inputs(str(path))
        self.assertEqual(before, module.LoadImagePath.fingerprint_inputs(f'"{path}"'))
        Image.new("RGB", (5, 5)).save(path)
        self.assertNotEqual(before, module.LoadImagePath.fingerprint_inputs(str(path)))


if __name__ == "__main__":
    unittest.main()
