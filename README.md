# kabe98 — Neo-Win98 Wallpaper Studio `v1.1.2 "Ñio"`

**kabe98** es una app de escritorio para **NixOS** y **KDE Plasma 6** con estética **Neo-Win98** (`Win98Classic` y `Win98Dark`). Permite buscar fondos de pantalla SFW de cualquier tema (paisajes, fotografía, videojuegos, arte, minimalismo o anime), escalarlos en GPU (**PyTorch CUDA** + **Spandrel**), compararlos antes y después, y gestionar `~/Pictures/Wallpapers`.

## Cómo ejecutarlo en NixOS

```bash
./kabe98.sh
```

También puedes iniciarlo desde `nix develop`:

```bash
nix develop --command uv run kabe98
```

Opciones de CLI:
- `kabe98 --gpu-info`: muestra el estado de CUDA y la VRAM disponible.
- `kabe98 --theme light` o `--theme dark`: fija `Win98Classic` o `Win98Dark` (por defecto sigue el tema activo de KDE Plasma).

## Atajos de teclado

- `Ctrl+1..4`: cambia entre las 4 pestañas.
- `Ctrl+F`: enfoca el buscador en **Explorar** o **Colección**.
- `0` / `1` / `2`: zoom **Ajustar / 100% / 200%** en el Comparador.
- `Enter`: aprueba y guarda el fondo activo en el Comparador.
- `Supr`: descarta el elemento seleccionado (bandeja, cola, comparador o papelera en Colección).

## Rutas XDG

- **Fondos finales (carpeta plana):** `~/Pictures/Wallpapers` (protege symlinks de `/nix/store`).
- **Configuración:** `~/.config/kabe98/config.json`.
- **Modelos GPU (verificados con SHA-256):** `~/.local/share/kabe98/models/`.
- **Caché temporal (miniaturas LRU 256 MB, staging y upscaled):** `~/.cache/kabe98/`.

## Arquitectura

El núcleo (`src/kabe98/core/`) está desacoplado de Qt (`src/kabe98/gui/`):

1. **Explorar / Descargar**: buscador SFW para **Wallhaven** y **Konachan** con indicador `✓≥mon`, vista previa y acceso directo a la página original; botón **Lote / URL directa (`gallery-dl`)** en diálogo aparte y bandeja temporal colapsable.
2. **Escalar (GPU)**: escalado FP16 con *tiling* y backoff automático ante CUDA OOM, columna de salida estimada, modelos `[Foto/General]` y `[Anime]` descargables con cancelación, más soporte para `.safetensors`/`.pth` locales (`.pt` bloqueado).
3. **Comparar / Aprobar**: visor dividido Antes/Después con caché de viewport, recorte manual opcional (`16:9`, `16:10`, `4:3`), **Aprobar y fijar en Plasma**, **Aprobar todo** y **Re-escalar con otro modelo**.
4. **Colección**: escaneo asíncrono de `~/Pictures/Wallpapers`, selección múltiple, ordenación por columnas, envío a GPU y papelera XDG segura.

---

## Licencia

[MIT](LICENSE) © 2026 shwk1
