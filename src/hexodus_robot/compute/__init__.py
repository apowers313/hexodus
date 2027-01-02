"""The compute library from Python (section 11.7).

with Compute() as compute:
    found = compute.features(gray)      # gray: 8 bits, height by width
    found["x"], found["descriptor"], compute.backend
"""

import ctypes
from functools import cache
from typing import Literal, Self

import numpy as np
import numpy.typing as npt

from hexodus_robot.paths import TREE

ABI_VERSION = 1
FEATURE = np.dtype(
    [("x", "<f4"), ("y", "<f4"), ("score", "<f4"), ("angle", "<f4"), ("size", "<f4"), ("descriptor", "u1", (20,))]
)
_BACKENDS = {"any": 0, "cpu": 1, "cuda": 2}


class ComputeError(Exception):
    """The library refused, or CUDA was asked for and is not there."""


class _Gray(ctypes.Structure):
    _fields_ = (
        ("data", ctypes.c_void_p),
        ("width", ctypes.c_int32),
        ("height", ctypes.c_int32),
        ("stride", ctypes.c_int32),
    )


class _Options(ctypes.Structure):
    _fields_ = (("max_count", ctypes.c_int32), ("threshold", ctypes.c_float))


@cache
def _library() -> ctypes.CDLL:
    """Built in the working tree, otherwise where the system looks for libraries."""
    built = TREE / "build/dev/compute/libhexodus_compute.so"
    library = ctypes.CDLL(str(built) if built.is_file() else "libhexodus_compute.so")
    if library.hexodus_compute_abi_version() != ABI_VERSION:
        raise ComputeError("libhexodus_compute.so is of another version")
    library.hexodus_compute_open.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
    library.hexodus_compute_features.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_Gray),
        ctypes.POINTER(_Options),
        ctypes.c_void_p,
        ctypes.c_int32,
        ctypes.POINTER(ctypes.c_int32),
    ]
    library.hexodus_compute_close.argtypes, library.hexodus_compute_close.restype = [ctypes.c_void_p], None
    for name in ("hexodus_compute_backend_name", "hexodus_compute_last_error"):
        function = getattr(library, name)
        function.argtypes, function.restype = [ctypes.c_void_p], ctypes.c_char_p
    return library


class Compute:
    """One context, for one thread at a time. "any" takes the graphics processor when there is one."""

    def __init__(self, backend: Literal["any", "cpu", "cuda"] = "any") -> None:
        self._library, self._context = _library(), ctypes.c_void_p()
        if self._library.hexodus_compute_open(_BACKENDS[backend], ctypes.byref(self._context)) != 0:
            raise ComputeError(
                self._library.hexodus_compute_last_error(None).decode() or "The compute library cannot be opened"
            )

    @property
    def backend(self) -> str:
        """What the last call really used: "cuda" or "cpu"."""
        return self._library.hexodus_compute_backend_name(self._open()).decode()

    @property
    def last_error(self) -> str:
        """Why the graphics processor is not used, or "" ."""
        return self._library.hexodus_compute_last_error(self._open()).decode()

    def features(
        self, gray: npt.NDArray[np.uint8], max_count: int = 500, threshold: float = 20.0
    ) -> npt.NDArray[np.void]:
        """Corners with descriptors, best first, as an array of the type FEATURE."""
        if gray.dtype != np.uint8 or gray.ndim != 2:
            raise ValueError("The picture must have 8 bits a pixel and two dimensions: height by width")
        gray = np.ascontiguousarray(gray)
        height, width = gray.shape
        found, count = np.zeros(max(max_count, 0), FEATURE), ctypes.c_int32()
        status = self._library.hexodus_compute_features(
            self._open(),
            _Gray(gray.ctypes.data, width, height, width),
            _Options(max_count, threshold),
            found.ctypes.data,
            len(found),
            ctypes.byref(count),
        )
        if status != 0:
            raise ComputeError(self.last_error)
        return found[: count.value]

    def close(self) -> None:
        self._library.hexodus_compute_close(self._context)
        self._context = ctypes.c_void_p()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _open(self) -> ctypes.c_void_p:
        if not self._context:
            raise ComputeError("This context is closed")
        return self._context
