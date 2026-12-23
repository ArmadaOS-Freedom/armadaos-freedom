# Iris V4L2 decoding test packages

This recipe rebuilds the Fedora 44 ARM64 Negativo17 FFmpeg 8.1.4 source package with two patches. The first adds linear P010 format negotiation and buffer handling. The second waits for the initial resolution event on the Iris decoder before sizing and allocating capture buffers. It does not change the startup order on other V4L2 drivers.

Build as root inside a disposable Fedora 44 ARM64 container with `curl`, `rpm` and `dnf5` available:

```sh
bash packages/ffmpeg-iris/build-rpms.sh /out
```

The script verifies the upstream source package and builds against Fedora and Negativo17 dependencies. It writes the nine matching runtime RPMs to `/out`; install them together in a disposable Fedora 44 ARM64 test image. This recipe is not part of the Freedom image build and does not replace any system package by default. The Negativo17 spec enables nonfree codecs; keep the resulting binaries private and do not redistribute them.

This change covers initial stream setup. It does not add support for nonzero crop origins or fix mid-stream resolution changes.
