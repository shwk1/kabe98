"""PyTorch CUDA + Spandrel GPU upscaling engine with tiled inference for 12 GB VRAM."""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from spandrel import ImageModelDescriptor, ModelLoader

from .image_ops import compute_proportional_target, save_image


@dataclass(frozen=True)
class GpuStatus:
    available: bool
    name: str
    total_vram_mb: int
    free_vram_mb: int
    used_vram_mb: int
    cuda_version: str


@dataclass(frozen=True)
class UpscaleResult:
    src_path: Path
    out_path: Path
    src_size: tuple[int, int]
    out_size: tuple[int, int]
    model_name: str
    scale: int
    elapsed_sec: float


def query_gpu_status() -> GpuStatus:
    if not torch.cuda.is_available():
        return GpuStatus(
            available=False,
            name="CPU (CUDA no disponible)",
            total_vram_mb=0,
            free_vram_mb=0,
            used_vram_mb=0,
            cuda_version=torch.version.cuda or "none",
        )
    idx = torch.cuda.current_device()
    name = torch.cuda.get_device_name(idx)
    free_b, total_b = torch.cuda.mem_get_info(idx)
    total_mb = total_b // (1024 * 1024)
    free_mb = free_b // (1024 * 1024)
    return GpuStatus(
        available=True,
        name=name,
        total_vram_mb=total_mb,
        free_vram_mb=free_mb,
        used_vram_mb=max(0, total_mb - free_mb),
        cuda_version=torch.version.cuda or "?",
    )


class UpscaleEngine:
    """Loads Spandrel models on CUDA and runs seamless tiled upscaling."""

    def __init__(self, *, use_fp16: bool = True) -> None:
        self._device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self._use_fp16 = use_fp16 and self._device.type == "cuda"
        self._loaded_path: Path | None = None
        self._descriptor: ImageModelDescriptor | None = None
        self._model_fp16: bool = False

    @property
    def device(self) -> torch.device:
        return self._device

    def unload(self) -> None:
        self._descriptor = None
        self._loaded_path = None
        if self._device.type == "cuda":
            torch.cuda.empty_cache()

    def load_model(self, model_path: Path) -> ImageModelDescriptor:
        resolved = model_path.resolve()
        if self._descriptor is not None and self._loaded_path == resolved:
            return self._descriptor

        self.unload()
        descriptor = ModelLoader(device=self._device).load_from_file(str(resolved))
        if not isinstance(descriptor, ImageModelDescriptor):
            raise TypeError(f"El archivo {model_path.name} no es un modelo de imagen compatible.")

        descriptor.eval()
        use_half = self._use_fp16 and getattr(descriptor, "supports_half", True)
        if use_half:
            try:
                descriptor.model.half()
                self._model_fp16 = True
            except Exception:
                descriptor.model.float()
                self._model_fp16 = False
        else:
            descriptor.model.float()
            self._model_fp16 = False

        self._descriptor = descriptor
        self._loaded_path = resolved
        return descriptor

    def upscale_pil(
        self,
        image: Image.Image,
        model_path: Path,
        *,
        tile_size: int = 512,
        tile_pad: int = 24,
        target_size: tuple[int, int] | None = None,
        progress_cb: Callable[[int, int], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> tuple[Image.Image, int]:
        descriptor = self.load_model(model_path)
        scale = int(descriptor.scale)
        rgb = image.convert("RGB")
        np_img = np.asarray(rgb, dtype=np.float32) / 255.0
        tensor = torch.from_numpy(np_img).permute(2, 0, 1).unsqueeze(0)  # NCHW

        _, _, h, w = tensor.shape
        out_tensor = self._run_tiled(
            descriptor,
            tensor,
            scale=scale,
            tile_size=tile_size,
            tile_pad=tile_pad,
            progress_cb=progress_cb,
            cancel_check=cancel_check,
        )

        out_np = (
            out_tensor.squeeze(0)
            .clamp(0.0, 1.0)
            .permute(1, 2, 0)
            .mul(255.0)
            .round()
            .byte()
            .cpu()
            .numpy()
        )
        result_img = Image.fromarray(out_np, mode="RGB")

        if target_size is not None:
            tw, th = target_size
            desired_w, desired_h = compute_proportional_target(
                w, h, tw, th, cover=True
            )
            if desired_w < result_img.width and desired_h < result_img.height:
                result_img = result_img.resize(
                    (desired_w, desired_h), Image.Resampling.LANCZOS
                )

        return result_img, scale

    def _infer_tile(
        self,
        descriptor: ImageModelDescriptor,
        tile: torch.Tensor,
    ) -> torch.Tensor:
        tile_dev = tile.to(self._device, non_blocking=True)
        if self._model_fp16:
            tile_dev = tile_dev.half()
        try:
            with torch.inference_mode():
                out = descriptor(tile_dev)
            return out.float().cpu()
        except RuntimeError:
            # Fallback to fp32 if a specific model fails in fp16
            if self._model_fp16:
                descriptor.model.float()
                self._model_fp16 = False
                with torch.inference_mode():
                    out = descriptor(tile.to(self._device).float())
                return out.float().cpu()
            raise

    def _run_tiled(
        self,
        descriptor: ImageModelDescriptor,
        tensor: torch.Tensor,
        *,
        scale: int,
        tile_size: int,
        tile_pad: int,
        progress_cb: Callable[[int, int], None] | None,
        cancel_check: Callable[[], bool] | None,
    ) -> torch.Tensor:
        batch, channels, height, width = tensor.shape
        out_h, out_w = height * scale, width * scale
        output = torch.empty((batch, channels, out_h, out_w), dtype=torch.float32)

        tiles_x = max(1, math.ceil(width / tile_size))
        tiles_y = max(1, math.ceil(height / tile_size))
        total_tiles = tiles_x * tiles_y
        done = 0

        for y in range(tiles_y):
            for x in range(tiles_x):
                if cancel_check and cancel_check():
                    raise InterruptedError("Upscaling cancelado por el usuario.")

                ofs_x = x * tile_size
                ofs_y = y * tile_size
                in_x0 = ofs_x
                in_x1 = min(ofs_x + tile_size, width)
                in_y0 = ofs_y
                in_y1 = min(ofs_y + tile_size, height)

                pad_x0 = max(in_x0 - tile_pad, 0)
                pad_x1 = min(in_x1 + tile_pad, width)
                pad_y0 = max(in_y0 - tile_pad, 0)
                pad_y1 = min(in_y1 + tile_pad, height)

                input_tile = tensor[:, :, pad_y0:pad_y1, pad_x0:pad_x1]
                out_tile = self._infer_tile(descriptor, input_tile)

                out_x0 = in_x0 * scale
                out_x1 = in_x1 * scale
                out_y0 = in_y0 * scale
                out_y1 = in_y1 * scale

                tile_x0 = (in_x0 - pad_x0) * scale
                tile_x1 = (in_x1 - pad_x0) * scale
                tile_y0 = (in_y0 - pad_y0) * scale
                tile_y1 = (in_y1 - pad_y0) * scale

                output[:, :, out_y0:out_y1, out_x0:out_x1] = out_tile[
                    :, :, tile_y0:tile_y1, tile_x0:tile_x1
                ]

                done += 1
                if progress_cb:
                    progress_cb(done, total_tiles)

        if self._device.type == "cuda":
            torch.cuda.empty_cache()
        return output

    def upscale_file(
        self,
        src_path: Path,
        out_dir: Path,
        model_path: Path,
        *,
        tile_size: int = 512,
        tile_pad: int = 24,
        target_size: tuple[int, int] | None = None,
        output_format: str = "png",
        quality: int = 95,
        progress_cb: Callable[[int, int], None] | None = None,
        cancel_check: Callable[[], bool] | None = None,
    ) -> UpscaleResult:
        t0 = time.perf_counter()
        with Image.open(src_path) as img:
            src_size = img.size
            upscaled, scale = self.upscale_pil(
                img,
                model_path,
                tile_size=tile_size,
                tile_pad=tile_pad,
                target_size=target_size,
                progress_cb=progress_cb,
                cancel_check=cancel_check,
            )

        out_dir.mkdir(parents=True, exist_ok=True)
        ext = ".jpg" if output_format.lower() in ("jpg", "jpeg") else f".{output_format.lower()}"
        out_path = out_dir / f"{src_path.stem}_{scale}x_{model_path.stem}{ext}"
        save_image(upscaled, out_path, fmt=output_format, quality=quality)
        elapsed = time.perf_counter() - t0
        return UpscaleResult(
            src_path=src_path,
            out_path=out_path,
            src_size=src_size,
            out_size=upscaled.size,
            model_name=model_path.stem,
            scale=scale,
            elapsed_sec=elapsed,
        )
