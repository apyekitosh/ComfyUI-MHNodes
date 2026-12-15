"""Split and reassemble H3 video latents on 17-frame reel boundaries."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import json
from pathlib import Path
from uuid import uuid4
from weakref import ref

import torch

from comfy.model_management import throw_exception_if_processing_interrupted
from comfy.nested_tensor import NestedTensor
from comfy.utils import ProgressBar, reshape_mask
from comfy_api.latest import io
import folder_paths

from .minimax_h3 import (
    FPS,
    REEL_FRAMES,
    REEL_LATENTS,
    audio_length,
    join_parts,
    latent_frames_for,
    pixel_frames,
    split,
    valid_tail,
)
from .video import save_video_preview


SegmentSettings = io.Custom("MH_H3_SEGMENT_SETTINGS")
SegmentMapType = io.Custom("MH_H3_SEGMENT_MAP")


@dataclass(frozen=True)
class Segment:
    start: int
    end: int

    @property
    def key(self) -> str:
        return f"{self.start}:{self.end}"

    @property
    def length(self) -> int:
        return self.end - self.start


@dataclass(frozen=True)
class SegmentMap:
    segments: tuple[Segment, ...]
    audio_frames: int | None

    def audio_bounds(self, index: int) -> tuple[int, int]:
        segment = self.segments[index]
        # Every cut uses the same absolute clock. The final segment also carries any audio
        # past the picture, so an unedited split/merge round trip preserves the whole track.
        start = min(audio_length(segment.start), self.audio_frames)
        end = self.audio_frames if index == len(self.segments) - 1 else min(
            audio_length(segment.end), self.audio_frames
        )
        return start, end


def _segment_ranges(total: int, length: int, overlap: int) -> tuple[Segment, ...]:
    if not valid_tail(total):
        raise ValueError(f"The H3 latent has {total} video frames. Expected 5 + 17 × n frames.")
    if length < 22 or not valid_tail(length) or not valid_tail(overlap) or overlap >= length:
        raise ValueError("Length must be 22, 39, 56… and overlap 5, 22, 39…, below length.")

    stride = length - overlap
    segments = []
    for start in range(0, total, stride):
        end = min(start + length, total)
        segments.append(Segment(start, end))
        if end == total:
            break
    return tuple(segments)


def _mask_parts(latent):
    mask = latent.get("noise_mask")
    if isinstance(mask, NestedTensor):
        parts = mask.unbind()
        return parts[0], (parts[1] if len(parts) > 1 else None)
    return mask, None


def _slice_video_mask(mask, video, start, end):
    if mask is None:
        return None
    # As in ComfyUI's mask preparation, ranks below five use a shared batch axis.
    temporal = mask if mask.ndim == 5 else mask.reshape(1, 1, -1, *mask.shape[-2:])
    if temporal.shape[2] == 1:
        return mask
    if temporal.shape[2] != video.shape[2]:
        temporal = reshape_mask(temporal.float(), (1, 1, video.shape[2], *mask.shape[-2:]))
    cropped = temporal[:, :, start:end]
    if mask.ndim == 3:
        return cropped[0, 0]
    if mask.ndim == 4 and mask.shape[0] == 1:
        return cropped[0]
    return cropped


def _slice_audio_mask(mask, audio, start, end):
    if mask is None:
        return None
    if start == end:
        return mask[..., :0]
    if mask.shape[-1] == 1:
        return mask
    if mask.shape[-1] != audio.shape[-1]:
        mask = reshape_mask(mask.float(), (1, 1, *audio.shape[2:]))
    return mask[..., start:end]


def _split_items(latent, video, audio, segment_map):
    video_mask, audio_mask = _mask_parts(latent)
    for index, segment in enumerate(segment_map.segments):
        start = segment.start // REEL_FRAMES * REEL_LATENTS
        end = start + latent_frames_for(segment.length)
        clip_video = video[:, :, start:end]
        clip_video_mask = _slice_video_mask(video_mask, video, start, end)
        clip_audio = clip_audio_mask = None
        if audio is not None:
            start_audio, end_audio = segment_map.audio_bounds(index)
            clip_audio = audio[..., start_audio:end_audio]
            clip_audio_mask = _slice_audio_mask(audio_mask, audio, start_audio, end_audio)
        item = dict(latent, samples=join_parts(clip_video, clip_audio))
        if video_mask is not None:
            item["noise_mask"] = join_parts(clip_video_mask, clip_audio_mask)
        yield item


@torch.inference_mode()
def _preview(item, length, vae, audio_vae):
    video, audio = split(item, "Preview segment")
    images = vae.decode(video[:1])
    if images.ndim == 5:
        images = images[0]
    if images.ndim != 4 or images.shape[0] < length:
        raise ValueError("Connect the MiniMax H3 video VAE to preview these segments.")

    soundtrack = None
    if audio_vae is not None and audio is not None and audio.shape[-1]:
        waveform = audio_vae.decode(audio[:1]).movedim(-1, 1)
        sample_rate = getattr(audio_vae, "audio_sample_rate", 32000)
        soundtrack = {
            "waveform": waveform[..., :round(length / FPS * sample_rate)],
            "sample_rate": sample_rate,
        }
    return save_video_preview(images[:length], FPS, soundtrack, prefix="MH_h3_segment")


def _identity(obj):
    return ref(obj) if obj is not None else None


def _matches(identity, obj):
    # Compare live objects so a recycled Python id can't inherit old previews.
    return obj is None if identity is None else obj is not None and identity() is obj


class PreviewCache:
    def __init__(self, video, audio):
        self.video = _identity(video)
        self.audio = _identity(audio)
        self.source_id = uuid4().hex
        self.vae = self.audio_vae = None
        self.files = {}

    def select_decoders(self, vae, audio_vae):
        if not (_matches(self.vae, vae) and _matches(self.audio_vae, audio_vae)):
            self.vae, self.audio_vae = _identity(vae), _identity(audio_vae)
            self.files.clear()
        temp = Path(folder_paths.get_temp_directory())
        self.files = {
            key: file for key, file in self.files.items()
            if (temp / file["subfolder"] / file["filename"]).is_file()
        }


# Bound the metadata cache without holding GPU tensors or models alive. ComfyUI manages the files.
_preview_caches = OrderedDict()


def _preview_cache(video, audio):
    key = (id(video), id(audio))
    cache = _preview_caches.pop(key, None)
    if cache is None or not (_matches(cache.video, video) and _matches(cache.audio, audio)):
        cache = PreviewCache(video, audio)
    _preview_caches[key] = cache
    if len(_preview_caches) > 16:
        _preview_caches.popitem(last=False)
    return cache


def _prepare_previews(cache, ranges, items, vae, audio_vae, preview_key, decode_all):
    available = {segment.key: (segment, item) for segment, item in zip(ranges, items)}
    if not decode_all and preview_key not in available:
        return {"h3_preview_message": ["Segment ranges changed. Select a segment to preview."]}
    if vae is None:
        return {"h3_preview": [], "h3_preview_message": ["Connect the H3 video VAE to preview a segment."]}

    cache.select_decoders(vae, audio_vae)
    requested = available if decode_all else {preview_key: available[preview_key]}
    missing = [(key, segment, item) for key, (segment, item) in requested.items() if key not in cache.files]
    progress = ProgressBar(len(missing)) if missing else None
    for key, segment, item in missing:
        throw_exception_if_processing_interrupted()
        cache.files[key] = _preview(item, segment.length, vae, audio_vae)
        progress.update(1)
    return {"h3_preview": [{"key": key, "file": cache.files[key]} for key in available if key in cache.files]}


class SplitH3LatentToList(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MH_SplitH3LatentToList",
            display_name="Split H3 Latent to List",
            category="MHNodes/minimax",
            description="Splits an H3 latent into overlapping clips with one caption per clip.",
            inputs=[
                io.Latent.Input("latent"),
                io.Int.Input("length", default=22, min=22, max=9984, step=REEL_FRAMES),
                io.Int.Input("overlap", default=5, min=5, max=9984, step=REEL_FRAMES),
                SegmentSettings.Input("segment_settings", optional=True, extra_dict={"socketless": True}),
                io.Vae.Input("vae", optional=True, lazy=True, tooltip="H3 video VAE for previews."),
                io.Vae.Input("audio_vae", optional=True, lazy=True, tooltip="H3 audio VAE for preview sound."),
            ],
            outputs=[
                io.Latent.Output(id="latents", is_output_list=True),
                io.String.Output(id="captions", is_output_list=True),
                SegmentMapType.Output(id="segment_map"),
            ],
            is_output_node=True,
        )

    @classmethod
    def check_lazy_status(cls, latent, length, overlap, segment_settings=None, **preview_inputs):
        settings = json.loads(segment_settings or "{}")
        if settings.get("preview") is None and not settings.get("decode_all"):
            return []
        return [name for name, value in preview_inputs.items() if value is None]

    @classmethod
    def execute(cls, latent, length, overlap, segment_settings=None, vae=None, audio_vae=None):
        video, audio = split(latent, "Source")
        ranges = _segment_ranges(pixel_frames(video.shape[2]), length, overlap)
        segment_map = SegmentMap(ranges, audio.shape[-1] if audio is not None else None)
        items = list(_split_items(latent, video, audio, segment_map))
        settings = json.loads(segment_settings or "{}")
        captions = settings.get("captions", {})
        texts = [captions.get(segment.key, "") for segment in ranges]
        cache = _preview_cache(video, audio)
        ui = {
            "h3_segments": [{"start": segment.start, "end": segment.end} for segment in ranges],
            "h3_preview_source": [cache.source_id],
        }
        preview_key = settings.get("preview")
        decode_all = settings.get("decode_all", False)
        if preview_key is not None or decode_all:
            ui.update(_prepare_previews(cache, ranges, items, vae, audio_vae, preview_key, decode_all))
        return io.NodeOutput(items, texts, segment_map, ui=ui)


def _merge_masks(masks, samples, stops, axis):
    if all(mask is None for mask in masks):
        return None
    first = masks[0]
    if first is not None:
        # Preserve the original resolution and dtype for masks already on the latent grid.
        mask_axis = -3 if axis == 2 else -1
        if all(mask is first for mask in masks) and (
            (axis == 2 and first.ndim == 2) or first.shape[mask_axis] == 1
        ):
            return first
        if first.ndim >= -mask_axis and all(
            mask is not None and mask.ndim == first.ndim
            and mask.shape[mask_axis] == sample.shape[axis]
            and mask.shape[:mask_axis] == first.shape[:mask_axis]
            and (axis != 2 or mask.shape[-2:] == first.shape[-2:])
            for mask, sample in zip(masks, samples)
        ):
            return torch.cat([mask.narrow(mask_axis, 0, stop) for mask, stop in zip(masks, stops)], dim=mask_axis)

    pieces = []
    for mask, sample, stop in zip(masks, samples, stops):
        if stop == 0:
            continue
        shape = (sample.shape[0], 1, *sample.shape[2:])
        fitted = sample.new_ones(shape) if mask is None else reshape_mask(mask.float(), shape).to(sample)
        pieces.append(fitted.narrow(axis, 0, stop))
    return torch.cat(pieces, dim=axis) if pieces else masks[0]


class MergeH3LatentList(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MH_MergeH3LatentList",
            display_name="Merge H3 Latent List",
            category="MHNodes/minimax",
            description="Reassembles the clip list in source order. Later clips own their overlaps.",
            inputs=[io.Latent.Input("latents"), SegmentMapType.Input("segment_map")],
            outputs=[io.Latent.Output(id="latent")],
            is_input_list=True,
        )

    @classmethod
    def execute(cls, latents, segment_map):
        if len(segment_map) != 1:
            raise ValueError("Connect one segment map from Split H3 Latent to List.")
        plan = segment_map[0]
        if len(latents) != len(plan.segments):
            raise ValueError(f"Expected {len(plan.segments)} H3 segments, got {len(latents)}.")

        videos, audios = [], []
        video_stops, audio_stops = [], []
        for index, (latent, segment) in enumerate(zip(latents, plan.segments)):
            label = f"Segment {index + 1}"
            video, audio = split(latent, label)
            if video.shape[2] != latent_frames_for(segment.length):
                raise ValueError(f"{label} must be {segment.length} video frames for this segment map.")
            if videos and (video.shape[:2] != videos[0].shape[:2] or video.shape[3:] != videos[0].shape[3:]):
                raise ValueError(f"{label} has a different video size or batch size.")
            is_last = index == len(latents) - 1
            next_start = segment.end if is_last else plan.segments[index + 1].start
            video_stops.append(video.shape[2] if is_last else (next_start - segment.start) // REEL_FRAMES * REEL_LATENTS)
            videos.append(video)

            if (audio is None) != (plan.audio_frames is None):
                raise ValueError(f"{label} has a different audio layout from the source.")
            if audio is not None:
                start, end = plan.audio_bounds(index)
                if audio.shape[-1] != end - start:
                    raise ValueError(f"{label} must have {end - start} audio latent frames for this segment map.")
                if audios and audio.shape[:-1] != audios[0].shape[:-1]:
                    raise ValueError(f"{label} has a different audio shape.")
                audio_stops.append(end - start if is_last else plan.audio_bounds(index + 1)[0] - start)
                audios.append(audio)

        if len(latents) == 1:
            return io.NodeOutput(latents[0])

        video = torch.cat([part[:, :, :stop] for part, stop in zip(videos, video_stops)], dim=2)
        audio = torch.cat([part[..., :stop] for part, stop in zip(audios, audio_stops)], dim=-1) if audios else None
        merged = dict(latents[0], samples=join_parts(video, audio))
        video_masks, audio_masks = zip(*(_mask_parts(latent) for latent in latents))
        video_mask = _merge_masks(video_masks, videos, video_stops, axis=2)
        audio_mask = _merge_masks(audio_masks, audios, audio_stops, axis=-1) if audios else None
        if video_mask is not None:
            merged["noise_mask"] = join_parts(video_mask, audio_mask)
        else:
            merged.pop("noise_mask", None)
        return io.NodeOutput(merged)
