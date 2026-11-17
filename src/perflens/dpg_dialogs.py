"""Modal dialogs for the Dear PyGui frontend (file pickers, help, confirm).

Dear PyGui is imported lazily inside the widget builders, so Linux checkouts
and CI (which never open a window) do not need the package installed.  The
pure helpers at the top of this module are unit-tested; the widget functions
below them can only be exercised by hand on Windows.

Every callback here runs on the Dear PyGui thread.  Only the CSV worker
thread touches ``app._events`` and never the GUI.
"""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .dpg_theme import PALETTE


def _dpg() -> Any:
    try:
        import dearpygui.dearpygui as dpg
    except ImportError as exc:
        raise RuntimeError(
            "Dear PyGuiがインストールされていません: pip install dearpygui"
        ) from exc
    return dpg


# -- pure helpers (unit-tested, no Dear PyGui) ------------------------------


def extension_suffix(extension: str) -> str:
    """Normalize ``"*.md"``, ``".md"``, or ``"md"`` to ``".md"``.

    Dialog callers pass glob-style filters (``"*.md"``) while Dear PyGui's
    ``add_file_extension`` wants a leading dot.  An empty input stays empty.
    """

    text = (extension or "").strip().lstrip("*")
    if not text:
        return ""
    if not text.startswith("."):
        text = "." + text
    return text


def default_save_name(extension: str, now: datetime | None = None) -> str:
    """Suggest a friendly default filename, e.g. ``PerfLens-20261117-1830.md``."""

    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M")
    return f"PerfLens-{stamp}{extension_suffix(extension)}"


def with_extension(path: str, extension: str) -> str:
    """Append the dialog's extension when the typed name has none.

    Mirrors Tk's ``defaultextension``: a name the user already gave an
    extension to is left alone instead of becoming ``report.txt.md``.
    """

    suffix = extension_suffix(extension)
    if not path or not suffix:
        return path
    if path.lower().endswith(suffix.lower()):
        return path
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    if "." in name:
        return path
    return path + suffix


def picked_path(app_data: Any) -> str | None:
    """Read the chosen path out of a Dear PyGui file-dialog payload.

    Returns ``None`` for cancel (no path) and for anything that is not the
    expected dict, so callers can simply return early.
    """

    if not isinstance(app_data, dict):
        return None
    if app_data.get("cancelled"):
        return None
    raw = app_data.get("file_path_name")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    name = app_data.get("file_name")
    if isinstance(name, str) and name.strip():
        current = app_data.get("current_path")
        if isinstance(current, str) and current.strip():
            return str(Path(current.strip()) / name.strip())
        return name.strip()
    return None


HELP_SECTIONS: tuple[tuple[str, str], ...] = (
    ("heading", "PerfLensの使い方"),
    (
        "body",
        "ゲームが「なぜ重いのか」を一緒に考える道具です。"
        "むずかしい言葉は出てこないので、気軽に試してください。",
    ),
    ("heading", "1. はかる"),
    (
        "body",
        "ゲームを起動して、一覧から遊んでいるゲームを選び、「計測を開始」を押します。"
        "30〜120秒ほど、いつもどおり遊んでください。終わったら Ctrl+Shift+F12 で止まります。",
    ),
    ("heading", "2. 結果を読む"),
    (
        "body",
        "平均の数字だけでなく、「いちばん重かった瞬間」も見ます。"
        "CPUとGPUのどちらが忙しそうか、次に何を試すといいかをやさしく伝えます。",
    ),
    ("heading", "3. あとから見返す"),
    (
        "body",
        "「履歴をみる」で前の計測を並べて見られます。"
        "設定を変える前と後をくらべると、効果があったか分かりやすいです。",
    ),
    ("heading", "フレーム生成を使っているとき"),
    (
        "body",
        "DLSSやFSRなどでフレームを増やしているなら、ホームの"
        "「フレーム生成を使っている」にチェックを入れてください。数字の読み方が変わります。",
    ),
    ("heading", "「この場面、何をしていた？」と聞かれたら"),
    (
        "body",
        "戦闘中・移動中・ロード中などを選ぶと、ふだんのプレイだけの実力を見積もります。"
        "よく分からなければ「スキップ」で大丈夫です。",
    ),
    ("heading", "CSVがあるとき"),
    (
        "body",
        "前に保存した計測データ（CSV）があるなら、「CSVをひらく」で同じように結果を見られます。",
    ),
)


# -- widget helpers ---------------------------------------------------------


def _delete_if_exists(dpg: Any, tag: str) -> None:
    if dpg.does_item_exist(tag):
        dpg.delete_item(tag)


def _analyze_csv_worker(app: Any, path: str) -> None:
    """Analyze one CSV off the GUI thread; only the event queue is touched."""

    try:
        from .presentation import analyze_capture_file_with_data

        presentation, capture, analysis = analyze_capture_file_with_data(path)
    except BaseException as exc:  # noqa: BLE001 - the worker reports, never raises
        app._events.put(("csv_failed", exc))
    else:
        app._events.put(("csv_done", (presentation, capture, analysis)))


def open_csv_dialog(app: Any) -> None:
    """Let the player pick a CSV and analyze it in a daemon worker thread."""

    dpg = _dpg()
    tag = "__csv_dialog__"
    _delete_if_exists(dpg, tag)

    def _on_selected(sender: Any, app_data: Any, user_data: Any) -> None:
        chosen = picked_path(app_data)
        if chosen is None:
            return
        app._set_status("CSVを読み込んでいます…")
        threading.Thread(
            target=_analyze_csv_worker,
            args=(app, chosen),
            name="PerfLensDpgCsv",
            daemon=True,
        ).start()

    with dpg.file_dialog(
        label="CSVをえらぶ",
        tag=tag,
        callback=_on_selected,
        modal=True,
        show=False,
        width=760,
        height=480,
        directory_selector=False,
    ):
        dpg.add_file_extension(".csv", color=PALETTE["accent"])
    dpg.show_item(tag)


def save_file_dialog(
    app: Any,
    title: str,
    extension: str,
    on_pick: Callable[[str], None],
) -> None:
    """Ask where to save, then hand the chosen path to ``on_pick``.

    ``on_pick`` runs inside the dialog callback, i.e. on the Dear PyGui
    thread, so it may touch widgets.
    """

    dpg = _dpg()
    tag = "__save_dialog__"
    _delete_if_exists(dpg, tag)
    suffix = extension_suffix(extension)

    def _on_saved(sender: Any, app_data: Any, user_data: Any) -> None:
        chosen = picked_path(app_data)
        if chosen is None:
            return
        try:
            on_pick(with_extension(chosen, extension))
        except Exception as exc:  # noqa: BLE001 - surface it instead of losing it
            app._show_error("保存できません", str(exc))

    with dpg.file_dialog(
        label=title,
        tag=tag,
        callback=_on_saved,
        modal=True,
        show=False,
        width=760,
        height=480,
        default_path=str(Path.home()),
        default_filename=default_save_name(extension),
        directory_selector=False,
    ):
        dpg.add_file_extension(suffix or ".*", color=PALETTE["accent"])
    dpg.show_item(tag)


def show_help(app: Any) -> None:
    """Open the modal usage guide (plain Japanese, no engine jargon).

    ``app`` is unused for now; the parameter keeps every dialog entry point
    callable the same way from the app.
    """

    dpg = _dpg()
    tag = "__help_modal__"
    _delete_if_exists(dpg, tag)
    with dpg.window(
        label="PerfLensの使い方",
        modal=True,
        show=False,
        tag=tag,
        width=640,
        height=620,
    ):
        with dpg.child_window(height=-46, border=False):
            for kind, text in HELP_SECTIONS:
                if kind == "heading":
                    dpg.add_text(text, color=PALETTE["accent"])
                else:
                    dpg.add_text(text, wrap=580)
                    dpg.add_spacer(height=6)
        dpg.add_button(
            label="とじる",
            width=-1,
            callback=lambda: dpg.hide_item(tag),
        )
    dpg.show_item(tag)


def confirm_modal(
    app: Any,
    title: str,
    message: str,
    ok_label: str,
    on_ok: Callable[[], None],
) -> None:
    """Generic yes/cancel modal; ``on_ok`` runs on the Dear PyGui thread."""

    dpg = _dpg()
    tag = "__confirm_modal__"
    _delete_if_exists(dpg, tag)

    def _accept() -> None:
        dpg.hide_item(tag)
        try:
            on_ok()
        except Exception as exc:  # noqa: BLE001 - never strand the player here
            app._show_error("エラー", str(exc))

    with dpg.window(
        label=title,
        modal=True,
        show=False,
        tag=tag,
        width=520,
        no_resize=True,
    ):
        dpg.add_text(message, wrap=480)
        with dpg.group(horizontal=True):
            dpg.add_button(label=ok_label, callback=lambda: _accept())
            dpg.add_button(label="やめる", callback=lambda: dpg.hide_item(tag))
    dpg.show_item(tag)


__all__ = [
    "HELP_SECTIONS",
    "confirm_modal",
    "default_save_name",
    "extension_suffix",
    "open_csv_dialog",
    "picked_path",
    "save_file_dialog",
    "show_help",
    "with_extension",
]
