"""Image inspection, formatting helpers, proportional scaling, and manual crop."""

from __future__ import annotations

from dataclasses import dataclass
from math import gcd
from pathlib import Path

from PIL import Image

from .config import VALID_OUTPUT_FORMATS


def format_aspect_label(width: int, height: int) -> str:
    if width <= 0 or height <= 0:
        return "?"
    g = gcd(width, height)
    rw, rh = width // g, height // g
    ratio = width / height
    if abs(ratio - 16 / 9) < 0.03:
        return "16:9"
    if abs(ratio - 16 / 10) < 0.03:
        return "16:10"
    if abs(ratio - 4 / 3) < 0.03:
        return "4:3"
    if abs(ratio - 5 / 4) < 0.03:
        return "5:4"
    if abs(ratio - 21 / 9) < 0.05:
        return "21:9"
    if rw > 32 or rh > 32:
        return f"{ratio:.2f}:1"
    return f"{rw}:{rh}"


def format_size_human(size_bytes: int) -> str:
    if size_bytes < 0:
        return "?"
    b = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if b < 1024.0 or unit == "GB":
            return f"{b:.1f} {unit}" if unit != "B" else f"{int(b)} B"
        b /= 1024.0
    return f"{size_bytes} B"


@dataclass(frozen=True)
class ImageInfo:
    path: Path
    width: int
    height: int
    size_bytes: int
    fmt: str
    is_symlink: bool = False
    is_protected: bool = False

    @property
    def aspect_label(self) -> str:
        return format_aspect_label(self.width, self.height)

    @property
    def size_human(self) -> str:
        return format_size_human(self.size_bytes)

    @property
    def is_low_res(self) -> bool:
        return self.width < 1920 or self.height < 1080


def inspect_image(path: Path) -> ImageInfo:
    is_sym = path.is_symlink()
    resolved = path.resolve()
    is_prot = is_sym and str(resolved).startswith("/nix/store/")
    stat_size = resolved.stat().st_size if resolved.exists() else 0
    with Image.open(path) as img:
        w, h = img.size
        fmt = (img.format or path.suffix.lstrip(".")).upper()
    return ImageInfo(
        path=path,
        width=w,
        height=h,
        size_bytes=stat_size,
        fmt=fmt,
        is_symlink=is_sym,
        is_protected=is_prot,
    )


def compute_proportional_target(
    src_w: int,
    src_h: int,
    target_w: int,
    target_h: int,
    *,
    cover: bool = True,
) -> tuple[int, int]:
    """Compute target dimensions preserving aspect ratio.

    When cover=True, both dimensions are >= target (ideal for wallpapers).
    When cover=False, the image fits inside target_w x target_h.
    """
    if src_w <= 0 or src_h <= 0:
        return target_w, target_h
    scale_w = target_w / src_w
    scale_h = target_h / src_h
    scale = max(scale_w, scale_h) if cover else min(scale_w, scale_h)
    return max(1, round(src_w * scale)), max(1, round(src_h * scale))


def apply_normalized_crop(
    img: Image.Image,
    box_norm: tuple[float, float, float, float],
) -> Image.Image:
    """Crop image using normalized coordinates (x0, y0, x1, y1) in [0.0, 1.0]."""
    x0, y0, x1, y1 = box_norm
    x0 = max(0.0, min(1.0, x0))
    y0 = max(0.0, min(1.0, y0))
    x1 = max(x0 + 0.01, min(1.0, x1))
    y1 = max(y0 + 0.01, min(1.0, y1))
    w, h = img.size
    left = int(round(x0 * w))
    top = int(round(y0 * h))
    right = max(left + 1, int(round(x1 * w)))
    bottom = max(top + 1, int(round(y1 * h)))
    return img.crop((left, top, right, bottom))


def compute_aspect_crop_box(
    width: int,
    height: int,
    target_aspect: float,
    anchor_y: float = 0.5,
    anchor_x: float = 0.5,
) -> tuple[float, float, float, float]:
    """Return normalized crop box (x0, y0, x1, y1) matching target_aspect."""
    if width <= 0 or height <= 0 or target_aspect <= 0:
        return (0.0, 0.0, 1.0, 1.0)
    current = width / height
    if abs(current - target_aspect) < 1e-3:
        return (0.0, 0.0, 1.0, 1.0)
    if current > target_aspect:
        crop_w = target_aspect / current
        x0 = (1.0 - crop_w) * max(0.0, min(1.0, anchor_x))
        return (x0, 0.0, x0 + crop_w, 1.0)
    crop_h = current / target_aspect
    y0 = (1.0 - crop_h) * max(0.0, min(1.0, anchor_y))
    return (0.0, y0, 1.0, y0 + crop_h)


def normalize_output_format(fmt: str) -> str:
    low = fmt.lower().strip()
    if low == "jpeg":
        return "jpg"
    if low not in VALID_OUTPUT_FORMATS:
        raise ValueError(f"Formato de salida no permitido: {fmt!r}")
    return low


def save_image(
    img: Image.Image,
    dest: Path,
    *,
    fmt: str = "png",
    quality: int = 95,
    compress_level: int = 4,
) -> Path:
    fmt_clean = normalize_output_format(fmt)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if fmt_clean == "jpg":
        rgb = img.convert("RGB")
        rgb.save(dest, format="JPEG", quality=quality, subsampling=0)
    elif fmt_clean == "webp":
        img.save(dest, format="WEBP", quality=quality, method=5)
    else:
        img.save(dest, format="PNG", compress_level=max(0, min(9, int(compress_level))))
    return dest
