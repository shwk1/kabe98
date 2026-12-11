"""Curated anime upscaling model catalog and local model discovery."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

MODEL_EXTENSIONS: frozenset[str] = frozenset({".pth", ".pt", ".safetensors"})


@dataclass(frozen=True)
class ModelSpec:
    id: str
    name: str
    filename: str
    scale: int
    description: str
    url: str | None = None
    size_hint_mb: int = 0


BUILTIN_MODELS: tuple[ModelSpec, ...] = (
    ModelSpec(
        id="realesrgan-x4plus-anime-6b",
        name="RealESRGAN x4plus Anime 6B",
        filename="RealESRGAN_x4plus_anime_6B.pth",
        scale=4,
        description="Clásico muy rápido y limpio para trazos anime (17 MB).",
        url="https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.2.4/RealESRGAN_x4plus_anime_6B.pth",
        size_hint_mb=17,
    ),
    ModelSpec(
        id="4x-animesharp",
        name="4x-AnimeSharp",
        filename="4x-AnimeSharp.pth",
        scale=4,
        description="Muy nítido para anime/VN clásicos sin suavizado excesivo (67 MB).",
        url="https://huggingface.co/Kim2091/AnimeSharp/resolve/main/4x-AnimeSharp.pth",
        size_hint_mb=67,
    ),
    ModelSpec(
        id="realesrgan-x2plus",
        name="RealESRGAN x2plus (2x suave)",
        filename="RealESRGAN_x2plus.pth",
        scale=2,
        description="Escalado 2x equilibrado para fondos 1280×720 → 2560×1440 (67 MB).",
        url="https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.1/RealESRGAN_x2plus.pth",
        size_hint_mb=67,
    ),
)


@dataclass(frozen=True)
class InstalledModel:
    spec: ModelSpec
    path: Path | None  # None if builtin not yet downloaded

    @property
    def is_installed(self) -> bool:
        return self.path is not None and self.path.is_file()


def list_models(models_dir: Path) -> list[InstalledModel]:
    models_dir.mkdir(parents=True, exist_ok=True)
    result: list[InstalledModel] = []
    known_filenames: set[str] = set()

    for spec in BUILTIN_MODELS:
        known_filenames.add(spec.filename)
        candidate = models_dir / spec.filename
        result.append(
            InstalledModel(
                spec=spec,
                path=candidate if candidate.is_file() else None,
            )
        )

    for file_path in sorted(models_dir.iterdir()):
        if (
            file_path.is_file()
            and file_path.suffix.lower() in MODEL_EXTENSIONS
            and file_path.name not in known_filenames
        ):
            custom = ModelSpec(
                id=f"custom-{file_path.stem}",
                name=f"{file_path.stem} (local)",
                filename=file_path.name,
                scale=0,  # Detected dynamically by spandrel on load
                description=f"Modelo local en {models_dir.name}/",
                url=None,
            )
            result.append(InstalledModel(spec=custom, path=file_path))

    return result


def download_model(
    spec: ModelSpec,
    models_dir: Path,
    *,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> Path:
    if not spec.url:
        raise ValueError(f"El modelo {spec.name} no tiene URL de descarga.")

    models_dir.mkdir(parents=True, exist_ok=True)
    dest = models_dir / spec.filename
    tmp = models_dir / f".{spec.filename}.part"

    with httpx.Client(follow_redirects=True, timeout=60.0) as client:
        with client.stream("GET", spec.url) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length", "0"))
            downloaded = 0
            with tmp.open("wb") as fh:
                for chunk in resp.iter_bytes(chunk_size=128 * 1024):
                    if cancel_check and cancel_check():
                        fh.close()
                        tmp.unlink(missing_ok=True)
                        raise InterruptedError("Descarga de modelo cancelada.")
                    fh.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb:
                        progress_cb(downloaded, total)

    tmp.replace(dest)
    return dest
