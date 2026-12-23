# Armada Emulation

## ES-DE and AppImages

Steam uses the Armada game launcher for shortcuts that launch AppImages. ES-DE starts its emulators itself, so Freedom's custom ES-DE template runs the ARMSX2, Cemu, Vita3K and Xenia Edge standalone commands through `/usr/libexec/armada/armada-image-launch` when it is available. The helper keeps the AppImage mounted until the emulator no longer needs it. Other executables keep their original arguments and environment.

Existing ES-DE templates are not overwritten by an install or update. If you use the stock Freedom templates, choose **Reset Configuration** in the ES-DE item menu to load the new ones; the previous files are saved as `.bak` under `~/ES-DE/custom_systems`. If you've customized your commands, keep the existing files and prefix the relevant emulator commands with `/usr/libexec/armada/armada-image-launch` instead.
