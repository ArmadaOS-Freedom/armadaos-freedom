# Y700 四代 USB 输入电流

适用设备为联想 Y700 四代 TB322FC（Elden，SM8750P）。以下实机结果来自 ArmadaOS Freedom 的 Linux 7.2.6。

## 现象与数据来源

在长边 USB-C 口进入充电泵快充时，标准 `USB_CURR_NOW` 返回约 **0–12 mA**。同一工况下，原厂固件的充电泵日志显示实际总输入电流接近 **5 A**。普通充电和停止给电池充电时，标准属性能读到合理的数量级。

同机型原厂 Android 的充电模块 `qti_battery_charger.ko` 通过只读 PMIC GLINK 请求暴露 `ibus_total`。模块的类型信息和请求构造确认读取命令为 `0x60`，属性为 `0x30`。实机与固件日志的对照确认回包单位为 mA。

## 内核与诊断

[内核补丁](../../packages/kernel/patches/0256-power-supply-battmgr-elden-ibus-total.patch) 将 `IBUS_TOTAL` 转为 µA 后供 `qcom-battmgr-usb/current_now` 使用。它与普通电池管理请求共用互斥锁，供应商回包使用独立的完成事件。测试用启动参数为 `qcom_battmgr.elden_ibus=1`，板级匹配为 `lenovo,elden`。补丁默认关闭，短边口、显式旁路和休眠恢复仍待实测。

在长边口接电时，可以用[充电诊断命令](../../system_files/usr/bin/armada-charge-debug)短时采集固件日志：

```bash
sudo armada-charge-debug --watch 5 --usb-input
```

诊断命令会在有有效充电泵样本时输出该样本。停止充电时，它可以输出常规输入监测的结果。没有有效样本时会报告不可用。日志模块首次加载后保留至下次重启。

## 实机验证

- 在 80% 停止给电池充电时，候选驱动报告 **0.10 A**，串联 USB-C 功率计显示约 **0.1 A**。
- 长边口普通充电时，候选驱动报告 **2.42–2.49 A**，固件常规输入监测为 **2.49 A**，功率计显示约 **2.4 A**。
- 长边口约 **45 W** 的充电泵快充时，原驱动报 **12 mA**，候选驱动连续 14 个样本为 **4.931–4.996 A**，同期固件充电泵为 **4.924–4.978 A**。切换期间电池电流维持在约 **8.6 A**，USB 输入保持在线。
- 同期充电泵电压约为 **9.05–9.08 V**，普通 USB 节点电压约为 **9.47–9.56 V**。电压测点仍待核对，本补丁的验证范围是 `current_now`。

相关实现见 [Elden 设备树](../../packages/kernel/dts/sm8750-lenovo-elden.dts)和 [Linux 7.2.6 电池管理驱动](https://raw.githubusercontent.com/gregkh/linux/v7.2.6/drivers/power/supply/qcom_battmgr.c)。
