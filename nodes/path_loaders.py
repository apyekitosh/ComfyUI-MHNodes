"""Load a picture, a mask, audio or a 3D model from an absolute path, without ComfyUI's
input folder. Each gives exactly what the matching core loader gives (Load Image, Load
Image (as Mask), Load Audio, Load 3D + Get 3D Components) and is re-read when the file
changes on disk, even at the same path."""
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageOps, ImageSequence

import comfy.model_management
import node_helpers
from comfy_api.latest import InputImpl, Types, io

MESH_SUFFIXES = {".glb", ".gltf", ".obj", ".stl"}


def absolute_file(path, what):
    """The file `path` names: absolute, existing, quotes from Windows' Copy as path allowed."""
    if not isinstance(path, str) or not path.strip():
        raise ValueError(f"Enter the absolute path to the {what}")
    value = path.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1]
    result = Path(value)
    if not result.is_absolute():
        raise ValueError(f"The {what} path must be absolute")
    if not result.is_file():
        raise ValueError(f"The {what} does not exist or is not a file: {value}")
    return result


def fingerprint(path, what):
    """Changes when the file does: its path, size and times (no need to read it all)."""
    source = absolute_file(path, what)
    stat = source.stat()
    return (str(source), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def checked(path, what):
    try:
        absolute_file(path, what)
    except (ValueError, OSError) as exc:
        return str(exc)
    return True


def load_image(path):
    """Core Load Image's steps on any file: (images, masks). The mask is the inverted alpha,
    or an empty 64x64 mask when the picture has none."""
    dtype = comfy.model_management.intermediate_dtype()
    device = comfy.model_management.intermediate_device()

    components = InputImpl.VideoFromFile(str(path)).get_components()
    if components.images.shape[0] > 0:
        images = components.images.to(device=device, dtype=dtype)
        if components.alpha is not None:
            masks = (1.0 - components.alpha[..., -1]).to(device=device, dtype=dtype)
        else:
            masks = torch.zeros((components.images.shape[0], 64, 64), dtype=dtype, device=device)
        return images, masks

    # What PyAV can't read (animated WebP), as the core node does.
    picture = node_helpers.pillow(Image.open, str(path))
    images, masks = [], []
    width, height = None, None
    for frame in ImageSequence.Iterator(picture):
        frame = node_helpers.pillow(ImageOps.exif_transpose, frame)
        rgb = frame.convert("RGB")
        if not images:
            width, height = rgb.size
        if rgb.size != (width, height):
            continue
        image = torch.from_numpy(np.array(rgb).astype(np.float32) / 255.0)[None,]
        if "A" in frame.getbands():
            alpha = np.array(frame.getchannel("A")).astype(np.float32) / 255.0
            mask = 1.0 - torch.from_numpy(alpha)
        else:
            mask = torch.zeros((64, 64), dtype=torch.float32, device="cpu")
        images.append(image.to(dtype=dtype))
        masks.append(mask.unsqueeze(0).to(dtype=dtype))
    return (
        torch.cat(images, dim=0).to(device=device, dtype=dtype),
        torch.cat(masks, dim=0).to(device=device, dtype=dtype),
    )


class LoadImagePath(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MH_LoadImagePath",
            display_name="Load Image - Path",
            category="MHNodes/image",
            description="Load Image from any path on disk: the picture and its alpha as a mask.",
            inputs=[
                io.String.Input(
                    "path",
                    default="",
                    tooltip="Absolute path on the Comfy server to a picture. Quoted paths are accepted.",
                )
            ],
            outputs=[
                io.Image.Output(display_name="image"),
                io.Mask.Output(display_name="mask"),
            ],
        )

    @classmethod
    def execute(cls, path):
        images, masks = load_image(absolute_file(path, "picture"))
        return io.NodeOutput(images, masks)

    @classmethod
    def validate_inputs(cls, path):
        return checked(path, "picture")

    @classmethod
    def fingerprint_inputs(cls, path):
        return fingerprint(path, "picture")


class LoadMaskPath(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MH_LoadMaskPath",
            display_name="Load Mask - Path",
            category="MHNodes/mask",
            description="Load Image (as Mask) from any path on disk: one channel of a picture as a mask.",
            inputs=[
                io.String.Input(
                    "path",
                    default="",
                    tooltip="Absolute path on the Comfy server to a picture. Quoted paths are accepted.",
                ),
                io.Combo.Input(
                    "channel",
                    options=["alpha", "red", "green", "blue"],
                    tooltip="The channel that becomes the mask. Alpha is inverted, as in the core node.",
                ),
            ],
            outputs=[io.Mask.Output(display_name="mask")],
        )

    @classmethod
    def execute(cls, path, channel):
        images, masks = load_image(absolute_file(path, "picture"))
        if channel == "alpha":
            return io.NodeOutput(masks)
        index = {"red": 0, "green": 1, "blue": 2}[channel]
        if index < images.shape[-1]:
            return io.NodeOutput(images[..., index].clone())
        return io.NodeOutput(torch.zeros(images.shape[:-1], dtype=images.dtype, device=images.device))

    @classmethod
    def validate_inputs(cls, path, channel):
        return checked(path, "picture")

    @classmethod
    def fingerprint_inputs(cls, path, channel):
        return fingerprint(path, "picture")


class LoadAudioPath(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MH_LoadAudioPath",
            display_name="Load Audio - Path",
            category="MHNodes/audio",
            description="Load Audio from any path on disk: an audio file, or the audio of a video.",
            inputs=[
                io.String.Input(
                    "path",
                    default="",
                    tooltip="Absolute path on the Comfy server to an audio or video file. Quoted paths are accepted.",
                )
            ],
            outputs=[io.Audio.Output(display_name="audio")],
        )

    @classmethod
    def execute(cls, path):
        from comfy_extras.nodes_audio import load  # core's own reader

        waveform, sample_rate = load(str(absolute_file(path, "audio file")))
        return io.NodeOutput({"waveform": waveform.unsqueeze(0), "sample_rate": sample_rate})

    @classmethod
    def validate_inputs(cls, path):
        return checked(path, "audio file")

    @classmethod
    def fingerprint_inputs(cls, path):
        return fingerprint(path, "audio file")


class LoadMeshPath(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MH_LoadMeshPath",
            display_name="Load Mesh - Path",
            category="MHNodes/3d",
            description=(
                "Load a GLB, GLTF, OBJ or STL from any path on disk: the editable MESH (as Get 3D "
                "Components gives it) and the file itself (as Load 3D gives it)."
            ),
            inputs=[
                io.String.Input(
                    "path",
                    default="",
                    tooltip="Absolute path on the Comfy server to a .glb, .gltf, .obj or .stl. Quoted paths are accepted.",
                )
            ],
            outputs=[
                io.Mesh.Output(display_name="mesh"),
                io.File3DAny.Output(display_name="model_3d"),
            ],
        )

    @classmethod
    def execute(cls, path):
        from comfy_extras.nodes_mesh_io import Get3DComponents  # core's own parser

        source = absolute_file(path, "3D model")
        model = Types.File3D(str(source))
        mesh = Get3DComponents.execute(model).result[0]
        return io.NodeOutput(mesh, model)

    @classmethod
    def validate_inputs(cls, path):
        result = checked(path, "3D model")
        if result is True and absolute_file(path, "3D model").suffix.lower() not in MESH_SUFFIXES:
            return "Load Mesh - Path reads .glb, .gltf, .obj and .stl"
        return result

    @classmethod
    def fingerprint_inputs(cls, path):
        return fingerprint(path, "3D model")


class LoadVideoFilePath(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MH_LoadVideoFilePath",
            display_name="Load Video File - Path",
            category="MHNodes/video",
            description="Load Video from any path on disk: the VIDEO the core node gives, for nodes that take one.",
            inputs=[
                io.String.Input(
                    "path",
                    default="",
                    tooltip="Absolute path on the Comfy server to a video. Quoted paths are accepted.",
                )
            ],
            outputs=[io.Video.Output(display_name="video")],
        )

    @classmethod
    def execute(cls, path):
        return io.NodeOutput(InputImpl.VideoFromFile(str(absolute_file(path, "video"))))

    @classmethod
    def validate_inputs(cls, path):
        return checked(path, "video")

    @classmethod
    def fingerprint_inputs(cls, path):
        return fingerprint(path, "video")
