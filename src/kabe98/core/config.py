"""Configuration paths, presets, and persistent settings for kabe98."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_NAME = "kabe98"

CLASSIC_2000S_TAGS: list[str] = [
    "kanon",
    "air_(visual_novel)",
    "love_hina",
    "chobits",
    "os-tan",
    "to_heart",
    "clannad",
    "shuffle!",
    "tsukihime",
    "haruhi_suzumiya",
]

ARCHIVE_ORG_PACKS: list[dict[str, str]] = [
    {
        "name": "Chobits Digital Fanbox",
        "url": "https://archive.org/details/chobits-digital-fanbox",
        "notes": "CD-ROM japonés de accesorios 4:3 (1024×768)",
    },
    {
        "name": "Sister Princess Desktop Accessories 2",
        "url": "https://archive.org/details/sisterprincess-2",
        "notes": "Colección de fondos clásicos de escritorio 4:3",
    },
    {
        "name": "Saber Marionette J (Themeworld)",
        "url": "https://archive.org/details/smjtheme",
        "notes": "Temas y fondos clásicos Win98/XP",
    },
]

IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
)


def _xdg_dir(env_var: str, fallback: Path) -> Path:
    raw = os.environ.get(env_var, "").strip()
    return Path(raw) if raw else fallback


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
    def config_file(self) -> Path:
        return self.config_dir / "config.json"

    def ensure_dirs(self) -> None:
        self.wallpapers_dir.mkdir(parents=True, exist_ok=True)
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self.upscaled_dir.mkdir(parents=True, exist_ok=True)
        self.config_dir.mkdir(parents=True, exist_ok=True)

    def save(self) -> None:
        self.ensure_dirs()
        data = asdict(self)
        for key in ("wallpapers_dir", "data_dir", "cache_dir", "config_dir"):
            data[key] = str(data[key])
        self.config_file.write_text(
            json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    @classmethod
    def load(cls) -> AppConfig:
        cfg = cls()
        if cfg.config_file.is_file():
            try:
                raw = json.loads(cfg.config_file.read_text(encoding="utf-8"))
                for key in ("wallpapers_dir", "data_dir", "cache_dir", "config_dir"):
                    if key in raw and isinstance(raw[key], str):
                        setattr(cfg, key, Path(raw[key]))
                for key in (
                    "default_min_width",
                    "default_sleep_request",
                    "default_tile_size",
                    "default_tile_pad",
                    "use_fp16",
                    "output_format",
                    "jpeg_quality",
                ):
                    if key in raw:
                        setattr(cfg, key, raw[key])
            except (OSError, ValueError, TypeError):
                pass
        cfg.ensure_dirs()
        return cfg
