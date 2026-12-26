"""Offline Tk checks for the command panel. No network or desktop capture is used."""
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest
tk = pytest.importorskip("tkinter")
from PIL import Image, ImageTk

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from windows import ui_components, ui_theme


class Panel(ui_components.RichWindowsUIMixin):
    def __init__(self, root, scale=1, language="zh-CN", appearance="dark"):
        self.root, self.tk = root, tk
        self.dpi_scale = scale
        self._sp = lambda px: max(1, round(px * scale))
        self.theme_pref, self.ui_language_pref = appearance, language
        self.live_on = self.task_active = False
        self.status_label = "Paused"
        self.tasks_history = []
        self._backend_working = False
        self._settings_win = self._history_win = self._reply_win = self._caption_win = None
        self._toggle_mic = Mock()
        self._on_drag_start = Mock()
        self._on_drag_move = Mock()
        self._on_stop_clicked = Mock()
        self._quit_app = Mock()
        self._open_settings_dialog = Mock()
        self._post_net = Mock(return_value=True)
        self.root.overrideredirect(True)
        self.root.wm_attributes("-alpha", 0)
        self._build_rich_floating_bar()
        self.root.deiconify()
        self.root.update()

    def _build_mascot(self):
        self._mascot_win, self._mascot_rise = None, 0

    def _floating_window(self):
        window = super()._floating_window()
        window.wm_attributes("-alpha", 0)
        return window


@pytest.fixture(scope="module")
def tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    try:
        yield root
    finally:
        root.destroy()


@pytest.fixture
def panel(monkeypatch, tk_root):
    monkeypatch.setattr(ui_components.ui_glass, "attach", lambda *a, **kw: None)
    monkeypatch.setattr(ui_components.ui_glass, "tint", lambda *a, **kw: None)
    win = tk.Toplevel(tk_root)
    win.withdraw()
    try:
        yield Panel(win)
    finally:
        if win.winfo_exists():
            win.destroy()


def test_panel_voice_send_stop_and_menu(panel):
    assert panel._bar_w <= 340 and panel._bar_h <= 64
    assert not panel._stop_badge.place_info()
    assert panel._menu.place_info()
    panel._draft.set("Hello")
    panel._rich_submit_entry()
    panel._post_net.assert_called_once_with("json", {
        "type": "input.text.append", "data": {"text": "Hello"}
    })
    assert panel._draft.get() == ""
    panel.status_label = "Working"
    panel._backend_working = True
    panel._redraw_rich_bar()
    assert panel._stop_badge.place_info()
    panel._toggle_tool_menu()
    assert panel._active_drawer == "menu"
    assert panel._drawer_win is not None
    assert panel._drawer_win.winfo_reqwidth() <= 110
    assert panel._drawer_win.winfo_reqheight() <= 150
    panel._close_drawer()
    assert panel._active_drawer is None


def test_panel_close_is_separate_from_stop_and_submit(panel):
    panel._draft.set("Unsent draft")
    panel._backend_working = True
    panel.status_label = "Working"
    panel._redraw_rich_bar()
    panel.root.update()
    stop, menu, close = panel._stop_badge, panel._menu, panel._close_button
    assert all(w.place_info() for w in (stop, menu, close, panel._action))
    assert close.winfo_reqwidth() >= 24 and close.winfo_reqheight() >= 24
    assert stop.winfo_x() + stop.winfo_width() <= menu.winfo_x()
    assert menu.winfo_x() + menu.winfo_width() <= close.winfo_x()
    assert panel.entry.winfo_x() + panel.entry.winfo_width() <= panel._action.winfo_x()
    close.event_generate("<ButtonRelease-1>", x=5, y=5)
    panel._quit_app.assert_called_once_with()
    panel._on_stop_clicked.assert_not_called()
    panel._post_net.assert_not_called()


def test_close_exits_local_client_and_preserves_managed_server(panel, monkeypatch):
    import threading
    from windows import miniskydive_win as desktop

    panel.stop_flag = threading.Event()
    panel.executor = Mock()
    panel._wake_live_event = Mock()
    panel.owns_backend = False
    panel._request_owned_backend_shutdown = (
        desktop.MiniSkydiveWindowsClient._request_owned_backend_shutdown.__get__(panel)
    )
    panel._quit_app.side_effect = lambda: desktop.MiniSkydiveWindowsClient._quit_app(panel)
    shutdown = Mock()
    monkeypatch.setattr(desktop._NO_PROXY_OPENER, "open", shutdown)
    panel._toggle_tool_menu()
    panel.root.update()
    drawer = panel._drawer_win
    assert drawer is not None
    panel._close_button.event_generate("<ButtonRelease-1>", x=10, y=10)
    assert panel.stop_flag.is_set()
    panel.executor.cancel_pending.assert_called_once()
    panel._wake_live_event.assert_called_once()
    shutdown.assert_not_called()
    assert not panel.root.winfo_exists() and not drawer.winfo_exists()


def test_tools_menu_is_a_compact_vertical_list(panel):
    panel._toggle_tool_menu()
    panel.root.update()
    assert panel._drawer_win.winfo_width() == panel._drawer_win.winfo_reqwidth()
    assert panel._drawer_win.winfo_rootx() + panel._drawer_win.winfo_width() == (
        panel.root.winfo_rootx() + panel._bar_w)
    tiles = panel._tool_tiles
    assert len(tiles) == 4
    assert [t.cget("text") for t in tiles] == ["屏幕标注", "模型连接", "任务记录", "偏好设置"]
    assert {(t.winfo_width(), t.winfo_height()) for t in tiles} == {(92, 30)}
    assert len({t.winfo_rootx() for t in tiles}) == 1
    for current, following in zip(tiles, tiles[1:]):
        assert following.winfo_rooty() - current.winfo_rooty() == 34
    tiles[-1].event_generate("<ButtonRelease-1>", x=2, y=2)
    panel._open_settings_dialog.assert_called_once_with()
    assert panel._active_drawer is None


@pytest.mark.parametrize("bar_y", [35, 149, 298])
def test_tools_stay_inside_a_short_work_area(panel, bar_y):
    panel._area = (0, 0, 360, 360)
    panel._bar_xy = (24, bar_y)
    panel._mascot_rise = 34
    panel._toggle_tool_menu()
    panel.root.update()
    drawer = panel._drawer_win
    assert drawer is not None
    left, top = drawer.winfo_rootx(), drawer.winfo_rooty()
    right, bottom = left + drawer.winfo_width(), top + drawer.winfo_height()
    assert left >= 0 and right == 360
    assert top >= 0 and bottom <= 360
    assert bottom <= bar_y or top >= bar_y + panel._bar_h


@pytest.mark.parametrize(("scale", "lang", "appearance"), [
    (1.0, "zh-CN", "dark"), (1.25, "en", "light"),
    (1.5, "zh-CN", "glass"), (2.0, "en", "dark"),
])
def test_compact_controls_at_windows_scale(monkeypatch, tk_root, scale, lang, appearance):
    monkeypatch.setattr(ui_components.ui_glass, "attach", lambda *a, **kw: None)
    monkeypatch.setattr(ui_components.ui_glass, "tint", lambda *a, **kw: None)
    win = tk.Toplevel(tk_root)
    win.withdraw()
    try:
        p = Panel(win, scale, lang, appearance)
        p.live_on = p._backend_working = True
        p.status_label = "Planning"
        p._draft.set("A long request " * 20)
        p._toggle_tool_menu()
        win.update()
        for w in (p._mic, p._stop_badge, p._action, p.entry, p._menu, p._close_button):
            assert w.winfo_ismapped()
            assert 0 <= w.winfo_x() < w.winfo_x() + w.winfo_width() <= p._bar_w
            assert 0 <= w.winfo_y() < w.winfo_y() + w.winfo_height() <= p._bar_h
        assert p._stop_badge.winfo_x() + p._stop_badge.winfo_width() < p._menu.winfo_x()
        assert p.entry.winfo_x() + p.entry.winfo_width() < p._action.winfo_x()
        assert p._drawer_win is not None
        assert p._drawer_win.winfo_width() < p._bar_w - p._mascot_width
        assert p._drawer_win.winfo_height() <= p._sp(150)
        assert p._drawer_win.winfo_width() <= p._sp(110)
        for tile in p._tool_tiles:
            title = p._type(tile.cget("text"), 12, p.p["fg"])
            assert p._sp(30) + title.width <= tile.winfo_width() - p._sp(5)
        p._toggle_tool_menu()
        assert p._active_drawer is None and p._draft.get().startswith("A long")
    finally:
        win.destroy()


def render_preview(destination):
    """Render actual Tk component images, without capturing anything on the desktop."""
    from unittest.mock import patch

    def composite(target, widget, origin):
        art = ImageTk.getimage(widget.photo).convert("RGBA")
        x = widget.winfo_rootx() - origin.winfo_rootx()
        y = widget.winfo_rooty() - origin.winfo_rooty()
        if widget is panel._placeholder:
            y += (widget.winfo_height() - art.height) // 2
        target.alpha_composite(art, (x, y))

    with patch.object(ui_components.ui_glass, "attach"), patch.object(ui_components.ui_glass, "tint"):
        root = tk.Tk()
        root.withdraw()
        try:
            panel = Panel(root)
            art = ui_theme.resting_mascot(panel._mascot_width)
            rise = round(art.height * 142 / 168)
            panel._mascot_rise = rise
            for opened in (False, True):
                if opened:
                    panel._toggle_tool_menu()
                root.update()
                bar = panel._bar_material.copy()
                for widget in (panel._mic, panel._menu, panel._close_button, panel._placeholder):
                    composite(bar, widget, root)
                margin = 16
                top = rise
                if opened:
                    drawer = panel._drawer_win
                    assert drawer is not None
                    top = root.winfo_rooty() - drawer.winfo_rooty()
                    menu = ui_theme.rounded(drawer.winfo_width(), drawer.winfo_height(), 15, panel.p["bar_bg"])
                    for widget in panel._tool_tiles:
                        composite(menu, widget, drawer)
                bg = Image.new("RGBA", (bar.width + 2 * margin, top + bar.height + 2 * margin), "#EAE2D4")
                bg.alpha_composite(art, (margin + 10, margin + top - rise))
                bg.alpha_composite(bar, (margin, margin + top))
                if opened:
                    assert drawer is not None
                    bg.alpha_composite(menu, (margin + drawer.winfo_rootx() - root.winfo_rootx(), margin))
                name = destination.with_name("pikadive-tools.png") if opened else destination
                bg.resize((bg.width * 2, bg.height * 2), Image.Resampling.LANCZOS).convert("RGB").save(name)
        finally:
            root.destroy()


if __name__ == "__main__":
    render_preview(Path(__file__).resolve().parents[1] / "docs" / "pikadive-windows.png")
