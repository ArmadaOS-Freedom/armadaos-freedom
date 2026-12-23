# TB710FU magnetic keyboard (pogo keyboard + touchpad)

TB710FU 原装 Pogo 磁吸键盘（键盘 + 触摸板）在 ArmadaOS Freedom 上的支持。
硬件供电与引脚复用全部在设备树内完成（不引入树外内核模块），用户态守护进程与
systemd unit 按仓库镜像布局集成：

| 路径 | 作用 |
|---|---|
| `packages/kernel/dts/sm8650-lenovo-tb710fu.dts.patch` | 新增 `uart7`（`serial@a9c000` + `serial2` alias）与 `qup_uart7_default` pinctrl；启用 `vreg_l1b_1p8`（1.8 V）与 `vreg_l8b_1p8`（3.296 V）常开供电；将 GPIO81 从 `SW_LID` 改为 `SW_TABLET_MODE` |
| `system_files/usr/lib/systemd/system/tb-pogo-keyboard.service` | 运行用户态守护进程 |
| `system_files/usr/libexec/armada/tbkb.py` | 按 `a9c000.serial` 查找 UART、通过 GPIO cdev 控制 `tx-en`、解帧 → `uinput` 键盘/触摸板、功能键与 LED 闭环 |
| `docs/keyboard-protocol.md` | 协议细节（帧格式、扰码表、包类型、LED 命令） |
| `docs/evidence/` | 实机运行证据（状态截图 + 12 s 原始字节流） |

`tb-pogo-keyboard.service` 带 `ConditionFirmware=device-tree-compatible(lenovo,tb710fu)`，
由 `build_files/40-vendor-system-files.sh` 统一 enable，只在本机型生效。

## 硬件

| 项 | 值 |
|---|---|
| UART | `qupv3_se7` = `serial@a9c000`（`qcom,geni-uart`，DTS alias `serial2`），921600 8N1 |
| 引脚 | `tlmm` GPIO62 (TX) / GPIO63 (RX)，function `qup1_se7` |
| `tx-en` | `tlmm` GPIO100（半双工方向脚：低电平接收、高电平发送）。DTS 不做 `gpio-hog`，由 `tbkb.py` 通过标准 Linux GPIO v2 字符设备（`/dev/gpiochip*`，`f100000.pinctrl` line 100）常拉低，仅在回写 LED 位图帧时短暂拉高 |
| 供电 | `vreg_l1b_1p8`（1.8 V 逻辑）+ `vreg_l8b_1p8`（键盘主供电，节点名沿用上游基础 DTS 的 `1p8`）。TB710FU 原厂设备树中两路 LDO 仅有 `lenovo_kb` 使用（无 SD 卡槽，`sdhci@8804000` 为 disabled），因此在 DTS 中设为 `regulator-always-on` / `regulator-boot-on` |
| L8B 电压 | **3.296 V**（`pmic5_pldo` 在 8 mV 步进下 ≤ 3.3 V 的最高档；请求 3.3 V 会触发 RPMh 电压约束失败，2.96 V 能用但不稳） |
| 吸附检测 | `tlmm` GPIO81（原厂 `lenovo_kb` 的 `plug-gpios`，非皮套霍尔 `hall_irq`）。DTS 已从 `SW_LID` 改为 `SW_TABLET_MODE`（`GPIO_ACTIVE_HIGH`：吸上拉低 = `0` 非平板模式，拔下 = `1` 平板模式） |

## 组成

- **设备树**：完成 UART7、pinctrl、`serial2` alias、两路 LDO 供电和 GPIO81 `SW_TABLET_MODE` 映射，无需树外内核模块或运行时 logind 合盖绕过脚本。
- **`tbkb.py`**：
  - 监听 `gpio-keys` 的 `SW_TABLET_MODE`（GPIO81）：未接键盘（`tablet mode = 1`）时关闭串口与 `tx-en`、主循环无限阻塞等待事件（零轮询、零日志刷屏），吸上键盘后再打开串口；
  - 仅在有触摸板平滑队列、待释放轻点或长按连发时使用 6 ms 短超时，空闲时避免高频唤醒；周期性 `stats` 与串口重开日志仅在开启 `TBKB_DEBUG=1` 或 `/run/tbkb-debug` 时输出；
  - 通过 sysfs 按 `a9c000.serial` 自动定位串口（回退 `/dev/ttyHS2`）；
  - 通过 `/dev/gpiochip*`（GPIO v2 ioctl）控制 GPIO100 `tx-en`，发 LED 帧时先 `termios.tcdrain()` 刷空发送缓冲再拉低方向脚；
  - PPP 解帧 + 滚动 XOR 解扰 + 校验和验证；
  - `uinput` 注入键盘、触摸板、音量键（`KEY_VOLUMEUP/DOWN`）、亮度键（`KEY_BRIGHTNESSUP/DOWN`）和麦克风静音键（`KEY_MICMUTE`）；
  - 通过 `systemd-logind` 动态查询当前活动会话用户（兼顾游戏模式与桌面模式）调用 `wpctl` 处理静音键与按 `@DEFAULT_AUDIO_SOURCE@` 实际状态同步麦克风 LED，并维护 CapsLock / 静音 / 麦克风三灯闭环。

## 已在真机验证

在 #217 参考实现（ArmadaOS `20261125.d944532` / Linux 7.2.6）上已验证：打字、Delete/方向键、触摸板（移动/轻点/双指滚动/双指轻点右键/三指拖）、0x12 功能键（静音/音量±/麦克风灯/亮度±/放大/收藏）、CapsLock 灯闭环（`keys=39 sends=39 mismatch=0`，延迟 45–130 ms）。

当前纯 DTS + GPIO cdev 版本待构建签名测试包后进行真机回归验证。

## 已知限制

- 麦克风静音键会注入 `KEY_MICMUTE` 交由桌面/PipeWire 处理，并按 `@DEFAULT_AUDIO_SOURCE@` 的实际静音状态同步键盘 LED；由于当前 TB710FU 声卡 DTS 暂无板载麦克风采集 DAI link，未接外置（蓝牙/USB）麦克风时无采集设备可切，指示灯保持熄灭（不再伪翻转点灯）。
- 亮度键改为注入 `KEY_BRIGHTNESSUP/DOWN` 交由桌面/合成器处理以保持滑条同步；桌面模式（KDE PowerDevil）可直接响应，游戏模式（gamescope）下的响应与 OSD 表现待真机确认。
- LDO 常开对无键盘场景待机电流的影响待实测。
