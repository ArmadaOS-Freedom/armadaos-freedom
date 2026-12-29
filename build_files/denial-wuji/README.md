# Wuji DVT2 Denial compositor RPM

The [companion RPM](../../denial-inputs/armada-denial-wuji-0.7.10-2.aarch64.rpm) contains the Wuji DVT2 compositor and its license notices. Release 2 timestamps input-method key presses and releases when they reach the compositor. This prevents Android from dropping keys when Fcitx reuses a timestamp after the on-screen keyboard reopens. It requires the exact Denial and Flutter Engine RPMs checked in `41-install-denial-mobile.sh`. The standard image installs the signed upstream packages and a separate Wuji launcher. The latter is generated from the pinned launcher because upstream 0.7.10 executes the sibling `deniald` regardless of `DENIAL_COMPOSITOR_BINARY`.

`denial-wuji-dpu-idle.patch` is against [Denial ffdf3ffc](https://github.com/denialwm/denial/commit/ffdf3ffcdad38e533ae99e55d0afa54c90915ef9). Build the `deniald` binary from that revision with the patch applied, the locked Rust dependencies, Flutter enabled and Fedora 44 ARM64 library dependencies. For the verified build the release profile used eight code generation units, LTO off, and `DENIAL_BUILD_VERSION=0.7.10-wuji-dpu-ffdf3ffc`.

Apply the [patch](denial-wuji-dpu-idle.patch) from the upstream checkout root. The verified cross-build used Rust 1.96.0, an aarch64 Fedora 44 sysroot, `aarch64-linux-gnu-gcc` and the upstream lockfile:

```sh
export CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=8
export DENIAL_BUILD_VERSION=0.7.10-wuji-dpu-ffdf3ffc
cargo build --locked --release --target aarch64-unknown-linux-gnu \
    --manifest-path compositor/Cargo.toml --features flutter --bin deniald
```

Use `build-rpm.sh` in a Fedora 44 build environment equipped with RPM build tools, with an empty output directory:

```sh
bash build_files/denial-wuji/build-rpm.sh /path/to/verified/deniald /path/to/output
```

The packager checks the executable's SHA-256 and preserves its bytes. The RPM is tracked in `denial-inputs/` so a clean checkout works without local files or release credentials. `verify_denial.py` checks the input before installation and the installed executable, Flutter libraries and desktop integration again before packaging. Update both pins and the corresponding source when replacing this binary. DroidLoom remains a separate opt-in build.
