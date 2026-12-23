# Y700 四代 USB 输入电流与功率

适用设备为联想 Y700 四代 TB322FC（Elden，SM8750P）。以下实机结果来自 ArmadaOS Freedom 的 Linux 7.2.6。

## 现象与数据来源

在长边 USB-C 口进入充电泵快充时，标准 `USB_CURR_NOW` 返回约 **0–12 mA**。同一工况下，原厂固件的充电泵日志显示实际总输入电流接近 **5 A**。普通充电和停止给电池充电时，标准属性能读到合理的数量级。

同机型原厂 Android 的充电模块 `qti_battery_charger.ko` 通过只读 PMIC GLINK 请求暴露 `ibus_total`。模块的类型信息和请求构造确认读取命令为 `0x60`，属性为 `0x30`。实机与固件日志的对照确认回包单位为 mA。

## 内核与诊断

[内核补丁](../../packages/kernel/patches/0256-power-supply-battmgr-elden-ibus-total.patch) 将 `IBUS_TOTAL` 转为 µA 后供 `qcom-battmgr-usb/current_now` 使用。它与普通电池管理请求共用互斥锁，供应商回包使用独立的完成事件。测试用启动参数为 `qcom_battmgr.elden_ibus=1`，板级匹配为 `lenovo,elden`。补丁默认关闭。显式旁路和休眠恢复仍待实测。

## USB 输入功率

启用 `qcom_battmgr.elden_ibus=1` 后，[输入功率补丁](../../packages/kernel/patches/0257-power-supply-battmgr-elden-usb-input-power.patch)按 UCSI 的受电端口状态选择 VBUS。C1 使用普通 USB 电压属性，C2 使用本机固件复用的 WLS 电压属性。短边独占供电时，C2 属性连续读到 9.30–9.39 V，普通 USB 电压属性仍读到未使用长边口的约 1.1–1.3 V。

驱动从同一请求序列取得所选 VBUS 和 `IBUS_TOTAL`，计算 `/sys/class/power_supply/qcom-battmgr-usb/power_now`，单位为 µW。换口期间和双口同时在线时返回数据不可用。已确认两口均离线时返回 0。该值是平板侧的接口输入功率。可用以下命令转换为瓦数。

```bash
awk '{ printf "%.2f W\n", $1 / 1000000 }' /sys/class/power_supply/qcom-battmgr-usb/power_now
```

临时加载候选模块后，短边口快充连续 9 次读到板端 VBUS 9.354–9.446 V、输入电流 5.921–6.324 A，`power_now` 为 54.74–59.97 W。电压、电流和功率的独立 sysfs 读取发生在不同时间，功率节点为每次读取自行采集一对有效电压和电流。试验结束后已恢复原驱动及 70%／80% 阈值。随后再次启用候选驱动，实测两口均离线时持续返回 0 W。用户确认候选驱动在长边和短边口都能正常读取输入数据。

在长边口接电时，可以用[充电诊断命令](../../system_files/usr/bin/armada-charge-debug)短时采集固件日志：

```bash
sudo armada-charge-debug --watch 5 --usb-input
```

诊断命令会在有有效充电泵样本时输出该样本。停止充电时，它可以输出常规输入监测的结果。没有有效样本时会报告不可用。日志模块首次加载后保留至下次重启。

## 实机验证

- 在 80% 停止给电池充电时，候选驱动报告 **0.10 A**，串联 USB-C 功率计显示约 **0.1 A**。
- 长边口普通充电时，候选驱动报告 **2.42–2.49 A**，固件常规输入监测为 **2.49 A**，功率计显示约 **2.4 A**。
- 长边口约 **45 W** 的充电泵快充时，原驱动报 **12 mA**，候选驱动连续 14 个样本为 **4.931–4.996 A**，同期固件充电泵为 **4.924–4.978 A**。切换期间电池电流维持在约 **8.6 A**，USB 输入保持在线。
- 同期充电泵电压约为 **9.05–9.08 V**，普通 USB 节点电压约为 **9.47–9.56 V**。这两组读数反映了不同的固件电压来源，输入功率使用所选 USB-C 端口的 VBUS。

相关实现见 [Elden 设备树](../../packages/kernel/dts/sm8750-lenovo-elden.dts)和 [Linux 7.2.6 电池管理驱动](https://raw.githubusercontent.com/gregkh/linux/v7.2.6/drivers/power/supply/qcom_battmgr.c)。
