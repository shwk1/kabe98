# kabe98 `v1.1.2 "Ñio"`

Aplicación de escritorio para buscar fondos de pantalla, escalarlos con la GPU y organizarlos en `~/Pictures/Wallpapers`. La hice para NixOS con KDE Plasma 6 y usa el estilo Neo-Win98 (`Win98Classic` y `Win98Dark`).

![kabe98: pestaña Escalar (GPU)](docs/img/kabe98-escalar.png)

## Cómo funciona

El trabajo se reparte en cuatro pestañas:

1. **Explorar**: busca en Wallhaven y Konachan, solo contenido SFW, con filtros por categoría, resolución y orientación. También acepta URLs directas o lotes mediante `gallery-dl`.
2. **Escalar**: escala imágenes con PyTorch (CUDA) y Spandrel. Trae modelos descargables para foto y para anime, y acepta modelos locales `.safetensors` o `.pth`. Procesa por bloques y reduce el tamaño de bloque si se queda sin VRAM.
3. **Comparar**: vista dividida antes/después, recorte opcional (16:9, 16:10, 4:3) y botón para aprobar el resultado y fijarlo como fondo en Plasma.
4. **Colección**: lista los fondos guardados, permite filtrarlos, enviarlos a escalar o moverlos a la papelera.

## Requisitos y limitaciones

- El escalado necesita una GPU NVIDIA con CUDA. CUDA se carga solo al escalar.
- Python 3.12 y [uv](https://github.com/astral-sh/uv). Las dependencias incluyen PyTorch con CUDA, así que el entorno ocupa varios GB.
- Probado solo en NixOS con Plasma 6. La opción de fijar el fondo depende de Plasma.
- Por seguridad, no carga modelos `.pt`, y los modelos descargados se verifican con SHA-256.

## Uso

```bash
./kabe98.sh
# o, desde el entorno de desarrollo:
nix develop --command uv run kabe98
```

Opciones:

```bash
kabe98 --gpu-info      # estado de CUDA y VRAM disponible
kabe98 --theme dark    # light o dark; por defecto sigue el tema de Plasma
```

### Atajos

| Tecla | Acción |
| :--- | :--- |
| `Ctrl+1`…`Ctrl+4` | Cambiar de pestaña |
| `Ctrl+F` | Ir al buscador (Explorar o Colección) |
| `0` `1` `2` | Zoom ajustar / 100 % / 200 % en Comparar |
| `Enter` | Aprobar y guardar en Comparar |
| `Supr` | Descartar el elemento seleccionado |

## Archivos que usa

| Ruta | Contenido |
| :--- | :--- |
| `~/Pictures/Wallpapers` | Fondos finales. Los enlaces a `/nix/store` se tratan como solo lectura. |
| `~/.config/kabe98/config.json` | Configuración |
| `~/.local/share/kabe98/models/` | Modelos de escalado |
| `~/.cache/kabe98/` | Miniaturas y archivos temporales |

## Estructura

La lógica (`src/kabe98/core/`) está separada de la interfaz Qt (`src/kabe98/gui/`), así que se puede probar sin abrir ventanas.

---

## Licencia

[MIT](LICENSE) © 2026 shwk1
