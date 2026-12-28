# Lenovo Y700 Wuji (TB324ZC) DVT2 firmware

Stock input: TB324ZC CN Android 16, ZUXOS 2.0.10.262. These vendor files are
for the matching Wuji hardware. They are not covered by the project's source
code license. They contain neither a partition image nor an RMTFS backup.

- `gen80200_zap.mbn`: GPU secure shader, installed under
  `qcom/kaanapali/Lenovo/wuji/` and included in the initramfs.
- `audio.tar.xz`: 57 ADSP, SoCCP and amplifier files under
  `qcom/kaanapali/lenovo/wuji/` (lowercase). See the [size and hash
  manifest](../../../build_files/wuji-audio-firmware.manifest).
- `modem.tar.xz`: 83 MPSS, modem DTB, IPA, OEM and MCFG files under
  `qcom/kaanapali/Lenovo/wuji/`. `modem.sha256` uses paths relative to this
  directory, including the stock empty `hw_configs_info.elf`.

`SHA256SUMS` pins the three inputs. To check all archive members without a
system installation, run from the repository root with a new destination:

```sh
python3 -B build_files/wuji_dvt2.py install-firmware "$(mktemp -d)"
```

Panel build data is separate: see the [kernel overlay](../../../packages/kernel/overlays/wuji-dvt2/README.md).
The universal EDL job checks the installed files, split volumes and expanded
payloads. Before issuing a descriptor for signing, it verifies the normal,
diagnostic and signed disk boot trees and the active `ARMADA_BOOT` seed's
binding to the installed OSTree deployment. CI then signs and verifies the
descriptor before upload. To recheck the signed media, use
`python3 build_files/verify_wuji_package.py --help` with the reassembled ZIP
and the original volumes. The descriptor and boot signatures use the repository
public key; no private key or optional Android touch decoder belongs here.
