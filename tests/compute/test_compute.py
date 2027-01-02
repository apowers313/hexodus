"""The Python wrapper gives what the C library gives, on the stored pictures."""

import os
import platform
import resource
import subprocess
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest
from PIL import Image

from hexodus_robot.compute import FEATURE, Compute, ComputeError
from hexodus_robot.paths import TREE
from patience import HANG

PICTURES = TREE / "compute/pictures"
pytestmark = pytest.mark.skipif(
    not (TREE / "build/dev/compute/libhexodus_compute.so").is_file(), reason="not built; run: tools/check cpp"
)


def gray(name: str) -> npt.NDArray[np.uint8]:
    with Image.open(PICTURES / f"{name}.pgm") as picture:
        return np.asarray(picture)


@pytest.mark.parametrize("path", sorted(PICTURES.glob("*.txt")), ids=lambda path: path.stem)
def test_as_stored(path: Path) -> None:
    with Compute("cpu") as compute:
        found = compute.features(gray(path.stem))
        assert compute.backend == "cpu"
    lines = [line.split() for line in path.read_text().splitlines()]
    assert len(found) == len(lines) > 50
    for feature, (x, y, score, angle, size, descriptor) in zip(found, lines, strict=True):
        assert [feature[k] for k in ("x", "y", "score", "size")] == [float(v) for v in (x, y, score, size)]
        assert feature["angle"] == np.float32(angle)
        assert feature["descriptor"].tobytes().hex() == descriptor


def test_cuda_gives_the_same_bytes() -> None:
    """Runs where compute/cuda/build has put its library into build/dev/compute and a graphics processor is there."""
    try:
        gpu = Compute("cuda")
    except ComputeError as error:
        pytest.skip(str(error))
    random = np.random.default_rng(2)
    with gpu, Compute("cpu") as cpu:
        for _ in range(200):
            height, width = random.integers(1, 260, 2)
            coarse = random.integers(0, 256, (height // 3 + 1, width // 3 + 1), dtype=np.uint8)
            picture = coarse.repeat(3, axis=0).repeat(3, axis=1)[:height, :width]
            count, threshold = int(random.integers(1, 700)), float(random.uniform(0.1, 255))
            assert np.array_equal(gpu.features(picture, count, threshold), cpu.features(picture, count, threshold))
        assert gpu.backend == "cuda", gpu.last_error


@pytest.mark.skipif(platform.machine() != "x86_64", reason="on the Nano this library is the right one")
def test_a_cuda_library_for_another_graphics_processor_is_refused_at_once() -> None:
    other, check = TREE / "build/cuda-53", TREE / "build/dev/compute/hexodus-compute-check"
    if not (other / "libhexodus_compute_cuda.so").is_file():
        pytest.skip("not built: there was no nvcc")
    environment = os.environ | {"LD_LIBRARY_PATH": str(other)}
    ended = subprocess.run([check, "--cuda", PICTURES], capture_output=True, text=True, env=environment, timeout=HANG)
    assert ended.returncode == 1
    assert "corners" not in ended.stdout  # it did not get as far as a picture


def test_too_little_memory_has_a_reason() -> None:
    side = 16384
    picture = np.zeros((side, side), np.uint8)
    with Compute("cpu") as compute:
        before = resource.getrlimit(resource.RLIMIT_AS)
        used = int(Path("/proc/self/statm").read_text().split()[0]) * resource.getpagesize()
        resource.setrlimit(resource.RLIMIT_AS, (used + side * side // 2, before[1]))
        try:
            with pytest.raises(ComputeError, match="memory"):
                compute.features(picture)
        finally:
            resource.setrlimit(resource.RLIMIT_AS, before)


def test_a_cut_out_picture_is_read_with_its_gaps() -> None:
    whole = gray("room")
    with Compute("cpu") as compute:
        assert np.array_equal(compute.features(whole[:, 40:240]), compute.features(whole[:, 40:240].copy()))


def test_wrong_use_is_refused_with_a_reason() -> None:
    picture = gray("tiles")
    compute = Compute("cpu")
    with pytest.raises(ValueError, match="8 bits"):
        compute.features(picture.astype(np.float32))  # type: ignore[arg-type]
    with pytest.raises(ComputeError, match="threshold"):
        compute.features(picture, threshold=0)
    with pytest.raises(ComputeError, match="max_count"):
        compute.features(picture, max_count=0)
    compute.close()
    compute.close()
    with pytest.raises(ComputeError, match="closed"):
        compute.features(picture)
    assert FEATURE.itemsize == 40
