# Trim MiniMax H3 Latent

Keeps a range of frames from a MiniMax H3 latent. Accepts video-only and joint audio-video latents.

## Inputs

- **latent**: the H3 latent to trim. It must have a valid H3 length of 5, 22, 39... (17n + 5) frames.
- **start**: the first frame kept: **0, 17, 34...** (17n), always a reel boundary.
- **end**: the frame where the trim stops, not included: **5, 22, 39...** (17n + 5). It counts from the source's first frame, not from start. It is limited to the source's length, so the default keeps everything up to the end.

Wired values snap down onto these grids. An end at or before start is an error.

## Output

- **latent**: frames `start` to `end`, a valid H3 length of `end - start` frames.

## Why these grids

The H3 video VAE encodes independent 17-frame reels, each packed `1, 4, 4, 4, 4` frames into 5 latent frames. Starting on a reel boundary means the trimmed latent is exactly what encoding those frames alone would give. Ending on 17n + 5 means the last reel is cut after its first `1, 4` latents, which decode the same 5 frames they decode inside the full reel.

## Audio and masks

Audio is cut at the same instants, to the nearest audio latent frame (40 per second against 24 video frames). When end reaches the source's last frame, any audio running past the picture is kept.

A noise mask, video-only or paired with audio, is trimmed the same way. Masks of one frame apply to all frames and are kept as they are. Other keys of the latent pass through.
