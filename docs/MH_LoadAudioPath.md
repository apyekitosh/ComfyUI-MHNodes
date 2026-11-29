# Load Audio - Path

Loads audio from any path on disk, the same as core **Load Audio** but without ComfyUI's `input` folder.

## Inputs
- **path**: full path to an audio file, or a video whose audio you want. Quoted and network paths work.

## Outputs
- **audio**: the whole track at its own sample rate and channels, exactly as Load Audio gives it.

## Notes
- Re-read when the file changes on disk; cached until then.
- For a range of a video's frames with the audio under them, use [Load Video - Path](MH_LoadVideoPath.md).
