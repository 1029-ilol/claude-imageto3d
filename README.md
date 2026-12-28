# claude-imageto3d

A Claude Code plugin that turns pictures into 3D models with Blender. Give one picture, or front/back/left/right/top/bottom
views, and ask Claude to make it 3D. You get `model.blend`, `model.glb` and `preview.png`.

Needs [Blender](https://www.blender.org) (tested with 5.3) and Python 3.

## Install

```
/plugin marketplace add 1029-ilol/claude-imageto3d
/plugin install claude-imageto3d@claude-imageto3d
```

Then ask, for example: `make cat.png 3D`, or `bunu 3D et: front.png, right.png, top.png`.

## Examples

### A 360 panorama becomes a piece of land

| Panorama | 3D model |
|---|---|
| ![panorama](examples/beach/panorama.jpg) | ![terrain](examples/beach/terrain-3d.jpg) |

### Four views of a place become a box

| Front | Right | Back | Left | 3D model |
|---|---|---|---|---|
| ![front](examples/beach/front.jpg) | ![right](examples/beach/right.jpg) | ![back](examples/beach/back.jpg) | ![left](examples/beach/left.jpg) | ![box](examples/beach/box-3d.jpg) |

### Three views of an object become a real volume

| Front | Right | Top | 3D model |
|---|---|---|---|
| ![front](examples/mug/front.png) | ![right](examples/mug/right.png) | ![top](examples/mug/top.png) | ![mug](examples/mug/model-3d.jpg) |

### One picture

| Picture | 3D model |
|---|---|
| ![duck](examples/duck/duck.jpg) | ![duck 3D](examples/duck/model-3d.jpg) |
| ![photo](examples/beach/back.jpg) | ![relief](examples/beach/relief-3d.jpg) |

## Without Claude

```bash
python3 skills/image-to-3d/scripts/img3d.py --front front.png --right right.png --top top.png --out result
```

## Limits

- Shapes come from silhouettes, brightness and colour, not from an AI model. Sides that no picture shows are not known.
- Hills in the panorama example are invented; the picture and the waterline are real.
- For the best volume, use views with a transparent or plain background.

## Formats

- **Tested:** PNG, JPEG, JPEG 2000, WebP, AVIF, HEIC, GIF, BMP, TIFF, TGA, ICO, PCX, PPM, PDF, SVG, KRA, HDR, EXR.
- **Supported in the code, not tested:** camera RAW (needs `rawpy`), DICOM (`pydicom`), FITS (`astropy`), PSD, DDS,
  Procreate, Sketch, and whatever ImageMagick or FFmpeg can open. HEIC, PDF and SVG were tested on macOS only.
- **Not supported:** Figma, CorelDRAW, Affinity, Clip Studio. Export a PNG first.

## License

Public domain ([Unlicense](LICENSE)). The beach panorama is
[Ingwe Beach Sunny](https://polyhaven.com/a/ingwe_beach_sunny) from Poly Haven (CC0).
