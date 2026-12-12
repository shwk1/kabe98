"""Global SFW wallpaper search client for Wallhaven API v1 and Konachan with HTTP pooling."""

from __future__ import annotations

import hashlib
import os
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx

from kabe98 import __version__

from .image_ops import format_aspect_label, format_size_human
from .library import unique_dest_path

WALLHAVEN_API = "https://wallhaven.cc/api/v1/search"
KONACHAN_API = "https://konachan.net/post.json"
USER_AGENT = f"kabe98/{__version__} (+https://github.com/shwk1/kabe98)"

MAX_THUMB_BYTES = 15 * 1024 * 1024  # 15 MiB cap for thumbnails/previews
MAX_WALLPAPER_BYTES = 100 * 1024 * 1024  # 100 MiB cap for full wallpapers

WALLHAVEN_CATEGORIES: dict[str, str] = {
    "all": "111",
    "general": "100",
    "anime": "010",
    "people": "001",
}

_client_lock = threading.Lock()
_shared_client: httpx.Client | None = None


def get_http_client() -> httpx.Client:
    """Return a shared connection-pooled httpx.Client (thread-safe)."""
    global _shared_client
    with _client_lock:
        if _shared_client is None or _shared_client.is_closed:
            _shared_client = httpx.Client(
                headers={"User-Agent": USER_AGENT},
                follow_redirects=True,
                timeout=httpx.Timeout(20.0, connect=10.0),
                limits=httpx.Limits(max_connections=16, max_keepalive_connections=10),
            )
        return _shared_client


def close_http_client() -> None:
    """Close the shared httpx.Client cleanly on application shutdown."""
    global _shared_client
    with _client_lock:
        if _shared_client is not None and not _shared_client.is_closed:
            _shared_client.close()
        _shared_client = None


def require_https_url(url: str) -> str:
    clean = url.strip()
    parsed = urlparse(clean)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ValueError(f"URL remota rechazada (solo https://): {url!r}")
    return clean


_require_https_url = require_https_url


@dataclass(frozen=True)
class SearchQuery:
    source: str = "wallhaven"  # "wallhaven" | "konachan"
    query: str = ""
    category: str = "all"  # "all" | "general" | "anime" | "people"
    sorting: str = "toplist"  # "relevance" | "toplist" | "date_added" | "random"
    min_resolution: str = ""  # "" | "1920x1080" | "2560x1440" | "3840x2160"
    orientation: str = "landscape"  # "landscape" | "portrait" | "any"
    page: int = 1
    seed: str = ""  # Wallhaven random pagination seed


@dataclass(frozen=True)
class SearchItem:
    source: str
    item_id: str
    width: int
    height: int
    file_size: int
    thumb_url: str
    preview_url: str
    full_url: str
    page_url: str
    ext: str

    @property
    def filename_stem(self) -> str:
        return f"{self.source}-{self.item_id}"

    @property
    def aspect_label(self) -> str:
        return format_aspect_label(self.width, self.height)

    @property
    def size_human(self) -> str:
        return "?" if self.file_size <= 0 else format_size_human(self.file_size)


@dataclass(frozen=True)
class SearchPage:
    items: list[SearchItem]
    page: int
    last_page: int
    total: int
    seed: str | None = None


def parse_min_resolution(min_resolution: str) -> tuple[int, int]:
    raw = min_resolution.strip().lower()
    if "x" not in raw:
        return (0, 0)
    parts = raw.split("x", 1)
    try:
        return (max(0, int(parts[0])), max(0, int(parts[1])))
    except ValueError:
        return (0, 0)


def build_wallhaven_params(query: SearchQuery) -> dict[str, str]:
    sorting = (
        query.sorting
        if query.sorting in ("relevance", "toplist", "favorites", "date_added", "random")
        else "toplist"
    )
    q_clean = query.query.strip()
    # Wallhaven's toplist always restricts to topRange (default 1M), hiding older titles when searching
    effective_sorting = "favorites" if (q_clean and sorting == "toplist") else sorting
    params: dict[str, str] = {
        "purity": "100",  # Strictly SFW
        "categories": WALLHAVEN_CATEGORIES.get(query.category, "111"),
        "sorting": effective_sorting,
        "page": str(max(1, int(query.page))),
    }
    if q_clean:
        params["q"] = q_clean
    elif effective_sorting == "toplist":
        params["topRange"] = "1M"
    if query.min_resolution.strip():
        params["atleast"] = query.min_resolution.strip()
    if query.orientation in ("landscape", "portrait"):
        params["ratios"] = query.orientation
    if sorting == "random" and query.seed.strip():
        params["seed"] = query.seed.strip()
    return params


def build_konachan_tags(query: SearchQuery) -> str:
    tokens: list[str] = ["rating:safe"]
    raw = query.query.strip()
    if raw:
        cleaned = [
            t.strip().replace(" ", "_")
            for t in raw.replace(",", " ").split()
            if t.strip() and not t.strip().lower().startswith("rating:")
        ]
        tokens.extend(cleaned)
    if query.sorting == "toplist":
        tokens.append("order:score")
    elif query.sorting == "random":
        tokens.append("order:random")
    return " ".join(tokens)


def _ext_from_url(url: str, fallback: str = ".jpg") -> str:
    suffix = Path(urlparse(url).path).suffix.lower()
    return suffix if suffix in (".jpg", ".jpeg", ".png", ".webp", ".bmp") else fallback


def _safe_https_or_empty(url: str) -> str:
    try:
        return _require_https_url(url)
    except ValueError:
        return ""


def search_wallhaven(query: SearchQuery, *, timeout: float = 20.0) -> SearchPage:
    params = build_wallhaven_params(query)
    client = get_http_client()
    resp = client.get(WALLHAVEN_API, params=params, timeout=timeout)
    resp.raise_for_status()
    payload = resp.json()

    data = payload.get("data") or []
    meta = payload.get("meta") or {}
    items: list[SearchItem] = []
    for entry in data:
        full_url = _safe_https_or_empty(str(entry.get("path") or ""))
        if not full_url:
            continue
        thumbs = entry.get("thumbs") or {}
        thumb_url = _safe_https_or_empty(str(thumbs.get("small") or thumbs.get("large") or "")) or full_url
        preview_url = _safe_https_or_empty(str(thumbs.get("large") or thumbs.get("original") or "")) or thumb_url
        items.append(
            SearchItem(
                source="wallhaven",
                item_id=str(entry.get("id") or ""),
                width=int(entry.get("dimension_x") or 0),
                height=int(entry.get("dimension_y") or 0),
                file_size=int(entry.get("file_size") or 0),
                thumb_url=thumb_url,
                preview_url=preview_url,
                full_url=full_url,
                page_url=_safe_https_or_empty(str(entry.get("url") or "")),
                ext=_ext_from_url(full_url),
            )
        )

    seed = str(meta.get("seed") or "").strip() or None
    return SearchPage(
        items=items,
        page=int(meta.get("current_page") or query.page),
        last_page=max(1, int(meta.get("last_page") or 1)),
        total=int(meta.get("total") or len(items)),
        seed=seed,
    )


def search_konachan(query: SearchQuery, *, timeout: float = 20.0) -> SearchPage:
    min_w, min_h = parse_min_resolution(query.min_resolution)
    params = {
        "tags": build_konachan_tags(query),
        "limit": "40",
        "page": str(max(1, int(query.page))),
    }
    client = get_http_client()
    resp = client.get(KONACHAN_API, params=params, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()

    items: list[SearchItem] = []
    for entry in data if isinstance(data, list) else []:
        # Fail-closed SFW enforcement: missing/None rating is rejected
        if str(entry.get("rating") or "").lower() != "s":
            continue
        w = int(entry.get("width") or 0)
        h = int(entry.get("height") or 0)
        if min_w and w < min_w:
            continue
        if min_h and h < min_h:
            continue
        if query.orientation == "landscape" and w <= h:
            continue
        if query.orientation == "portrait" and h <= w:
            continue

        full_url = _safe_https_or_empty(str(entry.get("file_url") or ""))
        if not full_url:
            continue
        thumb_url = _safe_https_or_empty(str(entry.get("preview_url") or entry.get("sample_url") or "")) or full_url
        preview_url = _safe_https_or_empty(str(entry.get("sample_url") or "")) or thumb_url
        post_id = str(entry.get("id") or "")
        items.append(
            SearchItem(
                source="konachan",
                item_id=post_id,
                width=w,
                height=h,
                file_size=int(entry.get("file_size") or 0),
                thumb_url=thumb_url,
                preview_url=preview_url,
                full_url=full_url,
                page_url=f"https://konachan.net/post/show/{post_id}" if post_id else "",
                ext=_ext_from_url(full_url),
            )
        )

    has_more = isinstance(data, list) and len(data) >= 40
    return SearchPage(
        items=items,
        page=max(1, int(query.page)),
        last_page=query.page + 1 if has_more else max(1, int(query.page)),
        total=len(items),
    )


def search_wallpapers(query: SearchQuery, *, timeout: float = 20.0) -> SearchPage:
    if query.source == "konachan":
        return search_konachan(query, timeout=timeout)
    return search_wallhaven(query, timeout=timeout)


def _stream_bounded_bytes(
    url: str,
    *,
    max_bytes: int,
    timeout: float,
) -> bytes:
    safe_url = require_https_url(url)
    client = get_http_client()
    buf = bytearray()
    with client.stream("GET", safe_url, timeout=timeout) as resp:
        resp.raise_for_status()
        # Re-validate final URL after any HTTP redirects (block https -> http downgrade)
        require_https_url(str(resp.url))
        cl = int(resp.headers.get("content-length") or 0)
        if cl > max_bytes:
            raise ValueError(f"Respuesta remota excede el límite de {max_bytes // (1024*1024)} MB.")
        for chunk in resp.iter_bytes(chunk_size=64 * 1024):
            buf.extend(chunk)
            if len(buf) > max_bytes:
                raise ValueError(f"Descarga abortada: supera {max_bytes // (1024*1024)} MB.")
    return bytes(buf)


def stream_to_file(
    url: str,
    dest: Path,
    *,
    max_bytes: int,
    timeout: float = 60.0,
    chunk_size: int = 128 * 1024,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    expected_sha256: str | None = None,
) -> Path:
    """Stream an HTTPS resource atomically to dest with byte cap, redirect check, and optional SHA-256."""
    safe_url = require_https_url(url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.parent / f".{dest.name}.{uuid.uuid4().hex[:8]}.part"
    hasher = hashlib.sha256() if expected_sha256 else None
    client = get_http_client()
    written = 0

    try:
        with client.stream("GET", safe_url, timeout=timeout) as resp:
            resp.raise_for_status()
            require_https_url(str(resp.url))
            total = int(resp.headers.get("content-length") or 0)
            if total > max_bytes:
                raise ValueError(
                    f"El archivo remoto supera el límite de {max_bytes // (1024 * 1024)} MB."
                )
            with tmp.open("wb") as fh:
                for chunk in resp.iter_bytes(chunk_size=chunk_size):
                    if cancel_check and cancel_check():
                        raise InterruptedError("Descarga cancelada por el usuario.")
                    written += len(chunk)
                    if written > max_bytes:
                        raise ValueError(
                            f"Descarga abortada: supera {max_bytes // (1024 * 1024)} MB."
                        )
                    fh.write(chunk)
                    if hasher is not None:
                        hasher.update(chunk)
                    if progress_cb:
                        progress_cb(written, total)

        if hasher is not None and expected_sha256:
            actual = hasher.hexdigest()
            if actual.lower() != expected_sha256.lower():
                raise ValueError(
                    f"SHA-256 inválido al descargar {dest.name}: "
                    f"esperado {expected_sha256[:12]}..., obtenido {actual[:12]}..."
                )
        tmp.replace(dest)
        return dest
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def fetch_cached_image_bytes(
    url: str,
    cache_dir: Path,
    *,
    timeout: float = 15.0,
    max_bytes: int = MAX_THUMB_BYTES,
) -> bytes:
    """Download a thumbnail/preview image with thread-safe disk cache and byte cap."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    cached = cache_dir / f"{digest}.img"
    if cached.is_file():
        try:
            os.utime(cached, None)
        except OSError:
            pass
        return cached.read_bytes()

    content = _stream_bounded_bytes(url, max_bytes=max_bytes, timeout=timeout)
    tmp = cache_dir / f".{digest}.{uuid.uuid4().hex[:8]}.part"
    try:
        tmp.write_bytes(content)
        tmp.replace(cached)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return content


def download_search_item(
    item: SearchItem,
    dest_dir: Path,
    *,
    timeout: float = 60.0,
    max_bytes: int = MAX_WALLPAPER_BYTES,
) -> Path:
    """Download the full-resolution wallpaper into dest_dir safely without collisions."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = unique_dest_path(dest_dir, item.filename_stem, item.ext)
    return stream_to_file(
        item.full_url,
        dest,
        max_bytes=max_bytes,
        timeout=timeout,
    )
