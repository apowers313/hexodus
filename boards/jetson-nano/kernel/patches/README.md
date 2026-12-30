# Patches to Linux 7.3.11 for the Jetson Nano

All of them change files of the kernel and are therefore under the GPL, version 2 (`../COPYING`).
`build-kernel` applies them in the order of their names, and stops if one does not apply.

| Patches | Origin | For the Nano |
|---|---|---|
| 0001 to 0005 | Arch Linux ARM, taken over with the set below | No effect. The kernel that was tested on the robot had them; drop them with the next kernel version |
| 0101 | <https://github.com/Kristianaaron/jetson-nano-omarchy>, commit `e85759ed3d3f35b04bbe0731fe849176ca3e5e4f` | Speed of the memory, from the tables that the boot loader leaves |
| 0102 | same | Pictures in the order of the graphics unit on the screen |
| 0103 | same | A clean stop of USB |
| 0201 | <https://github.com/BoneGoat/jetson-nano-ubuntu>, commit `3877a59190b341e8b4981e6bf191db47cc627eb5` | Temperatures where every program looks for them |
| 0301 to 0304 | This project | Starting a second kernel from the first (`kexec`), which the starter needs |

A new kernel version: change `versions.env`, run `build-kernel`, and repair or drop what no longer applies.
Try the result on the spare partition before it is given to anybody.
