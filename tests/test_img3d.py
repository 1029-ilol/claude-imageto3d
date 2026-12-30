import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/image-to-3d/scripts/img3d.py"


def run_img3d(output, *args):
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            *map(str, args),
            "--out",
            str(output)
        ],
        capture_output=True,
        text=True
    )


def assert_output_files(output):
    assert (output / "model.blend").is_file()
    assert (output / "model.glb").is_file()
    assert (output / "preview.png").is_file()


def test_single_image(tmp_path):
    output = tmp_path / "single"

    result = run_img3d(
        output,
        ROOT / "examples/duck/duck.jpg"
    )

    assert result.returncode == 0, result.stderr
    assert_output_files(output)


def test_multiple_views(tmp_path):
    output = tmp_path / "multiple"

    result = run_img3d(
        output,
        "--front", ROOT / "examples/mug/front.png",
        "--right", ROOT / "examples/mug/right.png",
        "--top", ROOT / "examples/mug/top.png"
    )

    assert result.returncode == 0, result.stderr
    assert_output_files(output)


def test_box_mode(tmp_path):
    output = tmp_path / "box"

    result = run_img3d(
        output,
        ROOT / "examples/beach/front.jpg",
        "--mode", "box"
    )

    assert result.returncode == 0, result.stderr
    assert_output_files(output)


def test_panorama_mode(tmp_path):
    output = tmp_path / "panorama"

    result = run_img3d(
        output,
        ROOT / "examples/beach/panorama.jpg",
        "--mode", "panorama"
    )

    assert result.returncode == 0, result.stderr
    assert_output_files(output)