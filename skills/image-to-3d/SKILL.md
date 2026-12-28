---
name: image-to-3d
description: Turn images into a 3D model with Blender. Use when the user gives one picture, a 360 panorama, or front/back/left/right/top/bottom views and asks to make it 3D (in any language, for example "bunu 3D et").
---

# Images to 3D

Run the script; do not write a new Blender script for this.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/skills/image-to-3d/scripts/img3d.py" PICTURE --out OUTPUT_FOLDER
python3 "${CLAUDE_PLUGIN_ROOT}/skills/image-to-3d/scripts/img3d.py" --front a.png --right b.png --top c.png --out OUTPUT_FOLDER
```

Views: `--front --back --left --right --top --bottom`. "Up/down" means top/bottom. Work out which file is which from the
user's words or the file names; ask only if that is impossible.

| Input | Mode (`--mode`) | Result |
|---|---|---|
| Object on transparent or plain background | `inflate` | rounded two-sided shape |
| Ordinary photo | `relief` | solid relief, brightness = height |
| Several cut-out views | `hull` | real volume from the silhouettes |
| Several full photos | `box` | box with a picture on each face |
| 2:1 360 panorama (`.hdr`/`.exr` automatically; for JPG/PNG pass the mode) | `terrain` | the ground as a solid block, water found by colour |
| The same, to stand inside it | `panorama` | ground and sky dome, seen from inside |

Options: `--depth 0.25` (thickness), `--depth-map grey.png` (relief from a real depth map, white = near), `--invert` (relief: dark parts stand out), `--res 160` (detail, up to 320; higher uses more memory).

Output: `model.blend`, `model.glb`, `preview.png`. **Read preview.png and check it before answering.** The script prints
the mode used; if it is not what the user wants, rerun with `--mode`.

Tell the user honestly: this is geometry from silhouettes and brightness, not an AI reconstruction. One photo gives no
information about the back side. `hull` cannot carve hollows that no silhouette shows.

In `terrain` the hills are invented (a photo holds no heights); only the picture and the waterline are real.

## Examples

Ready pictures are in `${CLAUDE_PLUGIN_ROOT}/examples`; use them to show the user what each mode does.

- `beach/panorama.jpg` with `--mode terrain` -> `beach/terrain-3d.jpg`
- `beach/front.jpg right.jpg back.jpg left.jpg` as four views -> `beach/box-3d.jpg`
- `mug/front.png right.png top.png` as three views -> `mug/model-3d.jpg`
- `duck/duck.jpg` alone -> `duck/model-3d.jpg`

## File formats

Read directly: PNG/APNG, all JPEG names, WebP, BMP, TGA, TIFF, EXR, HDR, JPEG 2000, DDS.
Converted first, using what is installed: GIF, ICO, PSD, PCX, PPM (Pillow); HEIC, AVIF, PDF, AI, ICNS (macOS `sips`,
Pillow or ImageMagick); SVG (`rsvg-convert` or ImageMagick); camera RAW (`rawpy`); DICOM (`pydicom`); FITS (`astropy`);
KRA, ORA, Procreate, Sketch (their stored preview).
Formats such as Figma, CorelDRAW, Affinity or Clip Studio have no open reader: ask for a PNG export.
If the script says it cannot read a file, say so; do not install packages without asking.
