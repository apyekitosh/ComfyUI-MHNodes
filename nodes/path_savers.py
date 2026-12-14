"""Native savers with arbitrary destinations and explicit overwrite protection.

Native code encodes into a private staging directory. Publication changes only paths/names;
no global ComfyUI paths or saver functions are patched. Preview files live in ComfyUI temp.
"""

from __future__ import annotations

import copy
import json
import logging
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid

import folder_paths
import torch
from comfy.cli_args import args
from comfy_api.latest import io
from comfy_extras.nodes_audio import SaveAudioAdvanced
from comfy_extras.nodes_images import SaveImageAdvanced
from comfy_extras.nodes_save_3d import Save3DAdvanced, SaveGaussianSplat
from comfy_extras.nodes_video import SaveVideo

log = logging.getLogger("MHNodes.PathSavers")
_SUFFIX = re.compile(r"_(\d{5,})(_?)(?=\.[^.]+$)")


def _schema(native, node_id, display_name, category):
    schema = copy.deepcopy(native.define_schema())
    schema.node_id, schema.display_name, schema.category = node_id, display_name, category
    schema.essentials_category = None
    schema.description = (
        "Native save behavior with an arbitrary destination. Relative paths use ComfyUI's "
        "output directory; absolute paths can point anywhere. Exact-name collisions go to "
        "ComfyUI temp unless overwrite is also enabled. Preview copies are kept in temp."
    )
    for field in schema.inputs:
        if field.id == "filename_prefix":
            field.tooltip = (
                "Destination path/prefix. Absolute paths may be outside ComfyUI output. "
                "Relative paths and formatting tokens behave as in the native saver. "
                "The format owns the extension; a matching extension here is accepted too."
            )
    schema.inputs += [
        io.Boolean.Input("exact_name", default=False,
                         tooltip="Off: native automatic numbering. On: no generation counter. "
                                 "Batches use a batch suffix unless %batch_num% gives unique names."),
        io.Boolean.Input("overwrite", default=False,
                         tooltip="Only used with exact_name. Off: collisions save the whole "
                                 "batch to temp. On: replace existing destination files."),
    ]
    return schema


def _destination(prefix, values):
    text = os.path.expandvars(os.path.expanduser(str(prefix).strip().strip('"')))
    if not text or text.endswith(("/", "\\")) or Path(text).name in ("", ".", ".."):
        raise ValueError("filename_prefix must include a filename, not just a directory.")
    width = height = 0
    if "images" in values and len(values["images"]):
        height, width = values["images"][0].shape[:2]
    elif "video" in values:
        width, height = values["video"].get_dimensions()
    # Match native filename substitutions without sending the external destination through
    # its output-folder containment check. Mapped drives, UNC shares and junctions can resolve
    # to a different root/spelling there. The user's chosen destination is intentional here.
    now = time.localtime()
    replacements = {"width": str(width), "height": str(height), "year": str(now.tm_year),
                    "month": f"{now.tm_mon:02}", "day": f"{now.tm_mday:02}",
                    "hour": f"{now.tm_hour:02}", "minute": f"{now.tm_min:02}",
                    "second": f"{now.tm_sec:02}"}
    for token, value in replacements.items():
        text = text.replace(f"%{token}%", value)
    path = Path(text)
    if not path.is_absolute():
        path = Path(folder_paths.get_output_directory()) / path
    path = Path(os.path.abspath(path))
    parent, name = path.parent, path.name
    parent.mkdir(parents=True, exist_ok=True)
    # Preserve the native counter convention; _reserve still provides the actual exclusive
    # collision protection when another execution chooses a name at the same time.
    counter = 1
    prefix = os.path.normcase(name + "_")
    with os.scandir(parent) as entries:
        for entry in entries:
            if os.path.normcase(entry.name[:len(prefix)]) != prefix:
                continue
            try:
                number = int(entry.name[len(prefix):].split(".")[0].split("_")[0])
            except ValueError:
                continue
            counter = max(counter, number + 1)
    return parent, name, counter


def _entries(value):
    if isinstance(value, dict):
        if all(k in value for k in ("filename", "subfolder", "type")):
            yield value
        for child in value.values():
            yield from _entries(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _entries(child)


def _names(sources, counter, exact_name):
    names, used = [], set()
    for index, source in enumerate(sources):
        match = _SUFFIX.search(source.name)
        if match is None:
            raise ValueError(f"Native saver returned an unexpected filename: {source.name}")
        base, extension = source.name[:match.start()], source.name[match.end():]
        if base.lower().endswith(extension.lower()):
            base = base[:-len(extension)]
        if exact_name:
            name = base + extension
            if os.path.normcase(name) in used:
                name = f"{base}_batch_{index:05}{extension}"
        else:
            name = f"{base}_{counter + int(match[1]) - 1:05}{match[2]}{extension}"
        used.add(os.path.normcase(name))
        names.append(name)
    return names


def _reserve(parent, sources, counter, exact_name, overwrite):
    """Exclusive reservations prevent auto-numbered or protected files being overwritten."""
    while True:
        names = _names(sources, counter, exact_name)
        targets = [parent / name for name in names]
        if exact_name and overwrite:
            return names, targets, False
        reserved = []
        try:
            for target in targets:
                with target.open("xb"):
                    pass
                reserved.append(target)
            return names, targets, True
        except FileExistsError:
            for target in reserved:
                target.unlink()
            if exact_name:
                return names, None, False
            counter += 1
        except BaseException:
            for target in reserved:
                target.unlink()
            raise


def _publish(sources, targets, reserved):
    try:
        for source, target in zip(sources, targets):
            # Encode first, then copy to a sibling temporary file and replace atomically.
            # Auto/protected destinations have been exclusively reserved by this execution.
            fd, scratch = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
            try:
                with os.fdopen(fd, "wb") as output, source.open("rb") as input_file:
                    shutil.copyfileobj(input_file, output, length=1024 * 1024)
                os.replace(scratch, target)
            finally:
                if os.path.exists(scratch):
                    os.unlink(scratch)
    except BaseException:
        if reserved:
            for target in targets:
                target.unlink(missing_ok=True)
        raise


def _save(cls, native, filename_prefix, exact_name, overwrite, values, preview=True):
    parent, name, counter = _destination(filename_prefix, values)
    output_root = Path(folder_paths.get_output_directory()).resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".mh_path_", dir=output_root) as staging:
        stage = Path(staging)
        prefix = str(stage.relative_to(output_root) / name)
        result = native.execute.__func__(cls, filename_prefix=prefix, **values)
        ui = copy.deepcopy(result.ui if isinstance(result.ui, dict) else result.ui.as_dict())
        entries, sources = [], []
        for entry in _entries(ui):
            if entry["type"] != "output":
                continue
            source = (output_root / entry["subfolder"] / entry["filename"]).resolve()
            if source.is_relative_to(stage):
                entries.append((entry, source))
                if source not in sources:
                    sources.append(source)
        if not sources:
            raise RuntimeError("The native saver returned no saved files.")
        names, targets, reserved = _reserve(parent, sources, counter, exact_name, overwrite)
        if targets is not None:
            _publish(sources, targets, reserved)
            saved_paths = [str(p) for p in targets]
        if preview or targets is None:
            temp_root = Path(folder_paths.get_temp_directory()).resolve()
            temp_subfolder = Path("mh_path_saves") / uuid.uuid4().hex
            temp_folder = temp_root / temp_subfolder
            temp_folder.mkdir(parents=True, exist_ok=True)
            mapping = {}
            for source, filename in zip(sources, names):
                destination = temp_folder / filename
                shutil.move(str(source), str(destination))
                mapping[source] = filename
            for entry, source in entries:
                entry.update(filename=mapping[source], subfolder=temp_subfolder.as_posix(), type="temp")
            if targets is None:
                saved_paths = [str(temp_folder / filename) for filename in names]
                log.warning("Exact-name destination already exists; overwrite is off. Saved to temp: %s",
                            ", ".join(saved_paths))
        else:
            # Latents intentionally create no preview copy.
            ui = {}
        ui["mh_saved_paths"] = saved_paths
        ui["mh_saved_to_temp"] = [targets is None]
        for path in saved_paths:
            log.info("saved %s", path)
        return io.NodeOutput(*(result.result or ()), ui=ui)


class SaveImageToPath(SaveImageAdvanced):
    @classmethod
    def define_schema(cls):
        return _schema(SaveImageAdvanced, "MH_SaveImageToPath", "Save Image to Path", "MHNodes/image")

    @classmethod
    def execute(cls, images, filename_prefix, format, exact_name=False, overwrite=False):
        return _save(cls, SaveImageAdvanced, filename_prefix, exact_name, overwrite,
                     {"images": images, "format": format})


class SaveVideoToPath(SaveVideo):
    @classmethod
    def define_schema(cls):
        return _schema(SaveVideo, "MH_SaveVideoToPath", "Save Video to Path", "MHNodes/video")

    @classmethod
    def execute(cls, video, filename_prefix, format, codec=None, exact_name=False, overwrite=False):
        return _save(cls, SaveVideo, filename_prefix, exact_name, overwrite,
                     {"video": video, "format": format, "codec": codec})


class Save3DToPath(Save3DAdvanced):
    @classmethod
    def define_schema(cls):
        return _schema(Save3DAdvanced, "MH_Save3DToPath", "Save 3D to Path", "MHNodes/3d")

    @classmethod
    def execute(cls, model_3d, viewport_state, width, height, filename_prefix,
                exact_name=False, overwrite=False, **kwargs):
        return _save(cls, Save3DAdvanced, filename_prefix, exact_name, overwrite,
                     dict(model_3d=model_3d, viewport_state=viewport_state, width=width,
                          height=height, **kwargs))


class SaveSplatToPath(SaveGaussianSplat):
    @classmethod
    def define_schema(cls):
        return _schema(SaveGaussianSplat, "MH_SaveSplatToPath", "Save Splat to Path", "MHNodes/3d")

    @classmethod
    def execute(cls, model_3d, viewport_state, width, height, filename_prefix,
                exact_name=False, overwrite=False, **kwargs):
        return _save(cls, SaveGaussianSplat, filename_prefix, exact_name, overwrite,
                     dict(model_3d=model_3d, viewport_state=viewport_state, width=width,
                          height=height, **kwargs))


class SaveAudioToPath(SaveAudioAdvanced):
    @classmethod
    def define_schema(cls):
        return _schema(SaveAudioAdvanced, "MH_SaveAudioToPath", "Save Audio to Path", "MHNodes/audio")

    @classmethod
    def execute(cls, audio, filename_prefix, format, exact_name=False, overwrite=False):
        return _save(cls, SaveAudioAdvanced, filename_prefix, exact_name, overwrite,
                     {"audio": audio, "format": format})


class _SaveAVLatent(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(node_id="_MH_SaveAVLatent", is_output_node=True,
                         inputs=[io.Latent.Input("samples"),
                                 io.String.Input("filename_prefix", default="latents/ComfyUI")],
                         hidden=[io.Hidden.prompt, io.Hidden.extra_pnginfo],
                         outputs=[io.Latent.Output(id="samples", display_name="samples")])

    @classmethod
    def execute(cls, samples, filename_prefix):
        import comfy.utils

        tensor = samples["samples"]
        parts = list(tensor.unbind()) if getattr(tensor, "is_nested", False) else [tensor]
        payload = {"latent_tensor": parts[0].contiguous(), "latent_format_version_0": torch.tensor([])}
        payload.update({f"latent_tensor_part_{i}": part.contiguous()
                        for i, part in enumerate(parts[1:], 1)})
        metadata = {}
        if not args.disable_metadata:
            if cls.hidden.prompt is not None:
                metadata["prompt"] = json.dumps(cls.hidden.prompt)
            for key, value in (cls.hidden.extra_pnginfo or {}).items():
                metadata[key] = json.dumps(value)
        parent, name, counter, subfolder, _ = folder_paths.get_save_image_path(
            filename_prefix, folder_paths.get_output_directory())
        filename = f"{name}_{counter:05}_.latent"
        comfy.utils.save_torch_file(payload, str(Path(parent) / filename), metadata=metadata or None)
        return io.NodeOutput(samples, ui={"latents": [dict(filename=filename, subfolder=subfolder, type="output")]})


class SaveLatentToPath(_SaveAVLatent):
    @classmethod
    def define_schema(cls):
        schema = _schema(_SaveAVLatent, "MH_SaveLatentToPath", "Save Latent to Path", "MHNodes/latent")
        schema.description = (
            "Save image/video or joint AV latent samples to any path without generating a "
            "preview. Relative paths use ComfyUI output. Automatic numbering is the default; "
            "exact-name collisions go to temp unless overwrite is also enabled."
        )
        return schema

    @classmethod
    def execute(cls, samples, filename_prefix, exact_name=False, overwrite=False):
        return _save(cls, _SaveAVLatent, filename_prefix, exact_name, overwrite,
                     {"samples": samples}, preview=False)
