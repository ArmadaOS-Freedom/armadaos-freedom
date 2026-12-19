# TB710FU magnetic keyboard (pogo keyboard + touchpad)

TB710FU 原装 Pogo 磁吸键盘（键盘 + 触摸板）在 ArmadaOS Freedom 上的支持。
最初作为真机验证用的参考实现放在本目录，现已按镜像布局拆分并接入内核构建与
systemd：

| 路径 | 作用 |
|---|---|
| `packages/kernel/out-of-tree/pogo_power/` | `pogo_power.ko`：两路 LDO 与 `tx-en` 控制，装入 `extra/pogo_power/` |
| `packages/kernel/dts/sm8650-lenovo-tb710fu.dts.patch` | 新增 `uart7`（`serial@a9c000`）、`qup_uart7_default` pinctrl、`pogo-power` 节点 |
| `system_files/usr/lib/modprobe.d/pogo_power.conf` | 固定模块参数 `vdd33_uv=vdd33_uv=3296000` |
| `system_files/usr/lib/systemd/system/tb-pogo-power.service` | 加载模块并打开电源轨（`enable=1`、`txen=0`） |
| `system_files/usr/lib/systemd/system/tb-pogo-keyboard.service` | 运行用户态守护进程 |
| `system_files/usr/libexec/armada/tbkb.py` | UART 解帧 → `uinput` 键盘/触摸板，功能键与 LED 闭环 |
| `system_files/usr/libexec/tb710fu/tb710fu-pogo-lid` | 仅 TB710FU：写 `/run/systemd/logind.conf.d/zz-tb-lid.conf`，合盖不 suspend |
| `docs/keyboard-protocol.md` | 协议细节（帧格式、扰码表、包类型、LED 命令） |
| `docs/evidence/` | 实机运行证据（状态截图 + 12 s 原始字节流） |

两个 unit 都带 `ConditionFirmware=device-tree-compatible(lenovo,tb710fu)`，由
`build_files/40-vendor-system-files.sh` 统一 enable，只在本机型生效。

## 硬件

| 项 | 值 |
|---|---|
| UART | `qupv3_se7` = `serial@a9c000`（`qcom,geni-uart`），921600 8N1 |
| 引脚 | `tlmm` GPIO62 (TX) / GPIO63 (RX)，function `qup1_se7` |
| `tx-en` | **GPIO100，必须由主机输出低电平**，否则键盘不发任何字节 |
| 供电 | `vreg_l1b_1p8`（pogo 逻辑 1.8 V，默认**从未开启**）+ `vreg_l8b_1p8`（键盘主供电） |
| L8B 电压 | PMIC 上限 **3.296 V**；请求 3.3 V 会被拒（`unsupportable voltage range: 3300000-3296000uV`）。2.96 V 能用但不稳，3.296 V 稳定 |
| 吸附检测 | GPIO81，DTS 里被描述为 `SW_LID`（`gpio-keys/event-hall-sensor`） |

## 组成

- `pogo_power.c` —— 可加载模块（323 行）：按全局名取两路 LDO（`regulator_get(NULL, "vreg_l1b_1p8"/"vreg_l8b_1p8")`）、用 gpiod lookup table 绑 GPIO100，导出 `/sys/class/pogo_power/power/{enable,txen}`。
- `tbkb.py` —— 用户态守护进程：PPP 解帧 + 解扰 + 校验、uinput 注入键盘与触摸板、0x12 consumer 功能键、CapsLock 灯闭环（合成器 `EV_LED` + 键盘状态帧回报）。
- 合盖处理没有直接改共享的 `armada-handheld.conf`：只在本机型运行时写 `/run/systemd/logind.conf.d/zz-tb-lid.conf` 并让 logind 重读配置，避免影响其他机型。

## 本地手动安装（调试用）

镜像构建会自动包含上面的文件；如需在不重刷镜像的情况下手工调试，可自行把
`pogo_power.ko`（与运行内核一致的源码树）和 `tbkb.py` 放到 `/var/lib/pogo` 并用
临时 unit 启动，但仓库布局下的正式路径是 `/usr/libexec/armada/tbkb.py` 与
`/usr/lib/modules/<kver>/extra/pogo_power/pogo_power.ko`。

## 已在真机验证

打字、Delete/方向键、触摸板（移动/轻点/双指滚动/双指轻点右键/三指拖）、0x12 功能键（静音/音量±/麦克风灯/亮度±/放大/收藏）、CapsLock 灯闭环（`keys=39 sends=39 mismatch=0`，延迟 45–130 ms）。

早期参考实现里的整机定制（KWin 分屏脚本、自研截图、会话切换、提示音）与本功能
无关且依赖未入库的 `/var/lib/pogo` 资源，已从守护进程剥离，后续如需可作为独立
PR 或配置项再加回。

## 需要注意 / 待商量

1. **模块 vs 纯用户态**：`/sys/class/regulator/*` 的 `microvolts`/`state` 都是 `DEVICE_ATTR_RO`（`drivers/regulator/core.c:623/694`），用户态改不了；所以要么 DTS 里把两路写成 `regulator-boot-on`/`always-on` + 固定电压（**开机即 3.296 V 是否波及 SDHCI/OCP 共用该轨尚未验证**），要么保留一个小模块。`tx-en` 那边不需要模块，`gpioset` 即可。
2. **`SW_LID`**：GPIO81 在 DTS 里被当成合盖开关，键盘一吸上就“合盖”。当前用仅本机型生效的 logind drop-in（`HandleLidSwitch=ignore`）绕过，代价是合盖也不休眠；是否改 DTS 拆分 `SW_LID` 与 hall 传感器以恢复正常合盖行为，想听维护者意见。
3. **已知缺口**：麦克风键目前只切换本地 LED（没有 capture 设备可切）；Steam 游戏模式下没有音量/亮度 OSD；待机功耗与发热尚未测；L8B 长期供电对共用该轨的外设影响待评估。
