# 通用部署

Linux 运行 vLLM 和 Brain，Windows 运行桌面客户端。两个服务仅监听 Linux 本机地址，Windows 通过 SSH 转发连接 Brain。

## Linux

准备带 venv 的 Python 3.12、兼容的 NVIDIA 驱动和两张显存充足的显卡。固定的 vLLM 依赖来自双 A800 BF16 环境，需要支持 CUDA 13 的驱动和足够的磁盘空间。共享服务器请先通过调度系统申请显卡。在仓库根目录运行。

```bash
bash deploy/portable/install-linux.sh
.venv-vllm/bin/python -c 'from huggingface_hub import snapshot_download; snapshot_download("Qwen/Qwen3.6-35B-A3B", local_dir="/absolute/model/path")'
bash deploy/portable/start-linux.sh /absolute/model/path
```

将模型路径改为可写的绝对路径，也可以使用已有模型目录。下载前请查看模型使用条款。用 `CUDA_VISIBLE_DEVICES` 指定分配给你的两张卡。启动器仅在本机 18182 和 8790 端口监听，临时生成 vLLM 令牌，日志保存在 `~/.local/state/pikadive`。按 Ctrl+C 停止本次启动的服务。

语音识别使用本地 SenseVoice，首次使用时会下载缺失文件。已有模型时可将 `PIKADIVE_ASR_DIR` 指向包含 `model.int8.onnx` 和 `tokens.txt` 的目录。

## Windows

安装带 Tk 的 Python 3.11 或 3.12，以及 OpenSSH 客户端。连接前按正常流程核实 Linux SSH 主机密钥。在仓库根目录的命令提示符中运行。

```bat
windows\install_windows.bat
Start-Pikadive.cmd user@host
```

启动器通过 SSH 将 Windows 本机 18790 端口转发到 Linux 本机 8790。需要时在系统提示中输入 SSH 密码。客户端默认暂停，点击麦克风开启语音，也可以输入文字。按 Esc 停止当前任务并暂停监听。关闭客户端会关闭本次隧道，Linux 服务需在 Linux 上停止。

该接口可以控制 Windows 桌面。请保持服务私有，只连接可信主机。共享屏幕时留意敏感窗口。
