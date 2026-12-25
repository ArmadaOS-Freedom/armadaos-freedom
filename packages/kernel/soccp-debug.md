# TB322FC SoCCP 握手调试

仅用于 Lenovo Elden 的 SM8750 SoCCP。配套内核和设备树会提供 root 专用属性 `soccp_handshake`，权限为 0600。该接口面向单个客户端，不提供任意寄存器写入或独立的常驻唤醒命令。

## 自动挂起路径

TB322FC 选择 s2idle 时，`suspend-dispatch` 在冻结用户空间前调用 `tb322fc-soccp-suspend`。仅当读到 `ready=1 tcsr=0x1 held=0` 时发送一次 `cycle`，随后确认 `ready=1 tcsr=0x8 held=0`。已在 D3 或处于活动状态时跳过握手。旧内核缺少该接口时仍可正常尝试挂起，PCIe 驱动独立判断是否能撤销带宽保底。

如果资源仍被持有、写入失败或发出请求后无法确认 D3，脚本会取消本次挂起并记录错误。不会自动重试、停止或重载固件。手动调试时请避免与系统挂起并发。

## 先观察

在已启动配套内核的设备上，以 root 读取平台设备属性。没有该文件时检查 DTB 和内核版本，不能用其他 remoteproc 替代。

```sh
h=/sys/bus/platform/devices/remoteproc-soccp/soccp_handshake
cat "$h"
```

- `ready=1` 表示指定的原厂固件处于运行状态并已完成 handover。它不代表 D0。
- `tcsr` 为 AP 侧寄存器读数。0x2 和 0x4 是活动状态指示，0x8 是 D3。0x1 的定义尚未确认。
- `held=1` 表示驱动仍保留握手资源。这时不应开始下一次挂起。
- `trace` 为阶段采样开关。`pong_irq` 为可选中断号，0 表示未获取。`pongs` 只统计调试命令期间观察到的上升沿，不参与握手判定。

如果需要查看 D3 在哪个阶段变化，先开启采样，完成一次正常睡眠并唤醒后关闭。以下命令本身不会触发挂起或向固件发请求。

```sh
printf 'trace_on\n' > "$h"
# 在正常唤醒后执行后两行
printf 'trace_off\n' > "$h"
journalctl -k -b --no-pager -g 'SoCCP|remoteproc-soccp'
```

按同一轮的时间顺序比较 `dpm_suspend_noirq`、`machine_suspend`、`dpm_resume_noirq` 的 begin 和 end。只有 `read=0` 的样本有效。若 machine_suspend 结束时已经从 0x8 变成 0x1，则变化发生在设备恢复之前。若该时刻仍为 0x8，随后才变为 0x1，优先检查设备恢复回调。这些读数不能单独证明固件复位。采样与日志可能改变时序。

## 单次主动试验

仅在设备空闲、无游戏、无其他 SoCCP 客户端、已确认 `ready=1 held=0` 时使用。优先在唤醒后观察到稳定 0x1 时单独测试，先记录结果，再决定是否测试挂起。不要在驱动卸载、固件重载或系统睡眠期间并发操作。

```sh
printf 'cycle\n' > "$h"
cat "$h"
journalctl -k -b --no-pager -g 'SoCCP (cycle|retry)' -n 5
```

驱动只接受 0x1 或 0x8 作为首次读数。持有 CX、MX、XO 和 1200 kB/s 带宽后，通过同一个 SMP2P 输出字的 bit 10 请求唤醒，先轮询 TCSR 的 D0/D1，再读取 SPARE 的 bit 0。随后通过 bit 9 请求休眠并重新确认 D3。三次轮询分别限时 10 ms。bit 0 的 stop 请求不会被覆盖。SPARE 的 bit 0 与 TCSR 的 0x1 分属不同寄存器。

- 成功需要写入返回成功、日志中 `wake=0 sleep=0 held=0`、随后 TCSR 确认 D3。判断最终驻留仍需检查 PCIe 的 `drop`、RPMh 投票及 CXSD、DDR 的增量。
- 若 `wake` 失败，驱动仍尝试返回 D3，命令返回错误。此时即使 `held=0` 也不能记录为握手成功。首次已是 D3 且未观察到活动状态时，不以未变化的旧 D3 判成功。
- 若 `held=1`，驱动阻止挂起。确认仍为 `ready=1` 后可以手动写入一次 `printf 'retry\n' > "$h"`，再读取状态。这会清除两个请求位并重发 sleep，使 SMP2P 产生新的通知。它不会再次请求唤醒。若仍未恢复，停止试验并保留日志，避免循环重试或强制撤票。

## 实现依据

- [高通 SM8750 设备树](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8750/blob/d50b305f7da9e14715a25120a4ac7b1a4b8b97c3/kernel_platform/qcom/opensource/devicetree/qcom/sun.dtsi#L3633-L3676)
- [高通 PAS 客户端状态转换](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/6028f47faddaa27700f8dd3a1d83906ea8f27170/drivers/remoteproc/qcom_q6v5_pas.c#L1138-L1279)
- [SPARE 用于补充确认唤醒](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/commit/318b02ddb231cef647c0448108c94031a1bfdeb2)
