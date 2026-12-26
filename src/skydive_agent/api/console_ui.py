# Modified for Pikadive. See THIRD_PARTY_NOTICES.md for source and license.
"""Zero-build HTML5 Live Console (`/console` and `/phone`) for Android Phone & Windows/Desktop control.

Connects directly to `/v1/session` WebSocket:
  - Live Phone / Windows / macOS screen mirror (`/v1/device/screenshot.jpg`) with SVG ink & touch-ripple overlay
  - One-click target switching (`Android Phone (ADB)` / `Windows` / `macOS` / `Auto`) + ADB device picker
  - 24 kHz browser WebAudio microphone streaming -> local SenseVoice ASR + mid-speech early action + instant barge-in
  - `Esc` instant stop, direct click-to-tap on the phone mirror, and live transcript / action feed
"""
from __future__ import annotations

CONSOLE_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Pikadive</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 48 48'%3E%3Crect width='48' height='48' rx='14' fill='%23ffd454'/%3E%3Cpath d='M27 4 11 27h12l-3 17 18-25H25z' fill='%2352311d'/%3E%3C/svg%3E">
<style>
  :root {
    --bg: #0b0f19;
    --panel: #131a2a;
    --border: #243049;
    --text: #f1f5f9;
    --muted: #94a3b8;
    --accent: #38bdf8;
    --green: #34d399;
    --red: #ef4444;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
    background: var(--bg); color: var(--text); height: 100vh; display: flex; flex-direction: column;
  }
  header {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    padding: 10px 18px; background: var(--panel); border-bottom: 1px solid var(--border);
  }
  .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 15px; }
  .badge {
    display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px;
    border-radius: 999px; font-size: 12px; font-weight: 600; background: #1e293b; border: 1px solid var(--border);
  }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--green); }
  .dot.working { background: var(--accent); box-shadow: 0 0 8px var(--accent); }
  .dot.paused { background: var(--muted); }
  .controls { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  select, input, button {
    background: #1a2336; color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 6px 11px; font-size: 13px; outline: none;
  }
  button { cursor: pointer; font-weight: 600; transition: 0.15s; }
  button:hover { border-color: var(--accent); }
  button.primary { background: #0284c7; border-color: #38bdf8; color: #fff; }
  button.danger { background: #dc2626; border-color: #f87171; color: #fff; }
  button.mic-on { background: #059669; border-color: #34d399; color: #fff; }
  main { flex: 1; display: grid; grid-template-columns: 1fr 360px; min-height: 0; }
  @media (max-width: 900px) { main { grid-template-columns: 1fr; } }
  .stage {
    position: relative; display: flex; align-items: center; justify-content: center;
    padding: 16px; overflow: hidden; background: radial-gradient(circle at center, #131c2e 0%, #090d16 100%);
  }
  .screen-wrap {
    position: relative; max-width: 100%; max-height: 100%; display: flex;
    border-radius: 14px; overflow: hidden; border: 1px solid var(--border);
    box-shadow: 0 18px 50px rgba(0,0,0,0.55);
  }
  #screenImg {
    display: block; max-width: 100%; max-height: calc(100vh - 145px);
    width: auto; height: auto; user-select: none;
  }
  #inkSvg {
    position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none;
  }
  #captionBox {
    position: absolute; bottom: 18px; left: 50%; transform: translateX(-50%);
    background: rgba(15, 23, 42, 0.88); backdrop-filter: blur(10px);
    border: 1px solid rgba(56, 189, 248, 0.45); border-radius: 12px;
    padding: 8px 16px; font-size: 14px; max-width: 82%; text-align: center;
    display: none; pointer-events: none;
  }
  .sidebar {
    background: var(--panel); border-left: 1px solid var(--border);
    display: flex; flex-direction: column; min-height: 0;
  }
  .log { flex: 1; overflow-y: auto; padding: 12px; display: flex; flex-direction: column; gap: 8px; font-size: 13px; }
  .msg { padding: 8px 10px; border-radius: 9px; background: #1a2336; border: 1px solid #243049; line-height: 1.45; word-break: break-word; }
  .msg.user { border-color: #0284c7; background: #0c243d; }
  .msg.say { border-color: #059669; background: #092622; }
  .msg .meta { font-size: 11px; color: var(--muted); margin-bottom: 2px; }
  footer {
    display: flex; gap: 8px; padding: 10px 12px; border-top: 1px solid var(--border); background: #0f1624;
  }
  footer input { flex: 1; padding: 9px 12px; font-size: 14px; }
  /* Warm surfaces and dark ink keep the controls legible at small sizes. */
  :root {
    color-scheme: light;
    --bg: #fff5d5; --panel: #fffaf0; --border: #e8c986;
    --text: #392518; --muted: #735839; --accent: #a25308;
    --green: #397747; --red: #b63828;
  }
  body { height: 100dvh; }
  header { padding: 12px 20px; flex-wrap: wrap; border-bottom: 3px solid #f3c543; }
  .brand { gap: 10px; }
  .brand-mark { width: 36px; height: 36px; flex: none; }
  .brand-name { font-size: 20px; letter-spacing: .04em; }
  .brand-sub { color: var(--muted); font-size: 11px; font-weight: 600; }
  .badge { background: #ffedb5; color: #50391e; }
  select, input, button { background: #fffdf7; color: var(--text); border-color: var(--border); }
  select:focus-visible, input:focus-visible, button:focus-visible { outline: 3px solid #a25308; outline-offset: 2px; }
  button:hover { background: #fff0b6; }
  button.primary { background: #ffd454; border-color: #b77b19; color: #392518; }
  button.mic-on { background: #ffdf83; color: #392518; border-color: #ad751b; }
  button.danger { background: #bc3c2b; border-color: #9d2e20; }
  .stage { background: radial-gradient(ellipse at top, #fff9e6, #f5d788); }
  .screen-wrap { border: 2px solid #d2a443; box-shadow: 0 12px 32px #79501c30; }
  .screen-wrap.empty { width: min(520px, 100%); min-height: 250px; background: #fff9e8; }
  .empty #screenImg, .empty #inkSvg { display: none; }
  .empty-state { display: none; width: 100%; padding: 32px 20px; text-align: center; color: var(--muted); }
  .empty .empty-state { display: block; }
  .empty-state svg { width: 70px; height: 60px; margin-bottom: 8px; }
  .empty-state strong { display: block; color: var(--text); font-size: 20px; margin-bottom: 8px; }
  .empty-state p { margin: 0; line-height: 1.6; font-size: 14px; }
  .sidebar { position: relative; padding-top: 8px; }
  .sidebar-heading { position: relative; padding: 16px 14px 10px; font-weight: 700; border-bottom: 1px solid var(--border); }
  footer { position: relative; margin-top: 58px; }
  .volt-art { position: absolute; width: 118px; height: auto; right: 14px; bottom: calc(100% - 3px); pointer-events: none; }
  .msg { background: #fffdf5; border-color: var(--border); }
  .msg.user { background: #ffedb5; border-color: #d6a631; }
  .msg.say { background: #fff0df; border-color: #df9e77; }
  .msg.error { border-color: #bf4532; background: #fff0e8; }
  footer { background: #fff3cb; }
  #captionBox { background: #fff5d9f2; color: var(--text); border-color: #c89131; }
  @media (max-width: 900px) {
    body { height: auto; min-height: 100dvh; }
    main { display: flex; flex-direction: column; }
    .stage { min-height: 28vh; padding: 12px; }
    #screenImg { max-height: 48vh; }
    .sidebar { flex: 1; min-height: 30vh; border-left: 0; border-top: 1px solid var(--border); }
    .log { min-height: 100px; max-height: 40vh; }
    header { padding: 10px 12px; }
    .controls { gap: 6px; }
  }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { transition-duration: .01ms !important; animation-duration: .01ms !important; }
  }
  /* Pikadive workspace: a screen canvas and a separate conversation rail. */
  :root {
    --bg:#211b2b; --panel:#fff9e9; --border:#dfc47b; --text:#342331;
    --muted:#70586b; --accent:#9a4d12; --green:#397747; --red:#a93328;
    --rail:#302437; --gold:#ffd454; --berry:#a7415d;
  }
  body {background:var(--rail); color:var(--text); }
  header {background:#302437; color:#fff5d5; border:0; padding:12px 22px;
    border-bottom:3px solid var(--gold); position:relative; z-index:2; }
  .brand-mark {width:34px;height:34px;}
  .brand-name {font-size:21px;letter-spacing:.035em;line-height:1.1;}
  .brand-sub {color:#e5cba1;font-size:11px;letter-spacing:.12em;}
  .badge {background:#483448;color:#fff5d5;border-color:#73566b;margin-left:8px;}
  .settings {position:relative;}
  .settings summary {cursor:pointer;list-style:none;display:inline-flex;align-items:center;
    padding:7px 13px;border:1px solid #775d70;border-radius:8px;color:#fff5d5;font-size:13px;}
  .settings summary::-webkit-details-marker {display:none;}
  .settings[open] summary {background:#574054;}
  .settings-panel {position:absolute;right:0;top:calc(100% + 8px);width:245px;
    padding:14px;background:var(--panel);color:var(--text);border:1px solid var(--border);
    border-radius:12px;box-shadow:0 12px 24px #211b2b55;display:grid;gap:9px;}
  .settings-panel label {font-size:12px;color:var(--muted);font-weight:700;}
  .settings-panel select {width:100%;min-width:0;}
  .settings-panel #refreshDevBtn {justify-self:start;}
  main {gap:0;grid-template-columns:minmax(0,1fr) minmax(310px,350px);}
  .stage {background-color:#302437;background-image:radial-gradient(#715064 1px,transparent 1px);
    background-size:19px 19px;align-items:center;}
  .stage-caption {position:absolute;left:18px;top:15px;color:#f7deb0;font-size:11px;
    letter-spacing:.16em;font-weight:700;pointer-events:none;}
  .stage-caption::before {content:"";display:inline-block;width:8px;height:8px;margin-right:7px;
    border-radius:50%;background:#ffd454;}
  .screen-wrap {border:2px solid #b98552;border-radius:14px;box-shadow:0 12px 32px #150e1c75;}
  .screen-wrap.empty {background:#fff3d3;border-color:#d2a443;}
  .sidebar {border:0;border-left:1px solid #b98552;padding:0;background:var(--panel);}
  .sidebar-heading {padding:18px 16px 12px;border:0;font-size:19px;letter-spacing:.02em;}
  .sidebar-heading small {display:block;font-size:10px;color:var(--muted);letter-spacing:.17em;
    margin-bottom:5px;font-weight:700;}
  .voice-rail {display:flex;align-items:center;gap:9px;padding:8px 14px 12px;
    border-bottom:1px solid var(--border);}
  #micBtn {display:inline-flex;align-items:center;gap:8px;border-radius:24px;
    background:#f3e5c5;border:1px solid #d3b779;padding:5px 11px 5px 5px;min-height:35px;}
  #micBtn::before {content:"";width:23px;height:23px;border-radius:50%;
    background:#8b7081;box-shadow:inset 0 0 0 3px #fff8e8;flex:none;}
  #micBtn.mic-on {background:#ffe39a;border-color:#a66c13;}
  #micBtn.mic-on::before {background:#b63828;}
  .voice-note {font-size:11px;color:var(--muted);}
  .log {padding:14px;gap:10px;}
  .log:empty::before {content:"新的指令与执行记录会显示在这里";color:var(--muted);
    font-size:12px;line-height:1.5;padding:11px 0;}
  .msg {border-radius:4px 13px 13px 13px;box-shadow:0 2px 0 #e8d5a8;}
  .msg.user {border-radius:13px 4px 13px 13px;}
  footer {margin:0;position:relative;padding:35px 12px 13px;background:#fff0c2;}
  .volt-art {right:14px;bottom:calc(100% - 30px);width:86px;z-index:1;}
  footer input {min-width:0;}
  #stopBtn {background:#bc3c2b;border-color:#9d2e20;}
  .settings summary:focus-visible {outline:3px solid #ffd454;outline-offset:3px;}
  @media (max-width:900px) {
    main {display:flex;flex-direction:column;}
    .sidebar {border-left:0;border-top:2px solid #b98552;}
    .stage {min-height:25vh;}
    .settings-panel {right:0;}
  }
  @media (max-width:480px) {
    header {padding:9px 10px;gap:7px;}
    .brand {gap:6px;flex-wrap:wrap;}
    .badge {margin-left:0;}
    .brand-mark {width:28px;height:28px;}
    .brand-name {font-size:17px;}
    .settings-panel {width:min(245px,85vw);}
    .voice-rail {flex-wrap:wrap;}
  }
</style>
</head>
<body>
<header>
  <div class="brand">
    <svg class="brand-mark" viewBox="0 0 48 48" aria-hidden="true"><rect width="48" height="48" rx="14" fill="#ffd454"/><path d="M27 4 11 27h12l-3 17 18-25H25z" fill="#52311d"/><circle cx="8" cy="35" r="4" fill="#e85a39"/><circle cx="40" cy="35" r="4" fill="#e85a39"/></svg>
    <div><div class="brand-name">Pikadive</div><div class="brand-sub">实时控制台</div></div>
    <span class="badge"><span id="statusDot" class="dot"></span><span id="statusText">连接中</span></span>
  </div>
  <div class="controls">
    <details class="settings">
      <summary>设备设置</summary>
      <div class="settings-panel">
        <label for="targetSelect">控制目标</label>
        <select id="targetSelect">
          <option value="auto">自动选择</option>
          <option value="android">Android 手机 (ADB)</option>
          <option value="windows">Windows 桌面</option>
          <option value="macos">macOS 桌面</option>
        </select>
        <label for="serialSelect">ADB 设备</label>
        <select id="serialSelect" title="ADB Device Serial">
          <option value="">自动选择 ADB 设备</option>
        </select>
        <button id="refreshDevBtn" title="刷新 ADB 设备">刷新设备列表</button>
      </div>
    </details>
    <button id="stopBtn" class="danger" style="display:none">■ 停止 (Esc)</button>
  </div>
</header>
<main>
  <div class="stage">
    <div class="stage-caption">PIKADIVE / SCREEN</div>
    <div class="screen-wrap empty" id="screenWrap">
      <img id="screenImg" alt="设备实时画面" />
      <div class="empty-state" role="status">
        <svg viewBox="0 0 80 68" fill="none" aria-hidden="true">
          <rect x="5" y="5" width="70" height="45" rx="9" stroke="#a66c13" stroke-width="3" fill="#ffedb5"/>
          <path d="M34 50v9m12-9v9M24 61h32" stroke="#a66c13" stroke-width="3" stroke-linecap="round"/>
          <path d="M43 11 29 30h11l-3 14 17-22H42z" fill="#d68b18"/>
        </svg>
        <strong>等待桌面画面</strong>
        <p>在 Windows 悬浮条输入指令，或开启语音</p>
      </div>
      <svg id="inkSvg" viewBox="0 0 1000 1000" preserveAspectRatio="none"></svg>
      <div id="captionBox"></div>
    </div>
  </div>
  <aside class="sidebar">
    <div class="sidebar-heading"><small>PIKADIVE / DIALOGUE</small>对话与操作记录</div>
    <div class="voice-rail">
      <button id="micBtn" aria-pressed="false">🎙 开启语音</button>
      <span class="voice-note">麦克风开关</span>
    </div>
    <div class="log" id="logBox" role="log" aria-label="对话与操作记录" aria-live="polite"></div>
    <footer>
      <img class="volt-art" src="/volt.png" alt="" onerror="this.hidden=true" />
      <input id="promptInput" aria-label="输入指令" placeholder="输入指令，Esc 可打断…" autocomplete="off" />
      <button id="sendBtn" class="primary">发送</button>
    </footer>
  </aside>
</main>
<script>
const PALETTE = {
  coral:"#FF685C", amber:"#FFB547", gold:"#F5C451", sky:"#38BDF8", cyan:"#22D3EE",
  mint:"#34D399", emerald:"#10B981", green:"#22C55E", rose:"#F472B6", pink:"#EC4899",
  red:"#EF4444", violet:"#A78BFA", purple:"#9333EA", blue:"#3B82F6", orange:"#FB923C",
  yellow:"#FACC15", white:"#F8FAFC", ink:"#162235", black:"#111827", gray:"#94A3B8"
};
const logBox = document.getElementById("logBox");
const statusDot = document.getElementById("statusDot");
const statusText = document.getElementById("statusText");
const stopBtn = document.getElementById("stopBtn");
const micBtn = document.getElementById("micBtn");
const targetSelect = document.getElementById("targetSelect");
const serialSelect = document.getElementById("serialSelect");
const screenImg = document.getElementById("screenImg");
const inkSvg = document.getElementById("inkSvg");
const captionBox = document.getElementById("captionBox");

let ws = null;
let micActive = false;
let micRequest = 0;
let audioCtx = null;
let micStream = null;
let audioSeq = 0;
let captionTimer = null;

function addLog(role, text) {
  if (!text) return;
  const d = document.createElement("div");
  d.className = "msg " + role;
  const t = new Date().toLocaleTimeString();
  d.innerHTML = `<div class="meta">${t} · ${role.toUpperCase()}</div><div></div>`;
  d.lastChild.textContent = text;
  logBox.appendChild(d);
  logBox.scrollTop = logBox.scrollHeight;
}

async function loadDeviceInfo() {
  try {
    const r = await fetch("/v1/device?scan_adb=1");
    const d = await r.json();
    targetSelect.value = d.configured_target || "auto";
    const curSerial = d.adb_serial || "";
    serialSelect.innerHTML = '<option value="">自动选择 ADB 设备</option>';
    for (const dev of (d.adb_devices || [])) {
      const opt = document.createElement("option");
      opt.value = dev.serial;
      opt.textContent = `${dev.serial} (${dev.state})`;
      if (dev.serial === curSerial) opt.selected = true;
      serialSelect.appendChild(opt);
    }
    serialSelect.style.display = (d.resolved_target === "android" || targetSelect.value === "android") ? "" : "none";
  } catch (e) {}
}

async function updateDeviceTarget() {
  const body = { device_target: targetSelect.value, adb_serial: serialSelect.value };
  await fetch("/v1/device", { method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body) });
  await loadDeviceInfo();
  refreshScreen();
  if (ws) ws.close();
}

targetSelect.addEventListener("change", updateDeviceTarget);
serialSelect.addEventListener("change", updateDeviceTarget);
document.getElementById("refreshDevBtn").addEventListener("click", loadDeviceInfo);

let refreshInFlight = false;
let screenTimer = null;
let screenEmpty = true;
let screenUrl = null;
async function refreshScreen() {
  if (document.hidden || refreshInFlight) return;
  clearTimeout(screenTimer);
  refreshInFlight = true;
  try {
    const response = await fetch("/v1/device/screenshot.jpg", { cache: "no-store" });
    if (!response.ok) throw new Error("Screenshot unavailable");
    screenEmpty = response.headers.get("X-Pikadive-Frame") === "empty";
    document.getElementById("screenWrap").classList.toggle("empty", screenEmpty);
    if (!screenEmpty) {
      const url = URL.createObjectURL(await response.blob());
      const old = screenUrl;
      screenUrl = url;
      screenImg.src = url;
      if (old) URL.revokeObjectURL(old);
    }
  } catch (e) {
    screenEmpty = true;
    document.getElementById("screenWrap").classList.add("empty");
  } finally {
    refreshInFlight = false;
    if (!document.hidden) screenTimer = setTimeout(refreshScreen, screenEmpty ? 2000 : 450);
  }
}
document.addEventListener("visibilitychange", () => {
  clearTimeout(screenTimer);
  if (!document.hidden) refreshScreen();
});
refreshScreen();

function showCaption(text, ttlMs = 6000) {
  if (!text) return;
  captionBox.textContent = text;
  captionBox.style.display = "block";
  clearTimeout(captionTimer);
  captionTimer = setTimeout(() => { captionBox.style.display = "none"; }, Math.min(20000, Math.max(2000, ttlMs)));
}

function drawInk(data) {
  const shape = (data.shape || "").toLowerCase();
  if (shape === "clear") { inkSvg.innerHTML = ""; captionBox.style.display = "none"; return; }
  const p = data.params || {};
  const ttl = Math.min(20000, Math.max(2500, data.ttl_ms || 10000));
  if (shape === "caption") { showCaption(p.text, ttl); return; }
  const col = (data.color && data.color.startsWith("#")) ? data.color : (PALETTE[(data.color || "").toLowerCase()] || "#FF685C");
  const fw = p.frame_w || 1280, fh = p.frame_h || 832;
  let el = null;
  if (shape === "label") {
    const nx = (p.nx != null ? p.nx : (p.x || 0) / fw) * 1000;
    const ny = (p.ny != null ? p.ny : (p.y || 0) / fh) * 1000;
    el = document.createElementNS("http://www.w3.org/2000/svg", "text");
    el.setAttribute("x", nx); el.setAttribute("y", ny);
    el.setAttribute("fill", col); el.setAttribute("font-size", "26"); el.setAttribute("font-weight", "bold");
    el.textContent = p.text || "";
  } else {
    const rawPts = (p.norm_points && p.norm_points.length)
      ? p.norm_points.map(pt => [pt[0] * 1000, pt[1] * 1000])
      : (p.points || []).map(pt => [pt[0] / fw * 1000, pt[1] / fh * 1000]);
    if (rawPts.length >= 2) {
      el = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
      el.setAttribute("points", rawPts.map(pt => `${pt[0].toFixed(1)},${pt[1].toFixed(1)}`).join(" "));
      el.setAttribute("fill", "none");
      el.setAttribute("stroke", col);
      el.setAttribute("stroke-width", Math.max(3, (p.width || 6) * 1.4));
      el.setAttribute("stroke-linecap", "round");
      el.setAttribute("stroke-linejoin", "round");
      if (shape === "marker") el.setAttribute("stroke-opacity", "0.48");
    }
  }
  if (el) {
    el.style.transition = "opacity 1.5s ease";
    inkSvg.appendChild(el);
    setTimeout(() => { el.style.opacity = "0"; setTimeout(() => el.remove(), 1550); }, ttl);
  }
}

function showRipple(nx, ny) {
  const c = document.createElementNS("http://www.w3.org/2000/svg", "circle");
  c.setAttribute("cx", nx * 1000); c.setAttribute("cy", ny * 1000); c.setAttribute("r", "22");
  c.setAttribute("fill", "none"); c.setAttribute("stroke", "#22D3EE"); c.setAttribute("stroke-width", "5");
  c.style.transition = "all 0.45s ease-out";
  inkSvg.appendChild(c);
  requestAnimationFrame(() => { c.setAttribute("r", "44"); c.style.opacity = "0"; });
  setTimeout(() => c.remove(), 480);
}

function connectWS() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  ws = new WebSocket(`${proto}//${location.host}/v1/session`);
  ws.binaryType = "arraybuffer";
  ws.onopen = () => {
    ws.send(JSON.stringify({
      type: "session.create",
      data: { client: "Pikadive-WebConsole/0.1", live: false, mode: "drive", modes: ["drive", "dry-run"], drive_consent: true }
    }));
  };
  ws.onmessage = (ev) => {
    if (typeof ev.data !== "string") return;
    const msg = JSON.parse(ev.data);
    const t = msg.type, d = msg.data || {};
    if (t === "computer.label.updated") {
      const lbl = d.detail || d.label || "Listening";
      const state = lbl.toLowerCase();
      const working = ["working", "action", "thinking"].includes(state);
      const paused = !micActive && ["idle", "listening", "paused"].includes(state);
      const labels = {listening: "正在监听", paused: "已暂停", idle: "就绪", working: "处理中",
                      action: "执行中", thinking: "思考中", hearing: "正在听写"};
      statusText.textContent = paused ? "语音已暂停" : (labels[state] || lbl);
      statusDot.className = "dot" + (working ? " working" : (paused ? " paused" : ""));
      stopBtn.style.display = working ? "" : "none";
    } else if (t === "ink.draw") {
      drawInk(d);
    } else if (t === "touch.ripple") {
      showRipple(d.nx || 0.5, d.ny || 0.5);
      setTimeout(refreshScreen, 160);
    } else if (t === "say") {
      showCaption(d.text, 7000);
      addLog("say", d.text);
    } else if (t === "input.speech.final" || t === "asr.final") {
      addLog("user", d.text);
    } else if (t === "task.updated" && d.summary) {
      refreshScreen();
    } else if (t === "error") {
      addLog("error", `${d.code || "ERR"}: ${d.message || ""}`);
    }
  };
  ws.onclose = () => {
    stopMicrophone();
    statusText.textContent = "重新连接中";
    statusDot.className = "dot paused";
    setTimeout(connectWS, 1200);
  };
}

function sendPrompt() {
  const inp = document.getElementById("promptInput");
  const txt = inp.value.trim();
  if (!txt || !ws || ws.readyState !== 1) return;
  addLog("user", txt);
  ws.send(JSON.stringify({ type: "input.text.append", data: { text: txt } }));
  inp.value = "";
}
document.getElementById("sendBtn").addEventListener("click", sendPrompt);
document.getElementById("promptInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.isComposing) sendPrompt();
});

function stopNow() {
  inkSvg.innerHTML = "";
  stopMicrophone();
  if (ws && ws.readyState === 1) {
    ws.send(JSON.stringify({ type: "computer.input.nack", data: { scope: "escape" } }));
  }
}
stopBtn.addEventListener("click", stopNow);
window.addEventListener("keydown", (e) => { if (e.key === "Escape") stopNow(); });

function stopMicrophone() {
  micRequest++;
  micBtn.disabled = false;
  micActive = false;
  micBtn.className = "";
  micBtn.setAttribute("aria-pressed", "false");
  micBtn.textContent = "🎙 开启语音";
  if (micStream) micStream.getTracks().forEach(t => t.stop());
  if (audioCtx) audioCtx.close().catch(() => {});
  audioCtx = null; micStream = null;
}
async function toggleMic() {
  if (micActive) {
    stopMicrophone();
    if (ws && ws.readyState === 1) ws.send(JSON.stringify({ type: "live.stop", data: {} }));
    return;
  }
  if (!ws || ws.readyState !== 1) return;
  const request = ++micRequest;
  micBtn.disabled = true;
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, sampleRate: 24000, echoCancellation: true, noiseSuppression: true }
    });
    if (request !== micRequest || !ws || ws.readyState !== 1) {
      stream.getTracks().forEach(t => t.stop());
      return;
    }
    micStream = stream;
    audioCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 24000 });
    const src = audioCtx.createMediaStreamSource(micStream);
    const proc = audioCtx.createScriptProcessor(1024, 1, 1);
    const t0 = performance.now() / 1000;
    proc.onaudioprocess = (e) => {
      if (request !== micRequest || !micActive || !ws || ws.readyState !== 1 || ws.bufferedAmount > 16000) return;
      const f32 = e.inputBuffer.getChannelData(0);
      const buf = new ArrayBuffer(13 + f32.length * 2);
      const dv = new DataView(buf);
      dv.setUint8(0, 2); // channel 2 = 24kHz PCM16 audio
      dv.setFloat64(1, performance.now() / 1000 - t0, false);
      dv.setUint32(9, ++audioSeq, false);
      for (let i = 0; i < f32.length; i++) {
        const s = Math.max(-1, Math.min(1, f32[i]));
        dv.setInt16(13 + i * 2, s < 0 ? s * 0x8000 : s * 0x7FFF, true);
      }
      ws.send(buf);
    };
    src.connect(proc);
    proc.connect(audioCtx.destination);
    micActive = true;
    micBtn.setAttribute("aria-pressed", "true");
    micBtn.className = "mic-on";
    micBtn.textContent = "🎙 正在监听 · 点击关闭";
    if (ws && ws.readyState === 1) ws.send(JSON.stringify({ type: "live.start", data: {} }));
  } catch (err) {
    if (request === micRequest) {
      stopMicrophone();
      addLog("error", "麦克风不可用，请检查设备和浏览器权限。");
    }
  } finally {
    if (request === micRequest) micBtn.disabled = false;
  }
}
micBtn.addEventListener("click", toggleMic);
window.addEventListener("pagehide", stopMicrophone);

loadDeviceInfo();
connectWS();
</script>
</body>
</html>
"""
