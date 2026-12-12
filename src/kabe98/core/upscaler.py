"""Lazy-loaded PyTorch CUDA + Spandrel GPU upscaling engine with uint8 tiled transfer."""

from __future__ import annotations

import math
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .image_ops import compute_proportional_target, normalize_output_format, save_image
from .library import unique_dest_path
from .models import MODEL_EXTENSIONS, expected_sha256_for_model, verify_file_sha256

MAX_OUTPUT_PIXELS = 120_000_000  # ~120 MP safety cap (~360 MiB uint8 RGB)


def _is_oom_error(exc: BaseException) -> bool:
    """Detect PyTorch/CUDA out-of-memory exceptions without forcing torch import."""
    msg = str(exc).lower()
    if "out of memory" in msg:
        return True
    torch_mod = sys.modules.get("torch")
    oom_cls = getattr(torch_mod, "OutOfMemoryError", None) if torch_mod is not None else None
    return bool(oom_cls is not None and isinstance(exc, oom_cls))


@dataclass(frozen=True)
class GpuStatus:
    available: bool
    name: str
    total_vram_mb: int
    free_vram_mb: int
    used_vram_mb: int
    cuda_version: str
    initialized: bool = True


@dataclass(frozen=True)
class UpscaleResult:
    src_path: Path
    out_path: Path
    src_size: tuple[int, int]
    out_size: tuple[int, int]
    model_name: str
    scale: int
    elapsed_sec: float


def query_gpu_status(*, allow_init: bool = True) -> GpuStatus:
    """Query CUDA GPU status. When allow_init=False, avoids loading torch/CUDA if idle."""
    if not allow_init and "torch" not in sys.modules:
        return GpuStatus(
            available=True,
            name="GPU en espera (carga al escalar)",
            total_vram_mb=0,
            free_vram_mb=0,
            used_vram_mb=0,
            cuda_version="lazy",
            initialized=False,
        )

    import torch

    if not torch.cuda.is_available():
        return GpuStatus(
            available=False,
            name="CPU (CUDA no disponible)",
            total_vram_mb=0,
            free_vram_mb=0,
            used_vram_mb=0,
            cuda_version=torch.version.cuda or "none",
            initialized=True,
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
        initialized=True,
    )


class UpscaleEngine:
    """Lazily loads PyTorch/Spandrel models on CUDA and runs tiled uint8 upscaling."""

    def __init__(self, *, use_fp16: bool = True) -> None:
        self._device: Any = None
        self._want_fp16 = bool(use_fp16)
        self._loaded_path: Path | None = None
        self._descriptor: Any = None
        self._model_fp16: bool = False

    def _ensure_device(self) -> Any:
        if self._device is None:
            import torch

            self._device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        return self._device

    def set_fp16(self, enabled: bool) -> None:
        """Update FP16 preference and reload/convert any cached model if precision changed."""
        new_val = bool(enabled)
        if new_val == self._want_fp16:
            return
        self._want_fp16 = new_val
        if self._descriptor is not None:
            # Unload so next load_model applies the exact requested precision cleanly
            self.unload()

    def unload(self) -> None:
        self._descriptor = None
        self._loaded_path = None
        self._model_fp16 = False
        if self._device is not None and self._device.type == "cuda":
            import torch

            torch.cuda.empty_cache()

    def load_model(self, model_path: Path) -> Any:
        resolved = model_path.resolve()
        if resolved.suffix.lower() not in MODEL_EXTENSIONS:
            raise ValueError(
                f"Extensión de modelo no permitida ({resolved.suffix}). "
                "Solo se permiten .safetensors y .pth."
            )

        if self._descriptor is not None and self._loaded_path == resolved:
            return self._descriptor

        expected_sha = expected_sha256_for_model(resolved)
        if expected_sha is not None:
            verify_file_sha256(resolved, expected_sha)

        from spandrel import ImageModelDescriptor, ModelLoader

        device = self._ensure_device()
        self.unload()
        descriptor = ModelLoader(device=device).load_from_file(str(resolved))
        if not isinstance(descriptor, ImageModelDescriptor):
            raise TypeError(f"El archivo {model_path.name} no es un modelo de imagen compatible.")

        descriptor.eval()
        use_half = (
            self._want_fp16
            and device.type == "cuda"
            and getattr(descriptor, "supports_half", True)
        )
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
        import torch

        descriptor = self.load_model(model_path)
        scale = int(descriptor.scale)
        rgb = image.convert("RGB")
        w, h = rgb.size
        out_pixels = (w * scale) * (h * scale)
        if out_pixels > MAX_OUTPUT_PIXELS:
            raise ValueError(
                f"La resolución de salida ({w * scale}×{h * scale}) supera el límite seguro de {MAX_OUTPUT_PIXELS // 1_000_000} MP."
            )

        np_img = np.asarray(rgb, dtype=np.float32) / 255.0
        tensor = torch.from_numpy(np_img).permute(2, 0, 1).unsqueeze(0)  # NCHW

        cur_tile = max(64, int(tile_size))
        pad = max(0, int(tile_pad))
        while True:
            try:
                out_uint8 = self._run_tiled(
                    descriptor,
                    tensor,
                    scale=scale,
                    tile_size=cur_tile,
                    tile_pad=min(pad, cur_tile // 2),
                    progress_cb=progress_cb,
                    cancel_check=cancel_check,
                )
                break
            except RuntimeError as exc:
                if _is_oom_error(exc) and cur_tile > 64:
                    if self._device is not None and self._device.type == "cuda":
                        torch.cuda.empty_cache()
                    cur_tile = max(64, cur_tile // 2)
                    continue
                raise

        out_np = out_uint8.squeeze(0).permute(1, 2, 0).numpy()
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

    def _infer_tile_uint8(self, descriptor: Any, tile: Any) -> Any:
        import torch

        device = self._ensure_device()
        tile_dev = tile.to(device)
        if self._model_fp16:
            tile_dev = tile_dev.half()
        try:
            with torch.inference_mode():
                out = descriptor(tile_dev)
                # Convert to uint8 on GPU before PCIe D2H copy (4x less bandwidth & CPU RAM)
                return out.clamp(0.0, 1.0).mul(255.0).round().byte().cpu()
        except RuntimeError as exc:
            if _is_oom_error(exc):
                if device.type == "cuda":
                    torch.cuda.empty_cache()
                # Let upscale_pil halve tile_size instead of doubling VRAM via FP32
                raise
            if self._model_fp16:
                if device.type == "cuda":
                    torch.cuda.empty_cache()
                descriptor.model.float()
                self._model_fp16 = False
                with torch.inference_mode():
                    out = descriptor(tile.to(device).float())
                    return out.clamp(0.0, 1.0).mul(255.0).round().byte().cpu()
            raise

    def _run_tiled(
        self,
        descriptor: Any,
        tensor: Any,
        *,
        scale: int,
        tile_size: int,
        tile_pad: int,
        progress_cb: Callable[[int, int], None] | None,
        cancel_check: Callable[[], bool] | None,
    ) -> Any:
        import torch

        batch, channels, height, width = tensor.shape
        out_h, out_w = height * scale, width * scale
        output = torch.empty((batch, channels, out_h, out_w), dtype=torch.uint8)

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
                out_tile = self._infer_tile_uint8(descriptor, input_tile)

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
        fmt_clean = normalize_output_format(output_format)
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
        out_path = unique_dest_path(
            out_dir, f"{src_path.stem}_{scale}x_{model_path.stem}", f".{fmt_clean}"
        )
        # Fast compression (level 1) for ephemeral cache/upscaled PNGs
        save_image(upscaled, out_path, fmt=fmt_clean, quality=quality, compress_level=1)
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
