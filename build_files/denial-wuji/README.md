# Wuji DVT2 Denial compositor RPM

The companion RPM supplies a second compositor used by the Wuji session. It depends on the exact upstream Denial and Flutter Engine RPMs needed for the preview. The ordinary Denial launcher and UI come from the upstream packages.

`denial-wuji-dpu-idle.patch` is against [Denial ffdf3ffc](https://github.com/denialwm/denial/commit/ffdf3ffcdad38e533ae99e55d0afa54c90915ef9). Build the `deniald` binary from that revision with the patch applied, the locked Rust dependencies, Flutter enabled and Fedora 44 ARM64 library dependencies. For the verified build the release profile used eight code generation units, LTO off, and `DENIAL_BUILD_VERSION=0.7.10-wuji-dpu-ffdf3ffc`.

Inside the Fedora 44 build environment with RPM build tools, package the compositor binary verified on the native DVT2 panel.

```sh
bash build_files/denial-wuji/build-rpm.sh /path/to/verified/deniald denial-inputs
```

The packager checks the executable's SHA-256 and preserves its bytes. The image installer checks the resulting RPM's SHA-256. The preview needs the verified RPM even when enabled in combination with DroidLoom. The package stays outside Git.
