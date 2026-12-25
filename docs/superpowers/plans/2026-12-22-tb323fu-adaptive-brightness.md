# TB323FU Steam 与 Plasma 自适应亮度实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 为 TB323FU 补齐 SSC 环境光，复用 #374 修复 Steam 自适应亮度，并用 Plasma 原生 SensorProxy 路径完成桌面验收。

**架构：** 原厂分区只读提取 → hexagonrpcd → SensorProxy `ssc-light`。Steam 使用 #374 的 CEF 控制和渐变，Plasma 使用 KWin 既有 `m_lightSensor`；五代停用旧 IIO 镜像桥，避免重复持有光感。

**技术栈：** Python 3、Gio/D-Bus、systemd/udev、JavaScript、Node test、V100 Docker、TB323FU 真机。

---

## 文件结构与职责

### 修改

- `system_files/usr/libexec/tb710fu/tb710fu-sensors-prepare`：多机型 SSC 文件提取；新增 `--baldur` 和 ext4 vendor 支持。
- `system_files/usr/lib/systemd/system-generators/tb710fu-sensors-generator`：为 Baldur 生成 SensorProxy 顺序、重试和停止超时。
- `system_files/usr/lib/systemd/system-sleep/45-tb710fu-sensors`：Baldur 睡前停流、唤醒恢复。
- `system_files/usr/lib/systemd/user/armada-steam-adaptive-brightness.service`：Elden/Baldur 条件与通用描述。
- `system_files/usr/lib/systemd/system/armada-als-bridge.service`：Elden/Baldur 禁用旧 IIO 桥。
- `system_files/usr/libexec/armada/armada-steam-adaptive-brightness`：通用模块说明，不改变控制算法。
- `tests/test_tb710fu_sensors.py`：Baldur 提取、服务、udev、generator 和休眠回归。
- `devices/lenovo-tb323fu/README.md`：用户使用范围、文件来源和恢复说明。

### 创建

- `system_files/usr/lib/systemd/system/tb323fu-sensors-prepare.service`：只读提取的独立 oneshot。
- `system_files/usr/lib/systemd/system/tb323fu-hexagonrpcd.service`：Baldur FastRPC 服务和沙箱。
- `system_files/usr/lib/udev/rules.d/81-armada-tb323fu-sensors.rules`：仅在 Baldur 启用 `ssc-light`。
- `tests/test_steam_adaptive_brightness_units.py`：Steam 与旧桥机型条件的契约测试。

---

### 任务 1：Baldur 原厂 SSC 文件只读提取

**文件：**
- 修改：`system_files/usr/libexec/tb710fu/tb710fu-sensors-prepare`
- 测试：`tests/test_tb710fu_sensors.py`

- [ ] **步骤 1：在当前 main 基线上运行已有测试**

在 V100 将干净工作树放到 `/home/danyi/tb323fu-adaptive-brightness-20261222/src`，用新的一次性容器执行，不在本机编译：

```bash
ssh V100 'docker run --rm -v /home/danyi/tb323fu-adaptive-brightness-20261222/src:/src -w /src local/armada-personal-kernel-builder:ubuntu24 python3 -B tests/test_tb710fu_sensors.py'
```

预期：现有测试全部 PASS；真实工具用例缺失依赖时只能按原测试声明 SKIP。

- [ ] **步骤 2：先增加 Baldur 提取测试和真正的负例机型**

在 `TB710FU`、`ELDEN` 后新增：

```python
BALDUR = b'lenovo,baldur\0qcom,kaanapali\0'
OTHER = b'lenovo,unsupported\0qcom,unknown\0'
```

新增测试，使用已有 ext4、只读 loop 和分区哈希夹具：

```python
def test_baldur_reads_ext4_vendor_without_writing_stock_partitions(self):
    self.compatible.write_bytes(BALDUR)
    image = bytearray(16 * SECTOR)
    struct.pack_into('<H', image, 1080, 0xEF53)
    lp_super(self.super, {'vendor_a': [(16, VENDOR_SECTOR)]}, image)
    loop = self.root / 'loop'
    loop.write_text(str(self.vendor))
    before = self.partition_hashes()
    self.assert_ok(self.run_helper(args=['--baldur'], FAKE_LOOP=str(loop)))
    self.assertEqual((self.state / 'fw/sensors/sns_reg.conf').read_text(), 'reg config')
    self.assertTrue((self.state / 'fw/sensors/config/json.lst').is_file())
    self.assertTrue((self.state / 'registry/sns_reg_version').is_file())
    self.assertEqual(self.partition_hashes(), before)
    self.assertIn('losetup --detach ' + str(loop), self.log.read_text())
```

- [ ] **步骤 3：运行新测试，确认因缺少 `--baldur` 而失败**

```bash
ssh V100 'docker run --rm -v /home/danyi/tb323fu-adaptive-brightness-20261222/src:/src -w /src local/armada-personal-kernel-builder:ubuntu24 python3 -B tests/test_tb710fu_sensors.py HelperTest.test_baldur_reads_ext4_vendor_without_writing_stock_partitions'
```

预期：FAIL，`usage: tb710fu-sensors-prepare [--elden]`；不是夹具语法错误。

- [ ] **步骤 4：实现最小的多机型参数与状态目录**

在 helper 中加入：

```python
BALDUR_MODEL = b'lenovo,baldur'
```

参数和状态目录保持原默认兼容：

```python
if args not in ([], ['--elden'], ['--baldur']):
    raise PrepareError('usage: tb710fu-sensors-prepare [--elden|--baldur]')
model = (ELDEN_MODEL if args == ['--elden'] else
         BALDUR_MODEL if args == ['--baldur'] else MODEL)
state_defaults = {
    MODEL: '/var/lib/tb710fu-sensors',
    ELDEN_MODEL: '/var/lib/tb322fc-sensors',
    BALDUR_MODEL: '/var/lib/tb323fu-sensors',
}
default_state = state_defaults[model]
```

ext4 分支改为：

```python
elif filesystem == 'ext4' and model in (ELDEN_MODEL, BALDUR_MODEL):
    sensor_files = vendor_ext4_sensor_files(super_path, vendor_offset, vendor_size, state)
```

同步更新模块说明，明确 `--elden` 与 `--baldur` 都是只读提取，不改变已有提取算法。

- [ ] **步骤 5：运行新增测试与完整 helper 回归**

```bash
ssh V100 'docker run --rm -v /home/danyi/tb323fu-adaptive-brightness-20261222/src:/src -w /src local/armada-personal-kernel-builder:ubuntu24 python3 -B tests/test_tb710fu_sensors.py HelperTest'
```

预期：Baldur、Elden、TB710FU 全部 PASS，原厂分区哈希不变。

- [ ] **步骤 6：提交任务 1**

```bash
git add system_files/usr/libexec/tb710fu/tb710fu-sensors-prepare tests/test_tb710fu_sensors.py
git commit -m "为五代增加原厂传感器文件只读提取"
```

---

### 任务 2：Baldur FastRPC、SensorProxy、udev 与休眠链路

**文件：**
- 创建：`system_files/usr/lib/systemd/system/tb323fu-sensors-prepare.service`
- 创建：`system_files/usr/lib/systemd/system/tb323fu-hexagonrpcd.service`
- 创建：`system_files/usr/lib/udev/rules.d/81-armada-tb323fu-sensors.rules`
- 修改：`system_files/usr/lib/systemd/system-generators/tb710fu-sensors-generator`
- 修改：`system_files/usr/lib/systemd/system-sleep/45-tb710fu-sensors`
- 测试：`tests/test_tb710fu_sensors.py`

- [ ] **步骤 1：增加五代服务与 `ssc-light` 契约测试**

在 `IntegrationTest` 新增文件路径并断言：

```python
BALDUR_DAEMON = SYSTEM / 'usr/lib/systemd/system/tb323fu-hexagonrpcd.service'
BALDUR_PREPARE = SYSTEM / 'usr/lib/systemd/system/tb323fu-sensors-prepare.service'
BALDUR_RULE = SYSTEM / 'usr/lib/udev/rules.d/81-armada-tb323fu-sensors.rules'
```

核心断言：

```python
def test_baldur_units_and_light_only_udev(self):
    for unit in (BALDUR_DAEMON, BALDUR_PREPARE):
        self.assertEqual(unit_values(unit, 'ConditionFirmware'),
                         ['device-tree-compatible(lenovo,baldur)'])
    self.assertEqual(unit_values(BALDUR_DAEMON, 'ExecStartPre'),
                     ['+/usr/bin/systemctl start tb323fu-sensors-prepare.service'])
    self.assertEqual(unit_values(BALDUR_DAEMON, 'Environment'),
                     ['HEXAGONRPCD_WRITABLE_REGISTRY=/var/lib/tb323fu-sensors/registry'])
    self.assertIn('/var/lib/tb323fu-sensors/fw',
                  unit_values(BALDUR_DAEMON, 'ExecStart')[0])
    self.assertEqual(unit_values(BALDUR_PREPARE, 'ExecStart'),
                     ['/usr/libexec/tb710fu/tb710fu-sensors-prepare --baldur'])
    rule = BALDUR_RULE.read_text()
    self.assertIn('ENV{IIO_SENSOR_PROXY_TYPE}="ssc-light"', rule)
    self.assertNotIn('ssc-accel', rule)
    self.assertNotIn('ssc-proximity', rule)
    self.assertIn('tb323fu-hexagonrpcd.service iio-sensor-proxy.service', rule)
```

generator 和 sleep hook 分别增加：

```python
baldur = self.run_generator(BALDUR)
self.assertEqual(list(baldur), ['iio-sensor-proxy.service.d/50-tb323fu-ssc.conf'])
self.assertIn('After=tb323fu-hexagonrpcd.service\n', next(iter(baldur.values())))
self.assertEqual(self.run_sleep_hook(BALDUR, ['pre', 'post'], 'active'),
                 ([show, stop, start], False))
```

- [ ] **步骤 2：运行契约测试，确认缺少文件和 Baldur 分支**

```bash
ssh V100 'docker run --rm -v /home/danyi/tb323fu-adaptive-brightness-20261222/src:/src -w /src local/armada-personal-kernel-builder:ubuntu24 python3 -B tests/test_tb710fu_sensors.py IntegrationTest'
```

预期：FAIL，Baldur unit 文件不存在或 generator 没有 `50-tb323fu-ssc.conf`。

- [ ] **步骤 3：实现三个 Baldur 专用文件**

`tb323fu-sensors-prepare.service` 使用 #357 相同的分区依赖和 oneshot 形式：

```ini
[Unit]
Description=Stage Lenovo Y700 Gen 5 sensor hub files
ConditionFirmware=device-tree-compatible(lenovo,baldur)
After=local-fs.target systemd-udev-trigger.service
Wants=dev-disk-by\x2dpartlabel-boot_a.device dev-disk-by\x2dpartlabel-boot_b.device
Wants=dev-disk-by\x2dpartlabel-dsp_a.device dev-disk-by\x2dpartlabel-dsp_b.device
Wants=dev-disk-by\x2dpartlabel-super.device dev-disk-by\x2dpartlabel-persist.device
After=dev-disk-by\x2dpartlabel-boot_a.device dev-disk-by\x2dpartlabel-boot_b.device
After=dev-disk-by\x2dpartlabel-dsp_a.device dev-disk-by\x2dpartlabel-dsp_b.device
After=dev-disk-by\x2dpartlabel-super.device dev-disk-by\x2dpartlabel-persist.device

[Service]
Type=oneshot
PrivateMounts=yes
ExecStart=/usr/libexec/tb710fu/tb710fu-sensors-prepare --baldur
```

`tb323fu-hexagonrpcd.service` 使用 #357 相同的沙箱，仅替换机型、prepare 单元和 `/var/lib/tb323fu-sensors`。udev 只写：

```udev
ACTION=="remove", GOTO="armada_tb323fu_sensors_end"
SUBSYSTEM!="misc", GOTO="armada_tb323fu_sensors_end"
KERNEL!="fastrpc-adsp-secure", GOTO="armada_tb323fu_sensors_end"
PROGRAM=="/usr/bin/grep -azFxq lenovo,baldur /sys/firmware/devicetree/base/compatible", ENV{IIO_SENSOR_PROXY_TYPE}="ssc-light", TAG+="systemd", ENV{SYSTEMD_WANTS}+="tb323fu-hexagonrpcd.service iio-sensor-proxy.service"
LABEL="armada_tb323fu_sensors_end"
```

- [ ] **步骤 4：扩展 generator 与休眠钩子**

两个文件的 case 都增加：

```sh
lenovo,baldur) board=tb323fu ;;
```

匹配正则改为 `lenovo,(tb710fu|elden|baldur)`。输出仍使用 `50-$board-ssc.conf`、`/run/$board-sensors`，不新增其他传感器类型。

- [ ] **步骤 5：运行完整服务回归与静态验证**

```bash
ssh V100 'docker run --rm -v /home/danyi/tb323fu-adaptive-brightness-20261222/src:/src -w /src local/armada-personal-kernel-builder:ubuntu24 python3 -B tests/test_tb710fu_sensors.py'
ssh V100 'docker run --rm -v /home/danyi/tb323fu-adaptive-brightness-20261222/src:/src -w /src local/armada-personal-kernel-builder:ubuntu24 sh -c "sh -n system_files/usr/lib/systemd/system-generators/tb710fu-sensors-generator && sh -n system_files/usr/lib/systemd/system-sleep/45-tb710fu-sensors && systemd-analyze verify system_files/usr/lib/systemd/system/tb323fu-*.service"'
```

预期：测试 PASS，shell 与 systemd 验证退出 0；没有 `ssc-accel`。

- [ ] **步骤 6：提交任务 2**

```bash
git add system_files/usr/lib/systemd/system/tb323fu-*.service system_files/usr/lib/udev/rules.d/81-armada-tb323fu-sensors.rules system_files/usr/lib/systemd/system-generators/tb710fu-sensors-generator system_files/usr/lib/systemd/system-sleep/45-tb710fu-sensors tests/test_tb710fu_sensors.py
git commit -m "为五代接入SSC环境光服务"
```

---

### 任务 3：Steam 接入 #374 并停用旧 IIO 桥

**文件：**
- 修改：`system_files/usr/lib/systemd/user/armada-steam-adaptive-brightness.service`
- 修改：`system_files/usr/lib/systemd/system/armada-als-bridge.service`
- 修改：`system_files/usr/libexec/armada/armada-steam-adaptive-brightness`
- 创建：`tests/test_steam_adaptive_brightness_units.py`

- [ ] **步骤 1：编写机型条件失败测试**

新测试读取真实 unit，执行其中的 grep 条件：

```python
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SYSTEM = REPO / 'system_files'
ADAPTIVE = SYSTEM / 'usr/lib/systemd/user/armada-steam-adaptive-brightness.service'
BRIDGE = SYSTEM / 'usr/lib/systemd/system/armada-als-bridge.service'


class SteamBrightnessUnitTests(unittest.TestCase):
    def check_compatible(self, compatible, expected):
        condition = next(line.split('=', 1)[1] for line in ADAPTIVE.read_text().splitlines()
                         if line.startswith('ExecCondition='))
        args = shlex.split(condition)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'compatible'
            path.write_bytes(compatible)
            args[-1] = str(path)
            result = subprocess.run(args, capture_output=True)
        self.assertEqual(result.returncode == 0, expected)

    def test_adaptive_supports_only_elden_and_baldur(self):
        for value in (b'lenovo,elden\0qcom,sm8750\0', b'lenovo,baldur\0qcom,kaanapali\0'):
            self.check_compatible(value, True)
        self.check_compatible(b'lenovo,tb710fu\0qcom,sm8650\0', False)

    def test_old_iio_bridge_is_disabled_on_both_new_service_boards(self):
        text = BRIDGE.read_text()
        self.assertIn('ConditionFirmware=!device-tree-compatible(lenovo,elden)', text)
        self.assertIn('ConditionFirmware=!device-tree-compatible(lenovo,baldur)', text)
```

- [ ] **步骤 2：运行新测试确认 Baldur 条件失败**

```bash
ssh V100 'docker run --rm -v /home/danyi/tb323fu-adaptive-brightness-20261222/src:/src -w /src local/armada-personal-kernel-builder:ubuntu24 python3 -B tests/test_steam_adaptive_brightness_units.py'
```

预期：FAIL，Baldur 返回不匹配，旧桥缺少 Baldur 排除条件。

- [ ] **步骤 3：修改服务条件与通用说明**

Steam unit 使用多模式精确匹配：

```ini
Description=Steam Game Mode adaptive brightness for supported Lenovo Y700 devices
ExecCondition=/usr/bin/grep -azFxq -e lenovo,elden -e lenovo,baldur /sys/firmware/devicetree/base/compatible
```

旧桥增加：

```ini
ConditionFirmware=!device-tree-compatible(lenovo,baldur)
```

注释改为 Elden/Baldur 都由 Game Mode 服务按需持有光感。Python docstring 改为：

```python
"""Connect Steam's Game Mode display setting to a supported Y700 light sensor."""
```

不改 lux 曲线、渐变、websocket、SensorProxy 或 Steam CEF 代码。

- [ ] **步骤 4：运行新测试和 #374 全量回归**

```bash
ssh V100 'docker run --rm -v /home/danyi/tb323fu-adaptive-brightness-20261222/src:/src -w /src local/armada-personal-kernel-builder:ubuntu24 python3 -B tests/test_steam_adaptive_brightness_units.py'
ssh V100 'docker run --rm -v /home/danyi/tb323fu-adaptive-brightness-20261222/src:/src -w /src local/armada-personal-kernel-builder:ubuntu24 python3 -B tests/test_steam_adaptive_brightness.py'
ssh V100 'docker run --rm -v /home/danyi/tb323fu-adaptive-brightness-20261222/src:/src -w /src local/armada-personal-kernel-builder:ubuntu24 node --test tests/steam-adaptive-brightness-test.cjs'
ssh V100 'docker run --rm -v /home/danyi/tb323fu-adaptive-brightness-20261222/src:/src -w /src local/armada-personal-kernel-builder:ubuntu24 python3 -B tests/als-bridge-test.py'
```

预期：全部 PASS，既有渐变与开关行为不变。

- [ ] **步骤 5：提交任务 3**

```bash
git add system_files/usr/lib/systemd/user/armada-steam-adaptive-brightness.service system_files/usr/lib/systemd/system/armada-als-bridge.service system_files/usr/libexec/armada/armada-steam-adaptive-brightness tests/test_steam_adaptive_brightness_units.py
git commit -m "让Steam自适应亮度支持五代"
```

---

### 任务 4：V100 完整相关回归与公开使用文档

**文件：**
- 修改：`devices/lenovo-tb323fu/README.md`
- 证据：`adaptive-brightness-20261222/v100/`（仓库外）

- [ ] **步骤 1：一次性运行所有相关测试**

```bash
ssh V100 'docker run --rm -v /home/danyi/tb323fu-adaptive-brightness-20261222/src:/src -w /src local/armada-personal-kernel-builder:ubuntu24 sh -c "python3 -B tests/test_tb710fu_sensors.py && python3 -B tests/test_steam_adaptive_brightness_units.py && python3 -B tests/test_steam_adaptive_brightness.py && node --test tests/steam-adaptive-brightness-test.cjs && python3 -B tests/als-bridge-test.py && python3 -B tests/als-bridge-dbus-test.py"'
```

预期：命令退出 0；保存完整输出到 `adaptive-brightness-20261222/v100/regression.log`。

- [ ] **步骤 2：补充用户文档，不写工作汇报**

在 `devices/lenovo-tb323fu/README.md` 说明：

```markdown
### 环境光与自适应亮度

Steam 游戏模式和 Plasma 可通过 ADSP 的 SSC 环境光传感器调节内屏亮度。系统只启用 `ssc-light`，不因此开放自动旋转或其他传感器。

首次使用时，准备服务从当前 Android 槽的 dsp、vendor 和 persist 只读提取传感器文件；persist 不写。SSC 使用 `/var/lib/tb323fu-sensors/registry` 的可写副本。Steam 关闭自适应亮度会停止渐变并释放光感；Plasma 使用 KWin 的原生自动亮度设置。
```

保留实际未验证范围，不宣称真机已通过。

- [ ] **步骤 3：检查文档、diff 和提交范围**

```bash
git diff --check
git status --short
git diff -- devices/lenovo-tb323fu/README.md
```

预期：无空白错误，无内部路径、日志、测试流水或无关文件。

- [ ] **步骤 4：提交文档**

```bash
git add devices/lenovo-tb323fu/README.md
git commit -m "记录五代环境光与自适应亮度用法"
```

---

### 任务 5：五代临时 SSC 服务与 Steam 真机验证

**文件：**
- 证据：`adaptive-brightness-20261222/device/`（仓库外）

- [ ] **步骤 1：上传相同源码并启动临时 SSC 服务**

将工作树中的 helper 放到设备 `/var/tmp/armada-adaptive-brightness-20261222/tb710fu-sensors-prepare`；Steam helper 和 JS 分别放到该目录下的 `usr/libexec/armada/` 与 `usr/share/armada/`，保留 helper 计算脚本路径所需的相对布局。不要覆盖 `/usr`。

以 root 运行提取，并用临时 systemd unit 启动两个后台服务：

```sh
ROOT=/var/tmp/armada-adaptive-brightness-20261222
ARMADA_SSC_STATE=/var/lib/tb323fu-sensors \
  /usr/bin/python3 -I "$ROOT/tb710fu-sensors-prepare" --baldur
systemd-run --unit=tb323fu-hexagonrpcd-test \
  --property=Environment=HEXAGONRPCD_WRITABLE_REGISTRY=/var/lib/tb323fu-sensors/registry \
  --property=Restart=always \
  /usr/bin/hexagonrpcd -f /dev/fastrpc-adsp-secure -d adsp -s -R /var/lib/tb323fu-sensors/fw
systemd-run --unit=tb323fu-sensor-proxy-test \
  --property=Environment=IIO_SENSOR_PROXY_TYPE=ssc-light \
  --property=Restart=always \
  /usr/libexec/iio-sensor-proxy
```

这些 unit 只存在于本次运行，不安装默认启动项。

- [ ] **步骤 2：验证真实光感并保存证据**

```sh
busctl --system get-property net.hadess.SensorProxy /net/hadess/SensorProxy net.hadess.SensorProxy HasAmbientLight
busctl --system get-property net.hadess.SensorProxy /net/hadess/SensorProxy net.hadess.SensorProxy LightLevelUnit
busctl --system get-property net.hadess.SensorProxy /net/hadess/SensorProxy net.hadess.SensorProxy LightLevel
```

预期：依次为 `b true`、`s "lux"`、有限非负 lux。分别遮光与补光，保存多次读数；失败则保留 hexagonrpcd／SensorProxy 日志，不进入亮度测试。

- [ ] **步骤 3：启动临时 Steam 服务并验证**

停止旧 `armada-als-bridge.service`，用临时用户 unit 运行上传的 #374 helper：

```sh
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
systemd-run --user --unit=armada-steam-adaptive-brightness-test \
  --property=Restart=on-failure \
  /usr/bin/python3 /var/tmp/armada-adaptive-brightness-20261222/usr/libexec/armada/armada-steam-adaptive-brightness
```

用户在 Steam 中完成：

1. 打开自适应亮度，确认开关可用。
2. 遮光与补光，确认背光渐进变化而非跳变。
3. 渐变途中关闭，确认立即停止，随后手动调光不被夺回。
4. 重启 Steam，确认开关和光感恢复。

记录 lux、背光原始值和用户体感。测试结束停止临时 Steam unit；旧桥保持停止，让任务 6 的 Plasma 使用与最终设计一致的单一路径。

---

### 任务 6：Plasma 真机验收、恢复与交付

**文件：**
- 证据：`adaptive-brightness-20261222/device/`（仓库外）
- 总结：`adaptive-brightness-20261222/结果.md`（仓库外）

- [ ] **步骤 1：切换 Plasma 并验证原生自动亮度**

保持临时 SSC 光感服务，用户切换到 Plasma，打开 KWin 原生自动亮度：

1. 分别遮光与补光，记录 lux 和 AW99706 原始背光。
2. 关闭自动亮度，确认后续光变化不再改背光，手动调光有效。
3. 分别记录 Steam 与 Plasma 的用户观感，不互相外推。

- [ ] **步骤 2：验证休眠边界并恢复测试环境**

运行现有睡前钩子，确认 SensorProxy 停止；运行唤醒钩子，确认仅恢复睡前运行的服务。不得打开深空闲。停止所有本任务临时 unit，恢复 Steam、旧桥、Plasma 和用户会话到测试前状态。

- [ ] **步骤 3：整理交付证据和最小复测步骤**

`结果.md` 分开列出：源码提交、V100 测试、SSC 真机、Steam 用户确认、Plasma 用户确认、未测范围和恢复状态。只有实际完成的项目才能写通过。

- [ ] **步骤 4：请求发布决定**

向用户展示最终 diff、测试证据和未测项。未经用户当次明确批准，不推送、不创建 PR、不转 Ready、不合并、不发布镜像。
