<p align="center"><img src="docs/media/banner.svg" width="100%" alt="Pikadive — a Windows desktop agent that listens while it acts"></p>

<p align="center"><a href="https://zihengxu-xukespear.github.io/"><strong>Ziheng Xu</strong></a> · South China University of Technology</p>

<p align="center">
  <a href="https://zihengxu-xukespear.github.io/research/pikadive/">Project page</a> ·
  <a href="#recorded-runs">Demos</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#inside-a-correction">Architecture</a> ·
  <a href="README.zh-CN.md">简体中文</a>
</p>

**Pikadive** lets you talk to a Windows desktop while it is working. Say “wait” before a pending click, point out a different target, or take the mouse back. A Windows companion handles the screen, microphone and input. A Linux server runs speech recognition and one Qwen vision-language model.

## Recorded runs

These three clips show the Qwen3.6-35B-A3B deployment controlling an isolated browser. Select a frame to open the MP4. The voice panel, bilingual captions and narration were added in editing.

<table>
<tr>
<td width="33%"><a href="https://raw.githubusercontent.com/ZihengXu-Xukespear/Pikadive/main/docs/live/A2-penguin-L1.mp4"><img src="docs/live/A2.gif" width="100%" alt="Pikadive draws a path for a penguin"></a><br><b>Draw a Way Home</b><br>Draw a bridge, recover from a fall and reach home.</td>
<td width="33%"><a href="https://raw.githubusercontent.com/ZihengXu-Xukespear/Pikadive/main/docs/live/A1-cups-L1.mp4"><img src="docs/live/A1.gif" width="100%" alt="A hidden ball and three cups"></a><br><b>Where’s the Ball?</b><br>One correct pick from a five-round drill. Two picks were correct overall.</td>
<td width="33%"><a href="https://raw.githubusercontent.com/ZihengXu-Xukespear/Pikadive/main/docs/live/B1-that-L1.mp4"><img src="docs/live/B1.gif" width="100%" alt="Choose the image shown when speech starts"></a><br><b>That One!</b><br>Save a frame at speech onset and match all three pictures.</td>
</tr>
</table>

These are selected Level 1 successes. The [project page](https://zihengxu-xukespear.github.io/research/pikadive/#demo) also presents three Level 5 illustrations with a bilingual player. [Penguin](docs/media/penguin.mp4) and [Postcards](docs/media/postcards.mp4) use scripted assistance. [Cups](docs/media/cups.mp4) replays recorded model actions. None of these edited examples determines the [evaluation results](https://zihengxu-xukespear.github.io/research/pikadive/#results).

## Quick start

The reference setup pairs Windows 11 with a Linux GPU host over SSH. It uses Qwen3.6-35B-A3B in BF16 across two 80 GB A800s. Keep both services on loopback. The desktop API can issue real keystrokes and mouse actions.

### 1. Start the Linux service

Use Python 3.12 with venv support and a compatible NVIDIA driver. Run the following from an allocated GPU host. Use an absolute path to your local model directory. The [deployment guide](deploy/portable/README.md) includes a download command, cache options and logs.

```bash
git clone https://github.com/ZihengXu-Xukespear/Pikadive.git
cd Pikadive
bash deploy/portable/install-linux.sh
bash deploy/portable/start-linux.sh /absolute/path/to/Qwen3.6-35B-A3B
```

Wait until the service reports that the model and Brain are ready. Leave this terminal running.

### 2. Connect the Windows desktop

Install Python 3.11 or 3.12 with Tk, Git and Windows OpenSSH Client. Verify the host key the first time you connect. In **Command Prompt**, replace `user@host` with your SSH destination.

```bat
git clone https://github.com/ZihengXu-Xukespear/Pikadive.git
cd Pikadive
windows\install_windows.bat
Start-Pikadive.cmd user@host
```

The launcher forwards local port 18790 to port 8790 on the Linux host. The companion starts paused. For a first check, open a non-sensitive window and type **“Describe this window without clicking.”** A text request sends a screenshot. Turn on the microphone for spoken corrections.

<p align="center"><img src="docs/pikadive-windows.png" width="430" alt="Paused Pikadive voice bar on Windows"></p>

| Control | What happens |
| --- | --- |
| Microphone | Start or pause continuous voice and screen updates. |
| `/rt` before a request | Use short frame sequences to follow a moving target. This can capture frames for the task while the microphone stays off. |
| “Let me take over” / “Back to you” | Pause execution for manual control, then explicitly hand it back. |
| **Esc** | Stop the current task and pause listening. |
| **×** | Exit the client and close its tunnel. Use Ctrl+C in the Linux terminal to stop the model service. |

## Inside a correction

[![From speech onset to revised Windows input](docs/media/architecture.png)](docs/media/architecture.pdf)

[Full-resolution PDF](docs/media/architecture.pdf) · [Editable PowerPoint](docs/media/architecture.pptx) · [Windows tools](docs/pikadive-tools.png)

1. **Listen during execution.** The [companion](windows/miniskydive_win.py) sends microphone audio and changing frames independently. Speech onset can pause pending input before the final transcript is available.
2. **Revise the next action.** The [session](src/skydive_agent/api/skydive_session.py) updates shared history. A fast path can issue short commands, while a review path checks the screen when completion is uncertain.
3. **Check the result.** The [Windows executor](src/skydive_agent/actions/windows_executor.py) applies input and returns feedback. A pending command can expire. A click already delivered to an application cannot be recalled.

## Development

Run from the repository root in the Windows environment created above.

```bat
.venv\Scripts\python.exe -m pip install -e ".[dev]"
.venv\Scripts\python.exe -m pytest -q tests benchmarks\pikadive
```

The [benchmark adapters](benchmarks/pikadive) and [recording notes](benchmarks/pikadive/showcase/live_README.md) describe the experimental tools. See [reproduction notes](docs/experiments.md) for the Arena version and optional cluster workflow. Local session histories, private configuration, raw recordings and model weights are excluded.

## License and credits

The desktop implementation builds on [MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) by MiG-NJU. Pikadive adds the Windows interface, remote Qwen deployment, interruption and handover changes, and experiment tools. See [Apache 2.0](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md) for attribution and separate asset terms.
