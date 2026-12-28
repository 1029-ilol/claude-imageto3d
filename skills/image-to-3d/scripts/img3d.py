#!/usr/bin/env python3
"""Images -> 3D model. Converts anything Blender cannot read, then runs build.py inside Blender."""
import argparse, json, os, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path

NATIVE = set('png apng jpg jpeg jpe jif jfif jfi webp bmp dib tga icb vda vst tif tiff exr hdr rgbe jp2 j2k jpf jpx dds'.split())
RAW = set('raw dng cr2 cr3 crw nef nrw arw srf sr2 orf rw2 raf pef ptx srw x3f 3fr fff iiq rwl dcr kdc erf mef mos mrw'.split())
ZIPPED = {'kra': ['mergedimage.png'], 'ora': ['mergedimage.png'], 'procreate': ['QuickLook/Thumbnail.png'], 'sketch': ['previews/preview.png']}
VIEWS = ['front', 'back', 'left', 'right', 'top', 'bottom']

def run(cmd):
    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        return True
    except (OSError, subprocess.SubprocessError):
        return False

def with_pillow(src, out):
    try:
        from PIL import Image
    except ImportError:
        return False
    try:
        import pillow_heif; pillow_heif.register_heif_opener()
    except ImportError:
        pass
    try:
        with Image.open(src) as im:
            im.seek(0)  # animations: first frame
            im.convert('RGBA').save(out)
        return True
    except Exception:
        return False

def with_library(src, out, ext):
    """Formats that need their own Python package (all optional)."""
    try:
        import numpy as np
        from PIL import Image
        if ext in RAW:
            import rawpy
            with rawpy.imread(str(src)) as r:
                Image.fromarray(r.postprocess()).save(out)
            return True
        if ext in ('dcm', 'dicom'):
            import pydicom
            a = pydicom.dcmread(src).pixel_array.astype(float)
        elif ext in ('fits', 'fit', 'fts'):
            from astropy.io import fits
            a = np.asarray(fits.getdata(src), float)
        else:
            return False
        while a.ndim > 2 and a.shape[-1] not in (3, 4):
            a = a[0]
        a = np.nan_to_num(a); lo, hi = np.percentile(a, [0.5, 99.5])
        Image.fromarray((np.clip((a - lo) / max(hi - lo, 1e-9), 0, 1) * 255).astype('uint8')).save(out)
        return True
    except Exception:
        return False

def readable(path, work, index):
    """Return a path Blender can open."""
    src = Path(path).expanduser().resolve()
    if not src.is_file():
        sys.exit(f'No such file: {path}')
    ext = src.suffix.lower().lstrip('.')
    if ext in NATIVE:
        return str(src)
    out = Path(work) / f'{index}.png'
    if ext in ZIPPED:
        with zipfile.ZipFile(src) as z:
            for name in ZIPPED[ext]:
                if name in z.namelist():
                    out.write_bytes(z.read(name)); return str(out)
    tries = [
        lambda: with_library(src, out, ext),
        lambda: ext in ('svg', 'svgz') and run(['rsvg-convert', '-w', '2048', '-o', str(out), str(src)]),
        lambda: with_pillow(src, out),
        lambda: ext != 'svgz' and run(['sips', '-s', 'format', 'png', str(src), '--out', str(out)]),
        lambda: run(['magick', f'{src}[0]', str(out)]),
        lambda: run(['ffmpeg', '-y', '-i', str(src), '-frames:v', '1', str(out)]),
    ]
    for attempt in tries:
        if attempt() and out.is_file() and out.stat().st_size:
            return str(out)
    sys.exit(f'Cannot read .{ext} with the tools on this computer. Export it as PNG, or install a reader '
             '(ImageMagick, pillow-heif, rawpy, pydicom, astropy, rsvg-convert).')

def find_blender():
    for c in [os.environ.get('BLENDER_EXE'), shutil.which('blender'), '/Applications/Blender.app/Contents/MacOS/Blender']:
        if c and Path(c).exists():
            return c
    sys.exit('Blender not found. Install it from blender.org or set BLENDER_EXE.')

def main():
    ap = argparse.ArgumentParser(description='Turn images into a 3D model.')
    ap.add_argument('image', nargs='?', help='one image (object, photo or 360 panorama)')
    for v in VIEWS:
        ap.add_argument(f'--{v}', help=f'{v} view')
    ap.add_argument('--mode', default='auto', choices=['auto', 'relief', 'inflate', 'hull', 'box', 'terrain', 'panorama'])
    ap.add_argument('--depth', type=float, default=0.25, help='relief/inflate thickness relative to width')
    ap.add_argument('--depth-map', help='grey picture for relief: white = near')
    ap.add_argument('--invert', action='store_true', help='relief: dark parts stand out')
    ap.add_argument('--res', type=int, default=160, help='mesh detail, 32-320')
    ap.add_argument('--out', default='model3d', help='output folder')
    a = ap.parse_args()
    given = {v: getattr(a, v) for v in VIEWS if getattr(a, v)}
    if a.image:
        given.setdefault('front', a.image)
    if not given:
        ap.error('give an image, or --front/--back/--left/--right/--top/--bottom')
    if len(given) > 1 and a.mode in ('relief', 'inflate', 'terrain', 'panorama'):
        ap.error(f'--mode {a.mode} takes one image')
    out = Path(a.out).resolve(); out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        job = {'images': {v: readable(p, work, v) for v, p in given.items()}, 'mode': a.mode,
               'depth': max(0.02, min(2.0, a.depth)), 'res': max(32, min(320, a.res)), 'out': str(out),
               'invert': a.invert, 'depth_map': readable(a.depth_map, work, 'depth') if a.depth_map else None}
        (Path(work) / 'job.json').write_text(json.dumps(job))
        cmd = [find_blender(), '-b', '--factory-startup', '-t', '2', '--python-exit-code', '1', '-P',
               str(Path(__file__).with_name('build.py')), '--', str(Path(work) / 'job.json')]
        if shutil.which('nice'):
            cmd = ['nice', '-n', '10'] + cmd
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    report = [l for l in r.stdout.splitlines() if l.startswith('IMG3D ')]
    if r.returncode or not report:
        sys.exit('Blender failed:\n' + (r.stdout + r.stderr)[-2000:])
    print(report[-1][6:])

if __name__ == '__main__':
    main()
