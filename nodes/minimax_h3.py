"""MiniMax H3 video continuation: guide a new take with the tail of an old one, then join them.

How the H3 video VAE lays out time decides everything here. It encodes in independent reels of
17 frames, each packed as 1 + 4 + 4 + 4 + 4 frames into 5 latent frames. A slice of a latent that
starts on a reel boundary is bit-identical to encoding those frames on their own; a slice from
anywhere else is something no encode would produce. These nodes therefore only ever cut on reel
boundaries, which for a 17n+5 video means a tail of 5, 22, 39... frames.

Audio has no reels: its encoder remembers everything before each latent frame, so a sliced audio
latent differs from a fresh encode for roughly its first 100 ms, then converges. It still decodes
to the right sound. The guide can optionally re-encode the audio instead, for comparison.
"""

from __future__ import annotations

import math

import torch
from comfy_api.latest import io

#: Pixel frames held by each latent frame of an H3 reel. Mirrors comfy.ldm.minimax.model.
FRAMES_PER_LATENT = (1, 4, 4, 4, 4)
REEL_FRAMES = 17
REEL_LATENTS = 5
VIDEO_CHANNELS = 24
FPS = 24
AUDIO_LATENTS_PER_SECOND = 40
#: Audio latent frames per pixel frame: 40 / 24.
AUDIO_PER_FRAME = AUDIO_LATENTS_PER_SECOND / FPS


def pixel_frames(latent_frames: int) -> int:
    return sum(FRAMES_PER_LATENT[k % REEL_LATENTS] for k in range(latent_frames))


def latent_frames_for(frames: int) -> int:
    """Latent frames holding `frames` pixel frames, for a valid 17n+5 count (or 1)."""
    if frames == 1:
        return 1
    return (frames - 5) // REEL_FRAMES * REEL_LATENTS + 2


def valid_tail(frames: int) -> bool:
    return frames >= 5 and (frames - 5) % REEL_FRAMES == 0


def snap_down(frames: int, what: str) -> int:
    """The largest 17n+5 count not above `frames`, for values that arrive through a wire."""
    if frames < 5:
        raise ValueError(f"{what} must be at least 5 frames, got {frames}.")
    return (frames - 5) // REEL_FRAMES * REEL_FRAMES + 5


def audio_length(frames: int) -> int:
    """Audio latent frames H3 pairs with a video of `frames` pixel frames."""
    return round(frames * AUDIO_PER_FRAME)


def split(latent: dict, what: str) -> tuple[torch.Tensor, torch.Tensor | None]:
    """(video, audio or None) from an H3 latent, checked."""
    samples = latent["samples"]
    if getattr(samples, "is_nested", False):
        parts = samples.unbind()
        video, audio = parts[0], (parts[1] if len(parts) > 1 else None)
    else:
        video, audio = samples, None
    if video.ndim != 5 or video.shape[1] != VIDEO_CHANNELS:
        raise ValueError(
            f"{what} is not a MiniMax H3 latent: expected video of shape "
            f"[B, {VIDEO_CHANNELS}, T, H, W], got {tuple(video.shape)}."
        )
    return video, audio


def join_parts(video: torch.Tensor, audio: torch.Tensor | None):
    if audio is None:
        return video
    import comfy.nested_tensor

    return comfy.nested_tensor.NestedTensor((video, audio))


class MiniMaxH3LatentInfo(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MH_MiniMaxH3LatentInfo",
            display_name="MiniMax H3 Latent Info",
            category="MHNodes/minimax",
            description=(
                "Reports H3 width, height and frame count in pixel space, plus duration at "
                "24 fps. Values appear beside the output sockets after execution. "
                "The latent passes through unchanged; supports video-only and AV latents."
            ),
            is_output_node=True,
            inputs=[io.Latent.Input("latent")],
            outputs=[
                io.Latent.Output(id="latent", display_name="latent"),
                io.Int.Output(id="width", display_name="width", tooltip="Width in pixels."),
                io.Int.Output(id="height", display_name="height", tooltip="Height in pixels."),
                io.Int.Output(id="frames", display_name="frames", tooltip="Pixel-frame count."),
                io.Float.Output(id="seconds", display_name="seconds", tooltip="Duration at 24 fps."),
            ],
        )

    @classmethod
    def execute(cls, latent) -> io.NodeOutput:
        video, _ = split(latent, "latent")
        width, height = video.shape[4] * 16, video.shape[3] * 16
        frames = pixel_frames(video.shape[2])
        seconds = frames / FPS
        return io.NodeOutput(latent, width, height, frames, seconds, ui={
            "width": [width], "height": [height], "frames": [frames], "seconds": [seconds],
        })


class MiniMaxH3AddAudio(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MH_MiniMaxH3AddAudio",
            display_name="Add Audio to H3 Latent",
            category="MHNodes/minimax",
            description=(
                "Adds missing H3 audio or pads a short audio stream to the video's duration "
                "with zero-filled samples ready for denoising. Preserves existing audio, "
                "video and mask values; new audio samples are fully unmasked. "
                "Zero-filled latents are not guaranteed to decode to silence."
            ),
            inputs=[io.Latent.Input("latent", tooltip="A MiniMax H3 latent, with or without audio.")],
            outputs=[io.Latent.Output(id="latent", display_name="latent")],
        )

    @classmethod
    def execute(cls, latent) -> io.NodeOutput:
        video, existing_audio = split(latent, "latent")
        frames = pixel_frames(video.shape[2])
        if frames < 1:
            raise ValueError("The video latent has no frames to add audio to.")
        total = audio_length(frames)
        kept = 0
        if existing_audio is not None:
            if existing_audio.ndim != 4 or existing_audio.shape[:3] != (video.shape[0], 32, 2):
                raise ValueError("Expected H3 audio of shape [B, 32, 2, T] matching the video batch.")
            kept = existing_audio.shape[-1]
            if kept >= total:
                return io.NodeOutput(latent)
        # Matches core's _av_latent: stereo audio with 32 channels at 40 latent frames/second.
        template = existing_audio if existing_audio is not None else video
        audio = template.new_zeros((video.shape[0], 32, 2, total))
        if kept:
            audio[..., :kept] = existing_audio
        out = latent.copy()
        out["samples"] = join_parts(video, audio)
        video_mask = latent.get("noise_mask")
        if video_mask is not None:
            existing_audio_mask = None
            if getattr(video_mask, "is_nested", False):
                parts = video_mask.unbind()
                video_mask = parts[0]
                if len(parts) > 1 and existing_audio is not None:
                    existing_audio_mask = parts[1]
            # Fit masks to the OLD audio length before appending ones. Resizing directly to
            # the new length would stretch the frozen region into the part we need to generate.
            if existing_audio_mask is not None and kept:
                import comfy.utils

                prefix_mask = comfy.utils.reshape_mask(existing_audio_mask.float(),
                                                       existing_audio.shape).to(audio.device)
                audio_mask = prefix_mask.new_ones(prefix_mask.shape[:-1] + (total,))
                audio_mask[..., :kept] = prefix_mask
            else:
                audio_mask = audio.new_ones((audio.shape[0], 1, 2, total))
            out["noise_mask"] = join_parts(video_mask, audio_mask)
        return io.NodeOutput(out)


def _encode_audio_tail(audio_vae, audio: torch.Tensor, start_frame: int) -> torch.Tensor:
    """Decode the whole audio, cut the waveform at the exact instant, encode the tail fresh.

    The whole track is decoded rather than just the tail because the decoder needs context on
    both sides of every sample; a decoded fragment smears its edges.
    """
    # Comfy's VAE wrapper hands audio over as [B, samples, channels], both ways.
    waveform = audio_vae.decode(audio)
    rate = getattr(audio_vae, "audio_sample_rate", 32000)
    start = round(start_frame / FPS * rate)
    return audio_vae.encode(waveform[:1, start:])


class MiniMaxH3AddLatentGuide(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MH_MiniMaxH3AddLatentGuide",
            display_name="Add Latent Guide for MiniMax H3",
            category="MHNodes/minimax",
            description=(
                "Add Guide for MiniMax H3, fed from a latent instead of an image: anchors the "
                "end of a previous take at a frame of the new one, without decoding and "
                "re-encoding it.\n\n"
                "The tail is cut on a reel boundary, so it is exactly what encoding those frames "
                "would give: 5, 22, 39... frames. The audio comes along unless switched off."
            ),
            inputs=[
                io.Conditioning.Input("positive"),
                io.Latent.Input("latent", tooltip="The new take's latent. Only its size is read."),
                io.Latent.Input("guide", tooltip="The previous take. Its last frames become the guide."),
                io.Int.Input(
                    # The frontend snaps to min + k*step, so this only ever offers 5, 22, 39...
                    "frames", default=22, min=5, max=9984, step=REEL_FRAMES,
                    tooltip="Frames to take from the end of the guide: 5, 22, 39... (17n + 5). "
                            "Limited to what the guide has.",
                ),
                io.Int.Input(
                    "frame_idx", default=0, min=-9999, max=9999,
                    tooltip="Frame of the new take the guide starts at. 0 for continuation. "
                            "Negative counts from the end.",
                ),
                io.Boolean.Input("use_audio", default=True,
                                 tooltip="Guide the audio as well, if the guide has any."),
                io.Vae.Input(
                    "audio_vae", optional=True,
                    tooltip="Optional. Connected, the audio is decoded and its tail encoded "
                            "fresh instead of sliced, as core's Add Guide does with real audio.",
                ),
            ],
            outputs=[
                io.Conditioning.Output(display_name="positive"),
                io.Int.Output(id="overlap", display_name="overlap",
                              tooltip="Frames the guide covers. Feed it to Join MiniMax H3 Latents."),
            ],
        )

    @classmethod
    def execute(cls, positive, latent, guide, frames, frame_idx, use_audio,
                audio_vae=None) -> io.NodeOutput:
        import node_helpers

        target, target_audio = split(latent, "latent")
        source, source_audio = split(guide, "guide")

        if source.shape[3:] != target.shape[3:]:
            raise ValueError(
                f"The guide is {source.shape[4] * 16}x{source.shape[3] * 16} but the new take is "
                f"{target.shape[4] * 16}x{target.shape[3] * 16}. A latent guide can't be resized; "
                f"generate both at the same size."
            )

        source_frames = pixel_frames(source.shape[2])
        target_frames = pixel_frames(target.shape[2])
        if source_frames < 5:
            raise ValueError("The guide has fewer than 5 frames, so there is no tail to take.")

        # Largest valid tail that is no longer than asked for, nor than the guide. Both are at
        # least 5, so this never drops below the shortest tail.
        wanted = min(frames, source_frames)
        overlap = (wanted - 5) // REEL_FRAMES * REEL_FRAMES + 5
        tail = latent_frames_for(overlap)

        resolved = frame_idx if frame_idx >= 0 else target_frames + frame_idx
        if resolved < 0 or resolved + overlap > target_frames:
            raise ValueError(
                f"A {overlap}-frame guide at frame_idx {frame_idx} does not fit in the new take's "
                f"{target_frames} frames."
            )

        keyframe = {
            "resolved_frame_index": resolved,
            "latent": source[:, :, -tail:].clone(),
        }

        if use_audio and source_audio is not None:
            if target_audio is None:
                raise ValueError("The guide has audio but the new take's latent doesn't. Use an "
                                 "AV latent, or switch use_audio off.")
            start_frame = source_frames - overlap
            if audio_vae is not None:
                guide_audio = _encode_audio_tail(audio_vae, source_audio, start_frame)
            else:
                # Audio runs at 40 latent frames a second against 24 video frames, so a reel
                # boundary usually falls between two audio latent frames: rounding puts the
                # audio at most 12.5 ms off the picture.
                guide_audio = source_audio[..., round(start_frame * AUDIO_PER_FRAME):]
            # Same limit as core: the guide audio may not run past the end of the new take.
            room = math.floor(target_audio.shape[-1] - AUDIO_PER_FRAME * resolved)
            if room < 1:
                raise ValueError(f"frame_idx {frame_idx} is past the end of the new take's audio.")
            keyframe["audio_latent"] = guide_audio[..., :room].clone()

        keyframes = list(positive[0][1].get("minimax_keyframes", []))
        keyframes.append(keyframe)
        positive = node_helpers.conditioning_set_values(positive, {"minimax_keyframes": keyframes})
        return io.NodeOutput(positive, overlap)


class MiniMaxH3JoinLatents(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MH_MiniMaxH3JoinLatents",
            display_name="Join MiniMax H3 Latents",
            category="MHNodes/minimax",
            description=(
                "Joins a take and its continuation into one latent, to be decoded as a unit. "
                "The first take is cut where the guide started and the second appended whole, so "
                "the seam falls on a reel boundary and the decoder blends across it like any "
                "other.\n\n"
                "Expects the continuation to have been guided at frame 0, as Add Latent Guide "
                "for MiniMax H3 does for continuation."
            ),
            inputs=[
                # Display names only: the ids stay as shipped so saved workflows keep their links.
                io.Latent.Input("first", display_name="source_latent", tooltip="The earlier take."),
                io.Latent.Input("second", display_name="new_latent",
                                tooltip="The continuation, guided by the end of the source."),
                io.Int.Input(
                    "overlap", default=22, min=5, max=9999, step=1,
                    tooltip="Frames the two share: the overlap output of the guide node.",
                ),
            ],
            outputs=[
                io.Latent.Output(id="samples", display_name="samples"),
                io.Int.Output(id="frames", display_name="frames",
                              tooltip="Pixel frames in the joined latent."),
            ],
        )

    @classmethod
    def execute(cls, first, second, overlap) -> io.NodeOutput:
        video_a, audio_a = split(first, "first")
        video_b, audio_b = split(second, "second")

        if video_a.shape[0] != video_b.shape[0] or video_a.shape[3:] != video_b.shape[3:]:
            raise ValueError(
                f"The takes differ in size: {tuple(video_a.shape)} and {tuple(video_b.shape)}."
            )
        if (audio_a is None) != (audio_b is None):
            raise ValueError("One take has audio and the other doesn't, so they can't be joined.")
        if not valid_tail(overlap):
            raise ValueError(
                f"overlap {overlap} is not a length a guide can have (5, 22, 39...). Connect the "
                f"guide node's overlap output."
            )

        frames_a = pixel_frames(video_a.shape[2])
        frames_b = pixel_frames(video_b.shape[2])
        if overlap > frames_a:
            raise ValueError(f"overlap {overlap} is longer than the first take ({frames_a} frames).")

        # A 17n+5 take minus a 17j+5 tail leaves whole reels, so this cut is a reel boundary.
        keep_frames = frames_a - overlap
        keep = video_a.shape[2] - latent_frames_for(overlap)
        video = torch.cat([video_a[:, :, :keep], video_b], dim=2)
        total = keep_frames + frames_b

        audio = None
        if audio_a is not None:
            # The second stream starts at the VIDEO seam. Inferring its start from its length
            # shifts it later if external/frozen audio ends before the video does, replaying
            # the overlap. Short audio must stay short rather than moving the splice.
            keep_audio = audio_length(keep_frames)
            if audio_a.shape[:-1] != audio_b.shape[:-1]:
                raise ValueError("The takes' audio streams have different non-temporal dimensions.")
            if audio_a.shape[-1] < keep_audio:
                raise ValueError(
                    "The first take's audio ends before the join timestamp "
                    f"({audio_a.shape[-1] / AUDIO_LATENTS_PER_SECOND:.3f}s versus "
                    f"{keep_frames / FPS:.3f}s). Fill that audio gap before joining; "
                    "concatenating would shift the continuation out of sync."
                )
            # Trim audio that runs past the final video; do not pad an early ending. Independent
            # 24 fps / 40 Hz rounding can leave a native-sized stream one audio frame short.
            room = audio_length(total) - keep_audio
            audio = torch.cat([audio_a[..., :keep_audio], audio_b[..., :room]], dim=-1)

        return io.NodeOutput({"samples": join_parts(video, audio)}, total)


def _grid_input(name, default, tooltip):
    # The frontend snaps to min + k*step, so only 5, 22, 39... are offered.
    return io.Int.Input(name, default=default, min=5, max=9984, step=REEL_FRAMES, tooltip=tooltip)


class MiniMaxH3ExtendLatent(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MH_MiniMaxH3ExtendLatent",
            display_name="Extend MiniMax H3 Latent",
            category="MHNodes/minimax",
            description=(
                "Continues a take by masking rather than guiding: the end of the source becomes "
                "the start of a longer latent, held fixed by a noise mask, and only the frames "
                "after it are generated.\n\n"
                "The kept tail starts on a reel boundary and the new frames follow on whole reels, "
                "so the result is a valid H3 length. Join MiniMax H3 Latents puts it back onto "
                "the source with the same overlap."
            ),
            inputs=[
                io.Latent.Input("latent", tooltip="The take to continue."),
                _grid_input("length", 39, "Total frames of the new latent, the kept overlap "
                                          "included: 5, 22, 39... (17n + 5)."),
                _grid_input("overlap", 22, "Frames kept from the end of the source: 5, 22, "
                                           "39... (17n + 5). Limited to what the source has."),
            ],
            outputs=[
                io.Latent.Output(id="latent", display_name="latent",
                                 tooltip="Kept tail, masked, followed by new frames to generate."),
                io.Int.Output(id="length", display_name="length",
                              tooltip="Frames actually used, after snapping to the grid."),
                io.Int.Output(id="overlap", display_name="overlap",
                              tooltip="Frames actually kept. Feed it to Join MiniMax H3 Latents."),
            ],
        )

    @classmethod
    def execute(cls, latent, length, overlap) -> io.NodeOutput:
        video, audio = split(latent, "latent")
        source_frames = pixel_frames(video.shape[2])
        if source_frames < 5:
            raise ValueError("The latent has fewer than 5 frames, so there is no tail to keep.")

        # Wired values can be anything: both snap down onto the grid, and the overlap can't be
        # longer than what the source holds.
        overlap = snap_down(min(snap_down(overlap, "overlap"), source_frames), "overlap")
        length = snap_down(length, "length")
        if length <= overlap:
            raise ValueError(
                f"length {length} leaves no new frames after a {overlap}-frame overlap. The "
                f"smallest length that adds any is {overlap + REEL_FRAMES}."
            )

        kept = latent_frames_for(overlap)
        total = latent_frames_for(length)
        batch, channels, _, height, width = video.shape

        # 1 is generated, 0 is kept: the sampler holds kept frames to the source every step.
        new_video = video.new_zeros((batch, channels, total, height, width))
        new_video[:, :, :kept] = video[:, :, -kept:]
        video_mask = video.new_ones((batch, 1, total, height, width))
        video_mask[:, :, :kept] = 0.0

        new_audio = audio_mask = None
        if audio is not None:
            # The tail's audio starts at the same instant as its picture, to the nearest audio
            # latent frame (40 a second against 24 video frames: at most 12.5 ms off).
            start = round((source_frames - overlap) * AUDIO_PER_FRAME)
            tail = audio[..., start:]
            audio_total = audio_length(length)
            keep_audio = min(tail.shape[-1], audio_total)
            new_audio = audio.new_zeros(audio.shape[:-1] + (audio_total,))
            new_audio[..., :keep_audio] = tail[..., :keep_audio]
            audio_mask = audio.new_ones((batch, 1) + tuple(audio.shape[2:-1]) + (audio_total,))
            audio_mask[..., :keep_audio] = 0.0

        out = {
            "samples": join_parts(new_video, new_audio),
            # Paired like the samples; the sampler fits each half to its own stream.
            "noise_mask": join_parts(video_mask, audio_mask),
        }
        return io.NodeOutput(out, length, overlap)


class MiniMaxH3RefineLatent(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MH_MiniMaxH3RefineLatent",
            display_name="Refine MiniMax H3 Latent",
            category="MHNodes/minimax",
            description=(
                "Prepares an existing continuation for a second pass: replaces its beginning "
                "with the refined previous segment's tail and holds that overlap fixed with a "
                "noise mask. The remaining current samples are preserved for refinement.\n\n"
                "Both segments must already share this overlap and have matching resolution. "
                "No decoding or re-encoding is needed. Audio is replaced and masked too, if present."
            ),
            inputs=[
                io.Latent.Input("previous", tooltip="The already refined previous segment."),
                io.Latent.Input("current", tooltip="The existing continuation to refine, including "
                                "its overlap with the previous segment."),
                _grid_input("overlap", 22, "Shared pixel frames: 5, 22, 39... (17n + 5). "
                            "Snapped down and limited to what both segments hold."),
            ],
            outputs=[
                io.Latent.Output(id="latent", display_name="latent",
                                 tooltip="Current segment with the refined overlap replaced and "
                                         "masked 0; the rest is masked 1 for refinement."),
                io.Int.Output(id="overlap", display_name="overlap",
                              tooltip="Corrected pixel-frame overlap. Feed to Join MiniMax H3 Latents."),
            ],
        )

    @classmethod
    def execute(cls, previous, current, overlap) -> io.NodeOutput:
        source, source_audio = split(previous, "previous")
        target, target_audio = split(current, "current")
        if source.shape[:2] != target.shape[:2] or source.shape[3:] != target.shape[3:]:
            raise ValueError(
                f"The segments must have matching batch, channels and resolution: "
                f"{tuple(source.shape)} and {tuple(target.shape)}."
            )
        if (source_audio is None) != (target_audio is None):
            raise ValueError("One segment has audio and the other doesn't. Use two video-only "
                             "latents or two audio-video latents.")

        source_frames = pixel_frames(source.shape[2])
        target_frames = pixel_frames(target.shape[2])
        if not valid_tail(source_frames) or not valid_tail(target_frames):
            raise ValueError("Both segments must have H3 lengths of 5, 22, 39... pixel frames "
                             "so the previous tail starts on a reel boundary.")
        overlap = snap_down(min(snap_down(overlap, "overlap"), source_frames, target_frames),
                            "overlap")
        kept = latent_frames_for(overlap)

        new_video = target.clone()
        new_video[:, :, :kept] = source[:, :, -kept:]
        batch, _, total, height, width = target.shape
        video_mask = target.new_ones((batch, 1, total, height, width))
        video_mask[:, :, :kept] = 0.0

        new_audio = audio_mask = None
        if target_audio is not None:
            if source_audio.shape[:-1] != target_audio.shape[:-1]:
                raise ValueError(
                    f"The audio streams must have matching non-temporal dimensions: "
                    f"{tuple(source_audio.shape)} and {tuple(target_audio.shape)}."
                )
            # Same rounded start as Extend: carry its audio tail forward without a codec pass.
            start = round((source_frames - overlap) * AUDIO_PER_FRAME)
            tail = source_audio[..., start:]
            keep_audio = min(tail.shape[-1], target_audio.shape[-1])
            if keep_audio < 1:
                raise ValueError("The previous segment has no audio at the overlap's start.")
            new_audio = target_audio.clone()
            new_audio[..., :keep_audio] = tail[..., :keep_audio]
            audio_mask = target_audio.new_ones((target_audio.shape[0], 1)
                                              + tuple(target_audio.shape[2:]))
            audio_mask[..., :keep_audio] = 0.0

        out = current.copy()
        out["samples"] = join_parts(new_video, new_audio)
        out["noise_mask"] = join_parts(video_mask, audio_mask)
        return io.NodeOutput(out, overlap)


# ---------------------------------------------------------------- both ends

#: Generated frames needed between two kept clips: the previous clip ends partway into a reel
#: ([1][4]), so the shortest bridge is the [4][4][4] that finishes it.
BRIDGE_FRAMES = 12


def _both_ends(previous, next_, what):
    """(video, audio) for each connected side, checked against each other."""
    if previous is None and next_ is None:
        raise ValueError(f"{what} needs previous_latent, next_latent, or both.")
    prev = split(previous, "previous_latent") if previous is not None else None
    nxt = split(next_, "next_latent") if next_ is not None else None
    if prev is not None and nxt is not None:
        a, b = prev[0], nxt[0]
        if a.shape[0] != b.shape[0] or a.shape[3:] != b.shape[3:]:
            raise ValueError(f"The latents differ in size: {tuple(a.shape)} and {tuple(b.shape)}.")
        if (prev[1] is None) != (nxt[1] is None):
            raise ValueError("One latent has audio and the other doesn't.")
    return prev, nxt


def _min_length(start: int, end: int, both: bool) -> int:
    # With one side, the new frames are whole reels; with two, they first finish the previous
    # clip's open reel and the next clip starts a fresh one.
    return start + end + (BRIDGE_FRAMES if both else REEL_FRAMES)


def _next_audio_start(length: int, end: int) -> int:
    """Where the next clip's audio begins inside a new latent of `length` frames."""
    return round((length - end) * AUDIO_PER_FRAME)


def _overlap_inputs():
    return [
        _grid_input("start_overlap", 22, "Frames kept from the end of previous_latent: 5, 22, "
                                         "39... (17n + 5). Ignored without it."),
        _grid_input("end_overlap", 22, "Frames kept from the start of next_latent: 5, 22, "
                                       "39... (17n + 5). Ignored without it."),
    ]


class MiniMaxH3ExtendLatentAdvanced(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MH_MiniMaxH3ExtendLatentAdvanced",
            display_name="Extend H3 Latent Advanced",
            category="MHNodes/minimax",
            description=(
                "Extend MiniMax H3 Latent, to either side or both: the end of previous_latent "
                "starts the new latent, the start of next_latent ends it, both held fixed by a "
                "noise mask, and only the frames between are generated. Connect one side to "
                "continue or to lead into a clip; both to fill the gap between two.\n\n"
                "Both kept clips sit on reel boundaries, so the result is a valid H3 length. Join "
                "H3 Latents Advanced puts it all back together.\n\n"
                "Connect current_latent to prepare an existing extension for another pass, as "
                "Refine MiniMax H3 Latent does: its samples are kept instead of empty frames, its "
                "length replaces length, and its overlaps are replaced with the (refined) clips "
                "around it and masked."
            ),
            inputs=[
                io.Latent.Input("previous_latent", optional=True,
                                tooltip="The clip before. Its end opens the new latent."),
                io.Latent.Input("next_latent", optional=True,
                                tooltip="The clip after. Its start closes the new latent."),
                *_overlap_inputs(),
                _grid_input("length", 56, "Total frames of the new latent, kept overlaps "
                                          "included: 5, 22, 39... (17n + 5). At least 12 more "
                                          "than both overlaps together, or 17 more than one. "
                                          "Ignored with current_latent."),
                io.Latent.Input("current_latent", optional=True,
                                tooltip="An existing extension to refine, overlaps included, at "
                                        "the clips' resolution. Its samples are kept between "
                                        "the overlaps; its length replaces length."),
            ],
            outputs=[
                io.Latent.Output(id="latent", display_name="latent",
                                 tooltip="Kept clips, masked, around new frames to generate."),
                io.Int.Output(id="length", display_name="length",
                              tooltip="Frames actually used, after snapping to the grid."),
                io.Int.Output(id="start_overlap", display_name="start_overlap",
                              tooltip="Frames actually kept from previous_latent; 0 without it."),
                io.Int.Output(id="end_overlap", display_name="end_overlap",
                              tooltip="Frames actually kept from next_latent; 0 without it."),
            ],
        )

    @classmethod
    def execute(cls, start_overlap, end_overlap, length, previous_latent=None,
                next_latent=None, current_latent=None) -> io.NodeOutput:
        prev, nxt = _both_ends(previous_latent, next_latent, "Extend H3 Latent Advanced")
        reference = (prev or nxt)[0]
        batch, channels, _, height, width = reference.shape
        current = current_audio = None
        if current_latent is not None:
            current, current_audio = split(current_latent, "current_latent")
            if (current.shape[:2] != reference.shape[:2]
                    or current.shape[3:] != reference.shape[3:]):
                raise ValueError(
                    f"current_latent must match the clips' batch, channels and resolution: "
                    f"{tuple(current.shape)} and {tuple(reference.shape)}. Upscale it first."
                )
            if (current_audio is None) != ((prev or nxt)[1] is None):
                raise ValueError("current_latent and the clips must all have audio, or none.")
            length = pixel_frames(current.shape[2])
            if not valid_tail(length):
                raise ValueError(f"current_latent has {length} frames; it needs a valid H3 "
                                 f"length of 5, 22, 39... (17n + 5).")

        # Wired values snap down onto the grid, and no overlap is longer than its clip.
        start = end = 0
        if prev is not None:
            prev_frames = pixel_frames(prev[0].shape[2])
            start = snap_down(min(snap_down(start_overlap, "start_overlap"), prev_frames),
                              "start_overlap")
        if nxt is not None:
            next_frames = pixel_frames(nxt[0].shape[2])
            end = snap_down(min(snap_down(end_overlap, "end_overlap"), next_frames), "end_overlap")
        if current is None:
            length = snap_down(length, "length")
        both = prev is not None and nxt is not None
        smallest = _min_length(start, end, both)
        if length < smallest:
            kept = f"{start} + {end}-frame overlaps" if both else f"a {start or end}-frame overlap"
            what = "current_latent's" if current is not None else "length"
            raise ValueError(f"{what} {length} frames leave no room for new frames after {kept}. "
                             f"The smallest length that adds any is {smallest}.")

        total = latent_frames_for(length)
        if current is not None:
            video = current.clone()
        else:
            video = reference.new_zeros((batch, channels, total, height, width))
        video_mask = reference.new_ones((batch, 1, total, height, width))
        if prev is not None:
            kept = latent_frames_for(start)
            video[:, :, :kept] = prev[0][:, :, -kept:]
            video_mask[:, :, :kept] = 0.0
        if nxt is not None:
            # The next clip's opening: it starts on a reel boundary, and the frames after it in
            # the original never affected it, so it is exact here too.
            kept = latent_frames_for(end)
            video[:, :, total - kept:] = nxt[0][:, :, :kept]
            video_mask[:, :, total - kept:] = 0.0

        audio = audio_mask = None
        template = (prev or nxt)[1]
        if template is not None:
            if current_audio is not None:
                if current_audio.shape[:-1] != template.shape[:-1]:
                    raise ValueError(
                        f"current_latent's audio must match the clips' channels: "
                        f"{tuple(current_audio.shape)} and {tuple(template.shape)}."
                    )
                audio_total = current_audio.shape[-1]
                audio = current_audio.clone()
            else:
                audio_total = audio_length(length)
                audio = template.new_zeros(template.shape[:-1] + (audio_total,))
            audio_mask = template.new_ones((batch, 1) + tuple(template.shape[2:-1]) + (audio_total,))
            if prev is not None:
                # From the same instant as the picture, to the nearest audio latent frame.
                tail = prev[1][..., round((prev_frames - start) * AUDIO_PER_FRAME):]
                count = min(tail.shape[-1], audio_total)
                audio[..., :count] = tail[..., :count]
                audio_mask[..., :count] = 0.0
            if nxt is not None:
                begin = _next_audio_start(length, end)
                head = nxt[1][..., :max(audio_total - begin, 0)]
                audio[..., begin:begin + head.shape[-1]] = head
                audio_mask[..., begin:begin + head.shape[-1]] = 0.0

        out = current_latent.copy() if current_latent is not None else {}
        out["samples"] = join_parts(video, audio)
        out["noise_mask"] = join_parts(video_mask, audio_mask)
        return io.NodeOutput(out, length, start, end)


class MiniMaxH3JoinLatentsAdvanced(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MH_MiniMaxH3JoinLatentsAdvanced",
            display_name="Join H3 Latents Advanced",
            category="MHNodes/minimax",
            description=(
                "Puts a latent made by Extend H3 Latent Advanced back between the clips it was "
                "made from: previous_latent up to where its overlap begins, the new latent whole, "
                "then next_latent from where its overlap ends. Either side may be left out, as it "
                "was for the extend. Every seam falls on the reel structure the clips already "
                "share, so the result is a valid H3 length."
            ),
            inputs=[
                io.Latent.Input("new_latent", tooltip="The sampled result of the extend."),
                io.Latent.Input("previous_latent", optional=True),
                io.Latent.Input("next_latent", optional=True),
                *_overlap_inputs(),
            ],
            outputs=[
                io.Latent.Output(id="samples", display_name="samples"),
                io.Int.Output(id="frames", display_name="frames",
                              tooltip="Pixel frames in the joined latent."),
            ],
        )

    @classmethod
    def execute(cls, new_latent, start_overlap, end_overlap, previous_latent=None,
                next_latent=None) -> io.NodeOutput:
        prev, nxt = _both_ends(previous_latent, next_latent, "Join H3 Latents Advanced")
        new_video, new_audio = split(new_latent, "new_latent")
        reference = (prev or nxt)[0]
        if new_video.shape[0] != reference.shape[0] or new_video.shape[3:] != reference.shape[3:]:
            raise ValueError(f"new_latent is {tuple(new_video.shape)} but the clips are "
                             f"{tuple(reference.shape)}.")
        if (new_audio is None) != ((prev or nxt)[1] is None):
            raise ValueError("new_latent and the clips disagree on having audio.")
        length = pixel_frames(new_video.shape[2])

        for value, name, side in ((start_overlap, "start_overlap", prev),
                                  (end_overlap, "end_overlap", nxt)):
            if side is not None and not valid_tail(value):
                raise ValueError(f"{name} {value} is not a valid overlap (5, 22, 39...). Connect "
                                 f"the extend node's {name} output.")
        start = start_overlap if prev is not None else 0
        end = end_overlap if nxt is not None else 0
        if length < _min_length(start, end, prev is not None and nxt is not None):
            raise ValueError(f"new_latent is {length} frames, too short to hold these overlaps.")

        videos, keep_frames, rest_frames = [], 0, 0
        if prev is not None:
            prev_frames = pixel_frames(prev[0].shape[2])
            if start > prev_frames:
                raise ValueError(f"start_overlap {start} is longer than previous_latent "
                                 f"({prev_frames} frames).")
            # A 17n+5 clip minus a 17k+5 overlap leaves whole reels: a clean cut.
            keep_frames = prev_frames - start
            videos.append(prev[0][:, :, :prev[0].shape[2] - latent_frames_for(start)])
        videos.append(new_video)
        if nxt is not None:
            next_frames = pixel_frames(nxt[0].shape[2])
            if end > next_frames:
                raise ValueError(f"end_overlap {end} is longer than next_latent "
                                 f"({next_frames} frames).")
            # The new latent ends on next's own opening, kept exactly, so next simply carries on
            # from there: its remaining latent frames follow the [1][4] they were made after.
            rest_frames = next_frames - end
            videos.append(nxt[0][:, :, latent_frames_for(end):])
        total = keep_frames + length + rest_frames
        video = torch.cat(videos, dim=2)

        audio = None
        if new_audio is not None:
            # As Join MiniMax H3 Latents does it: each stream starts at its VIDEO seam, short audio
            # stays short rather than moving a splice, and nothing is padded at the end.
            streams = [s[1] for s in (prev, nxt) if s is not None] + [new_audio]
            if any(s.shape[:-1] != streams[0].shape[:-1] for s in streams):
                raise ValueError("The latents' audio streams have different non-temporal dimensions.")
            parts, keep_audio = [], 0
            if prev is not None:
                # The same rounded instant the extend took the previous clip's audio from, so the
                # new latent's audio carries straight on from it.
                keep_audio = audio_length(keep_frames)
                if prev[1].shape[-1] < keep_audio:
                    raise ValueError(
                        "previous_latent's audio ends before the join timestamp "
                        f"({prev[1].shape[-1] / AUDIO_LATENTS_PER_SECOND:.3f}s versus "
                        f"{keep_frames / FPS:.3f}s). Fill that audio gap before joining; "
                        "concatenating would shift the new frames out of sync."
                    )
                parts.append(prev[1][..., :keep_audio])
            room = audio_length(total) - keep_audio
            if nxt is not None:
                # The new latent's audio up to where it holds next's opening -- the point its
                # generated sound was made to lead into -- then next's own audio from its start.
                bridge = _next_audio_start(length, end)
                if new_audio.shape[-1] < bridge:
                    raise ValueError("new_latent's audio ends before next_latent's opening.")
                parts.append(new_audio[..., :bridge])
                parts.append(nxt[1][..., :max(0, room - bridge)])
            else:
                parts.append(new_audio[..., :room])
            audio = torch.cat(parts, dim=-1)

        return io.NodeOutput({"samples": join_parts(video, audio)}, total)


def _trim_mask(mask, steps, start, end, audio=False):
    """Cut a noise mask to [start, end) of a stream that is `steps` latent frames long."""
    import comfy.utils

    if audio:  # [B, 1, 2, T]: time is the last axis
        if mask.shape[-1] == 1:
            return mask
        if mask.shape[-1] != steps:
            mask = comfy.utils.reshape_mask(mask.float(), (1, 1, *mask.shape[2:-1], steps))
        return mask[..., start:end]
    # As in ComfyUI's mask preparation, video masks below rank five share one batch axis.
    temporal = mask if mask.ndim == 5 else mask.reshape(1, 1, -1, *mask.shape[-2:])
    if temporal.shape[2] == 1:
        return mask
    if temporal.shape[2] != steps:
        temporal = comfy.utils.reshape_mask(temporal.float(), (1, 1, steps, *temporal.shape[-2:]))
    return temporal[:, :, start:end]


class MiniMaxH3TrimLatent(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MH_MiniMaxH3TrimLatent",
            display_name="Trim MiniMax H3 Latent",
            category="MHNodes/minimax",
            description=(
                "Keeps the frames from start to end of an H3 latent, both counted from the "
                "source's first frame. Start falls on a reel boundary (0, 17, 34...) and end on "
                "a valid H3 length (5, 22, 39...), so the result is a valid 17n + 5 take that "
                "decodes exactly like those frames of the source. Audio and noise masks are "
                "trimmed to match."
            ),
            inputs=[
                io.Latent.Input("latent"),
                io.Int.Input("start", default=0, min=0, max=9979, step=REEL_FRAMES,
                              tooltip="First frame kept: 0, 17, 34... (17n)."),
                _grid_input("end", 9984, "Frame where the trim stops, not included, counted "
                                         "from the source's first frame: 5, 22, 39... "
                                         "(17n + 5). Limited to the source's length."),
            ],
            outputs=[io.Latent.Output(id="latent", display_name="latent")],
        )

    @classmethod
    def execute(cls, latent, start, end) -> io.NodeOutput:
        video, audio = split(latent, "latent")
        source_frames = pixel_frames(video.shape[2])
        if not valid_tail(source_frames):
            raise ValueError(f"The latent has {source_frames} frames; trimming needs a valid H3 "
                             f"length of 5, 22, 39... (17n + 5).")

        # Wired values can be anything: snap them onto the grid, and stop at the source's end.
        start = max(start, 0) // REEL_FRAMES * REEL_FRAMES
        end = snap_down(min(snap_down(end, "end"), source_frames), "end")
        if end <= start:
            raise ValueError(f"end {end} must be after start {start}. The shortest trim from "
                             f"{start} ends at {start + 5}, and the source has {source_frames} "
                             f"frames.")

        first = start // REEL_FRAMES * REEL_LATENTS
        last = first + latent_frames_for(end - start)
        new_video = video[:, :, first:last]

        new_audio = audio_start = audio_end = None
        if audio is not None:
            audio_start = min(round(start * AUDIO_PER_FRAME), audio.shape[-1])
            # Trimming to the source's end keeps any audio that runs past the picture.
            audio_end = audio.shape[-1] if end == source_frames else min(
                round(end * AUDIO_PER_FRAME), audio.shape[-1])
            new_audio = audio[..., audio_start:audio_end]

        out = latent.copy()
        out["samples"] = join_parts(new_video, new_audio)
        mask = latent.get("noise_mask")
        if mask is not None:
            video_mask, audio_mask = mask, None
            if getattr(mask, "is_nested", False):
                parts = mask.unbind()
                video_mask, audio_mask = parts[0], (parts[1] if len(parts) > 1 else None)
            video_mask = _trim_mask(video_mask, video.shape[2], first, last)
            if audio_mask is not None and audio is not None:
                audio_mask = _trim_mask(audio_mask, audio.shape[-1], audio_start, audio_end, audio=True)
            out["noise_mask"] = join_parts(video_mask, audio_mask if new_audio is not None else None)
        return io.NodeOutput(out)
