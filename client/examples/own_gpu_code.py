"""Your own CUDA code on every picture, in a program of your own.

Gray is the brightness the camera delivers, never compressed. The library is yours, for example built with
    nvcc -shared -Xcompiler -fPIC -o libmine_cuda.so mine.cu
from a file that has
    extern "C" int extract(const unsigned char* gray, int width, int height);
Start it with the path of the library: python own_gpu_code.py ./libmine_cuda.so
"""

import ctypes
import sys

from rospider_client import Robot

mine = ctypes.CDLL(sys.argv[1])
mine.extract.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
mine.extract.restype = ctypes.c_int

with Robot() as robot:
    for f in robot.camera.frames("gray"):
        height, width = f.gray.shape
        found = mine.extract(f.gray.ctypes.data, width, height)
        print(f"picture {f.number}: {found}", flush=True)
