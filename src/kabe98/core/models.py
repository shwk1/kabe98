"""Curated photo/general and anime upscaling model catalog with SHA-256 verification."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

# .pt (TorchScript) is intentionally blocked to prevent arbitrary code execution via torch.jit.load
MODEL_EXTENSIONS: frozenset[str] = frozenset({".pth", ".safetensors"})
MAX_MODEL_BYTES = 512 * 1024 * 1024  # 512 MiB safety cap


@dataclass(frozen=True)
class ModelSpec:
    id: str
    name: str
    filename: str
    scale: int
    description: str
    category: str = "general"  # "general" | "anime" | "local"
    url: str | None = None
    size_hint_mb: int = 0
    sha256: str | None = None

    @property
    def category_badge(self) -> str:
        if self.category == "anime":
            return "[Anime]"
        if self.category == "general":
            return "[Foto/General]"
        return "[Local]"

    @property
    def requires_pickle_confirmation(self) -> bool:
        """Local .pth files without a pinned SHA-256 require explicit user confirmation."""
        return (
            self.category == "local"
            and self.sha256 is None
            and self.filename.lower().endswith(".pth")
        )


BUILTIN_MODELS: tuple[ModelSpec, ...] = (
    ModelSpec(
        id="realesrgan-x4plus",
        name="RealESRGAN x4plus",
        filename="RealESRGAN_x4plus.pth",
        scale=4,
        category="general",
        description="Modelo general 4x para fotografía, paisajes, arquitectura y juegos (64 MB).",
        url="https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth",
        size_hint_mb=64,
        sha256="4fa0d38905f75ac06eb49a7951b426670021be3018265fd191d2125df9d682f1",
    ),
    ModelSpec(
        id="4x-ultrasharp",
        name="4x-UltraSharp",
        filename="4x-UltraSharp.pth",
        scale=4,
        category="general",
        description="Detalle muy nítido 4x para fotografía, arte digital, renders 3D y juegos (64 MB).",
        url="https://huggingface.co/Kim2091/UltraSharp/resolve/main/4x-UltraSharp.pth",
        size_hint_mb=64,
        sha256="a5812231fc936b42af08a5edba784195495d303d5b3248c24489ef0c4021fe01",
    ),
    ModelSpec(
        id="realesrgan-x4plus-anime-6b",
        name="RealESRGAN x4plus Anime 6B",
        filename="RealESRGAN_x4plus_anime_6B.pth",
        scale=4,
        category="anime",
        description="Rápido y limpio 4x para anime, ilustración y novelas visuales (17 MB).",
        url="https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.2.4/RealESRGAN_x4plus_anime_6B.pth",
        size_hint_mb=17,
        sha256="f872d837d3c90ed2e05227bed711af5671a6fd1c9f7d7e91c911a61f155e99da",
    ),
    ModelSpec(
        id="4x-animesharp",
        name="4x-AnimeSharp",
        filename="4x-AnimeSharp.pth",
        scale=4,
        category="anime",
        description="Muy nítido 4x para anime e ilustración sin suavizado excesivo (64 MB).",
        url="https://huggingface.co/Kim2091/AnimeSharp/resolve/main/4x-AnimeSharp.pth",
        size_hint_mb=64,
        sha256="e7a7de2dafd7331c1992862bbbcd9e9712a9f9f8e6303f0aaa59b4341d359bab",
    ),
    ModelSpec(
        id="realesrgan-x2plus",
        name="RealESRGAN x2plus (2x suave)",
        filename="RealESRGAN_x2plus.pth",
        scale=2,
        category="anime",
        description="Escalado 2x equilibrado para 1280×720 → 2560×1440 en anime o general (64 MB).",
        url="https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.1/RealESRGAN_x2plus.pth",
        size_hint_mb=64,
        sha256="49fafd45f8fd7aa8d31ab2a22d14d91b536c34494a5cfe31eb5d89c2fa266abb",
    ),
)

_BUILTIN_SHA256_BY_FILENAME: dict[str, str] = {
    m.filename: m.sha256 for m in BUILTIN_MODELS if m.sha256
}


@dataclass(frozen=True)
class InstalledModel:
    spec: ModelSpec
    path: Path | None  # None if builtin not yet downloaded

    @property
    def is_installed(self) -> bool:
        return self.path is not None and self.path.is_file()


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(256 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_file_sha256(path: Path, expected_sha256: str) -> None:
    actual = compute_file_sha256(path)
    if actual.lower() != expected_sha256.lower():
        raise ValueError(
            f"Integridad SHA-256 inválida para {path.name}: "
            f"esperado {expected_sha256[:12]}..., obtenido {actual[:12]}..."
        )


def expected_sha256_for_model(path: Path) -> str | None:
    return _BUILTIN_SHA256_BY_FILENAME.get(path.name)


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
                name=file_path.stem,
                filename=file_path.name,
                scale=0,  # Detected dynamically by spandrel on load
                category="local",
                description=f"Modelo local en {models_dir.name}/",
                url=None,
                sha256=None,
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
    hasher = hashlib.sha256()

    try:
        with httpx.Client(follow_redirects=True, timeout=60.0) as client:
            with client.stream("GET", spec.url) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("content-length", "0"))
                if total > MAX_MODEL_BYTES:
                    raise ValueError(f"El modelo excede el límite de {MAX_MODEL_BYTES // (1024*1024)} MB.")
                downloaded = 0
                with tmp.open("wb") as fh:
                    for chunk in resp.iter_bytes(chunk_size=128 * 1024):
                        if cancel_check and cancel_check():
                            raise InterruptedError("Descarga de modelo cancelada.")
                        downloaded += len(chunk)
                        if downloaded > MAX_MODEL_BYTES:
                            raise ValueError("Descarga abortada: tamaño de modelo excede el límite.")
                        fh.write(chunk)
                        hasher.update(chunk)
                        if progress_cb:
                            progress_cb(downloaded, total)

        if spec.sha256 and hasher.hexdigest().lower() != spec.sha256.lower():
            raise ValueError(
                f"SHA-256 inválido al descargar {spec.filename}: "
                f"esperado {spec.sha256[:12]}..., obtenido {hasher.hexdigest()[:12]}..."
            )
        tmp.replace(dest)
        return dest
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
