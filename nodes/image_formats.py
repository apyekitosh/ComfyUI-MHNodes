"""High-depth image encoding using ComfyUI and Pillow's existing TIFF tools."""

from __future__ import annotations

import struct

import torch
from PIL.TiffImagePlugin import ImageFileDirectory_v2


BIT_DEPTHS = ("auto", "8-bit", "16-bit", "32-bit float")
EXR_COLORSPACES = ("sRGB", "linear", "linear ACEScg")


def resolve_bit_depth(filetype: str, bit_depth: str) -> str:
    if bit_depth not in BIT_DEPTHS:
        raise ValueError(f"Unknown bit depth: {bit_depth!r}.")
    if bit_depth == "auto":
        return "16-bit" if filetype == "exr" else "8-bit"
    supported = {
        "png": ("8-bit", "16-bit"),
        "exr": ("16-bit", "32-bit float"),
        "tiff": ("8-bit", "16-bit", "32-bit float"),
    }.get(filetype, ("8-bit",))
    if bit_depth not in supported:
        raise ValueError(f"{filetype.upper()} does not support {bit_depth} output here. "
                         f"Choose {', '.join(supported)} or auto.")
    return bit_depth


def _encode_tiff(image: torch.Tensor, bit_depth: str) -> bytes:
    """Single-strip, uncompressed TIFF: RGB(A)/gray uint16 or IEEE float32.

    Pillow cannot construct multichannel float/uint16 Images, but its TIFF directory
    encoder writes the standard tags. Keep the tensor's interleaved samples intact.
    """
    height, width, channels = image.shape
    floating = bit_depth == "32-bit float"
    bits = 32 if floating else 16
    byte_count = height * width * channels * (bits // 8)
    if byte_count + 4096 >= 2**32:
        raise ValueError("This frame exceeds classic TIFF's 4 GiB limit; use EXR instead.")
    pixels = image.detach().float().cpu()
    array = (pixels.numpy().astype("<f4") if floating else
             pixels.clamp(0, 1).mul(65535).round().numpy().astype("<u2"))
    directory = ImageFileDirectory_v2(prefix=b"II")
    for tag, value in {
        256: width, 257: height, 258: (bits,) * channels, 259: 1,
        262: 1 if channels == 1 else 2, 273: 0, 277: channels,
        278: height, 279: byte_count, 284: 1,
        339: (3 if floating else 1,) * channels,
    }.items():
        directory[tag] = value
    if channels == 4:
        directory[338] = (2,)  # unassociated (straight) alpha
    # Pillow relocates the zero strip offset to immediately after the directory.
    return b"II" + struct.pack("<HI", 42, 8) + directory.tobytes(offset=8) + array.tobytes()


def encode_high_depth(image, filetype, bit_depth, colorspace, prompt=None, extra_pnginfo=None):
    if image.ndim != 3 or image.shape[-1] not in (1, 3, 4):
        raise ValueError("image must be a single [H, W, C] tensor with 1, 3 or 4 channels.")
    if filetype == "tiff":
        return _encode_tiff(image, bit_depth)

    # Use the same encoder and metadata injection as native Save Image (Advanced).
    from comfy_extras.nodes_images import _encode_image, inject_exr_metadata, inject_png_metadata

    native_depth = "16-bit float" if filetype == "exr" and bit_depth == "16-bit" else bit_depth
    encoded = _encode_image(image.detach().float(), filetype, native_depth, colorspace)
    if filetype == "exr":
        return inject_exr_metadata(encoded, prompt, extra_pnginfo, colorspace)
    return inject_png_metadata(encoded, prompt, extra_pnginfo)
