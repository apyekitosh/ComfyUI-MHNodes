"""CPU checks for pixel-space inspection and adding native H3 audio without losing masks."""

import importlib.util
from pathlib import Path
import unittest

import torch
from comfy.nested_tensor import NestedTensor


spec = importlib.util.spec_from_file_location(
    "mh_minimax_h3_tools", Path(__file__).resolve().parents[1] / "nodes" / "minimax_h3.py"
)
h3 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h3)


class LatentInfoTests(unittest.TestCase):
    def test_pixel_dimensions_duration_and_ui_for_both_stream_types(self):
        # Includes partial reels so the conversion can't be replaced by a fixed T multiplier.
        for steps, expected_frames in ((1, 1), (2, 5), (5, 17), (7, 22), (12, 39), (37, 124)):
            video = torch.zeros(1, 24, steps, 30, 54)
            for samples in (video, NestedTensor((video, torch.zeros(1, 32, 2, 207)))):
                with self.subTest(steps=steps, av=getattr(samples, "is_nested", False)):
                    latent = {"samples": samples, "metadata": "unchanged"}
                    out = h3.MiniMaxH3LatentInfo.execute(latent)
                    passthrough, width, height, frames, seconds = out.result
                    self.assertIs(passthrough, latent)
                    self.assertEqual((width, height, frames), (864, 480, expected_frames))
                    self.assertEqual(seconds, expected_frames / 24)
                    self.assertEqual(out.ui, {
                        "width": [width], "height": [height], "frames": [frames], "seconds": [seconds],
                    })

    def test_can_execute_without_connected_outputs(self):
        schema = h3.MiniMaxH3LatentInfo.define_schema()
        self.assertTrue(schema.is_output_node)
        self.assertEqual([s.id for s in schema.outputs], ["latent", "width", "height", "frames", "seconds"])


class AddAudioTests(unittest.TestCase):
    def test_native_audio_shape_rounding_dtype_and_metadata(self):
        for steps, audio_steps in ((2, 8), (7, 37), (12, 65), (37, 207)):
            with self.subTest(steps=steps):
                video = torch.randn(2, 24, steps, 2, 3, dtype=torch.float16)
                latent = {"samples": video, "batch_index": [2, 7]}
                out, = h3.MiniMaxH3AddAudio.execute(latent).result
                kept_video, audio = out["samples"].unbind()
                self.assertIs(kept_video, video)
                self.assertEqual(audio.shape, (2, 32, 2, audio_steps))
                self.assertEqual(audio.dtype, video.dtype)
                self.assertEqual(audio.device, video.device)
                self.assertEqual(torch.count_nonzero(audio), 0)
                self.assertEqual(out["batch_index"], [2, 7])
                self.assertNotIn("noise_mask", out)
                self.assertIs(latent["samples"], video)
                self.assertIsNot(out, latent)

    def test_video_masks_survive_while_audio_is_fully_denoisable(self):
        video = torch.randn(2, 24, 12, 2, 3)
        for mask in (torch.rand(2, 1, 12, 2, 3), torch.rand(1, 2, 3)):
            for nested in (False, True):
                with self.subTest(shape=mask.shape, nested=nested):
                    original = mask.clone()
                    noise_mask = NestedTensor((mask,)) if nested else mask
                    samples = NestedTensor((video,)) if nested else video
                    latent = {"samples": samples, "noise_mask": noise_mask}
                    out, = h3.MiniMaxH3AddAudio.execute(latent).result
                    video_mask, audio_mask = out["noise_mask"].unbind()
                    self.assertIs(video_mask, mask)
                    torch.testing.assert_close(video_mask, original)
                    self.assertEqual(audio_mask.shape, (2, 1, 2, 65))
                    self.assertTrue((audio_mask == 1).all())
                    self.assertIs(latent["noise_mask"], noise_mask)

    def test_refine_accepts_added_audio_and_masks_both_streams(self):
        previous, = h3.MiniMaxH3AddAudio.execute({"samples": torch.ones(1, 24, 12, 2, 3)}).result
        current, = h3.MiniMaxH3AddAudio.execute({"samples": torch.zeros(1, 24, 17, 2, 3)}).result
        refined, overlap = h3.MiniMaxH3RefineLatent.execute(previous, current, 22).result
        self.assertEqual(overlap, 22)
        video_mask, audio_mask = refined["noise_mask"].unbind()
        self.assertTrue((video_mask[:, :, :7] == 0).all())
        self.assertTrue((video_mask[:, :, 7:] == 1).all())
        self.assertTrue((audio_mask[..., :37] == 0).all())
        self.assertTrue((audio_mask[..., 37:] == 1).all())

    def test_short_audio_keeps_samples_and_adds_only_missing_tail(self):
        video = torch.randn(2, 24, 82, 2, 3)
        audio = torch.randn(2, 32, 2, 401, dtype=torch.float16)
        latent = {"samples": NestedTensor((video, audio)), "metadata": "retained"}
        original = audio.clone()
        out, = h3.MiniMaxH3AddAudio.execute(latent).result
        out_video, out_audio = out["samples"].unbind()
        self.assertIs(out_video, video)
        self.assertEqual(out_audio.shape, (2, 32, 2, 462))
        self.assertEqual(out_audio.dtype, audio.dtype)
        torch.testing.assert_close(out_audio[..., :401], original)
        self.assertTrue((out_audio[..., 401:] == 0).all())
        self.assertNotIn("noise_mask", out)
        self.assertEqual(out["metadata"], "retained")
        torch.testing.assert_close(audio, original)

    def test_padding_preserves_frozen_and_fractional_masks_without_stretching(self):
        video = torch.randn(2, 24, 82, 2, 3)
        audio = torch.randn(2, 32, 2, 401)
        video_mask = torch.rand(2, 1, 82, 2, 3)
        masks = (torch.zeros(1, 1, 1, 1), torch.rand(2, 1, 2, 401))
        for mask in masks:
            with self.subTest(mask_shape=mask.shape):
                original = mask.clone()
                latent = {"samples": NestedTensor((video, audio)),
                          "noise_mask": NestedTensor((video_mask, mask))}
                out, = h3.MiniMaxH3AddAudio.execute(latent).result
                out_video_mask, out_audio_mask = out["noise_mask"].unbind()
                self.assertIs(out_video_mask, video_mask)
                torch.testing.assert_close(out_audio_mask[..., :401], mask.expand(2, 32, 2, 401))
                self.assertTrue((out_audio_mask[..., 401:] == 1).all())
                torch.testing.assert_close(mask, original)

    def test_padding_with_video_only_mask_keeps_audio_unmasked(self):
        video = torch.randn(1, 24, 7, 2, 3)
        video_mask = torch.zeros(1, 1, 7, 2, 3)
        audio = torch.randn(1, 32, 2, 20)
        latent = {"samples": NestedTensor((video, audio)), "noise_mask": video_mask}
        out, = h3.MiniMaxH3AddAudio.execute(latent).result
        vm, am = out["noise_mask"].unbind()
        self.assertIs(vm, video_mask)
        self.assertTrue((am == 1).all())
        self.assertEqual(am.shape[-1], 37)

    def test_padding_allows_extension_and_join_after_early_audio_ending(self):
        video = torch.randn(1, 24, 82, 2, 3)
        audio = torch.randn(1, 32, 2, 401)
        padded, = h3.MiniMaxH3AddAudio.execute({"samples": NestedTensor((video, audio))}).result
        extension, _, overlap = h3.MiniMaxH3ExtendLatent.execute(padded, 56, 22).result
        joined, frames = h3.MiniMaxH3JoinLatents.execute(padded, extension, overlap).result
        joined_video, joined_audio = joined["samples"].unbind()
        self.assertEqual(frames, 311)
        self.assertEqual(h3.pixel_frames(joined_video.shape[2]), frames)
        self.assertLessEqual(abs(joined_audio.shape[-1] - h3.audio_length(frames)), 1)
        torch.testing.assert_close(joined_audio[..., :401], audio)

    def test_full_length_and_longer_audio_pass_through(self):
        video = torch.zeros(1, 24, 7, 2, 3)
        for steps in (37, 50):
            with self.subTest(steps=steps):
                av = {"samples": NestedTensor((video, torch.ones(1, 32, 2, steps)))}
                out, = h3.MiniMaxH3AddAudio.execute(av).result
                self.assertIs(out, av)

    def test_invalid_audio_and_video_are_rejected(self):
        video = torch.zeros(1, 24, 7, 2, 3)
        av = {"samples": NestedTensor((video, torch.ones(1, 8, 37)))}
        with self.assertRaisesRegex(ValueError, "Expected H3 audio"):
            h3.MiniMaxH3AddAudio.execute(av)
        for node in (h3.MiniMaxH3AddAudio, h3.MiniMaxH3LatentInfo):
            with self.assertRaisesRegex(ValueError, "not a MiniMax H3 latent"):
                node.execute({"samples": torch.zeros(1, 16, 2, 3)})


class TrimTests(unittest.TestCase):
    def setUp(self):
        # 27 latent frames = 90 pixel frames; 155 audio frames runs a little past the picture.
        self.video = torch.randn(1, 24, 27, 2, 3)
        self.audio = torch.randn(1, 32, 2, 155)

    def trim(self, latent, start, end):
        out, = h3.MiniMaxH3TrimLatent.execute(latent, start, end).result
        return out

    def test_video_and_audio_cut_on_the_same_frames(self):
        latent = {"samples": NestedTensor((self.video, self.audio)), "batch_index": [3]}
        out = self.trim(latent, 17, 56)
        video, audio = out["samples"].unbind()
        torch.testing.assert_close(video, self.video[:, :, 5:17])
        self.assertEqual(h3.pixel_frames(video.shape[2]), 39)
        torch.testing.assert_close(audio, self.audio[..., 28:93])
        self.assertEqual(out["batch_index"], [3])
        self.assertNotIn("noise_mask", out)

    def test_video_only_and_whole_range(self):
        out = self.trim({"samples": self.video}, 0, 90)
        torch.testing.assert_close(out["samples"], self.video)
        out = self.trim({"samples": self.video}, 85, 90)
        torch.testing.assert_close(out["samples"], self.video[:, :, 25:27])

    def test_end_is_limited_to_the_source_and_keeps_trailing_audio(self):
        out = self.trim({"samples": NestedTensor((self.video, self.audio))}, 34, 9984)
        video, audio = out["samples"].unbind()
        torch.testing.assert_close(video, self.video[:, :, 10:])
        torch.testing.assert_close(audio, self.audio[..., 57:])

    def test_wired_values_snap_down(self):
        out = self.trim({"samples": self.video}, 20, 60)
        torch.testing.assert_close(out["samples"], self.video[:, :, 5:17])

    def test_masks_follow_the_trim(self):
        video_mask = torch.rand(1, 1, 27, 2, 3)
        audio_mask = torch.rand(1, 1, 2, 155)
        latent = {"samples": NestedTensor((self.video, self.audio)),
                  "noise_mask": NestedTensor((video_mask, audio_mask))}
        out = self.trim(latent, 17, 56)
        trimmed_video, trimmed_audio = out["noise_mask"].unbind()
        torch.testing.assert_close(trimmed_video, video_mask[:, :, 5:17])
        torch.testing.assert_close(trimmed_audio, audio_mask[..., 28:93])

        still = torch.rand(1, 2, 3)
        out = self.trim({"samples": self.video, "noise_mask": still}, 17, 56)
        self.assertIs(out["noise_mask"], still)

        frames = torch.rand(27, 2, 3)
        out = self.trim({"samples": self.video, "noise_mask": frames}, 17, 56)
        torch.testing.assert_close(out["noise_mask"], frames[5:17].reshape(1, 1, 12, 2, 3))

    def test_rejects_empty_ranges_and_invalid_sources(self):
        with self.assertRaisesRegex(ValueError, "must be after start"):
            self.trim({"samples": self.video}, 34, 22)
        with self.assertRaisesRegex(ValueError, "valid H3 length"):
            self.trim({"samples": torch.randn(1, 24, 5, 2, 3)}, 0, 5)


if __name__ == "__main__":
    unittest.main()
