# Reproducing the experiments

The public client, Linux service and unit tests run without any Arena files. The recorded runs and the benchmark results on the [project page](https://zihengxu-xukespear.github.io/research/pikadive/#results) serve different purposes. The [CSV](media/results.csv) gives the measured scores. The selected videos show the mechanics of individual tasks.

## Optional browser experiments

Use the [official Arena tree](https://github.com/MiG-NJU/MiniSkydive/tree/5af59114a045eaf00a5e9eb833d0c68c8e67af04/skydive-arena) from commit `5af59114a045eaf00a5e9eb833d0c68c8e67af04`. Place its directory at `skydive-arena/` in the project root, alongside `benchmarks/`. See the benchmark distribution for its licenses and installation requirements. The harness expects Playwright for Python and a Chromium browser. Use the adapter help to check ports and recording paths before running a task.

```bat
.venv\Scripts\python.exe -m pip install playwright
.venv\Scripts\python.exe -m playwright install chromium
.venv\Scripts\python.exe benchmarks\pikadive\arena_run.py --help
.venv\Scripts\python.exe benchmarks\pikadive\showcase\live_capture.py --help
```

Run these in an isolated test session. The desktop launcher, Arena adapter and optional fast worker use different port defaults. Keep the desktop session separate from the test harness. The [recording notes](../benchmarks/pikadive/showcase/live_README.md) describe the extra tools used for different tasks. Raw sessions and private machine state are omitted. Tests which require them can skip.

## Cluster-specific scripts

[deploy/scut](../deploy/scut/) and [windows/scut.py](../windows/scut.py) preserve the Slurm deployment for reference. They assume a numeric cluster user, an existing matching two-GPU allocation, a service tree at `~/skydive/MiniSkydive`, and access to a local node cache. Set `PIKADIVE_SSH_HOST` to a configured OpenSSH alias if adapting this workflow. The scripts contain no login credentials. For a Linux host without this scheduler layout, use the [portable deployment](../deploy/portable/README.md).
