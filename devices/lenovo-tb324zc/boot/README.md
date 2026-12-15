# Y700 无极 Android 启动包

本工具使用已解锁 TB324ZC 中国版 ZUXOS 2.0.10.262 的 B 槽完整 `boot` 备份。封包前核对整个 96 MiB 输入的 SHA-256。其他固件、A 槽或其他机型的镜像需要分别验证。

在仓库根目录运行。`$stock_boot`、`$runtime`、`$tools` 和 `$output` 分别指原厂 boot 备份、无极 `kShimC.bin`、打包工具目录和新的输出目录。

```sh
python3 -B devices/lenovo-tb324zc/boot/build_android_boot.py \
  --stock-boot "$stock_boot" \
  --runtime "$runtime" \
  --packer "$tools/MultiBootKernelPatcher" \
  --unpacker "$tools/UnpackTool" \
  --avbtool packages/kshim-tools/vendor/avbtool.py \
  --out "$output"
```

仅对接收诊断标记的 runtime 使用 `--dt-probe-report-slots`，它在 boot 头的命令行中加入两个占位参数。普通菜单包保留原命令行。两种包都使用由原厂 Android 内核和 4 MiB kShimC 组成的布局。`init_boot`、`vendor_boot`、`dtbo` 和独立 `vbmeta` 分区继续由原厂启动链提供。

输出 `boot.img` 使用新的 `NONE` AVB 元数据，其散列可独立核验。原厂镜像的 v4 头将签名长度记为零，内核之后的对齐区还包含两份 GKI 签名。重打包会移除这两份签名并重建外层 AVB 元数据。原厂内核的原字节可由 manifest 恢复，封包脚本会解包比对并验证重新打包结果。实际能否临时启动取决于设备固件对候选镜像的处理。

## Linux 内存诊断

以下命令从仓库根目录执行。使用已应用 Freedom 补丁且未做原地编译的内核源作为 `$kernel_src`，每次构建给出新的输出目录。示例使用 ARM64 交叉工具链、主机 C 编译器、Python 3、gzip、fdtget 和 kmod。

```sh
boot=devices/lenovo-tb324zc/boot
version=$( . packages/kernel/BASE.env && echo "$VERSION" )
KERNEL_HOST_CHECKS_ONLY=1 WORK_DIR="$work/src" OUT_DIR="$work/checks" \
  bash packages/kernel/scripts/build-kernel.sh
kernel_src="$work/src/linux-$version"
bash "$boot/build_diagnostic_kernel.sh" "$kernel_src" "$work/display"
bash "$boot/build_diagnostic_initramfs.sh" "$kernel_src" "$work/ram" --display-probe
kernel_image="$work/display/Image"
wuji_dtb="$work/display/wuji.dtb"
initrd="$work/ram/wuji-diagnostic.cpio.gz"
run=$(sha256sum <"$initrd" | cut -c1-12)
```

默认板树的内屏由固件初始化，kShimC 用实际地址、尺寸和行跨度补齐 framebuffer。加上 `--display-probe` 时，诊断程序在两次写入后分别回读五个像素，记录为 `WUJI_DISPLAY_FRAME`。面板是否实际刷新仍需单独核实。省去该参数可只显示诊断文字。

### USB 2.0 外设诊断

`--usb` 将 SE5 上的 PTN3222、M31 PHY、DWC3 和 CDC ACM 串口编入诊断内核。使用固件选中的端口。`$merged_stock` 指本机对应槽的合并设备树，需保留符号。核对引脚、供电、复位、DMA、IRQ 和角色后可把下方输出用于封包。

```sh
bash "$boot/build_diagnostic_kernel.sh" "$kernel_src" "$work/usb" --usb
python3 -B "$boot/verify_usb_tree.py" "$merged_stock" "$work/usb/wuji.dtb"
kernel_image="$work/usb/Image"
wuji_dtb="$work/usb/wuji.dtb"
```

### 用相同版本的完整 Freedom 内核诊断

将完整内核包解到 `$package` 目录，保留 `lib/modules/<版本>` 结构。完整 ARM64 Image 与原厂 Android 放在一起会超出本机 boot 镜像预算。小内核从压缩的内存根文件系统获取原始 Image 和诊断 initramfs，检查板型与文件尺寸后使用 `kexec_file_load` 交接。两阶段共用传入的板树。以下示例使用上一步的 USB 板树。

```sh
modules="$package/lib/modules/$version"
bash "$boot/build_diagnostic_kernel.sh" "$kernel_src" "$work/stage" --stage
bash "$boot/build_diagnostic_initramfs.sh" "$kernel_src" "$work/target" \
  --display-probe --unified-usb "$modules"
bash "$boot/build_unified_initramfs.sh" "$kernel_src" "$modules/vmlinuz" \
  "$work/target/wuji-diagnostic.cpio.gz" "$work/handoff"
kernel_image="$work/stage/Image"
wuji_dtb="$work/usb/wuji.dtb"
initrd="$work/handoff/wuji-stage.cpio.gz"
run=$(cat "$work/handoff/run.tag")
```

`--unified-usb` 仅带入同包的 `phy-nxp-ptn3222.ko` 和 `dwc3-qcom.ko`。目标内核需要内置 configfs、USB gadget 和 ACM。串口仅输出本次标记、系统、内存与显示诊断，不提供 shell。若只需内屏诊断，省去 `--unified-usb "$modules"`，并使用 `$work/stage/wuji.dtb`。引导脚本的 `--qemu` 模式只接受虚拟机板型。

### 封包与返回

使用 kShimC 的 `tb324zc_linux_diagnostic_defconfig` 生成 `$runtime`。以下命令沿用开头的原厂镜像和工具路径。先检查输出目录中的 `report.json` 和 `boot.img` 哈希。

```sh
python3 -B "$boot/build_linux_diagnostic.py" \
  --stock-boot "$stock_boot" --linux-image "$kernel_image" \
  --dtb "$wuji_dtb" --initrd "$initrd" --runtime "$runtime" \
  --packer "$tools/MultiBootKernelPatcher" --unpacker "$tools/UnpackTool" \
  --avbtool packages/kshim-tools/vendor/avbtool.py \
  --bootargs "armada.wuji_run=$run console=tty0 fbcon=nodefer fbcon=rotate:3 clk_ignore_unused pd_ignore_unused regulator_ignore_unused rdinit=/init panic=10 oops=panic" \
  --out "$output"
```

确认设备为已解锁的 TB324ZC .262 B 槽，使用 `fastboot boot` 临时加载。菜单默认进入原厂 Android。封包时指定 `--default-entry maintenance` 可让倒计时结束后自动选择 Linux 诊断。正常运行的 `/init` 在 75 秒后请求重启。回到 Android 后核对启动 ID、槽位、vbmeta 摘要、基带版本和触控设备。仅看到 Android 返回不足以证明目标内核进入用户空间。
