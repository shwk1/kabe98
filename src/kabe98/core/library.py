"""Wallpaper collection manager for ~/Pictures/Wallpapers (flat folder)."""

from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from PIL import Image

from . import shutter, tsui
from .config import IMAGE_EXTENSIONS
from .image_ops import ImageInfo, inspect_image, normalize_output_format, save_image


def list_wallpapers(wallpapers_dir: Path) -> list[ImageInfo]:
    """Return all image files directly inside wallpapers_dir (flat structure)."""
    if not wallpapers_dir.is_dir():
        return []
    items: list[ImageInfo] = []
    for entry in sorted(wallpapers_dir.iterdir(), key=lambda p: p.name.lower()):
        if entry.name.startswith("."):
            continue
        if not (entry.is_file() or entry.is_symlink()):
            continue
        if entry.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        try:
            items.append(inspect_image(entry))
        except Exception:
            continue
    return items


def unique_dest_path(wallpapers_dir: Path, stem: str, ext: str) -> Path:
    ext_clean = ext if ext.startswith(".") else f".{ext}"
    safe_stem = "".join(
        ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in stem
    ).strip("._") or "wallpaper"
    candidate = wallpapers_dir / f"{safe_stem}{ext_clean}"
    counter = 1
    while candidate.exists() or candidate.is_symlink():
        candidate = wallpapers_dir / f"{safe_stem}_{counter}{ext_clean}"
        counter += 1
    return candidate


def approve_to_wallpapers(
    image: Image.Image | Path,
    wallpapers_dir: Path,
    *,
    stem: str,
    fmt: str = "png",
    quality: int = 95,
) -> Path:
    """Save an approved image directly into wallpapers_dir (flat, no subdirs)."""
    fmt_clean = normalize_output_format(fmt)
    wallpapers_dir.mkdir(parents=True, exist_ok=True)
    ext = f".{fmt_clean}"
    dest = unique_dest_path(wallpapers_dir, stem, ext)
    if isinstance(image, Path):
        if image.suffix.lower() == ext:
            shutil.copy2(image, dest)
            return dest
        with Image.open(image) as pil_img:
            return save_image(pil_img, dest, fmt=fmt_clean, quality=quality)
    return save_image(image, dest, fmt=fmt_clean, quality=quality)


def _xdg_trash_root() -> Path:
    xdg_data = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg_data) if xdg_data else (Path.home() / ".local" / "share")
    return base / "Trash"


def trash_wallpaper(path: Path) -> Path:
    """Move a wallpaper to the XDG user trash; refuses NixOS protected symlinks."""
    if path.is_symlink() and str(path.resolve()).startswith("/nix/store/"):
        raise PermissionError(
            f"Archivo protegido por NixOS/Home Manager (symlink a /nix/store): {path.name}"
        )
    trash_root = _xdg_trash_root()
    files_dir = trash_root / "files"
    info_dir = trash_root / "info"
    files_dir.mkdir(parents=True, exist_ok=True)
    info_dir.mkdir(parents=True, exist_ok=True)

    target = files_dir / path.name
    counter = 1
    while target.exists() or target.is_symlink():
        target = files_dir / f"{path.stem}_{counter}{path.suffix}"
        counter += 1

    # Record original path (do not dereference user symlinks) and move before writing .trashinfo
    orig_path = path if path.is_symlink() else path.resolve()
    shutil.move(str(path), str(target))

    info_file = info_dir / f"{target.name}.trashinfo"
    deleted_at = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    info_file.write_text(
        f"[Trash Info]\nPath={quote(str(orig_path))}\nDeletionDate={deleted_at}\n",
        encoding="utf-8",
    )
    return target


def apply_plasma_wallpaper(path: Path) -> tuple[bool, str]:
    """Apply a static wallpaper, then pause Shutter's slideshow so it stays."""
    ok, msg = _apply_static_wallpaper(path)
    if ok and shutter.pause_slideshow():
        msg += " (Shutter slideshow paused)"
    return ok, msg


def _apply_static_wallpaper(path: Path) -> tuple[bool, str]:
    """Set wallpaper via Tsui when its socket exists, else via KDE Plasma CLI."""
    if tsui.socket_exists():
        return tsui.apply_wallpaper(path)
    tool = shutil.which("plasma-apply-wallpaperimage")
    if not tool:
        return (
            False,
            "plasma-apply-wallpaperimage no está en PATH (tu plugin org.nixos.neowin98.wallpaper rotará automáticamente desde ~/Pictures/Wallpapers).",
        )
    proc = subprocess.run(
        [tool, "--", str(path.resolve())],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    if proc.returncode == 0:
        return True, f"Fondo aplicado en Plasma: {path.name}"
    return False, (proc.stderr or proc.stdout or "Error al aplicar fondo").strip()
