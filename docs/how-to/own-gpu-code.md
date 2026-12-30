# Your own code on the GPU

Your code runs in a program of your own and gets the pictures of the camera. Nothing of the robot has to be changed. This page uses
CUDA, NVIDIA's way to program its graphics processors, on a Jetson or on a PC with an NVIDIA card.

**What was tried:** the function below, compiled for both and run on a PC with pictures of the simulator. Not on the Nano; there only the
project's own CUDA code has run.

## 1. Write a function

It takes the brightness of a picture, one byte for each point, and gives a number back. This one counts the bright points. Save it as
`mine.cu`:

```cpp mine.cu
// Counts the points brighter than 200.
#include <cuda_runtime.h>

__global__ void bright(const unsigned char* gray, int pixels, int* found) {
  const int i = blockIdx.x * blockDim.x + threadIdx.x;
  if (i < pixels && gray[i] > 200) atomicAdd(found, 1);
}

extern "C" int extract(const unsigned char* gray, int width, int height) {
  static unsigned char* picture = nullptr;  // memory of the GPU, taken once
  static int* found = nullptr;
  static int room = 0;
  const int pixels = width * height;
  int count = 0;
  if (pixels > room) {
    cudaFree(picture);
    if (cudaMalloc(&picture, pixels) != cudaSuccess) return -1;
    room = pixels;
  }
  if (!found && cudaMalloc(&found, sizeof(int)) != cudaSuccess) return -1;
  cudaMemcpy(picture, gray, pixels, cudaMemcpyHostToDevice);
  cudaMemset(found, 0, sizeof(int));
  bright<<<(pixels + 255) / 256, 256>>>(picture, pixels, found);
  cudaMemcpy(&count, found, sizeof(int), cudaMemcpyDeviceToHost);
  return cudaGetLastError() == cudaSuccess ? count : -1;
}
```

## 2. Compile it

On a PC:

```sh
nvcc -shared -Xcompiler -fPIC -o libmine_cuda.so mine.cu
```

On the Jetson Nano, where the compiler is in `/opt/cuda/bin`, name the type of its graphics processor:

```sh
nvcc -gencode arch=compute_53,code=sm_53 -shared -Xcompiler -fPIC -o libmine_cuda.so mine.cu
```

A warning that support for older types will be removed does no harm.

## 3. Run it on the pictures

[own_gpu_code.py](../../client/examples/own_gpu_code.py) loads the library and calls it. With the simulator running, and its `export`
lines pasted:

```console
$ ~/rospider/bin/python client/examples/own_gpu_code.py ./libmine_cuda.so
picture 83: 0
picture 84: 0
```

Ctrl-C ends it. It is 0 because nothing in the simulated room is so bright. Lower the 200 in `mine.cu`, and it counts.

- Copying a picture to the graphics processor and back takes time. Small work is often faster on the ordinary processor.
- `robot.camera.frames("gray")` gives a new picture when your code is ready for one, and leaves out those it was too slow for.
- To [start it with the robot](own-program.md), its unit needs one more line for the right to use the graphics processor:
  `SupplementaryGroups=video render`.

## To make it part of the project

Then every program gets the result ready-made, like `features`, and page, Python and ROS need no change:

1. a C function in `compute/rospider_compute.h`, with a version for the ordinary processor, which is the reference, and one for CUDA if
   it is worth it;
2. a few lines in `camera/render.cpp` that call it and name the columns of the result;
3. the new kind in the camera's entry in `robots/<robot>/robot.toml`;
4. stored pictures and results in `compute/pictures/`, so that `rospider-compute-check` can compare the two versions.

The rules are in [section 11.7 of the architecture](../../ARCHITECTURE.md#117-gpu-compute).
