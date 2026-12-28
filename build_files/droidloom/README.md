# DroidLoom preview inputs

This optional integration uses the Denial Mobile session. Apply that feature before enabling DroidLoom. The default image leaves both features off.

`build-rpms.sh SOURCES OUTPUT` converts the pinned upstream aarch64 runtime,
Android image and base image to Fedora 44 RPMs. Run it in a Fedora 44 aarch64
container equipped with `rpm-build`, GnuPG, curl, Python 3 and Zstandard. `SOURCES` is a
cache directory; the script downloads missing public inputs and verifies the
upstream signatures and the pinned digests. It does not run Android or replace
host libraries.

Create the bundle from the three RPM names at the archive root:

```sh
mkdir -p build-inputs
(cd /absolute/path/to/rpms && tar -cf /absolute/path/to/Freedom/build-inputs/droidloom.tar *.rpm)
ARMADA_DENIAL_MOBILE=1 ARMADA_DROIDLOOM=1 \
  ARMADA_DROIDLOOM_RPMS=build-inputs/droidloom.tar \
  just build armada wuji-denial-preview
```

Keep only the intended RPM bundles in `build-inputs/`. The rootfs build
mounts the directory read-only and verifies the selected archive against its
SHA-256 digest. The tar stays out of the image. The first launch uses
DroidLoom's authenticated setup for the current
user. The first-run template does not share the user's host folders with
Android. The preview inherits Freedom's system security policy.

## Language and media

When DroidLoom starts in Denial, Android follows the desktop's English or
Simplified Chinese preference. With the system default, the effective
Denial message locale determines the language. An explicit language list
in Android takes precedence. The synchronizer uses the packaged cell's
existing local ADB service and fixed guest address, and stops with the
session. It does not connect to USB devices.

The system service asks the kernel for the system DMA heap before starting
Android. Codec2 needs this device to decode audio and video. If the kernel
does not supply it, applications can start but playback may fail.

## First launch

In Denial, open **Start Android apps** to go through DroidLoom's normal first-time setup. Denial's Android settings manage later starts and stops. The preview starts with host folder sharing off, does not include Google apps, and does not start Android automatically in Plasma or Game Mode. See the [DroidLoom v0.1.0-73 source](https://github.com/denialwm/droidloom/tree/v0.1.0-73), its third-party notices, and the installed licenses.
