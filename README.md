# kabe98 — Neo-Win98 Anime Wallpaper Studio

**kabe98** es una app de escritorio para **NixOS** y **KDE Plasma 6** con estética **Neo-Win98** (`Win98Classic` y `Win98Dark`). Descarga fondos anime SFW de 2000–2008 desde `konachan.net` y `archive.org`, los escala en GPU (**RTX 5070 Ti Laptop** con **PyTorch CUDA** y **Spandrel**) y gestiona `~/Pictures/Wallpapers`.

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

- `src/kabe98/core/`: contiene la lógica independiente de Qt (`config.py`, `downloader.py`, `upscaler.py`, `models.py`, `image_ops.py` y `library.py`).
- `src/kabe98/gui/`: implementa la interfaz Qt6 (`PySide6`, estilo `Fusion`, esquinas `0px`, `Iosevka Aile` y `DepartureMono Nerd Font`) en cuatro pestañas:
  1. **Descargar (SFW)**: descarga fondos con `gallery-dl` usando presets de los 2000, evita duplicados con `~/Pictures/Wallpapers/.archive.sqlite3`, respeta la pausa entre peticiones y muestra una vista previa en vivo.
  2. **Escalar (GPU)**: procesa lotes en GPU (FP16 con *tiling* para 12 GB VRAM), descarga modelos anime en un clic (`RealESRGAN_x4plus_anime_6B`, `4x-AnimeSharp`, `RealESRGAN_x2plus`) y carga archivos `.pth` o `.safetensors` locales.
  3. **Comparar y aprobar**: ofrece un divisor interactivo antes y después con zoom sincronizado y recorte manual opcional (`16:9`, `16:10`, `4:3`) antes de guardar en `~/Pictures/Wallpapers`.
  4. **Colección**: lista la carpeta plana `~/Pictures/Wallpapers`, protege los symlinks de NixOS (`/nix/store`), envía fondos al escalador y los aplica en Plasma.
