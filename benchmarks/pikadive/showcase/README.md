# Pikadive Arena 录制与双语后期

Windows 本次成片位于工作区根的 `Pikadive-Arena`。在 Edge 或 Chrome 本地打开 `index.html`。原始浏览器录像、Arena 导出、后期缓存和对应时间点位于同一工作区的 `.omx/showcase`。随成片分发的 `reports`、`manifest.json`、`SHA256SUMS.txt` 可用于逐条复核。

## 当前版本

22 段成片覆盖 13 类任务。视频保留浏览器操作片段，裁去独立得分界面。语音框在后期合成，界面复用 Windows 原版素材，声波来自中文音轨。语音指令来自场内事件，标为指令配音和同步解说的内容为后配说明。后期不会把脚本操作记为模型测评结果。
架构图和网页展示位于 [Pikadive](https://zihengxu-xukespear.github.io/research/pikadive/)。网页演示只采用 07、01、08。

## 样本来源

- 01、03、05、12、13 根据历史 35B 鼠标和键盘记录重放三仙归洞。不同小轮使用不同题目。验证题目哈希、选杯和单轮的 correct，分数为本轮加分。
- 02、06、11、14 根据 35B 操作日志在原始 Arena 连续模式重放海报协作。06、14 是同一等级的两场独立记录。14 按实际重放显示 871 分，原记录 872 分。
- 04 是当次 35B 单局练习的直接录屏，附加任务提示见判定文件。完成 7/8 步，2 次失误，保留搭档修改，Arena 判定通过。操作时只使用页面画面和任务声音。
- 07、10 是通过可见画面规划路线后执行的画路救企鹅练习。08 通过语音模板和图片相似度完成选图。09 用现场语音和模板识别打印停令。以上四项为脚本辅助演示。
- 15 至 22 是 8 个新增任务的辅助操作录像。B2 仅命中 2/3，作为部分演示保留。E1 的键位已经隐藏，两项音乐任务仅配说明性旁白。除三仙归洞按单轮判定和 15 的部分演示外，其余场次均通过且未被判无效。成功片段经筛选，不能用于估算基准通过率。影片为无背景音乐的屏幕录制。双语语音由本地 Arena 指令素材和 Windows 语音解说组成。

## 重新生成

在 MiniSkydive 项目根目录使用 Windows PowerShell。后期需要保留录屏工作目录，以及本次使用的本机 Python、NumPy、Pillow、FFmpeg、ffprobe、微软中文和英文桌面语音。录制阶段额外使用 Playwright 及其浏览器。视频输入不含用户桌面或麦克风。

```powershell
$project = (Get-Location).Path
$source = Join-Path $project 'benchmarks/pikadive/showcase'
$work = (Resolve-Path '../.omx/showcase').Path
$out = Join-Path (Resolve-Path '..').Path 'Pikadive-Arena'
$python = Join-Path $project '.venv/Scripts/python.exe'
& $python "$source/render_reel.py" $work $out "$source/dialogue.json"
& $python "$source/verify_reel.py" $work $out "$source/dialogue.json"
& $python "$source/pack_reel.py" $out
```

在第一条 Python 命令末尾追加影片编号如 `08` 可单独重做该片。视频取自固定的浏览器录像及其相对时间。需要再次操作 Arena 时，先保存已有原片及其配套元数据，使用对应的 `record_*.py` 查看 `--help`。04 为独立现场录制，重新编码沿用已保存的实录。中文为默认音轨，英文为第二音轨，播放器借助 `audio` 中的英文副本解决部分浏览器的音轨切换限制。字幕同时压入画面，并提供双语 SRT。
