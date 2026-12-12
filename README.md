# kabe98 — Neo-Win98 Wallpaper Studio

**kabe98** es una app de escritorio para **NixOS** y **KDE Plasma 6** con estética **Neo-Win98** (`Win98Classic` y `Win98Dark`). Permite buscar fondos de pantalla SFW de cualquier tema (paisajes, fotografía, videojuegos, arte, minimalismo o anime), escalarlos en GPU (**RTX 5070 Ti Laptop** con **PyTorch CUDA** y **Spandrel**) y gestionar `~/Pictures/Wallpapers`.

## Cómo ejecutarlo en NixOS

```bash
./kabe98.sh
```

También puedes iniciarlo desde `nix develop`:

```bash
nix develop --command uv run kabe98
```

Opciones disponibles:
- `kabe98 --gpu-info`: muestra el estado de CUDA y la VRAM disponible.
- `kabe98 --theme light` o `--theme dark`: fija `Win98Classic` o `Win98Dark` (por defecto sigue el tema activo de KDE Plasma).

## Arquitectura del proyecto

El proyecto separa el núcleo de la interfaz para añadir una TUI en el futuro sin duplicar lógica:

- `src/kabe98/core/`: contiene la lógica independiente de Qt (`config.py`, `search.py`, `downloader.py`, `upscaler.py`, `models.py`, `image_ops.py` y `library.py`).
- `src/kabe98/gui/`: implementa la interfaz Qt6 (`PySide6`, estilo `Fusion`, esquinas `0px`, `Iosevka Aile` y `DepartureMono Nerd Font`) en cuatro pestañas:
  1. **Explorar y Descargar**: incluye un buscador SFW para **Wallhaven** y **Konachan** con filtros esenciales (categoría, orden, resolución mínima y orientación), grilla paginada de miniaturas antes de descargar y dos acciones rápidas (guardar directo en `~/Pictures/Wallpapers` o descargar para escalar en GPU). Mantiene además un modo de lote y URL directa con `gallery-dl` (incluidos `archive.org` y presets opcionales de anime 2000s).
  2. **Escalar (GPU)**: procesa lotes en GPU (FP16 con *tiling* para 12 GB VRAM), ofrece modelos descargables en un clic clasificados en `[Foto/General]` (`RealESRGAN x4plus`, `4x-UltraSharp`) y `[Anime]` (`RealESRGAN x4plus Anime 6B`, `4x-AnimeSharp`, `RealESRGAN x2plus`), y carga archivos `.pth` o `.safetensors` locales.
  3. **Comparar y aprobar**: ofrece un divisor interactivo antes y después con zoom sincronizado y recorte manual opcional (`16:9`, `16:10`, `4:3`) antes de guardar en `~/Pictures/Wallpapers`.
  4. **Colección**: lista la carpeta plana `~/Pictures/Wallpapers`, protege los symlinks de NixOS (`/nix/store`), envía fondos al escalador y los aplica en Plasma.
