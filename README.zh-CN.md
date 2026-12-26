<p align="center"><img src="docs/media/banner.svg" width="100%" alt="Pikadive，支持流式语音与视觉感知的全双工桌面智能体"></p>

<p align="center"><a href="https://zihengxu-xukespear.github.io/"><strong>Ziheng Xu</strong></a> · South China University of Technology</p>

<p align="center">
  <a href="https://zihengxu-xukespear.github.io/research/pikadive/">项目主页</a> ·
  <a href="#实机启动">实机启动</a> ·
  <a href="#一次改口如何生效">架构说明</a> ·
  <a href="README.md">English</a>
</p>

**Pikadive** 是一款支持流式语音与视觉感知的全双工桌面智能体。它一边执行键鼠操作，一边听你说话、观察屏幕。你一开口，它就可以在语音转写完成前暂停待执行的动作，再结合新指令和近期画面调整下一步。你也可以随时接管鼠标。

## 先看三次实录

| [![画路救企鹅](docs/live/A2.gif)](https://raw.githubusercontent.com/ZihengXu-Xukespear/Pikadive/main/docs/live/A2-penguin-L1.mp4) | [![三仙归洞](docs/live/A1.gif)](https://raw.githubusercontent.com/ZihengXu-Xukespear/Pikadive/main/docs/live/A1-cups-L1.mp4) | [![就这张](docs/live/B1.gif)](https://raw.githubusercontent.com/ZihengXu-Xukespear/Pikadive/main/docs/live/B1-that-L1.mp4) |
| --- | --- | --- |
| **画路救企鹅** · 落水一次后重新画桥到家。 | **三仙归洞** · 五轮答对两轮，片中展示其中一轮。 | **就这张！** · 在语音开始时保存画面，连续三次匹配正确。 |

点击画面可打开 MP4。三段都是 Qwen3.6-35B-A3B 操作隔离浏览器的 L1 选段，语音框、双语解说和字幕在录制后合成。[项目主页](https://zihengxu-xukespear.github.io/research/pikadive/#demo)另有三段 L5 演示。[企鹅](docs/media/penguin.mp4)与[明信片](docs/media/postcards.mp4)使用脚本辅助，[杯子](docs/media/cups.mp4)回放模型操作。选段不用于计算评测分数。

## 实机启动

参考配置为 Windows 11 桌面、Linux 推理机和两张 80 GB A800。模型使用 BF16，由 vLLM 做双卡张量并行。服务器只监听本机地址，Windows 通过 SSH 连接。

### 第一步，在 Linux 主机启动服务

准备 Python 3.12、venv 和兼容的 NVIDIA 驱动。把最后一行的路径换成存放完整模型的绝对路径。模型下载命令、显卡选择和服务日志见[部署文档](deploy/portable/README.zh-CN.md)。

```bash
git clone https://github.com/ZihengXu-Xukespear/Pikadive.git
cd Pikadive
bash deploy/portable/install-linux.sh
bash deploy/portable/start-linux.sh /absolute/path/to/Qwen3.6-35B-A3B
```

等待模型和桌面会话服务就绪，保持终端运行。

### 第二步，在 Windows 打开悬浮窗

安装带 Tk 的 Python 3.11 或 3.12、Git 和 OpenSSH 客户端。先用自己的 SSH 账号连接一次并核验主机指纹。打开 **命令提示符**，将 `user@host` 替换为你的 SSH 目标。

```bat
git clone https://github.com/ZihengXu-Xukespear/Pikadive.git
cd Pikadive
windows\install_windows.bat
Start-Pikadive.cmd user@host
```

客户端建立本地 18790 到远端 8790 的隧道，启动时保持暂停。下次使用时，如果服务器仍在运行，只需在项目根目录执行最后一行。

<p align="center"><img src="docs/pikadive-windows.png" width="430" alt="暂停状态的 Windows 悬浮窗"></p>

### 第三步，验证连接

1. 打开不含隐私信息的窗口，输入「描述当前窗口，只回答，不点击」。发送文字指令时会附带屏幕截图。
2. 打开麦克风后，可以在任务中改口。「我来操作」暂停动作，「交给你了」恢复执行。按 **Esc** 可结束任务并暂停监听。
3. 跟踪运动目标时，可输入 `/rt 跟踪移动目标，停下后点击一次`。即使麦克风处于关闭状态，任务期间也会持续采集屏幕。
4. 点击 **×** 退出桌面端并断开隧道。要同时停止推理服务，在 Linux 启动终端按 Ctrl+C。

仅连接可信服务器。不要向公网开放桌面控制接口。工具菜单和录屏范围见[界面截图](docs/pikadive-tools.png)。

## 一次改口如何生效

[![Pikadive 系统架构](docs/media/architecture.png)](docs/media/architecture.pdf)

[矢量 PDF](docs/media/architecture.pdf) · [可编辑 PPT](docs/media/architecture.pptx) · [实验说明](docs/experiments.md)

- **监听**　麦克风和屏幕分别采集。检测到新语音时，客户端可以暂停尚未执行的指令，等完整转写到达后再决定下一步。
- **决策**　快速动作和复核共用一套模型与会话历史。简单任务直接输出动作，需要确认时读取新截图复核。
- **执行**　Windows 本地执行键鼠操作并回传结果。已经送达应用的点击无法靠后续改口撤销。

## 开发与来源

```bat
.venv\Scripts\python.exe -m pip install -e ".[dev]"
.venv\Scripts\python.exe -m pytest -q tests benchmarks\pikadive
```

源码包括[桌面客户端](windows/)、[推理服务](src/skydive_agent/)、[实验适配器](benchmarks/pikadive/)和[视频录制说明](benchmarks/pikadive/showcase/live_README.md)。模型权重、个人会话和原始录屏不随仓库分发。

Pikadive 在 MiG-NJU 的 [MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) 基础上开发。改动涵盖 Windows 交互、远程 Qwen 部署、实时打断、人工接管和实验工具。详见 [Apache 2.0 许可](LICENSE)与[第三方声明](THIRD_PARTY_NOTICES.md)。
