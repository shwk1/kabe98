"""Mutation-hardened core unit tests for kabe98."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from PIL import Image

from kabe98.core.config import AppConfig
from kabe98.core.downloader import (
    DownloadJob,
    DownloadResult,
    _snapshot_images,
    build_gallery_dl_cmd,
    build_konachan_url,
    collect_local_images,
    extract_zip_images,
    validate_http_url,
)
from kabe98.core.image_ops import (
    ImageInfo,
    apply_normalized_crop,
    compute_aspect_crop_box,
    compute_proportional_target,
    inspect_image,
    save_image,
)
from kabe98.core.library import (
    approve_to_wallpapers,
    list_wallpapers,
    trash_wallpaper,
)
from kabe98.core.models import (
    BUILTIN_MODELS,
    MODEL_EXTENSIONS,
    ModelSpec,
    verify_file_sha256,
)
from kabe98.core.search import (
    SearchItem,
    SearchQuery,
    build_konachan_tags,
    build_wallhaven_params,
    parse_min_resolution,
)

# ---------------------------------------------------------------------------
# image_ops.py
# ---------------------------------------------------------------------------


def test_image_info_defaults_and_low_res_boundaries() -> None:
    hd = ImageInfo(Path("a.png"), width=1920, height=1080, size_bytes=100, fmt="PNG")
    assert hd.is_symlink is False
    assert hd.is_protected is False
    assert hd.is_low_res is False

    narrow = ImageInfo(Path("b.png"), width=1919, height=1080, size_bytes=100, fmt="PNG")
    assert narrow.is_low_res is True

    short = ImageInfo(Path("c.png"), width=1920, height=1079, size_bytes=100, fmt="PNG")
    assert short.is_low_res is True


@pytest.mark.parametrize(
    ("w", "h", "expected"),
    [
        (0, 1080, "?"),
        (1920, 0, "?"),
        (-10, 100, "?"),
        (1920, 1080, "16:9"),
        (1366, 768, "16:9"),
        (1920, 1200, "16:10"),
        (1024, 768, "4:3"),
        (1025, 768, "4:3"),
        (1280, 1024, "5:4"),
        (1281, 1024, "5:4"),
        (2560, 1080, "21:9"),
        (300, 200, "3:2"),
        (1000, 333, "3.00:1"),
        (33, 32, "1.03:1"),
        (32, 33, "0.97:1"),
        (32, 31, "32:31"),
        (31, 32, "31:32"),
    ],
)
def test_image_info_aspect_label_branches(w: int, h: int, expected: str) -> None:
    info = ImageInfo(Path("x.png"), width=w, height=h, size_bytes=10, fmt="PNG")
    assert info.aspect_label == expected


def test_image_info_size_human_units() -> None:
    assert ImageInfo(Path("a"), 1, 1, 0, "PNG").size_human == "0 B"
    assert ImageInfo(Path("a"), 1, 1, 512, "PNG").size_human == "512 B"
    assert ImageInfo(Path("a"), 1, 1, 1024, "PNG").size_human == "1.0 KB"
    assert ImageInfo(Path("a"), 1, 1, 1024 * 1024, "PNG").size_human == "1.0 MB"
    assert ImageInfo(Path("a"), 1, 1, 2 * 1024**3, "PNG").size_human == "2.0 GB"


def test_inspect_image_regular_and_non_nix_symlink(tmp_path: Path) -> None:
    real = tmp_path / "real.png"
    Image.new("RGB", (64, 48), (1, 2, 3)).save(real)

    info = inspect_image(real)
    assert info.width == 64
    assert info.height == 48
    assert info.fmt == "PNG"
    assert info.size_bytes > 0
    assert info.is_symlink is False
    assert info.is_protected is False

    link = tmp_path / "link.png"
    link.symlink_to(real)
    link_info = inspect_image(link)
    assert link_info.is_symlink is True
    assert link_info.is_protected is False

    # PNG content saved with .jpg extension: format must come from PIL (PNG), not suffix
    mismatched = tmp_path / "actually_png.jpg"
    Image.new("RGB", (16, 16), (9, 9, 9)).save(mismatched, format="PNG")
    assert inspect_image(mismatched).fmt == "PNG"


def test_proportional_target_cover_fit_and_invalid() -> None:
    assert compute_proportional_target(0, 768, 2560, 1440) == (2560, 1440)
    assert compute_proportional_target(1024, 0, 2560, 1440) == (2560, 1440)
    assert compute_proportional_target(-1, 768, 2560, 1440) == (2560, 1440)

    # Cover 4:3 onto 2560x1440 -> 2560x1920
    assert compute_proportional_target(1024, 768, 2560, 1440, cover=True) == (2560, 1920)
    # Fit 4:3 inside 2560x1440 -> 1920x1440
    assert compute_proportional_target(1024, 768, 2560, 1440, cover=False) == (1920, 1440)
    # Wide 2000x500 onto 1000x1000 -> cover=4000x1000, fit=1000x250
    assert compute_proportional_target(2000, 500, 1000, 1000, cover=True) == (4000, 1000)
    assert compute_proportional_target(2000, 500, 1000, 1000, cover=False) == (1000, 250)


def test_apply_normalized_crop_exact_region_and_pixels() -> None:
    img = Image.new("RGB", (200, 100), (0, 0, 0))
    for y in range(20, 80):
        for x in range(50, 150):
            img.putpixel((x, y), (255, 10, 20))

    cropped = apply_normalized_crop(img, (0.25, 0.2, 0.75, 0.8))
    assert cropped.size == (100, 60)
    assert cropped.getpixel((0, 0)) == (255, 10, 20)
    assert cropped.getpixel((99, 59)) == (255, 10, 20)

    # Tiny/degenerate box still produces at least 1x1
    tiny = apply_normalized_crop(img, (0.5, 0.5, 0.5, 0.5))
    assert tiny.width >= 1 and tiny.height >= 1


def test_aspect_crop_box_all_orientations_and_invalid() -> None:
    assert compute_aspect_crop_box(0, 100, 16 / 9) == (0.0, 0.0, 1.0, 1.0)
    assert compute_aspect_crop_box(100, 0, 16 / 9) == (0.0, 0.0, 1.0, 1.0)
    assert compute_aspect_crop_box(100, 100, 0.0) == (0.0, 0.0, 1.0, 1.0)
    assert compute_aspect_crop_box(1920, 1080, 16 / 9) == (0.0, 0.0, 1.0, 1.0)
    assert compute_aspect_crop_box(1921, 1080, 16 / 9) == (0.0, 0.0, 1.0, 1.0)

    # Taller image (4:3 -> 16:9) with non-centered anchor_y=0.25
    x0, y0, x1, y1 = compute_aspect_crop_box(4096, 3072, 16 / 9, anchor_y=0.25)
    assert (x0, x1) == (0.0, 1.0)
    expected_h = (4 / 3) / (16 / 9)  # 0.75
    assert y0 == pytest.approx((1.0 - expected_h) * 0.25)
    assert y1 == pytest.approx(y0 + expected_h)

    # Wider image (21:9 -> 4:3) with non-centered anchor_x=0.25
    wx0, wy0, wx1, wy1 = compute_aspect_crop_box(2560, 1080, 4 / 3, anchor_x=0.25)
    assert (wy0, wy1) == (0.0, 1.0)
    expected_w = (4 / 3) / (2560 / 1080)
    assert wx0 == pytest.approx((1.0 - expected_w) * 0.25)
    assert wx1 == pytest.approx(wx0 + expected_w)


def test_save_image_formats_and_parent_creation(tmp_path: Path) -> None:
    img = Image.new("RGBA", (32, 24), (10, 20, 30, 255))

    p_png = save_image(img, tmp_path / "lvl1" / "lvl2" / "a.png", fmt="png")
    assert p_png == tmp_path / "lvl1" / "lvl2" / "a.png"
    assert Image.open(p_png).format == "PNG"
    # Second save into same existing directory verifies exist_ok=True
    p_png2 = save_image(img, tmp_path / "lvl1" / "lvl2" / "a2.png", fmt="png")
    assert p_png2.is_file()

    p_jpg = save_image(img, tmp_path / "b.jpg", fmt="jpg", quality=90)
    assert p_jpg == tmp_path / "b.jpg"
    assert Image.open(p_jpg).format == "JPEG"

    p_webp = save_image(img, tmp_path / "c.webp", fmt="webp", quality=90)
    assert p_webp == tmp_path / "c.webp"
    assert Image.open(p_webp).format == "WEBP"


# ---------------------------------------------------------------------------
# library.py
# ---------------------------------------------------------------------------


def test_list_wallpapers_missing_dir_and_filters(tmp_path: Path) -> None:
    assert list_wallpapers(tmp_path / "nonexistent") == []

    (tmp_path / ".hidden.png").write_bytes(b"ignore")
    (tmp_path / "notes.txt").write_text("hi", encoding="utf-8")
    (tmp_path / "subdir").mkdir()
    (tmp_path / "corrupt.png").write_bytes(b"not-a-png")
    valid = tmp_path / "ok.png"
    Image.new("RGB", (64, 48), (0, 128, 128)).save(valid)

    items = list_wallpapers(tmp_path)
    assert [i.path for i in items] == [valid]


def test_approve_to_wallpapers_pil_path_copy_and_convert(tmp_path: Path) -> None:
    dest_dir = tmp_path / "lvl1" / "wallpapers"
    img = Image.new("RGB", (64, 48), (0, 128, 128))
    p1 = approve_to_wallpapers(img, dest_dir, stem="chobits-4x", fmt="png")
    p2 = approve_to_wallpapers(img, dest_dir, stem="chobits-4x", fmt="png")
    assert p1.name == "chobits-4x.png"
    assert p2.name == "chobits-4x_1.png"

    # Approve from Path with same extension (direct copy)
    p3 = approve_to_wallpapers(p1, dest_dir, stem="copied", fmt="png")
    assert p3.name == "copied.png"
    assert Image.open(p3).format == "PNG"

    # Approve from Path with different extension (re-encode to JPEG)
    p4 = approve_to_wallpapers(p1, dest_dir, stem="converted", fmt="jpg")
    assert p4.name == "converted.jpg"
    assert Image.open(p4).format == "JPEG"


def test_trash_wallpaper_moves_file_handles_collision_and_symlinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    # 1. Normal file -> moved to Trash/files + .trashinfo created
    f1 = tmp_path / "wall.png"
    f1.write_bytes(b"img1")
    t1 = trash_wallpaper(f1)
    assert not f1.exists()
    assert t1 == fake_home / ".local/share/Trash/files/wall.png"
    assert t1.read_bytes() == b"img1"
    info1 = fake_home / ".local/share/Trash/info/wall.png.trashinfo"
    assert info1.is_file()
    assert "[Trash Info]" in info1.read_text(encoding="utf-8")

    # 2. Collision in Trash -> wall_1.png
    f2 = tmp_path / "wall.png"
    f2.write_bytes(b"img2")
    t2 = trash_wallpaper(f2)
    assert t2 == fake_home / ".local/share/Trash/files/wall_1.png"
    assert (fake_home / ".local/share/Trash/info/wall_1.png.trashinfo").is_file()

    # 3. Non-/nix/store symlink -> allowed to trash
    real = tmp_path / "target.png"
    real.write_bytes(b"real")
    sym = tmp_path / "user_link.png"
    sym.symlink_to(real)
    t3 = trash_wallpaper(sym)
    assert not sym.exists()
    assert t3.name == "user_link.png"

    # 4. /nix/store symlink -> refused
    nix_link = tmp_path / "win98-wallpaper.jpg"
    nix_link.symlink_to("/nix/store/fake-hash-wallpaper/win98-wallpaper.jpg")
    with pytest.raises(PermissionError, match="NixOS"):
        trash_wallpaper(nix_link)


# ---------------------------------------------------------------------------
# downloader.py
# ---------------------------------------------------------------------------


def test_download_dataclasses_defaults() -> None:
    job = DownloadJob(tags=["kanon"])
    assert job.horizontal_only is True
    assert job.order_historic is True
    res = DownloadResult(new_files=[], return_code=0)
    assert res.cancelled is False


def test_konachan_url_sfw_and_combinations() -> None:
    full = build_konachan_url("kanon", order_historic=True, date_range="2007-01-01..2009-12-31")
    assert full == "https://konachan.net/post?tags=rating:safe+kanon+order:id+date:2007-01-01..2009-12-31"

    no_tag = build_konachan_url(None, order_historic=False, date_range=None)
    assert no_tag == "https://konachan.net/post?tags=rating:safe"

    blank_tag = build_konachan_url("   ", order_historic=True, date_range="  ")
    assert blank_tag == "https://konachan.net/post?tags=rating:safe+order:id"


def test_gallery_dl_cmd_filters_and_archive_dir_creation(tmp_path: Path) -> None:
    archive = tmp_path / "lvl1" / "nested_db" / ".archive.sqlite3"
    cmd = build_gallery_dl_cmd(
        "https://konachan.net/post?tags=rating:safe+kanon+order:id",
        dest_dir=tmp_path,
        limit=8,
        min_width=1280,
        horizontal_only=True,
        sleep_request=1.0,
        archive_db=archive,
    )
    assert archive.parent.is_dir()
    # Second call with existing archive parent verifies exist_ok=True
    cmd_repeat = build_gallery_dl_cmd(
        "https://konachan.net/post?tags=rating:safe+kanon+order:id",
        dest_dir=tmp_path,
        limit=8,
        min_width=1280,
        horizontal_only=True,
        sleep_request=1.0,
        archive_db=archive,
    )
    assert cmd_repeat == cmd
    assert "--range" in cmd and "1-8" in cmd
    assert "--sleep-request" in cmd
    assert "--filter" in cmd and "width >= 1280 and width > height" in cmd
    assert "--download-archive" in cmd and str(archive) in cmd
    assert "directory=[]" in cmd

    # Without min_width, horizontal_only, or archive_db
    cmd2 = build_gallery_dl_cmd(
        "https://konachan.net/post?tags=rating:safe",
        dest_dir=tmp_path,
        limit=5,
        min_width=0,
        horizontal_only=False,
        sleep_request=1.0,
        archive_db=None,
    )
    assert "--filter" not in cmd2
    assert "--download-archive" not in cmd2


def test_snapshot_images_and_collect_local_images(tmp_path: Path) -> None:
    assert _snapshot_images(tmp_path / "does_not_exist") == set()

    img1 = tmp_path / "a.png"
    Image.new("RGB", (16, 16), (1, 2, 3)).save(img1)
    txt = tmp_path / "readme.txt"
    txt.write_text("x", encoding="utf-8")
    sub = tmp_path / "sub"
    sub.mkdir()
    img2 = sub / "b.jpg"
    Image.new("RGB", (16, 16), (4, 5, 6)).save(img2)
    (sub / "ignore.md").write_text("no", encoding="utf-8")

    snap = _snapshot_images(tmp_path)
    assert snap == {img1}

    # Build a zip pack too
    zpath = tmp_path / "pack.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.write(img1, arcname="in_zip.png")

    # Collect with duplicates, dir, txt, and zip
    collected = collect_local_images(
        [img1, img1, txt, sub, zpath],
        extract_dir=tmp_path / "extracted",
    )
    names = [p.name for p in collected]
    assert names == ["a.png", "b.jpg", "in_zip.png"]

    # Without extract_dir, zip is ignored (not returned as image)
    collected_no_extract = collect_local_images([zpath], extract_dir=None)
    assert collected_no_extract == []


def test_zip_extraction_blocks_traversal_and_handles_collisions(tmp_path: Path) -> None:
    zpath = tmp_path / "pack.zip"
    img_bytes_path = tmp_path / "sample.png"
    Image.new("RGB", (32, 32), (255, 0, 0)).save(img_bytes_path)

    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("folder/", "")
        zf.write(img_bytes_path, arcname="../../evil.png")
        zf.write(img_bytes_path, arcname="sub/evil.png")
        zf.writestr("readme.txt", "ignore me")

    out_dir = tmp_path / "extracted"
    files = extract_zip_images(zpath, out_dir)
    assert [f.name for f in files] == ["evil.png", "evil_1.png"]
    assert all(f.parent == out_dir / "pack" for f in files)


# ---------------------------------------------------------------------------
# search.py & models.py
# ---------------------------------------------------------------------------


def test_wallhaven_params_always_sfw_and_apply_filters() -> None:
    q = SearchQuery(
        source="wallhaven",
        query="cyberpunk city",
        category="general",
        sorting="relevance",
        min_resolution="2560x1440",
        orientation="landscape",
        page=2,
    )
    params = build_wallhaven_params(q)
    assert params["purity"] == "100"
    assert params["categories"] == "100"
    assert params["sorting"] == "relevance"
    assert params["q"] == "cyberpunk city"
    assert params["atleast"] == "2560x1440"
    assert params["ratios"] == "landscape"
    assert params["page"] == "2"


def test_konachan_search_tags_always_safe_and_parse_res() -> None:
    q = SearchQuery(source="konachan", query="night, sky", sorting="toplist")
    tags = build_konachan_tags(q)
    assert tags == "rating:safe night sky order:score"
    assert parse_min_resolution("2560x1440") == (2560, 1440)
    assert parse_min_resolution("") == (0, 0)
    assert parse_min_resolution("invalid") == (0, 0)


def test_search_item_metadata_and_builtin_model_categories() -> None:
    item = SearchItem(
        source="wallhaven",
        item_id="9oe8yd",
        width=3840,
        height=2160,
        file_size=2 * 1024 * 1024,
        thumb_url="https://example.com/t.jpg",
        preview_url="https://example.com/p.jpg",
        full_url="https://example.com/f.jpg",
        page_url="https://example.com",
        ext=".jpg",
    )
    assert item.filename_stem == "wallhaven-9oe8yd"
    assert item.aspect_label == "16:9"
    assert item.size_human == "2.0 MB"

    badges = {m.category_badge for m in BUILTIN_MODELS}
    assert "[Foto/General]" in badges
    assert "[Anime]" in badges


# ---------------------------------------------------------------------------
# P0 / P1 / P2 security, config & hardening tests
# ---------------------------------------------------------------------------


def test_gallery_dl_blocks_flag_injection_and_non_http_urls(tmp_path: Path) -> None:
    for bad in ("--exec=id", "-c /etc/passwd", "file:///etc/passwd", "ftp://example.com/a"):
        with pytest.raises(ValueError):
            validate_http_url(bad)
        with pytest.raises(ValueError):
            build_gallery_dl_cmd(
                bad,
                dest_dir=tmp_path,
                limit=1,
                min_width=0,
                horizontal_only=False,
                sleep_request=1.0,
                archive_db=None,
            )

    cmd = build_gallery_dl_cmd(
        "https://konachan.net/post?tags=rating:safe",
        dest_dir=tmp_path,
        limit=2,
        min_width=0,
        horizontal_only=False,
        sleep_request=1.0,
        archive_db=None,
    )
    assert "--ignore-config" in cmd
    assert cmd[-2] == "--"
    assert cmd[-1] == "https://konachan.net/post?tags=rating:safe"


def test_sfw_override_attempts_are_stripped() -> None:
    url = build_konachan_url("rating:explicit", order_historic=False, date_range="2008&evil=1")
    assert "rating:explicit" not in url
    assert "rating:safe" in url
    assert "&evil=1" not in url

    tags = build_konachan_tags(SearchQuery(source="konachan", query="rating:explicit kanon"))
    assert tags == "rating:safe kanon order:score"


def test_zip_bomb_limits_are_enforced(tmp_path: Path) -> None:
    zpath = tmp_path / "bomb.zip"
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.png", b"\x00" * (2 * 1024 * 1024))

    with pytest.raises(ValueError, match="límite"):
        extract_zip_images(zpath, tmp_path / "out", max_single_bytes=1024 * 1024)

    zcount = tmp_path / "many.zip"
    with zipfile.ZipFile(zcount, "w") as zf:
        for i in range(5):
            zf.writestr(f"img_{i}.png", b"abc")

    with pytest.raises(ValueError, match="límite seguro"):
        extract_zip_images(zcount, tmp_path / "out2", max_files=3)


def test_models_sha256_and_pt_blocked(tmp_path: Path) -> None:
    assert ".pt" not in MODEL_EXTENSIONS
    assert ".safetensors" in MODEL_EXTENSIONS
    assert all(m.sha256 and len(m.sha256) == 64 for m in BUILTIN_MODELS)

    sample = tmp_path / "fake.pth"
    sample.write_bytes(b"corrupt weights")
    with pytest.raises(ValueError, match="SHA-256"):
        verify_file_sha256(sample, "0" * 64)

    local_pth = ModelSpec("c1", "custom", "my.pth", 0, "local", category="local")
    local_st = ModelSpec("c2", "custom", "my.safetensors", 0, "local", category="local")
    assert local_pth.requires_pickle_confirmation is True
    assert local_st.requires_pickle_confirmation is False


def test_config_sanitization_persistence_and_upscaled_cleanup(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.json"
    cfg_file.write_text(
        '{"default_tile_size": 0, "output_format": "exe", "theme_mode": "bogus", "jpeg_quality": 999}',
        encoding="utf-8",
    )
    cfg = AppConfig.load(config_file=cfg_file)
    assert cfg.default_tile_size == 64
    assert cfg.output_format == "png"
    assert cfg.theme_mode == "auto"
    assert cfg.jpeg_quality == 100

    cfg.cache_dir = tmp_path / "cache"
    cfg.config_dir = tmp_path / "cfg"
    cfg.ensure_dirs()
    orphan = cfg.upscaled_dir / "orphan_4x.png"
    orphan.write_bytes(b"tmp")
    assert cfg.cleanup_upscaled_cache() == 1
    assert not orphan.exists()

    cfg.use_fp16 = False
    cfg.theme_mode = "dark"
    cfg.last_model_id = "4x-ultrasharp"
    cfg.save()
    reloaded = AppConfig.load(config_file=cfg.config_file)
    assert reloaded.use_fp16 is False
    assert reloaded.theme_mode == "dark"
    assert reloaded.last_model_id == "4x-ultrasharp"


def test_trash_respects_xdg_data_home_and_rejects_invalid_format(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    xdg = tmp_path / "custom_xdg_data"
    monkeypatch.setenv("XDG_DATA_HOME", str(xdg))
    f = tmp_path / "pic.png"
    f.write_bytes(b"123")
    moved = trash_wallpaper(f)
    assert moved == xdg / "Trash" / "files" / "pic.png"

    with pytest.raises(ValueError, match="Formato"):
        approve_to_wallpapers(Image.new("RGB", (8, 8)), tmp_path, stem="x", fmt="exe")
