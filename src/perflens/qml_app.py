"""QML desktop frontend entry point (PySide6 + Qt Quick).

Runs independently of the Tk/DPG entry points.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtGui import QIcon
    from PySide6.QtQml import QQmlApplicationEngine

    from .qml_bridge import ResultsBridge
    from .qml_games import GamesBridge

if getattr(sys, "frozen", False):
    # PyInstaller onedir: the package lives in <app>/perflens, so QML is a
    # sibling of the package directory, not two directories above the file.
    QML_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent)) / "qml"
else:
    QML_DIR = Path(__file__).resolve().parents[2] / "qml"

# Tokens shared by the application palette, custom controls, and chart.
#                             dark, light, vivid (default)
_THEME_COLORS = {
    "window":               ("#0d1526", "#f2f5f9", "#141e31"),
    "text":                 ("#e5edf9", "#17263a", "#f8fbff"),
    "base":                 ("#101b2f", "#ffffff", "#192740"),
    "alternateBase":        ("#16233b", "#e9eff6", "#253854"),
    "muted":                ("#93a9c7", "#4b5e75", "#c5d9f2"),
    "accent":               ("#65d6c4", "#00645d", "#75fadc"),
    "selection":            ("#2c615b", "#00645d", "#2d6379"),
    "selectionText":        ("#e5edf9", "#ffffff", "#f8fbff"),
    "visited":              ("#b3b8ef", "#574381", "#dec8ff"),
    "chrome":               ("#131f33", "#ffffff", "#1d2c45"),
    "border":               ("#30425e", "#ced9e6", "#4c6890"),
    "divider":              ("#344660", "#ced9e6", "#4c6890"),
    "surfaceTop":           ("#192941", "#ffffff", "#293e5d"),
    "surfaceBottom":        ("#142137", "#f8fafc", "#1f304c"),
    "chartSurfaceBottom":   ("#111d30", "#f7faff", "#1c2b46"),
    "accentTile":           ("#1c393f", "#dcf2ec", "#1d4851"),
    "accentTileBorder":     ("#355961", "#9ccbc2", "#448d90"),
    "button":               ("#243753", "#e7edf5", "#314e70"),
    "buttonBorder":         ("#405672", "#879ab1", "#708fba"),
    "buttonHover":          ("#253c58", "#e1eaf5", "#3d5e84"),
    "buttonDown":           ("#1a3046", "#d2e0ee", "#2c476b"),
    "buttonDisabled":       ("#172338", "#e9eef4", "#22334d"),
    "buttonDisabledBorder": ("#2b3b54", "#ced9e6", "#425978"),
    "paletteDisabledButton": ("#1a2941", "#e9eef4", "#22334d"),
    "primary":              ("#254e4c", "#00645d", "#75fadc"),
    "primaryHover":         ("#306260", "#00534e", "#95ffe4"),
    "primaryDown":          ("#204943", "#004640", "#4ce5c2"),
    "primaryText":          ("#e5edf9", "#ffffff", "#093047"),
    "primaryBorder":        ("#548c85", "#00564f", "#75fadc"),
    "selected":             ("#1b3244", "#dcf2ec", "#284a65"),
    "selectedBorder":       ("#305264", "#85bdb2", "#4e86a7"),
    "midlight":             ("#314766", "#d8e2ed", "#415b7e"),
    "mid":                  ("#405570", "#a2b2c6", "#607ba4"),
    "dark":                 ("#465d78", "#7489a2", "#7a96bf"),
    "shadow":               ("#080e1b", "#405571", "#080e1b"),
    "plot":                 ("#0d182a", "#f4f8fc", "#131f34"),
    "grid":                 ("#20314a", "#cbd9e8", "#344e73"),
    "axis":                 ("#405570", "#7e93ad", "#7292bc"),
    "spike":                ("#ff747e", "#b52147", "#ff90ab"),
    "spikeHalo":            ("#281a2a", "#f7dce5", "#472b48"),
    "error":                ("#ff929a", "#9e1838", "#ffadc0"),
}


def _theme_colors(name: str) -> dict[str, str]:
    column = {"dark": 0, "light": 1, "vivid": 2}.get(name.strip().lower(), 2)
    return {key: colors[column] for key, colors in _THEME_COLORS.items()}


# Light-only palette for the "pocket" preview: iOS-like surfaces, a system-blue
# accent, and chart tokens for a soft area fill. Kept separate from
# _THEME_COLORS so the existing QML themes stay byte-identical.
POCKET_COLORS: dict[str, str | float] = {
    "window": "#F2F4F9",
    "text": "#101828",
    "base": "#FFFFFF",
    "alternateBase": "#F4F6FA",
    "muted": "#8A94A6",
    "accent": "#2F6BFF",
    "selection": "#2F6BFF",
    "selectionText": "#FFFFFF",
    "visited": "#7C5CFF",
    "chrome": "#FFFFFF",
    "border": "#E6EAF2",
    "divider": "#EDF0F5",
    "surfaceTop": "#FFFFFF",
    "surfaceBottom": "#FFFFFF",
    "chartSurfaceBottom": "#FFFFFF",
    "accentTile": "#EAF0FF",
    "accentTileBorder": "#C9D8FF",
    "button": "#F2F4F8",
    "buttonBorder": "#E3E8F1",
    "buttonHover": "#EAEEF6",
    "buttonDown": "#DEE4EF",
    "buttonDisabled": "#F2F4F8",
    "buttonDisabledBorder": "#EAEEF5",
    "paletteDisabledButton": "#EEF1F6",
    "primary": "#2F6BFF",
    "primaryHover": "#2456D6",
    "primaryDown": "#1E49BF",
    "primaryText": "#FFFFFF",
    "primaryBorder": "#2F6BFF",
    "selected": "#EFF3FF",
    "selectedBorder": "#C9D8FF",
    "midlight": "#DDE3EE",
    "mid": "#C7CFDD",
    "dark": "#AEB8C9",
    "shadow": "#DCE1EA",
    "plot": "#FFFFFF",
    "grid": "#EEF1F6",
    "axis": "#D6DCE7",
    "spike": "#FF4D4F",
    "spikeHalo": "#FFE4E0",
    "error": "#D92D20",
    # Pocket-only tokens read by qml/Pocket*.qml.
    "accentTint": "#EAF0FF",
    "accentPressed": "#2456D6",
    "ink": "#101828",
    "inkSecondary": "#5B6472",
    "inkTertiary": "#98A2B3",
    "hairline": "#140F172A",
    "rowTint": "#0A2F6BFF",
    "mint": "#0E9F6E",
    "mintTint": "#E7F7F0",
    "coral": "#D6455D",
    "coralTint": "#FFF0EF",
    "pageTop": "#EEF2FB",
    "pageMid": "#F7F5FA",
    "pageBottom": "#F0F7F4",
    "chartFill": "#332F6BFF",
    "chartLineWidth": 2.0,
    "chartVerticalGrid": 0,
}


def _window_icon() -> QIcon:
    """Oscilloscope mark used for the window and taskbar icon.

    Geometry matches the 100-unit proposal (ring, optional ticks, frame-time
    trace, spike dot). Ticks are dropped below 48 px so the mark stays a clean
    ring and trace in the taskbar.
    """

    import math

    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import (
        QBrush,
        QColor,
        QIcon,
        QImage,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
        QPixmap,
    )

    ink = QColor("#F8FBFF")
    accent = QColor("#75FADC")
    coral = QColor("#FF90AB")
    tick_ink = QColor(248, 251, 255, 150)

    icon = QIcon()
    for size in (256, 192, 144, 96, 72, 64, 48, 40, 36, 32, 24, 20, 16):
        image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        with QPainter(image) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.scale(size / 100.0, size / 100.0)

            tile = QLinearGradient(0, 0, 0, 100)
            tile.setColorAt(0.0, QColor("#1B2C46"))
            tile.setColorAt(1.0, QColor("#0B1422"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(tile))
            painter.drawRoundedRect(QRectF(0, 0, 100, 100), 23, 23)

            if size >= 48:
                painter.setPen(
                    QPen(tick_ink, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                )
                for i in range(12):
                    angle = math.radians(i * 30)
                    painter.drawLine(
                        QPointF(50 + 44.5 * math.cos(angle), 50 + 44.5 * math.sin(angle)),
                        QPointF(50 + 48.5 * math.cos(angle), 50 + 48.5 * math.sin(angle)),
                    )

            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(
                QPen(
                    ink,
                    3.6 if size >= 48 else 7.0,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            painter.drawEllipse(QPointF(50, 50), 40, 40)

            trace = QPainterPath()
            points = ((22, 54), (34, 54), (40, 34), (48, 72), (56, 44), (63, 54), (78, 54))
            trace.moveTo(*points[0])
            for point in points[1:]:
                trace.lineTo(*point)
            painter.setPen(
                QPen(
                    accent,
                    6.0 if size >= 48 else 7.5,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            painter.drawPath(trace)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(coral)
            radius = 2.8 if size >= 48 else 4.0
            painter.drawEllipse(QPointF(48, 72), radius, radius)
        icon.addPixmap(QPixmap.fromImage(image))
    return icon


def _qml_url(name: str) -> str:
    return (QML_DIR / name).as_uri()


class PerfLensBridge:
    """Application state exposed to QML (plain data, no analysis logic)."""

    def __init__(self) -> None:
        from PySide6.QtCore import QObject, Property, Signal, Slot  # noqa: E402

        class _Bridge(QObject):
            screenChanged = Signal()
            statusChanged = Signal()

            def __init__(self) -> None:
                super().__init__()
                self._screen = "home"
                self._status = "CSVを開けます"

            def _get_screen(self) -> str:
                return self._screen

            def _set_screen(self, value: str) -> None:
                if value != self._screen:
                    self._screen = value
                    self.screenChanged.emit()

            @Slot(str)
            def show(self, name: str) -> None:
                self._set_screen(name)

            def _get_status(self) -> str:
                return self._status

            def _set_status(self, value: str) -> None:
                if value != self._status:
                    self._status = value
                    self.statusChanged.emit()

            screen = Property(str, _get_screen, _set_screen, notify=screenChanged)
            status = Property(str, _get_status, _set_status, notify=statusChanged)

        self._impl = _Bridge()

    @property
    def qobject(self):
        """The QObject to expose as the ``bridge`` context property."""

        return self._impl


def _register_chart() -> None:
    from PySide6.QtCore import QPointF, Property, Qt, Slot
    from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen
    from PySide6.QtQml import qmlRegisterType
    from PySide6.QtQuick import QQuickPaintedItem

    class FrameTimeChart(QQuickPaintedItem):
        _plot_inset = 8
        plotInset = Property(int, lambda self: self._plot_inset, constant=True)

        def __init__(self, parent=None) -> None:
            super().__init__(parent)
            self._trace = QPainterPath()
            self._markers: tuple[QPointF, ...] = ()
            self._has_data = False
            self._first = QPointF()
            self._last = QPointF()
            self._fill_color = QColor(0, 0, 0, 0)
            self._set_colors(_theme_colors(""))

        def _set_colors(self, colors) -> None:
            # chartFill is optional: without it the painter keeps the original
            # bare polyline used by main.qml.
            self._plot_color = QColor(colors["plot"])
            self._fill_color = QColor(colors.get("chartFill", "#00000000"))
            self._line_pen = QPen(
                QColor(colors["accent"]), float(colors.get("chartLineWidth", 1.5))
            )
            self._grid_pen = QPen(QColor(colors["grid"]), 1)
            self._axis_pen = QPen(QColor(colors["axis"]), 1)
            self._vertical_grid = bool(int(colors.get("chartVerticalGrid", 1)))
            self._spike_halo_pen = QPen(QColor(colors["spikeHalo"]), 8)
            self._spike_pen = QPen(QColor(colors["spike"]), 4.5)
            self._line_pen.setCosmetic(True)
            for pen in (self._spike_halo_pen, self._spike_pen):
                pen.setCosmetic(True)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)

        @Slot("QVariantMap")
        def set_colors(self, colors) -> None:
            self._set_colors(colors)
            self.update()

        @Slot("QVariantList", "QVariantList", "QVariantList", "QVariantList", float, float, float)
        def set_series(self, xs, ys, spikes_x, spikes_y, start, end, ymax) -> None:
            # Build a new normalized snapshot on the GUI thread. paint() only
            # reads it while Qt Quick synchronizes with the render thread.
            self._trace = QPainterPath()
            self._markers = ()
            self._has_data = bool(xs) and end > start
            if self._has_data:
                span = end - start

                def point(x, y):
                    return QPointF((x - start) / span, 1.0 - y / ymax)

                self._first = point(xs[0], ys[0])
                self._last = point(xs[-1], ys[-1])
                self._trace.moveTo(self._first)
                for i in range(1, len(xs)):
                    self._trace.lineTo(point(xs[i], ys[i]))
                self._markers = tuple(point(x, y) for x, y in zip(spikes_x, spikes_y))
            self.update()

        def paint(self, painter: QPainter) -> None:
            width, height = self.width(), self.height()
            inset = self._plot_inset
            plot_height = height - 2 * inset
            painter.fillRect(self.contentsBoundingRect(), self._plot_color)
            if width <= 1 or plot_height <= 0:
                return
            painter.setPen(self._grid_pen)
            if self._vertical_grid:
                for fraction in (0.0, 0.25, 0.5, 0.75, 1.0):
                    x = (width - 1) * fraction
                    painter.drawLine(QPointF(x, inset), QPointF(x, height - inset))
            for fraction in (0.0, 0.25, 0.5, 0.75):
                y = inset + plot_height * fraction
                painter.drawLine(QPointF(0, y), QPointF(width - 1, y))
            painter.setPen(self._axis_pen)
            painter.drawLine(QPointF(0, height - inset), QPointF(width - 1, height - inset))
            if not self._has_data:
                return
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(0, inset)
            painter.scale(width - 1, plot_height)
            if self._fill_color.alpha() > 0:
                area = QPainterPath(self._trace)
                area.lineTo(self._last.x(), 1.0)
                area.lineTo(self._first.x(), 1.0)
                area.closeSubpath()
                top, bottom = QColor(self._fill_color), QColor(self._fill_color)
                bottom.setAlpha(0)
                gradient = QLinearGradient(QPointF(0, 0), QPointF(0, 1))
                gradient.setColorAt(0, top)
                gradient.setColorAt(1, bottom)
                painter.fillPath(area, QBrush(gradient))
            painter.setPen(self._line_pen)
            # Cosmetic pens keep width in device units under plot scaling.
            painter.drawPath(self._trace)
            painter.drawPoint(self._first)
            if self._markers:
                painter.setPen(self._spike_halo_pen)
                painter.drawPoints(self._markers)
                painter.setPen(self._spike_pen)
                painter.drawPoints(self._markers)

    qmlRegisterType(FrameTimeChart, "PerfLens", 1, 0, "FrameTimeChart")


def _preload_qt_dlls() -> None:
    """Preload QML-side Qt DLLs so QLibrary can resolve QML plugins.

    Some Qt plugins under PySide6/qml link Qt DLLs that have no Python
    binding (e.g. Qt6QuickControls2Basic/Fusion styles, Dialogs impl).
    QLibrary loads plugins with a search path that does not cover the
    PySide6 directory, so those dependencies fail unless already resident
    in the process (measured 0.35 s for 52 DLLs on real hardware).
    Failures are ignored: an unused module simply stays unloaded.
    """

    import ctypes

    from PySide6 import __file__ as _pyside_init

    directory = os.path.dirname(os.path.abspath(_pyside_init))
    for name in sorted(os.listdir(directory)):
        if name.startswith(("Qt6Qml", "Qt6Quick")) and name.endswith(".dll"):
            try:
                ctypes.WinDLL(os.path.join(directory, name))
            except OSError:
                continue


_WINDOWS_ICON_HANDLES: dict[str, tuple[object, object]] = {}


def _apply_windows_native_icon(window: object) -> None:
    """Set WM_SETICON explicitly for the Windows taskbar button.

    The Windows taskbar can keep showing pythonw.exe's icon even when the
    QWindow icon/titlebar icon is set (and when the process is a venv
    redirector spawning the base pythonw child). Loading the .ico and sending
    WM_SETICON from inside this process covers that case.
    """

    if sys.platform != "win32":
        return
    try:
        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.platformName() in {"offscreen", "minimal"}:
            return
        hwnd = int(window.winId())
        if not hwnd:
            return
        icon_path = QML_DIR.parent / "assets" / "perflens.ico"
        if not icon_path.is_file():
            return
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.LoadImageW.argtypes = [
            wintypes.HINSTANCE,
            wintypes.LPCWSTR,
            wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.SendMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.SendMessageW.restype = ctypes.c_void_p
        key = str(icon_path)
        handles = _WINDOWS_ICON_HANDLES.get(key)
        if handles is None:
            big = user32.LoadImageW(None, key, 1, 256, 256, 0x10)
            small = user32.LoadImageW(None, key, 1, 32, 32, 0x10)
            handles = (big, small)
            _WINDOWS_ICON_HANDLES[key] = handles
        big, small = handles
        if big:
            user32.SendMessageW(hwnd, 0x80, 1, big)
        if small:
            user32.SendMessageW(hwnd, 0x80, 0, small)
    except (AttributeError, OSError, TypeError, ValueError):
        pass


def _apply_window_icon(engine: object) -> None:
    """Apply the PerfLens icon to the actual top-level QML windows.

    QGuiApplication.setWindowIcon() alone was not enough on Windows taskbars:
    the taskbar button kept showing pythonw.exe's Python icon. Setting the
    QWindow icon explicitly makes the branded mark show for every window.
    """

    try:
        icon = _window_icon()
    except (AttributeError, OSError, RuntimeError, TypeError):
        return
    try:
        roots = engine.rootObjects()
    except AttributeError:
        return
    for root in roots:
        try:
            root.setIcon(icon)
        except (AttributeError, TypeError):
            continue
        _apply_windows_native_icon(root)


def _configure_qml_theme(colors: dict[str, str]) -> None:
    from PySide6.QtGui import QColor, QGuiApplication, QPalette
    from PySide6.QtQuickControls2 import QQuickStyle

    # Basic consumes the QML palette, including the FileDialog sidebar text
    # that Fusion leaves black in Qt 6.10.
    if QQuickStyle.name() != "Basic":
        QQuickStyle.setStyle("Basic")
    palette = QPalette()
    role = QPalette.ColorRole
    roles = {
        role.Window: "window",
        role.WindowText: "text",
        role.Base: "base",
        role.AlternateBase: "alternateBase",
        role.Text: "text",
        role.Button: "button",
        role.ButtonText: "text",
        role.PlaceholderText: "muted",
        role.Highlight: "selection",
        role.HighlightedText: "selectionText",
        role.Accent: "accent",
        role.Light: "mid",
        role.Midlight: "midlight",
        role.Mid: "mid",
        role.Dark: "dark",
        role.Shadow: "shadow",
    }
    for color_role, token in roles.items():
        palette.setColor(color_role, QColor(colors[token]))
    disabled = QPalette.ColorGroup.Disabled
    for text_role in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(disabled, text_role, QColor(colors["muted"]))
    palette.setColor(disabled, role.Button, QColor(colors["paletteDisabledButton"]))
    QGuiApplication.setPalette(palette)

    font = QGuiApplication.font()
    if sys.platform == "win32":
        font.setFamily("Yu Gothic UI")
    font.setPixelSize(14)
    QGuiApplication.setFont(font)


def _pocket_controls(engine, games, results, settings, history):
    """Optional pocket-only controls outside the shared shell bridge contract."""

    from PySide6.QtCore import QObject, Property, QUrl, Signal, Slot

    class PocketControls(QObject):
        candidatesChanged = Signal()
        saveChanged = Signal()
        preferencesChanged = Signal()
        historyChanged = Signal()

        candidateState = Property(str, lambda self: games.state, notify=candidatesChanged)
        promptState = Property(str, lambda self: results.promptState, notify=saveChanged)
        savingRun = Property(bool, lambda self: results.savingRun, notify=saveChanged)
        saveNote = Property(str, lambda self: results.saveNote, notify=saveChanged)
        settingsError = Property(str, lambda self: settings.saveError, notify=preferencesChanged)
        historyMessage = Property(str, lambda self: history.statusMessage, notify=historyChanged)
        storagePath = Property(str, lambda self: settings.storagePath, constant=True)
        stopHotkeyLabel = Property(str, lambda self: settings.stopHotkeyLabel, constant=True)

        @Slot(str)
        def filterCandidates(self, query: str) -> None:
            games.filterCandidates(query)

        @Slot(QUrl)
        def saveAiPrompt(self, url: QUrl) -> None:
            results.saveAiPrompt(url)

        @Slot(result="QVariantMap")
        def chartSnapshot(self):
            return results.chartSnapshot()

    controls = PocketControls(engine)
    games.stateChanged.connect(controls.candidatesChanged)
    results.changed.connect(controls.saveChanged)
    results.promptStateChanged.connect(controls.saveChanged)
    settings.changed.connect(controls.preferencesChanged)
    history.stateChanged.connect(controls.historyChanged)
    return controls


def _create_engine(
    bridge: PerfLensBridge,
    results: ResultsBridge,
    games: GamesBridge,
    *,
    pocket: bool = False,
    capture: CaptureBridge | None = None,
    history: HistoryBridge | None = None,
    shell: str | None = None,
    settings: object | None = None,
) -> QQmlApplicationEngine:
    from PySide6.QtQml import QQmlApplicationEngine

    from .qml_capture import CaptureBridge
    from .qml_history import HistoryBridge
    from .qml_settings import SettingsBridge

    if sys.platform == "win32":
        _preload_qt_dlls()
    if pocket:
        colors = dict(POCKET_COLORS)
    else:
        colors = _theme_colors(os.environ.get("PERFLENS_QML_THEME", ""))
    _configure_qml_theme(colors)

    entry = shell or ("PerfLens.qml" if pocket else "main.qml")
    if entry != "PerfLens.qml":
        _register_chart()
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("bridge", bridge.qobject)
    engine.rootContext().setContextProperty("results", results.qobject)
    engine.rootContext().setContextProperty("games", games.qobject)
    # Context properties do not take ownership. Embedded shells can omit
    # these bridges, so parent their default QObjects to the engine.
    if settings is None:
        settings = SettingsBridge()
        settings.qobject.setParent(engine)
    if capture is None:
        capture = CaptureBridge(lambda: games.selected_identity, results, settings=settings)
        capture.qobject.setParent(engine)
    if history is None:
        history = HistoryBridge(results)
        history.qobject.setParent(engine)
    engine.rootContext().setContextProperty("capture", capture.qobject)
    engine.rootContext().setContextProperty("history", history.qobject)
    engine.rootContext().setContextProperty("settings", settings.qobject)
    engine.rootContext().setContextProperty("uiColors", colors)
    # Visual-only opt-out: no change to page switching or chart input timing.
    initial: dict[str, object] = {"animationsEnabled": os.environ.get("PERFLENS_REDUCED_MOTION") != "1"}
    if entry == "PerfLens.qml":
        initial["pocketControls"] = _pocket_controls(
            engine, games.qobject, results.qobject, settings.qobject, history.qobject
        )
    engine.setInitialProperties(initial)
    engine.load(_qml_url(entry))
    _apply_window_icon(engine)
    _install_windows_title_bar(engine, settings, colors)
    return engine


def _hex_colorref(value: object) -> int | None:
    """Convert ``#RRGGBB`` to a Windows COLORREF (0x00BBGGRR)."""

    if not isinstance(value, str):
        return None
    text = value.strip().lstrip("#")
    if len(text) != 6:
        return None
    try:
        red = int(text[0:2], 16)
        green = int(text[2:4], 16)
        blue = int(text[4:6], 16)
    except ValueError:
        return None
    return red | (green << 8) | (blue << 16)


def _is_dark_color(value: object) -> bool:
    if not isinstance(value, str):
        return True
    text = value.strip().lstrip("#")
    if len(text) != 6:
        return True
    try:
        red = int(text[0:2], 16)
        green = int(text[2:4], 16)
        blue = int(text[4:6], 16)
    except ValueError:
        return True
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue < 128


def _apply_windows_title_bar(window: object, colors: dict[str, str]) -> bool:
    """Match the Windows native title bar to the QML theme.

    The QML shell already draws its own top bar; on Windows the native caption
    above it stays white unless DWM dark mode and caption colours are applied.
    Failures are ignored on older Windows builds or unusual window handles.
    """

    if sys.platform != "win32":
        return False
    try:
        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.platformName() in {"offscreen", "minimal"}:
            return False
        hwnd = int(window.winId())
        if not hwnd:
            return False
        import ctypes
        from ctypes import wintypes

        dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
        dwmapi.DwmSetWindowAttribute.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

        def set_attribute(attribute: int, value: object) -> None:
            dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
            )

        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (Windows 10 2004+ / 11).
        dark = wintypes.BOOL(1 if _is_dark_color(colors.get("bg")) else 0)
        set_attribute(20, dark)
        # DWMWA_BORDER_COLOR = 34, CAPTION_COLOR = 35, TEXT_COLOR = 36.
        for attribute, key in ((34, "border"), (35, "bg"), (36, "text")):
            colorref = _hex_colorref(colors.get(key))
            if colorref is not None:
                set_attribute(attribute, wintypes.DWORD(colorref))
        return True
    except (AttributeError, OSError, TypeError, ValueError, RuntimeError):
        return False


def _install_windows_title_bar(engine: object, settings: object, fallback: dict[str, str]) -> None:
    if sys.platform != "win32":
        return
    try:
        from PySide6.QtCore import QTimer
    except ImportError:
        return

    def sync(*_args: object) -> None:
        roots = engine.rootObjects()
        if not roots:
            return
        _apply_window_icon(engine)
        colors = fallback
        try:
            live = settings.qobject.property("colors")
            if isinstance(live, dict):
                colors = live
        except (AttributeError, TypeError):
            pass
        _apply_windows_title_bar(roots[0], colors)

    sync()
    QTimer.singleShot(0, sync)
    QTimer.singleShot(150, sync)
    try:
        settings.qobject.colorsChanged.connect(sync)
    except (AttributeError, TypeError):
        pass
    try:
        roots = engine.rootObjects()
        if roots:
            # Fullscreen/maximize transitions can recreate or restyle the
            # native frame. Re-apply the DWM caption colours whenever the
            # visibility state changes so the white caption never returns.
            roots[0].visibilityChanged.connect(sync)
    except (AttributeError, TypeError, RuntimeError):
        pass


def _is_windows_elevated() -> bool:
    """Return whether the current process is running with Windows admin rights."""

    if sys.platform != "win32":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def _relaunch_elevated() -> bool:
    """Relaunch the current command through UAC, preserving source paths/args.

    The frozen launcher already carries a requireAdministrator manifest; this
    helper covers source runs (`python -m perflens gui`) and the explicit
    restart button when UAC was previously declined. Set
    ``PERFLENS_NO_ELEVATE=1`` to opt out for diagnostics.
    """

    if sys.platform != "win32":
        return False
    if _is_windows_elevated():
        return False
    try:
        import ctypes
        import subprocess
        from ctypes import wintypes

        if getattr(sys, "frozen", False):
            executable = sys.executable
            parameters = subprocess.list2cmdline(sys.argv[1:])
        else:
            executable = sys.executable
            paths = [os.getcwd() if entry == "" else entry for entry in sys.path]
            bootstrap = (
                "import sys; "
                f"sys.path[:0] = {paths!r}; "
                "from perflens.cli import main; "
                f"raise SystemExit(main({sys.argv[1:]!r}))"
            )
            parameters = subprocess.list2cmdline(["-c", bootstrap])
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        shell32.ShellExecuteW.argtypes = [
            wintypes.HWND,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            ctypes.c_int,
        ]
        shell32.ShellExecuteW.restype = ctypes.c_void_p
        result = shell32.ShellExecuteW(
            None, "runas", executable, parameters or None, os.getcwd(), 1
        )
        return result is not None and int(result) > 32
    except (AttributeError, OSError, TypeError, ValueError):
        return False


def _set_windows_app_id(pocket: bool = False) -> None:
    """Give the taskbar our own identity instead of python.exe's.

    Windows groups taskbar buttons by AppUserModelID; a plain Python launch
    otherwise keeps the interpreter's ID and icon. No-op off Windows.
    """

    if sys.platform != "win32":
        return
    try:
        import ctypes

        suffix = ".pocket" if pocket else ".qml"
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "parumezatizu.PerfLens" + suffix
        )
    except OSError:
        pass


def run_qml_gui(*, pocket: bool = False, shell: str | None = None) -> int:
    """Start the independent QML desktop UI and return its exit code."""

    if (
        sys.platform == "win32"
        and os.environ.get("PERFLENS_NO_ELEVATE") != "1"
        and _relaunch_elevated()
    ):
        return 0
    _set_windows_app_id(pocket)
    from PySide6.QtGui import QGuiApplication

    from .qml_bridge import ResultsBridge
    from .qml_capture import CaptureBridge
    from .qml_games import GamesBridge
    from .qml_history import HistoryBridge
    from .edition import edition_label
    from .qml_settings import SettingsBridge

    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName(edition_label())
    app.setOrganizationName("parumezatizu")
    app.setWindowIcon(_window_icon())
    bridge, results = PerfLensBridge(), ResultsBridge()
    from .qml_hotkeys import StartHotkeyBridge

    settings = SettingsBridge()
    games = GamesBridge()
    capture = CaptureBridge(lambda: games.selected_identity, results, settings=settings)
    history = HistoryBridge(results)
    hotkeys = StartHotkeyBridge(games, capture, settings)
    engine = _create_engine(
        bridge,
        results,
        games,
        pocket=pocket,
        capture=capture,
        history=history,
        shell=shell,
        settings=settings,
    )
    engine.rootContext().setContextProperty("hotkeys", hotkeys.qobject)
    hotkeys.start()
    try:
        if not engine.rootObjects():
            print("QMLの読み込みに失敗しました", file=sys.stderr)
            return 1
        return app.exec()
    finally:
        try:
            hotkeys.shutdown()
        finally:
            capture.shutdown()
            # A start finishing after the event loop exits may still own a live
            # capture. Keep the bridge alive through the worker's cleanup.
            capture.wait_for_work(-1)
        history.wait_for_work()
        games.wait_for_scan()
        results.wait_for_load()
        del engine


if __name__ == "__main__":
    raise SystemExit(run_qml_gui())
