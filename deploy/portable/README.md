# Portable deployment

The Linux host runs vLLM and the Brain. Windows runs the desktop companion. Both services listen on Linux loopback, and SSH forwards the Brain to Windows loopback.

## Linux

Use Python 3.12 with venv, a compatible NVIDIA driver and two GPUs with sufficient VRAM. The pinned vLLM environment follows the tested two-A800 BF16 setup. A CUDA 13 compatible driver and sufficient disk space for model weights and dependencies are required. Run from the repository root.

```bash
bash deploy/portable/install-linux.sh
.venv-vllm/bin/python -c 'from huggingface_hub import snapshot_download; snapshot_download("Qwen/Qwen3.6-35B-A3B", local_dir="/absolute/model/path")'
bash deploy/portable/start-linux.sh /absolute/model/path
```

Replace the model path with a writable absolute directory, or use an existing local copy. Review the model's terms before downloading. The launcher uses ports 18182 and 8790 on loopback, generates a new in-memory vLLM token, and writes logs under `~/.local/state/pikadive`. Set `CUDA_VISIBLE_DEVICES` before starting to select two assigned GPUs. Use the scheduler's allocation on shared systems. Press Ctrl+C to stop the processes started by this launcher.

Speech recognition uses local SenseVoice. Its files are downloaded on first use if missing. Set `PIKADIVE_ASR_DIR` to an existing directory containing `model.int8.onnx` and `tokens.txt` to use a preloaded copy.

## Windows

Install Python 3.11 or 3.12 with Tk and OpenSSH Client. Verify the Linux SSH host key through your normal trusted process before connecting. From the repository root in Command Prompt:

```bat
windows\install_windows.bat
Start-Pikadive.cmd user@host
```

The launcher connects to the running Linux Brain over SSH and forwards local port 18790 to remote loopback port 8790. Enter the SSH password at the system prompt if needed. The companion starts paused. Click the microphone to enable listening or type a request. Esc stops the current task and pauses listening. Closing the companion closes its tunnel. The Linux service continues until stopped on Linux.

This API can control the Windows desktop. Keep it private and connect only to a trusted host. Review requests and avoid sensitive windows while screen sharing is active.
