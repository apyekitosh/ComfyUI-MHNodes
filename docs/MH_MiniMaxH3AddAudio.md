# Add Audio to H3 Latent

Adds an empty audio stream to a **video-only MiniMax H3 latent**, or fills the missing tail when an existing audio stream ends before the video. Added samples are ready to generate sound by sampling. This creates latent samples, not a silent waveform or an encoded audio guide.

## Input / output

- **latent** input: an H3 latent, with or without audio.
- **latent** output: a joint audio-video latent with the same video samples and metadata.

Missing audio is zero-filled with native H3 shape `[batch, 32, 2, time]`. Its length matches the video's duration at 24 fps, rounded to the nearest audio latent frame at 40 Hz. It uses the video's device and dtype when creating a stream, or the existing audio's device and dtype when extending one.

Existing audio samples are copied unchanged and zero-filled samples are appended only at the end. Audio that already reaches or exceeds the video's duration passes through unchanged; this node never trims it.

If a noise mask exists, its video part is preserved exactly. Any audio mask is fitted to the original audio size as the sampler would, then extended with **1** for the new tail. A frozen audio prefix (**0**) stays frozen, and fractional mask values are retained. Without an audio mask, existing and added audio remain fully available to denoise. Without any noise mask, no mask is added. The input is not modified.

Use the resulting latent with your normal H3 conditioning and sampler to generate the missing sound. The video remains subject to its existing mask and your sampler settings. For example, a 277-frame video with 401 audio latent frames is extended to 462 audio frames, with 61 new samples available to generate.

Padding establishes the correct timeline length for later extension and joining, but **zero-filled audio latents are not guaranteed silence**. Sample the padded segment before using its tail as a frozen continuation overlap if you want newly generated audio there.

No VAE, encoding pass or additional dependencies are needed.
