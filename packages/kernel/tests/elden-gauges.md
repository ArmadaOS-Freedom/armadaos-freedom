# Y700 四代（TB322FC）双电量计验证

在仓库根目录运行 `python3 packages/kernel/tests/test_elden_gauges.py /path/to/patched/linux`。需要宿主机 C 编译器。测试从应用补丁后的驱动提取请求和回包逻辑，用模拟数据检查映射与错误处理。

## 记录一次插电和拔电过程

在测试镜像的终端中运行以下命令。阶段名可以自定。一次测试使用同一阶段名，避免把同一放电窗口拆开。

```sh
mkdir -p "$HOME/.local/state/elden"
log="$HOME/.local/state/elden/$(date +%Y%m%d-%H%M%S).jsonl"
armada-battery-window --elden-watch desk >> "$log"
# 拔电后观察约 15 分钟，按 Ctrl+C 停止，再执行下两行
armada-battery-window < "$log"
armada-battery-window --elden-sample check
```

启动时记录一行，此后监听内核上报的 USB 在线状态、电池状态、整包百分比和满充容量变化。拔电或在电池供电下启动时，额外采样 15 分钟，间隔约 10 秒，重新接电后停止定时采样。接电期间若没有相关事件，日志保留上次读数，不能视为拔电前一刻的测量。需要精确对照时可在拔电前另开终端运行单次采样。工具不安装后台服务，不阻止休眠。

每行 JSON 的 gauges 保存原始节点值。missing 列出缺失、读取失败或非整数的节点，对应值为 null。若 fg1_soc 和 fg2_soc 都缺失，只能观察整包。read_ms 为顺序读取耗时，usb_changed 为真说明读取前后供电状态不同。汇总中的 gauge_changes 按采集顺序列出关键变化，完整分路电压、电流和温度保留在原始日志中。estimates 仅覆盖相邻、屏幕状态相同且能确认放电的短区间，长缺口和休眠时间不外推。

## 平板读数

仅 `lenovo,elden` 在 `/sys/class/power_supply/battery/` 下提供这些只读属性。读取时使用联想 HQ GET（0x60），无需启用 `elden_ibus`。驱动不定时轮询，不修改系统电量或充电阈值。

| 节点 | 十进制属性编号 | 含义 |
| --- | --- | --- |
| fg1_temp / fg2_temp | 12 / 13 | 温度 |
| fg1_current / fg2_current | 14 / 15 | 电流 |
| fg1_voltage / fg2_voltage | 16 / 17 | 电压 |
| fg1_soh / fg2_soh | 22 / 23 | 分路健康度 |
| fg1_cycle_count / fg2_cycle_count | 24 / 25 | 分路循环次数 |
| battery_soh | 36 | 联想电池健康度，与通用 state_of_health 分开记录 |
| fg1_soc / fg2_soc | 44 / 45 | 分路剩余电量 |

HQ 数据按有符号 32 位原值输出。量纲、方向、无效值和两路对应的物理位置均待实机核对。勿把负值当作有效健康度，勿直接平均两路 SOC。前置诊断补丁的 capacity_raw 为通用 BATT_CAPACITY 原值，驱动将它除以 100 后上报 capacity。

在长时间接电结束前、拔电后立即及负载稳定后分别执行一次。每次读取为独立请求，记录时间和 USB 在线状态。比较 charge_full 是否发生变化，以及两路 SOC 和 capacity_raw 是否同步下降。charge_counter 可能由整数电量反算，不能单独证明实际耗电量。

```sh
cd /sys/class/power_supply/battery || exit 1
date -Is
cat ../qcom-battmgr-usb/online
for name in status capacity capacity_raw charge_full charge_counter current_now voltage_now temp state_of_health battery_soh fg1_* fg2_*; do
    printf '%s ' "$name"
    cat "$name" || echo unavailable
done
```
