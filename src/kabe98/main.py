"""Entry point for kabe98 (desktop GUI today; lazy-loads PyTorch/CUDA)."""

from __future__ import annotations

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kabe98",
        description="Neo-Win98 Wallpaper Downloader & GPU Upscaler",
    )
    parser.add_argument(
        "--theme",
        choices=("auto", "light", "dark"),
        default=None,
        help="Tema visual Neo-Win98 (por defecto usa la preferencia guardada / KDE Plasma).",
    )
    parser.add_argument(
        "--gpu-info",
        action="store_true",
        help="Muestra el estado de CUDA/VRAM detectado y sale.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.gpu_info:
        from kabe98.core.upscaler import query_gpu_status

        st = query_gpu_status(allow_init=True)
        print(
            f"CUDA={st.available} | GPU={st.name} | CUDA_VER={st.cuda_version} | "
            f"VRAM={st.used_vram_mb}/{st.total_vram_mb} MiB"
        )
        return 0 if st.available else 1

    from kabe98.gui.app import run_gui

    return run_gui(theme_mode=args.theme)


if __name__ == "__main__":
    sys.exit(main())
