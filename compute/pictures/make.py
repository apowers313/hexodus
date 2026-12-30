"""Draws the test pictures of this folder: python compute/pictures/make.py

Afterward: build/dev/compute/rospider-compute-check --write compute/pictures
"""

from pathlib import Path

import numpy as np
import numpy.typing as npt
from PIL import Image, ImageDraw

SIZE = (320, 200)
type Gray = npt.NDArray[np.uint8]


def noise(random: np.random.Generator, strength: float) -> npt.NDArray[np.float64]:
    """Clouds: random fields of several coarsenesses, added."""
    total = np.zeros((SIZE[1], SIZE[0]))
    for cells, share in ((5, 0.5), (15, 0.3), (60, 0.2)):
        field = Image.fromarray(random.uniform(0, 255, (cells, cells)).astype(np.uint8))
        total += share * np.asarray(field.resize(SIZE, Image.Resampling.BICUBIC), dtype=np.float64)
    return (total - total.mean()) * strength


def room(random: np.random.Generator) -> Gray:
    """Boxes and disks before a wall, unevenly lit."""
    picture = Image.new("L", SIZE, 120)
    draw = ImageDraw.Draw(picture)
    for _ in range(40):
        x, y = random.integers(-20, SIZE[0]), random.integers(-20, SIZE[1])
        w, h = random.integers(8, 70, 2)
        shape = draw.rectangle if random.random() < 0.6 else draw.ellipse
        shape((int(x), int(y), int(x + w), int(y + h)), fill=int(random.integers(10, 245)))
    lit = np.asarray(picture) * np.linspace(0.6, 1.1, SIZE[0]) + noise(random, 0.3) + random.normal(0, 3, SIZE[::-1])
    return np.clip(lit, 0, 255).astype(np.uint8)


def tiles() -> Gray:
    """Squares with gaps: many corners of exactly the same contrast, so the order of equal ones is tested."""
    y, x = np.mgrid[0 : SIZE[1], 0 : SIZE[0]]
    return np.where((x % 25 < 14) & (y % 25 < 14), 210, 40).astype(np.uint8)


def static(random: np.random.Generator) -> Gray:
    """Nothing but noise, up to pure black and white: far more corners than are kept."""
    return random.integers(0, 256, SIZE[::-1]).astype(np.uint8)


def main() -> None:
    random = np.random.default_rng(1)
    for name, picture in (("room", room(random)), ("tiles", tiles()), ("static", static(random))):
        Image.fromarray(picture).save(Path(__file__).parent / f"{name}.pgm")


if __name__ == "__main__":
    main()
