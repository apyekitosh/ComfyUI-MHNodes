"""MHNodes - simple, general-purpose ComfyUI nodes."""

import logging

from typing_extensions import override

from comfy_api.latest import ComfyExtension, io

from .nodes import (
    AnyList,
    AnyPlot,
    AnyToPipe,
    BlockifyMaskToGrid,
    CompositeImageMasked,
    CropImageAndMask,
    DepthToNormal,
    EmptyMask,
    ErodeDilate,
    ExecutionFlowController,
    ImageMaskFromBatch,
    ImageMaskFromTail,
    LinearGradientFromCoords,
    ListSize,
    LoadImagesPath,
    LoadImagePath,
    LoadMaskPath,
    LoadAudioPath,
    LoadMeshPath,
    LoadVideoFilePath,
    LoadLatentPreview,
    LoadLatentPath,
    LoadVideoInput,
    LoadVideoPath,
    MaskTrackCrop,
    MaskTrackStitch,
    MergeH3LatentList,
    MiniMaxH3AddLatentGuide,
    MiniMaxH3AddAudio,
    MiniMaxH3ExtendLatent,
    MiniMaxH3ExtendLatentAdvanced,
    MiniMaxH3JoinLatents,
    MiniMaxH3JoinLatentsAdvanced,
    MiniMaxH3LatentInfo,
    MiniMaxH3RefineLatent,
    ModelCompatibleInt,
    PadFrameCount,
    PadFrameCountAdvanced,
    PipeToAny,
    QuickMath,
    SaveImageSequence,
    Save3DToPath,
    SaveAudioToPath,
    SaveImageToPath,
    SaveLatentToPath,
    SaveSplatToPath,
    SaveVideoToPath,
    SaveLatentPreview,
    SplitH3LatentToList,
    TrailMasks,
    VAEDecodeDirectory,
    VideoPreview,
)

WEB_DIRECTORY = "./js"

log = logging.getLogger("MHNodes")


class MHNodesExtension(ComfyExtension):
    @override
    async def on_load(self) -> None:
        # These are side features. If either fails to start the nodes must still register,
        # so each is isolated rather than allowed to take the pack down with it.
        try:
            from . import latent_store

            latent_store.setup()
        except Exception as exc:
            log.error("latent store did not start: %s", exc)

        try:
            from . import video_store

            video_store.setup()
        except Exception as exc:
            log.error("video preview routes did not start: %s", exc)

    @override
    async def get_node_list(self) -> list[type[io.ComfyNode]]:
        return [
            SaveImageSequence,
            Save3DToPath,
            SaveAudioToPath,
            SaveImageToPath,
            SaveLatentToPath,
            SaveSplatToPath,
            SaveVideoToPath,
            LinearGradientFromCoords,
            CropImageAndMask,
            DepthToNormal,
            CompositeImageMasked,
            TrailMasks,
            ErodeDilate,
            AnyToPipe,
            PipeToAny,
            SaveLatentPreview,
            LoadLatentPreview,
            LoadLatentPath,
            ImageMaskFromBatch,
            ImageMaskFromTail,
            EmptyMask,
            PadFrameCount,
            PadFrameCountAdvanced,
            ModelCompatibleInt,
            MiniMaxH3AddLatentGuide,
            MiniMaxH3AddAudio,
            MiniMaxH3ExtendLatent,
            MiniMaxH3JoinLatents,
            MiniMaxH3LatentInfo,
            MiniMaxH3RefineLatent,
            SplitH3LatentToList,
            MergeH3LatentList,
            VideoPreview,
            LoadVideoInput,
            LoadVideoPath,
            LoadImagesPath,
            LoadImagePath,
            LoadMaskPath,
            LoadAudioPath,
            LoadMeshPath,
            LoadVideoFilePath,
            ExecutionFlowController,
            AnyList,
            AnyPlot,
            ListSize,
            QuickMath,
            MaskTrackCrop,
            MaskTrackStitch,
            VAEDecodeDirectory,
            BlockifyMaskToGrid,
            MiniMaxH3ExtendLatentAdvanced,
            MiniMaxH3JoinLatentsAdvanced,
        ]


async def comfy_entrypoint() -> MHNodesExtension:
    return MHNodesExtension()
