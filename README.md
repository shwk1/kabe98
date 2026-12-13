# kabe98 `v1.1.2 "Ñio"`

Aplicación de escritorio en Python (PySide6) para descubrir fondos de pantalla, escalarlos en GPU con **PyTorch (CUDA)** y **Spandrel**, y mantener curada la colección en `~/Pictures/Wallpapers`. Diseñada para **NixOS** con **KDE Plasma 6** y estilo Neo-Win98 adaptable al tema claro u oscuro del escritorio.

![kabe98: pestaña Escalar (GPU)](docs/img/kabe98-escalar.png)

## Flujo de trabajo

La interfaz organiza el proceso en cuatro pestañas:

1. **Explorar:** busca en Wallhaven y Konachan (solo contenido SFW) con filtros de categoría, resolución y orientación. También admite URLs directas o lotes mediante `gallery-dl`.
2. **Escalar:** procesa imágenes en GPU con PyTorch (CUDA) y Spandrel. Incluye modelos descargables para fotografía y anime, además de soporte para pesos locales `.safetensors` o `.pth`. Divide la imagen en bloques y reduce el tamaño automáticamente si se agota la VRAM.
3. **Comparar:** vista dividida antes/después, recorte opcional (`16:9`, `16:10`, `4:3`) y aprobación directa para guardar el resultado y fijarlo como fondo en Plasma.
4. **Colección:** explora los fondos guardados, permite filtrarlos, reenviarlos a escalado o moverlos a la papelera.

## Requisitos y alcance

- **GPU NVIDIA con CUDA:** obligatoria para el escalado; CUDA se inicializa de forma diferida solo al escalar.
- **Entorno y tamaño:** Python 3.12 y [`uv`](https://github.com/astral-sh/uv). Al incluir PyTorch con soporte CUDA, el entorno virtual ocupa varios GB.
- **Plataforma:** probado únicamente en NixOS con KDE Plasma 6 (la acción de fijar el fondo depende de Plasma).
- **Seguridad de modelos:** rechaza archivos `.pt` y valida con SHA-256 todos los modelos descargados.

## Uso

```bash
./kabe98.sh
# o desde el entorno de desarrollo:
nix develop --command uv run kabe98
```

El lanzador reenvía cualquier opción directamente al CLI:

```bash
./kabe98.sh --gpu-info      # estado de CUDA y VRAM disponible
./kabe98.sh --theme dark    # light o dark; por defecto sigue el tema de Plasma
```

### Atajos de teclado

| Tecla | Acción |
| :--- | :--- |
| `Ctrl+1`…`Ctrl+4` | Cambiar de pestaña |
| `Ctrl+F` | Enfocar el buscador (Explorar o Colección) |
| `0`, `1`, `2` | Zoom ajustar / 100 % / 200 % en Comparar |
| `Enter` | Aprobar y guardar en Comparar |
| `Supr` | Descartar el elemento seleccionado |

## Rutas y almacenamiento

| Ruta | Contenido |
| :--- | :--- |
| `~/Pictures/Wallpapers` | Colección final (los enlaces hacia `/nix/store` se tratan como solo lectura) |
| `~/.config/kabe98/config.json` | Configuración |
| `~/.local/share/kabe98/models/` | Modelos de escalado |
| `~/.cache/kabe98/` | Miniaturas y temporales |

## Arquitectura

La lógica de negocio (`src/kabe98/core/`) está desacoplada de la capa Qt (`src/kabe98/gui/`), lo que permite ejecutar pruebas unitarias sin abrir ventanas gráficas.

## Ecosistema relacionado

Se integra con [`shutter`](https://github.com/shwk1/shutter) (control de slideshow y transiciones sobre `~/Pictures/Wallpapers`) y [`nixos-config`](https://github.com/shwk1/nixos-config).

---

## Licencia

[MIT](LICENSE) © 2026 shwk1
