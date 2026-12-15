"""CPU checks for H3 reel slicing, caption alignment and lossless pasteback."""

import importlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
import unittest
from unittest.mock import Mock, patch

import torch
from comfy.nested_tensor import NestedTensor


package = ModuleType("mh_h3_segment_tests")
package.__path__ = [str(Path(__file__).resolve().parents[1] / "nodes")]
sys.modules[package.__name__] = package
h3 = importlib.import_module(package.__name__ + ".minimax_h3_segments")
split = h3.SplitH3LatentToList.execute
merge = h3.MergeH3LatentList.execute


def make_video(frames):
    return torch.arange(h3.latent_frames_for(frames), dtype=torch.float32).view(1, 1, -1, 1, 1).expand(-1, 24, -1, 2, 2)


class H3SegmentsTests(unittest.TestCase):
    def test_reel_windows_and_caption_order_with_short_tail(self):
        source = {"samples": make_video(90), "batch_index": [7]}
        result = split(source, 39, 5, json.dumps({"captions": {"0:39": "Start", "68:90": "End"}}))
        clips, captions, plan = result.result
        self.assertEqual([(s.start, s.end) for s in plan.segments], [(0, 39), (34, 73), (68, 90)])
        self.assertEqual(captions, ["Start", "", "End"])
        for clip, steps in zip(clips, (12, 12, 7)):
            self.assertEqual(clip["samples"].shape[2], steps)
            self.assertEqual(clip["batch_index"], [7])
        torch.testing.assert_close(merge(clips, [plan]).result[0]["samples"], source["samples"])

    def test_later_segment_owns_overlap_even_when_three_segments_overlap(self):
        clips, _, plan = split({"samples": make_video(90)}, 56, 39).result
        clips = [dict(clip, samples=torch.full_like(clip["samples"], index)) for index, clip in enumerate(clips)]
        merged = merge(clips, [plan]).result[0]["samples"]
        self.assertEqual(merged[0, 0, :, 0, 0].tolist(), [0] * 5 + [1] * 5 + [2] * 17)

    def test_audio_absolute_rounding_short_and_long_audio_and_masks(self):
        video = make_video(107)
        video_mask = video[:, :1].clone()
        for audio_frames in (25, 177, 184):
            with self.subTest(audio_frames=audio_frames):
                audio = torch.arange(audio_frames, dtype=torch.float32).view(1, 1, 1, -1).expand(-1, 32, 2, -1)
                audio_mask = audio[:, :1].clone()
                source = {"samples": NestedTensor((video, audio)), "noise_mask": NestedTensor((video_mask, audio_mask))}
                clips, _, plan = split(source, 22, 5).result
                self.assertEqual(plan.audio_bounds(2)[0], min(57, audio_frames))
                merged = merge(clips, [plan]).result[0]
                for field in ("samples", "noise_mask"):
                    for actual, expected in zip(merged[field].unbind(), source[field].unbind()):
                        torch.testing.assert_close(actual, expected)

    def test_preview_uses_only_selected_segment_and_keeps_outputs(self):
        vae = Mock()
        vae.decode.return_value = torch.zeros(1, 22, 4, 4, 3)
        source = {"samples": make_video(90)}
        self.assertEqual(h3.SplitH3LatentToList.check_lazy_status(source, 39, 5, vae=None), [])
        settings = json.dumps({"preview": "68:90"})
        self.assertEqual(h3.SplitH3LatentToList.check_lazy_status(source, 39, 5, settings, vae=None), ["vae"])
        self.assertEqual(h3.SplitH3LatentToList.check_lazy_status(source, 39, 5, settings), [])
        with patch.object(h3, "save_video_preview", return_value={"filename": "test.mp4"}) as save:
            result = split(source, 39, 5, settings, vae=vae)
        self.assertEqual(vae.decode.call_count, 1)
        torch.testing.assert_close(vae.decode.call_args.args[0], source["samples"][:, :, 20:])
        self.assertEqual(save.call_args.args[0].shape, (22, 4, 4, 3))
        self.assertEqual(result.ui["h3_preview"][0]["key"], "68:90")
        self.assertEqual(len(result.result[0]), 3)

    def test_decode_all_reuses_previews_and_rebuilds_missing_files(self):
        source = {"samples": make_video(90)}
        vae = Mock()
        one = json.dumps({"preview": "68:90"})
        all_segments = json.dumps({"decode_all": True})
        with TemporaryDirectory() as temp:
            def render(item, length, video_vae, audio_vae):
                filename = f"preview-{renderer.call_count}.mp4"
                (Path(temp) / filename).touch()
                return {"filename": filename, "subfolder": ""}

            with patch.object(h3, "_preview", side_effect=render) as renderer, \
                    patch.object(h3.folder_paths, "get_temp_directory", return_value=temp):
                first = split(source, 39, 5, one, vae=vae).ui
                self.assertEqual(renderer.call_count, 1)
                ready = split(source, 39, 5, all_segments, vae=vae).ui
                self.assertEqual(renderer.call_count, 3)
                self.assertEqual([clip["key"] for clip in ready["h3_preview"]], ["0:39", "34:73", "68:90"])
                self.assertEqual(ready["h3_preview"][-1], first["h3_preview"][0])
                self.assertEqual(split(source, 39, 5, all_segments, vae=vae).ui, ready)
                self.assertEqual(renderer.call_count, 3)

                (Path(temp) / first["h3_preview"][0]["file"]["filename"]).unlink()
                split(source, 39, 5, one, vae=vae)
                self.assertEqual(renderer.call_count, 4)

                another_source = {"samples": source["samples"].clone()}
                changed = split(another_source, 39, 5, one, vae=vae).ui
                self.assertNotEqual(changed["h3_preview_source"], first["h3_preview_source"])
                changed_vae = split(source, 39, 5, one, vae=Mock()).ui
                self.assertEqual(changed_vae["h3_preview_source"], first["h3_preview_source"])
                self.assertEqual(renderer.call_count, 6)

    def test_rejects_invalid_grid_and_changed_counts_or_lengths(self):
        source = {"samples": make_video(90)}
        with self.assertRaisesRegex(ValueError, "below length"):
            split(source, 22, 22)
        with self.assertRaisesRegex(ValueError, "Expected 5"):
            split({"samples": source["samples"][:, :, :-1]}, 39, 5)
        clips, _, plan = split(source, 39, 5).result
        with self.assertRaisesRegex(ValueError, "Expected 3"):
            merge(clips[:-1], [plan])
        with self.assertRaisesRegex(ValueError, "Segment 3 must be 22 video frames"):
            merge([clips[0], clips[1], clips[0]], [plan])


if __name__ == "__main__":
    unittest.main()
