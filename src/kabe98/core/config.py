"""Configuration paths, presets, and validated persistent settings for kabe98."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_NAME = "kabe98"

VALID_OUTPUT_FORMATS: frozenset[str] = frozenset({"png", "webp", "jpg"})
VALID_THEME_MODES: frozenset[str] = frozenset({"auto", "light", "dark"})

IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
)


def _xdg_dir(env_var: str, fallback: Path) -> Path:
    raw = os.environ.get(env_var, "").strip()
    return Path(raw) if raw else fallback


def _clamp_int(val: object, lo: int, hi: int, default: int) -> int:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return default
    return max(lo, min(hi, int(val)))


def _clamp_float(val: object, lo: float, hi: float, default: float) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return default
    return max(lo, min(hi, float(val)))


@dataclass
class AppConfig:
    wallpapers_dir: Path = field(
        default_factory=lambda: Path.home() / "Pictures" / "Wallpapers"
    )
    data_dir: Path = field(
        default_factory=lambda: _xdg_dir(
            "XDG_DATA_HOME", Path.home() / ".local" / "share"
        )
        / APP_NAME
    )
    cache_dir: Path = field(
        default_factory=lambda: _xdg_dir(
            "XDG_CACHE_HOME", Path.home() / ".cache"
        )
        / APP_NAME
    )
    config_dir: Path = field(
        default_factory=lambda: _xdg_dir(
            "XDG_CONFIG_HOME", Path.home() / ".config"
        )
        / APP_NAME
    )
    default_min_width: int = 1280
    default_sleep_request: float = 1.0
    default_tile_size: int = 512
    default_tile_pad: int = 24
    use_fp16: bool = True
    output_format: str = "png"  # "png" | "webp" | "jpg"
    jpeg_quality: int = 95
    theme_mode: str = "auto"  # "auto" | "light" | "dark"
    last_model_id: str = ""

    @property
    def archive_db(self) -> Path:
        return self.wallpapers_dir / ".archive.sqlite3"

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def staging_dir(self) -> Path:
        return self.cache_dir / "staging"

    @property
    def upscaled_dir(self) -> Path:
        return self.cache_dir / "upscaled"

    @property
    def thumbs_dir(self) -> Path:
        return self.cache_dir / "thumbs"

    @property
    def config_file(self) -> Path:
        return self.config_dir / "config.json"

    def ensure_dirs(self) -> None:
        self.wallpapers_dir.mkdir(parents=True, exist_ok=True)
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self.upscaled_dir.mkdir(parents=True, exist_ok=True)
        self.thumbs_dir.mkdir(parents=True, exist_ok=True)
        self.config_dir.mkdir(parents=True, exist_ok=True)

    def cleanup_upscaled_cache(self) -> int:
        """Remove orphaned temporary files in cache/upscaled on startup."""
        if not self.upscaled_dir.is_dir():
            return 0
        removed = 0
        root = self.upscaled_dir.resolve()
        for entry in self.upscaled_dir.iterdir():
            try:
                if entry.is_file() and entry.resolve().is_relative_to(root):
                    entry.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                pass
        return removed

    def cleanup_staging_packs(self) -> int:
        """Remove extracted temporary ZIP packs under cache/staging/packs on startup."""
        packs_dir = self.staging_dir / "packs"
        if not packs_dir.is_dir() or packs_dir.is_symlink():
            return 0
        root = self.staging_dir.resolve()
        try:
            resolved = packs_dir.resolve()
            if not resolved.is_relative_to(root) or resolved == root:
                return 0
            count = sum(1 for p in resolved.rglob("*") if p.is_file())
            shutil.rmtree(resolved, ignore_errors=True)
            return count
        except OSError:
            return 0

    def evict_thumbs_cache(self, max_bytes: int = 256 * 1024 * 1024) -> int:
        """LRU-evict oldest thumbnail cache files when total size exceeds max_bytes."""
        if not self.thumbs_dir.is_dir() or max_bytes < 0:
            return 0
        root = self.thumbs_dir.resolve()
        entries: list[tuple[float, int, Path]] = []
        total = 0
        for entry in self.thumbs_dir.iterdir():
            try:
                if not entry.is_file() or entry.is_symlink():
                    continue
                if not entry.resolve().is_relative_to(root):
                    continue
                st = entry.stat()
                entries.append((st.st_mtime, st.st_size, entry))
                total += st.st_size
            except OSError:
                continue
        if total <= max_bytes:
            return 0
        entries.sort(key=lambda item: item[0])  # oldest mtime first
        removed = 0
        for _mtime, size, path in entries:
            if total <= max_bytes:
                break
            try:
                path.unlink(missing_ok=True)
                total -= size
                removed += 1
            except OSError:
                pass
        return removed

    def sanitize(self) -> None:
        self.default_min_width = _clamp_int(self.default_min_width, 0, 7680, 1280)
        self.default_sleep_request = _clamp_float(self.default_sleep_request, 0.5, 30.0, 1.0)
        self.default_tile_size = _clamp_int(self.default_tile_size, 64, 2048, 512)
        self.default_tile_pad = _clamp_int(self.default_tile_pad, 0, 128, 24)
        self.use_fp16 = bool(self.use_fp16)
        fmt = str(self.output_format).lower().strip()
        self.output_format = fmt if fmt in VALID_OUTPUT_FORMATS else "png"
        self.jpeg_quality = _clamp_int(self.jpeg_quality, 50, 100, 95)
        theme = str(self.theme_mode).lower().strip()
        self.theme_mode = theme if theme in VALID_THEME_MODES else "auto"
        self.last_model_id = str(self.last_model_id or "").strip()

    def save(self) -> None:
        self.sanitize()
        self.ensure_dirs()
        data = asdict(self)
        for key in ("wallpapers_dir", "data_dir", "cache_dir", "config_dir"):
            data[key] = str(data[key])
        self.config_file.write_text(
            json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    @classmethod
    def load(cls, config_file: Path | None = None) -> AppConfig:
        cfg = cls()
        target = config_file or cfg.config_file
        if target.is_file():
            try:
                raw = json.loads(target.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for key in ("wallpapers_dir", "data_dir", "cache_dir", "config_dir"):
                        if key in raw and isinstance(raw[key], str) and raw[key].strip():
                            setattr(cfg, key, Path(raw[key]))
                    for key in (
                        "default_min_width",
                        "default_sleep_request",
                        "default_tile_size",
                        "default_tile_pad",
                        "use_fp16",
                        "output_format",
                        "jpeg_quality",
                        "theme_mode",
                        "last_model_id",
                    ):
                        if key in raw:
                            setattr(cfg, key, raw[key])
            except (OSError, ValueError, TypeError):
                pass
        cfg.sanitize()
        cfg.ensure_dirs()
        return cfg
