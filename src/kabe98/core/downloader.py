"""gallery-dl wrapper for Konachan SFW and local/archive.org pack ingestion."""

from __future__ import annotations

import shutil
import subprocess
import threading
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

from .config import IMAGE_EXTENSIONS


@dataclass(frozen=True)
class DownloadJob:
    tags: list[str]
    limit_per_query: int = 8
    min_width: int = 1280
    horizontal_only: bool = True
    order_historic: bool = True
    date_range: str | None = None  # e.g. "2007-01-01..2009-12-31"
    sleep_request: float = 1.0
    dest_dir: Path = field(default_factory=Path)
    archive_db: Path | None = None
    custom_url: str | None = None


@dataclass
class DownloadResult:
    new_files: list[Path]
    return_code: int
    cancelled: bool = False


def build_konachan_url(
    tag: str | None,
    *,
    order_historic: bool = True,
    date_range: str | None = None,
) -> str:
    """Build a strictly SFW konachan.net URL with optional tag, order:id, and date range."""
    parts: list[str] = ["rating:safe"]
    if tag and tag.strip():
        parts.append(quote(tag.strip(), safe="()!_-"))
    if order_historic:
        parts.append("order:id")
    if date_range and date_range.strip():
        parts.append(f"date:{date_range.strip()}")
    query = "+".join(parts)
    return f"https://konachan.net/post?tags={query}"


def build_gallery_dl_cmd(
    url: str,
    *,
    dest_dir: Path,
    limit: int,
    min_width: int,
    horizontal_only: bool,
    sleep_request: float,
    archive_db: Path | None,
) -> list[str]:
    binary = shutil.which("gallery-dl")
    if not binary:
        raise FileNotFoundError(
            "gallery-dl no está instalado en PATH. Ejecuta kabe98 dentro de `nix develop`."
        )

    filter_parts: list[str] = []
    if min_width > 0:
        filter_parts.append(f"width >= {int(min_width)}")
    if horizontal_only:
        filter_parts.append("width > height")

    cmd: list[str] = [
        binary,
        "--range",
        f"1-{max(1, int(limit))}",
        "--sleep-request",
        str(max(0.5, float(sleep_request))),
    ]
    if filter_parts:
        cmd.extend(["--filter", " and ".join(filter_parts)])
    if archive_db is not None:
        archive_db.parent.mkdir(parents=True, exist_ok=True)
        cmd.extend(["--download-archive", str(archive_db)])

    cmd.extend(
        [
            "-o",
            f"base-directory={dest_dir}",
            "-o",
            "directory=[]",
            url,
        ]
    )
    return cmd


def _snapshot_images(directory: Path) -> set[Path]:
    if not directory.is_dir():
        return set()
    return {
        p
        for p in directory.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    }


def run_download_job(
    job: DownloadJob,
    *,
    log_cb: Callable[[str], None] | None = None,
    file_cb: Callable[[Path], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> DownloadResult:
    job.dest_dir.mkdir(parents=True, exist_ok=True)
    before = _snapshot_images(job.dest_dir)
    emitted: set[Path] = set()

    urls: list[tuple[str, str]] = []
    if job.custom_url and job.custom_url.strip():
        urls.append(("URL", job.custom_url.strip()))
    elif job.tags:
        for tag in job.tags:
            clean = tag.strip()
            if not clean:
                continue
            urls.append(
                (
                    clean,
                    build_konachan_url(
                        clean,
                        order_historic=job.order_historic,
                        date_range=job.date_range,
                    ),
                )
            )
    else:
        urls.append(
            (
                "histórico",
                build_konachan_url(
                    None,
                    order_historic=job.order_historic,
                    date_range=job.date_range,
                ),
            )
        )

    last_rc = 0
    cancelled = False
    skipped_total = 0

    for label, url in urls:
        if cancel_event and cancel_event.is_set():
            cancelled = True
            break

        if log_cb:
            log_cb(f">>> [{label}] {url}")

        # When archive_db is enabled, widen gallery-dl's scan range so already-archived
        # items are skipped and we still fetch up to limit_per_query *new* files.
        scan_limit = (
            max(job.limit_per_query * 20, 200)
            if job.archive_db is not None
            else job.limit_per_query
        )
        cmd = build_gallery_dl_cmd(
            url,
            dest_dir=job.dest_dir,
            limit=scan_limit,
            min_width=job.min_width,
            horizontal_only=job.horizontal_only,
            sleep_request=job.sleep_request,
            archive_db=job.archive_db,
        )

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        assert proc.stdout is not None
        new_in_query = 0
        reached_limit = False

        for line in proc.stdout:
            if cancel_event and cancel_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                cancelled = True
                if log_cb:
                    log_cb("[CANCELADO] Descarga detenida por el usuario.")
                break
            stripped = line.rstrip()
            if not stripped:
                continue
            if stripped.startswith("#"):
                skipped_total += 1
                if log_cb:
                    log_cb(stripped)
                continue
            if log_cb:
                log_cb(stripped)
            candidate = Path(stripped.lstrip("* ").strip())
            if (
                candidate.suffix.lower() in IMAGE_EXTENSIONS
                and candidate.is_file()
                and candidate not in emitted
            ):
                emitted.add(candidate)
                new_in_query += 1
                if file_cb:
                    file_cb(candidate)
                if new_in_query >= job.limit_per_query:
                    reached_limit = True
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    break

        if cancelled:
            break
        if reached_limit:
            last_rc = 0
        else:
            last_rc = proc.wait()
            if last_rc != 0 and log_cb:
                log_cb(f"[AVISO] gallery-dl finalizó con código {last_rc} para '{label}'.")

    if skipped_total > 0 and log_cb:
        log_cb(
            f"[INFO] {skipped_total} archivo(s) saltado(s) porque ya existían en .archive.sqlite3."
        )

    after = _snapshot_images(job.dest_dir)
    new_files = sorted(after - before, key=lambda p: p.stat().st_mtime)
    return DownloadResult(
        new_files=new_files,
        return_code=last_rc,
        cancelled=cancelled,
    )


def collect_local_images(paths: list[Path], extract_dir: Path | None = None) -> list[Path]:
    """Collect image files from dropped files, folders, or .zip packs (e.g. archive.org)."""
    found: list[Path] = []
    seen: set[Path] = set()

    def _add(p: Path) -> None:
        resolved = p.resolve()
        if resolved not in seen and p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS:
            seen.add(resolved)
            found.append(p)

    for raw in paths:
        if raw.is_file():
            if raw.suffix.lower() == ".zip" and extract_dir is not None:
                found.extend(extract_zip_images(raw, extract_dir))
            else:
                _add(raw)
        elif raw.is_dir():
            for child in sorted(raw.rglob("*")):
                if child.is_file() and child.suffix.lower() in IMAGE_EXTENSIONS:
                    _add(child)

    return found


def extract_zip_images(zip_path: Path, dest_root: Path) -> list[Path]:
    """Safely extract image files from a ZIP pack (blocks path traversal)."""
    target_dir = dest_root / zip_path.stem
    target_dir.mkdir(parents=True, exist_ok=True)
    extracted: list[Path] = []

    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            member_path = Path(member.filename)
            if member_path.suffix.lower() not in IMAGE_EXTENSIONS:
                continue
            # Flatten safely by basename to avoid zip-slip / path traversal
            safe_name = member_path.name
            if not safe_name or safe_name in (".", ".."):
                continue
            out_path = target_dir / safe_name
            counter = 1
            while out_path.exists():
                out_path = target_dir / f"{member_path.stem}_{counter}{member_path.suffix}"
                counter += 1
            with zf.open(member, "r") as src, out_path.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted.append(out_path)

    return extracted
