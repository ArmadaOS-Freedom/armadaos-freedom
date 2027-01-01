# 联想拯救者 Y700 四代

ArmadaOS Freedom 为 Y700 四代提供 kShimC 多系统启动、Steam 游戏模式和面向平板的输入与外设支持。本页记录 TB322FC 的功能状态、已知问题和开发入口。

| 项目 | 配置 |
|---|---|
| 型号 | TB322FC |
| SoC | Qualcomm SM8750 |
| 设备树标识 | `lenovo,elden`、`qcom,sm8750` |
| 内核 | [ArmadaOS Freedom 统一内核](../../packages/kernel/PATCHES.md) |
| Armada Control 配置 | `lenovo-tb322fc`，无风扇平板 |

## 功能状态

| 功能 | 当前状态 |
|---|---|
| kShimC 启动菜单 | 中文菜单、方向和音量／电源键操作已确认 |
| Android 启动 | 可从菜单进入原厂 Android |
| 机身 Linux | 可进入 ArmadaOS 和 Steam 游戏模式 |
| 触屏 | 坐标已修正，点击和滑动已确认正常 |
| Game Mode 显示方向 | 启动时固定 `right`（270°），使用 DPU 硬件旋转；固定方向方案已完成用户实机验收 |
| 90°方向覆盖 | `0234` 修正 QSEED 反射后的取像方向；90°齿轮及四方向 KMS／寄存器技术核验完成，见[旋转验证记录](rotation.md) |
| Steam 会话重开 | 一次固定 270°会话重启的技术检查通过；早期方向切换试验的半屏闪烁原因仍单独追踪 |
| G9 手柄 | 基础按键、单按／双击 Home 及 RGB 控制已确认正常 |
| Armada Control | 使用四代独立配置，隐藏风扇相关入口 |
| 相机总线与空闲释放 | `7.2.6-y700-camera2` 实机通过总线同步、双摄 RAW 和 10/20 分钟 RTC 待机唤醒。默认集成版已完成编译与配置检查，后续电源修订待实机验证。 |

实机结果对应各项所列版本和场景。长期稳定性及其它显示切换场景仍在验证中。

## Game Mode 固定横屏

设备配置提供 `ARMADA_PANEL_ORIENTATION=right`，Steam 启动脚本将它作为 `ORIENTATION` 默认值；`ARMADA_GAMESCOPE_USE_ROTATION_SHADER=0` 使 Gamescope 请求 DPU 旋转，不强制合成器旋转着色器。正常启动即选择 270°，无需在启动后重开 Steam 切换方向。加速度计已通过 SSC 实机验证，Game Mode 的自动切向仍待四个方向实测。

显式的会话 `ORIENTATION`、`/etc/armada/display-orientation.conf` 保存的用户选择和 `FORCE_COMPOSITION_ROTATION=1` 软件回退仍有效。排查时创建的用户会话 `99-rescue-normal.conf` 会继续覆盖设备默认值；验证正常启动前需移除此临时覆盖，并保留副本便于恢复。

2026-11-17，固定 270°方案完成新内核、完整模块和 initramfs 的配套部署、签名 A/B 启动包写入及正常开机，用户确认实机验证完成。开机和一次同方向 Steam 会话重启的 KMS 采样均为两个活动 UBWC plane、rotation 270°、1904×3040@60 Hz，采集日志未见此前的显示提交超时。前序静态标记图和 30 秒齿轮也已实屏确认。

用户验收未逐项列出游戏、刷新率和测试时长；高刷切换、休眠恢复、其它 DPU12 设备及长期稳定性继续分场景验证。早期方向切换试验的半屏闪烁原因仍单独追踪，本次验收不用于宣称已定位该历史故障根因。

90°方向覆盖在此基础上通过 `0234` 修正最终反射下的 QSEED pixel-extension fetch，默认启动仍为270°。2026-11-18至19日完成90°静态／齿轮与四方向硬件状态技术核验；连续重启时的 Decky 退出和 Gamescope 清理报错仍单独保留，未扩称切换生命周期全部通过。补丁原理、构建来源和验证边界见[旋转验证记录](rotation.md)。

### Steam 主界面缩放

Y700 四代、五代和无极在只使用内屏的游戏模式下，开启 Steam「设置 → 显示 → 自动缩放用户界面」会以 1.5 倍显示主菜单。关闭自动缩放后可用滑块自行调整。再次切回手动时会保留上一次选择的倍率。

界面缩放只改变控件和文字的大小，内屏输出、主菜单渲染高度和每款游戏的分辨率设置保持不变。

## G9 手柄

四代适配旧版 G9（USB `3537:1134`）：

- 摇杆、十字键和 ABXY 可正常操作。
- 单按 Home 打开原菜单，双击 Home 打开右侧快捷菜单。
- 在 Armada Control 的 RGB 页面控制灯光开关、颜色和亮度。

按键通过独立的 InputPlumber 设备配置与 `lenovo_legion_g9` 映射接入，灯光复用 GCM HID 后端。匹配同时考虑平板型号和手柄 ID，与五代的 G9 2026（`3537:1136`）配置分开维护。

## 已知问题与待完成项

- **板载传感器：** 通过 Qualcomm SSC 读取加速度、环境光、距离和磁力计。陀螺仪可通过 `ssccli --sensor gyroscope --timeout 5` 查看三轴数据，应用接入待验证。霍尔盖合开关已加入设备树，尚需刷入新镜像后实测磁吸盖开合。
- **桌面自动旋转：** SensorProxy 使用 Elden 专用的安装矩阵校正 SSC 加速度计的 X、Y 轴。`ssccli` 仍显示 SSC 原始坐标。
- **测温：** 设备树按原厂的 `cust,all-ntc-names` 接入十五路 PMK8550 ADC 热敏电阻。桌面工具复现 ZUXOS `1.5.10.259` 的 Lenovo 外壳温度估算（模型 V3、prod 1），只用于显示。物理读数、估算结果和休眠恢复待新镜像实测。
- **SoC 协处理器和调试：** SoCCP 的原厂固件加载、CoreSight TNOC/TPDA/TPDM 的绑定待新镜像实测。SPSS 固件内存已保留，远程处理器、SPCom 和 StrongBox 仍待适配。
- **CDSP：** Elden 设备树启用 CDSP 和 FastRPC。启动服务从原厂 Android `modem_a` 或 `modem_b` 分区只读获取 CDSP 固件。此版本的启动和待机恢复待新镜像实测。
- **主动手写笔：** 原厂通过 Novatek 触控控制器提供。缺少配件做实测，暂缓适配。

- **蓝牙：** WCN7861 驱动与五份固件已接入正式打包流程；新镜像的冷启动、配对、重连及休眠恢复待真机验证，见[蓝牙固件与构建说明](bluetooth.md)。

- **充电与双 USB：** 充电功率上报、快充兼容性及长边／短边端口行为仍需完善。
- **安装与更新：** 公共安装流程仍在完善，OTA 源码策略与钩子已接入，完整的引导载荷同步及系统更新尚未通过端到端验证。
- **启动器：** 手动／自动机型选择与默认启动项仅在本次启动内生效，持久化暂缓。TF 卡启动及高级启动操作不在上述已确认范围内。
- **手柄扩展功能：** 独立背键、IMU、震动、其它手柄模式及插拔／休眠恢复尚未完整验证。
- **相机：** `7.2.6-y700-camera2` 实测通过内核总线初始化、双摄 RAW、后摄手动调焦和停流后的资源释放，DDR 可退出最高档锁定。默认集成版还需复测这些项目。色彩标定、AE/AWB/AF、软件 ISP、应用集成、DDR/CX/AOSS 深层驻留和精确待机瓦数仍待验证。见[相机与待机记录](camera/README.md)。

## 桌面硬件状态

在桌面应用菜单打开 **Armada 硬件状态**（英文菜单为 **Armada Hardware Status**）。按回车重新读取，输入 `q` 退出。终端运行 `armada-hardware-status` 可读取一次快照，附加 `--no-ssc` 可跳过 SSC 即时采样。

界面显示盖合状态、SSC 传感器、各路物理温度和外壳估算，以及 ADSP、CDSP、SoCCP、SPSS 和 CoreSight 的运行状态。外壳估算只在模型所需的物理读数均可用时显示。工具无需管理员权限。

原厂 Android 上的 SPSS 在 `188101c.remoteproc-spss` 绑定，固件使用 `0x9b0a0000` 起始的保留内存。Linux 的状态页可以独立确认这段保留内存、远程处理器和 SPCom 设备。移植需要验证引导程序交接、签名固件选择和 SPSS 专用的 GLINK 传输。[Android SM8750 SPSS 驱动](https://github.com/LineageOS/android_kernel_oneplus_sm8750/blob/0c7e7eb67745dfe25af521fefdaa7e384c66d00a/drivers/remoteproc/qcom_spss.c) · [GLINK SPSS 驱动](https://github.com/LineageOS/android_kernel_oneplus_sm8750/blob/0c7e7eb67745dfe25af521fefdaa7e384c66d00a/drivers/rpmsg/qcom_glink_spss.c)

## 内核与启动

四代与[五代](../lenovo-tb323fu/README.md)共用 [`packages/kernel`](../../packages/kernel/) 中的 Linux 基础内核及 Freedom 补丁集。统一构建产生内核、完整模块树和两代各自的设备树；驱动中的板级行为按机型匹配。

四代使用 `lenovo,elden` / SM8750，五代使用 `lenovo,baldur` / SM8850。两代仍需各自的设备树和启动载荷，**boot 镜像不能互刷**。统一内核并不意味着两代已经共用安装包或完成 OTA 验证。

四代的 `0153`、`0154`、`0155` 内核补丁提供按 `lenovo,elden` 匹配的显示关停与启动处理；五代显示支持使用独立的 Baldur 匹配。固定方向配置不等于所有会话恢复问题已经解决。

引导构建见[四代引导说明](boot/README.md)，其中分别介绍原厂 Android 基座打包和机身 Linux／诊断环境打包。四代使用 `tb322fc_android_defconfig` 启动器配置，不能直接套用五代的 DTB 和离线打包布局。

系统更新目标为 Freedom 的 `ghcr.io/armadaos-freedom/armadaos-freedom`，支持 `stable`、`beta`、`testing` 渠道。四代的引导同步由 [`armada-kshim-sync`](../../system_files/usr/libexec/armada/armada-kshim-sync) 及其配套工具处理；渠道配置与完整 OTA 验证是两项工作，当前验证范围见上方已知问题。

## 源码与来源

| 文件 | 用途 |
|---|---|
| [设备配置](../../system_files/usr/lib/armada/devices/lenovo-tb322fc.conf) | 机型识别、显示旋转和触屏选择 |
| [板级 DTS](../../packages/kernel/dts/sm8750-lenovo-elden.dts) | 保留上游原始设备树 |
| [DTS 适配补丁](../../packages/kernel/dts/sm8750-lenovo-elden.dts.patch) | 启动交接与运行时适配 |
| [相机伴生片段](../../packages/kernel/dts/sm8750-lenovo-elden-camera.dtsi) | 补齐板级 DTS 引用的控制节点 |
| [内核补丁](../../packages/kernel/patches/) | 显示、内存映射等驱动适配 |

板级 DTS 原样取自 [h0cheung/tb322fc-linux-kernel](https://github.com/h0cheung/tb322fc-linux-kernel) 的固定提交 [`6f97250ead155fc3b980856323e99a4623dae73d`](https://github.com/h0cheung/tb322fc-linux-kernel/blob/6f97250ead155fc3b980856323e99a4623dae73d/arch/arm64/boot/dts/qcom/sm8750-lenovo-elden.dts)，保留 BSD-3-Clause SPDX 和 Qualcomm 版权；本项目的适配通过独立补丁维护。

<details>
<summary>设备树适配细节</summary>

相机伴生片段来自同一固定提交的 `sm8750.dtsi` 第 3072–3309 行，摘出 `cci0`、`cci1`、`camss` 三个完整节点并置于 `&soc {}` 下，仅归一化缩进，保留源文件的 BSD-3-Clause SPDX 与 Qualcomm 版权。它补齐 `&camss`、`&cci0`、`&cci0_i2c0`、`&cci1`、`&cci1_i2c0` 标签；对应驱动由共享补丁 0240–0249 提供。

DTS 适配补丁的主要内容：

- 紧接 `#include "sm8750-pmics.dtsi"` 之后包含相机伴生片段。
- 给 CAMCC 设置共享 TITAN_TOP 域生命周期内的两条最低 ICC 票，CAMSS 仅保留实际消费的两条吞吐路径；空闲关域后归零，不以关闭 fw_devlink 绕过总线同步。
- 删除 `memory@a0000000` 节点及其 RAM 注释：内存节点由运行时引导 DT（kShim handoff_memory）重建，原作者的固定 RAM map 未在本机确认。
- `chosen` 保留 `#address-cells`、`#size-cells`、`ranges` 与 simple-framebuffer 模板；`framebuffer` 去掉 unit-address 与固定 `reg`/`width`/`height`/`stride`/`format`，改加 `status = "disabled"`，由运行时 simplefb 处理器按模板填真实地址与尺寸。不向 framebuffer 添加 `memory-region`。
- 给 `reserved-memory` 下的 `ramoops@c2000000` 与 `splash-region@fc800000` 加 `status = "disabled"`，保留其地址元数据但停用，因为这些固定地址未经验证。
- 从 `&mdss` 删除 `memory-region = <&splash_mem>` 与 `iommus`，其余内容不变。
- 保留原 DTS 的 `&apps_smmu` 覆盖（含 `qcom,preserve-boot-mappings`）：该属性的消费方是 `../../packages/kernel/patches/0146-iommu-arm-smmu-elden-boot-handoff.patch`，本目录不重复实现，也不引入全局 SMMU 变通。
- 其余内容（音频、WiFi、USB、面板、触摸等）保持不变。

</details>
