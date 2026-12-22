# TB323FU Steam 与 Plasma 自适应亮度设计

日期：2026-12-22

## 目标与范围

以已合并的 #374 为参考，为 Y700 五代 TB323FU（`lenovo,baldur`）修复 Steam 游戏模式和 Plasma 桌面的自适应亮度。两代使用相同的 NT36523 面板和 AW99706 背光接口，先复用 #374 的 lux→亮度曲线与渐变参数，再由用户确认五代实际观感。

本次只开放 SSC 环境光 `ssc-light`。不开放加速度计、旋转、接近度、磁力计，不改变内核、深空闲、TEO、显示刷新率或其他电源策略。源码验证和真机验收完成前不推送、不创建 PR。

## 已确认的根因

#374 依赖 #357 已补齐的四代 SSC 支持。五代当前 Freedom 没有对应的板级 SSC 文件和服务，只把 `lenovo,baldur` 加入 Steam 服务条件不能得到光感。

2026-12-22 对当前 R2 的只读检查确认：

- AW99706 背光存在，范围为 0–4095。
- `/dev/fastrpc-adsp-secure` 已存在，系统中已有 iio-sensor-proxy 3.9、libssc 和 hexagonrpcd。
- SensorProxy 不可激活，`HasAmbientLight`、`LightLevelUnit`、`LightLevel` 均不可读。
- hexagonrpcd、iio-sensor-proxy 未运行，五代 SSC 文件、规则与服务均未安装。
- 当前 R2 尚无 #374 的 Steam 用户服务。

因此需要分别修复 SSC 光感供给和 Steam 控制两层；Plasma 使用现有 KWin SensorProxy 路径。

## 方案比较

### 采用：共享 SSC 光感，复用 #374，保留 Plasma 原生路径

五代只读提取原厂传感器文件，启动 hexagonrpcd 和 SensorProxy；Steam 复用 #374，Plasma 继续使用 KWin 原生自动亮度。五代停用旧的通用 IIO 镜像桥，避免两个 Steam 调光所有者。

### 不采用：只补 SSC，继续通用 IIO 桥

改动略少，但持续占用光感，且与 #374 的按需订阅、关闭释放和渐变行为不一致。

### 不采用：另写五代专用 Steam／Plasma 调光服务

会重复 #374 和 KWin 已有职责，并引入多个背光所有者。

## 组件设计

### 1. 原厂 SSC 文件与 FastRPC

扩展现有 `tb710fu-sensors-prepare`，保留原默认行为，新增 `--baldur`：

- 仅匹配 `lenovo,baldur`，状态目录为 `/var/lib/tb323fu-sensors`。
- 从当前 Android 槽的 `dsp_<slot>`、动态分区 `vendor_<slot>` 和 `persist` 只读提取。
- 五代 vendor 按已确认的 ext4 路径处理，使用只读 loop，不写任何原厂分区。
- DSP 库和传感器配置在来源变化时重新提取；注册表只复制一次，之后由 SSC 写入副本。
- 提取失败不替换上一份有效文件。

新增五代专用的 prepare 与 hexagonrpcd 服务，沿用 #357 的沙箱、重试和 `/dev/fastrpc-adsp-secure` 权限边界。

### 2. SensorProxy 与休眠

新增 `81-armada-tb323fu-sensors.rules`，只在五代 secure FastRPC 节点设置：

- `IIO_SENSOR_PROXY_TYPE="ssc-light"`。
- 启动 `tb323fu-hexagonrpcd.service` 和 `iio-sensor-proxy.service`。

扩展已有 generator，为五代生成 SensorProxy 的启动顺序、重试和 3 秒停止超时。扩展休眠钩子，睡前停止采样，唤醒后仅恢复睡前运行或排队中的服务。

### 3. Steam 自适应亮度

复用 #374 的 Python 与 JavaScript：

- 服务匹配 Elden 和 Baldur，其他机型不启动。
- 服务描述和模块说明改为受支持的 Y700 通用表述。
- 保留 lux 曲线、40 ms 渐变、提亮／调暗速率、开关释放、代理更换后的重新订阅。
- `armada-als-bridge.service` 在 Elden 和 Baldur 上均不运行，避免旧 IIO 镜像桥与 #374 同时持有光感；其他机型维持原行为。
- 没有真实 lux 时不提供虚假可用状态，服务继续等待和重试。

### 4. Plasma 自动亮度

不修改 KWin。KWin 已根据输出配置启用 `m_lightSensor`，由 SensorProxy 提供真实光感。Plasma 与 Steam 分开验证，不能把 Steam 的通过结论外推给桌面。

## 错误处理与恢复

- 原厂分区只读；只写 `/var/lib/tb323fu-sensors` 的提取文件和注册表副本。
- 文件校验失败、布局不支持或服务未就绪时，不进入 Steam 亮度调节，按既有间隔重试。
- 关闭自适应亮度立即释放光感并停止渐变，保留用户当前手动亮度。
- 测试优先使用临时服务，不换内核、不重启系统；恢复测试期间改动的服务状态。

## 验证设计

### 离线红绿测试

先增加会失败的五代测试，再实现：

- `--baldur` 的 ext4 只读提取、槽选择、缓存、失败保留和原厂分区不变。
- 五代服务条件、udev 仅含 `ssc-light`、generator 和休眠恢复。
- Steam 服务同时接受 Elden／Baldur，旧 IIO 桥在两代都停用，其他机型不变。
- 现有 #374 的 lux 曲线、渐变、开关和 SensorProxy 更换测试保持通过。

### V100

运行相关 Python、Node、shell、systemd 和可用真实工具测试；重 CPU 工作只在 V100 Docker。记录源码提交、测试命令和结果，不把夹具当作硬件证据。

### 五代真机

按以下顺序分别记账：

1. 临时 SSC 服务得到真实 `HasAmbientLight`、`LightLevelUnit=lux` 和可重复的遮光／补光读数。
2. Steam 开关可用，光变化引起渐进背光变化；关闭后立即停止，手动亮度保持；重启 Steam 后恢复。
3. 切换到 Plasma，启用原生自动亮度，重复光变化和关闭后的手动亮度检查。
4. 检查睡前停流与唤醒恢复；不因此开启深空闲。

最后由用户分别确认 Steam 和 Plasma 的实际观感。临时测试不自动改默认启动、不创建发布版本。

## 交付边界

交付独立源码分支、离线测试证据、五代分层真机结果和最小用户复测步骤。明确哪些结果来自夹具、临时服务、完整镜像和用户确认。推送、创建 PR、转 Ready、合并或发布均另行取得当次授权。
