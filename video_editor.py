"""
F-Clipper (PySide6 + ffmpeg) - layers, media box and project manager, fully mouse driven.

Run from source:  pip install PySide6 imageio-ffmpeg numpy   then   python video_editor.py
Build the .exe:   double-click build_exe.bat (Windows)
"""
import dataclasses
import array
import ctypes
import hashlib
import json
import itertools
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass, field

try:
    # Optional PyO3 bridge. The package provides a Python fallback when the
    # compiled extension is not installed, so this never gates editor startup.
    from fclipper_engine import Engine as _FClipperEngine
    _ENGINE = _FClipperEngine()
except Exception:
    # Keep the editor launchable if this source is copied without the optional
    # bridge package. Media processing continues on the existing Python path.
    _ENGINE = None

try:
    import numpy as np          # live color preview; exporting does not need it
except ImportError:
    np = None

from PySide6.QtCore import (QEasingCurve, QEvent, QMimeData, QObject, QPoint, QPointF, QProcess, QPropertyAnimation, QRectF, QSize, QSizeF,
                            QStandardPaths, Qt, QTimer, QUrl, Signal)
from PySide6.QtGui import (QAction, QActionGroup, QBrush, QColor, QDesktopServices, QIcon, QImage, QKeySequence,
                           QCursor, QFont, QFontMetricsF, QMovie, QTransform, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
                           QShortcut)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox,
                               QDialog, QDialogButtonBox, QFileDialog, QFontComboBox, QFormLayout, QFrame,
                               QGraphicsEffect, QGraphicsItem, QGraphicsPixmapItem, QGraphicsRectItem,
                               QGraphicsBlurEffect, QGraphicsScene, QGraphicsView, QGridLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel,
                               QListView, QListWidget, QListWidgetItem, QMainWindow,
                               QMessageBox, QProgressBar, QPushButton, QScrollArea, QSlider,
                               QMenu, QPlainTextEdit, QSizePolicy, QSpinBox, QDoubleSpinBox, QSplitter, QStackedWidget, QStyle, QTabBar, QTabWidget, QTableWidget, QTableWidgetItem, QHeaderView, QToolButton,
                               QVBoxLayout, QWidget, QWidgetAction, QMenuBar)

FPS = 30
APP_NAME = "F-Clipper"
MIME = "application/x-fclipper-media"
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif", ".tif", ".tiff"}
MEDIA_FILTER = ("Media files (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.wmv *.flv *.png *.jpg "
                "*.jpeg *.bmp *.webp *.gif *.mp3 *.wav *.m4a *.aac *.flac *.ogg);;All files (*)")
COLORS = {"video": "#706081", "image": "#815174", "audio": "#526f91", "text": "#8a4c4f",
          "filter": "#84674d", "effect": "#4c7570", "brush": "#b45b32", "custom": "#604568",
          "transition": "#a05e32"}
SYNTHETIC_KINDS = {"filter", "effect", "brush", "custom", "transition"}
LABEL_W, RULER_H, ROW_H = 84, 26, 46
AUDIO_ROW_H = 28
WAVEFORM_HZ = 50
MAX_LAYERS = 32

# The original stylesheet uses 43 distinct theme colors. Keep the same 43 slots
# in every palette; timeline media colors and user-selected colors remain content colors.
THEME_SURFACE_SLOTS = (
    "#040309", "#080610", "#090711", "#0a0812", "#0d0a17", "#100c19",
    "#100d1b", "#120e1d", "#151020", "#171122", "#1a1428", "#1d162b",
    "#1d172c", "#21192f", "#211a30", "#211a31", "#241a32", "#241b32",
    "#261c35", "#261d37", "#2a203f", "#2b203b",
)
THEME_LINE_SLOTS = (
    "#302440", "#30263f", "#392b50", "#3b2a4e", "#493b5e", "#4a365e",
    "#65537c", "#786394", "#806b9d",
)
THEME_TEXT_SLOTS = (
    "#a3afcc", "#aaa2bd", "#b5aec9", "#69637c", "#e8edff", "#edf1ff",
    "#f4f6ff", "#ffffff",
)
THEME_ACCENT_SLOTS = ("#d85a25", "#e66b32", "#f17a41", "#ffb28a")
THEME_COLOR_SLOTS = (THEME_SURFACE_SLOTS + THEME_LINE_SLOTS +
                     THEME_TEXT_SLOTS + THEME_ACCENT_SLOTS)


def _make_theme(surfaces, lines, texts, accents):
    values = tuple(surfaces) + tuple(lines) + tuple(texts) + tuple(accents)
    if len(values) != len(THEME_COLOR_SLOTS):
        raise ValueError("Every F-Clipper theme must define all 43 palette slots")
    return dict(zip(THEME_COLOR_SLOTS, values))


def _palette_gradient(start, end, count):
    a, b = QColor(start), QColor(end)
    return tuple(QColor(round(a.red() + (b.red() - a.red()) * i / max(1, count - 1)),
                        round(a.green() + (b.green() - a.green()) * i / max(1, count - 1)),
                        round(a.blue() + (b.blue() - a.blue()) * i / max(1, count - 1))).name()
                 for i in range(count))


THEME_PALETTES = {
    "fclipper": _make_theme(
        THEME_SURFACE_SLOTS, THEME_LINE_SLOTS, THEME_TEXT_SLOTS, THEME_ACCENT_SLOTS),
    "warm_light": _make_theme(
        ("#fffdf9", "#f8f4ec", "#fcfaf5", "#f2ede4", "#ede5d9", "#e6ddd1",
         "#f6f1e9", "#e9e0d5", "#fdfaf4", "#f0e8dc", "#e9dfd1", "#f4eee4",
         "#eee6db", "#e8ded1", "#ded3c3", "#e3d8c9", "#e6dccf", "#dbd0c1",
         "#d3c8ba", "#e0d6c9", "#d8cdbf", "#d0c5b7"),
        ("#c4b8aa", "#c1b5a7", "#b9ac9d", "#b5a897", "#ad9f8e", "#a99b8b",
         "#9f9181", "#958777", "#8c7e70"),
        ("#615b53", "#71685f", "#5d574f", "#8a8278", "#403a33", "#201d19",
         "#161616", "#ffffff"),
        ("#b94f20", "#a84016", "#84320d", "#e3a07c")),
    "cool_light": _make_theme(
        ("#fbfdff", "#f3f7fb", "#f8fafc", "#eef3f8", "#e7eef5", "#dfe8f1",
         "#f4f7fb", "#e6edf4", "#fcfdff", "#edf3f8", "#e4edf5", "#f0f5fa",
         "#eaf0f6", "#e4ebf3", "#d7e1ec", "#dce6ef", "#e0e9f1", "#d5e0eb",
         "#ccd8e5", "#d9e4ef", "#d3deea", "#cad6e3"),
        ("#bac7d5", "#b4c3d2", "#aab9c9", "#a1b1c2", "#96a8ba", "#8da0b3",
         "#8498ad", "#7c91a7", "#7389a0"),
        ("#5b6876", "#687687", "#576573", "#8792a0", "#3d4956", "#202832",
         "#141a20", "#ffffff"),
        ("#1769aa", "#125c9b", "#0b477d", "#82bde9")),
    "midnight_blue": _make_theme(
        ("#030711", "#070d1b", "#090f1e", "#0c1323", "#0d1628", "#101a2e",
         "#111b30", "#121e34", "#162139", "#18233d", "#1b2946", "#1a2844",
         "#1e2b49", "#22304e", "#232f4b", "#283652", "#2b3855", "#2e3c5a",
         "#303f5e", "#344362", "#394968", "#293753"),
        ("#3b4a67", "#3d4d6b", "#425171", "#47577a", "#4d5e82", "#52658b",
         "#5b6f95", "#6379a0", "#6b82a8"),
        ("#c2c2c2", "#bcbcbc", "#d0d0d0", "#898989", "#dfdfdf", "#f5f5f5",
         "#e9e9e9", "#ffffff"),
        ("#b94b17", "#943b0d", "#d66a2c", "#f0a374")),
    "deep_teal": _make_theme(
        ("#04100f", "#071614", "#091917", "#0c1e1b", "#0e211e", "#102522",
         "#112824", "#142c28", "#17312c", "#19342f", "#1c3933", "#1a3731",
         "#203d37", "#23423b", "#22403a", "#274740", "#2a4a43", "#2d4e47",
         "#31534b", "#34574f", "#395d54", "#294a43"),
        ("#3c5e56", "#41645c", "#456a61", "#4a7066", "#50776c", "#567d72",
         "#5c8478", "#638b7e", "#699184"),
        ("#c3c3c3", "#b8b8b8", "#d1d1d1", "#898989", "#dedede", "#f4f4f4",
         "#e9e9e9", "#ffffff"),
        ("#277b67", "#1d6555", "#43a38d", "#9bd8c5")),
    "rose_light": _make_theme(
        _palette_gradient("#fffafd", "#e3d5e0", 22),
        _palette_gradient("#d2becd", "#897183", 9),
        ("#615b53", "#71685f", "#5d574f", "#8a8278", "#403a33", "#201d19", "#161616", "#ffffff"),
        ("#a43d69", "#8c2e56", "#702344", "#dfa0bb")),
    "sage_light": _make_theme(
        _palette_gradient("#fbfff9", "#d6e2d4", 22),
        _palette_gradient("#bbcfba", "#718c72", 9),
        ("#5b6259", "#6b7369", "#565d54", "#838b80", "#3c433b", "#1e231d", "#141713", "#ffffff"),
        ("#3c805e", "#2e694b", "#20533a", "#91c9a8")),
    "graphite_dark": _make_theme(
        _palette_gradient("#191a20", "#08090d", 22),
        _palette_gradient("#30323c", "#626774", 9),
        ("#aeb3bf", "#b9bdc8", "#c5c9d2", "#767b87", "#e0e2e8", "#eff0f4", "#f7f7f9", "#ffffff"),
        ("#d15b32", "#bd4723", "#a63b1c", "#f29a72")),
    "violet_dark": _make_theme(
        _palette_gradient("#1c1630", "#090611", 22),
        _palette_gradient("#35264f", "#7656a3", 9),
        ("#c2c2c2", "#bcbcbc", "#d0d0d0", "#898989", "#dfdfdf", "#f5f5f5", "#e9e9e9", "#ffffff"),
        ("#bd5ae0", "#a544cd", "#8436aa", "#dda5f1")),
    "sunrise_light": _make_theme(
        _palette_gradient("#fffaf6", "#e8cbbb", 22),
        _palette_gradient("#dbb59d", "#9b6b54", 9),
        ("#63554f", "#75645b", "#66564f", "#97857c", "#40332c", "#241a15", "#17120f", "#ffffff"),
        ("#c45e32", "#a94c25", "#873819", "#efad88")),
    "ocean_light": _make_theme(
        _palette_gradient("#f5fcfc", "#c5dfe0", 22),
        _palette_gradient("#a9cdcf", "#5f9296", 9),
        ("#536264", "#617477", "#536466", "#809294", "#344547", "#1d292a", "#141c1d", "#ffffff"),
        ("#267c82", "#1e6970", "#15545a", "#9ad5d5")),
    "obsidian_dark": _make_theme(
        _palette_gradient("#17191e", "#07080b", 22),
        _palette_gradient("#30343d", "#737985", 9),
        ("#b9bec8", "#c5c9d1", "#d1d4da", "#858b96", "#e6e8ec", "#f4f5f7", "#fafafa", "#ffffff"),
        ("#b9bfc9", "#969daa", "#757d8b", "#dfe2e8")),
    "burgundy_dark": _make_theme(
        _palette_gradient("#211018", "#0a060a", 22),
        _palette_gradient("#44232f", "#895268", 9),
        ("#cbbbc1", "#d2c4c9", "#dfd3d7", "#96818a", "#eee8eb", "#f8f4f6", "#fcfafb", "#ffffff"),
        ("#c34a71", "#a83a5f", "#852b49", "#e39bb4")),
}
THEME_NAMES = {
    "fclipper": "F-Clipper (Default)",
    "warm_light": "Warm Paper (Light)",
    "cool_light": "Cool Mist (Light)",
    "midnight_blue": "Midnight Blue (Dark)",
    "deep_teal": "Deep Teal (Dark)",
    "rose_light": "Rose Quartz (Light)",
    "sage_light": "Sage Garden (Light)",
    "graphite_dark": "Graphite (Dark)",
    "violet_dark": "Violet Night (Dark)",
    "sunrise_light": "Sunrise (Light)",
    "ocean_light": "Ocean Glass (Light)",
    "obsidian_dark": "Obsidian (Dark)",
    "burgundy_dark": "Burgundy Night (Dark)",
}
THEME_LIGHT_IDS = {"warm_light", "cool_light", "rose_light", "sage_light",
                   "sunrise_light", "ocean_light"}
THEME_EXTRA_ALIASES = {
    "#0c0914": "#090711", "#100c1b": "#100c19", "#11101a": "#080610",
    "#222222": "#040309",
    "#171123": "#100d1b", "#191326": "#0d0a17", "#1c1528": "#1d162b",
    "#5a4b70": "#302440",
    "#322944": "#302440", "#716684": "#65537c",
    "#98a6c7": "#a3afcc", "#8190b5": "#a3afcc", "#8290b4": "#a3afcc",
    "#9ba8c9": "#a3afcc", "#9ba9ca": "#a3afcc", "#cbd5ee": "#b5aec9",
    "#8794b4": "#aaa2bd", "#6f7c9a": "#69637c", "#e6ebff": "#e8edff",
    "#f5f6ff": "#f4f6ff", "#f4f1fb": "#edf1ff", "#f5f3ff": "#edf1ff",
    "#f7f4ff": "#edf1ff", "#fff0e6": "#edf1ff", "#fff1e7": "#edf1ff",
    "#ff7a32": "#e66b32", "#ff873b": "#f17a41", "#ff9a52": "#f17a41",
    "#ffae69": "#ffb28a", "#ffe08a": "#ffb28a", "#ffd0ad": "#ffb28a",
    "#cb8052": "#f17a41", "#ff782e": "#e66b32",
}


def theme_settings_path():
    root = QStandardPaths.writableLocation(QStandardPaths.GenericConfigLocation)
    if not root:
        root = os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(root, APP_NAME, "settings.json")


def load_theme_id():
    try:
        with open(theme_settings_path(), "r", encoding="utf-8") as stream:
            theme_id = json.load(stream).get("theme", "fclipper")
        return theme_id if theme_id in THEME_PALETTES else "fclipper"
    except (OSError, ValueError, TypeError, AttributeError):
        return "fclipper"


ACTIVE_THEME_ID = load_theme_id()
ACTIVE_THEME_MAP = THEME_PALETTES[ACTIVE_THEME_ID]
ACTIVE_THEME_IS_LIGHT = ACTIVE_THEME_ID in THEME_LIGHT_IDS


def theme_color(value):
    """Return the active palette equivalent of a current F-Clipper theme color."""
    if ACTIVE_THEME_ID == "fclipper":
        return value
    raw = str(value).lower()
    canonical = THEME_EXTRA_ALIASES.get(raw, raw)
    return ACTIVE_THEME_MAP.get(canonical, value)


def theme_contrast_text():
    return "#111111" if ACTIVE_THEME_IS_LIGHT else "#ffffff"


def theme_css(style):
    """Recolor a stylesheet without changing media-specific or user-picked colors."""
    if ACTIVE_THEME_ID == "fclipper":
        return style
    mapping = dict(ACTIVE_THEME_MAP)
    mapping.update({key: theme_color(key) for key in THEME_EXTRA_ALIASES})
    pattern = re.compile("|".join(re.escape(color) for color in sorted(mapping, key=len, reverse=True)),
                         re.IGNORECASE)
    return pattern.sub(lambda match: mapping.get(match.group(0).lower(), match.group(0)), style)


def apply_theme_to_widget_styles(root):
    """Apply the selected palette to local stylesheets set during widget construction."""
    for widget in root.findChildren(QWidget):
        style = widget.styleSheet()
        if style:
            widget.setStyleSheet(theme_css(style))


def save_theme_id(theme_id):
    path = theme_settings_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, "r", encoding="utf-8") as stream:
            settings = json.load(stream)
    except (OSError, ValueError, TypeError):
        settings = {}
    if not isinstance(settings, dict):
        settings = {}
    settings["theme"] = theme_id
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as stream:
        json.dump(settings, stream, indent=2)
    os.replace(temporary, path)


def load_notification_preferences():
    try:
        with open(theme_settings_path(), "r", encoding="utf-8") as stream:
            settings = json.load(stream)
        if not isinstance(settings, dict):
            settings = {}
        enabled = bool(settings.get("notification_sound_enabled", True))
        volume = float(settings.get("notification_sound_volume", 0.65))
        if not math.isfinite(volume):
            volume = 0.65
        return enabled, min(1.0, max(0.0, volume))
    except (OSError, ValueError, TypeError, AttributeError):
        return True, 0.65


def save_notification_preferences(enabled, volume):
    path = theme_settings_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, "r", encoding="utf-8") as stream:
            settings = json.load(stream)
    except (OSError, ValueError, TypeError):
        settings = {}
    if not isinstance(settings, dict):
        settings = {}
    settings["notification_sound_enabled"] = bool(enabled)
    settings["notification_sound_volume"] = min(1.0, max(0.0, float(volume)))
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as stream:
        json.dump(settings, stream, indent=2)
    os.replace(temporary, path)


CURSOR_STYLES = {
    "orange": "F-Clipper pointer",
    "crosshair": "Crosshair",
    "hand": "Hand",
    "eyedropper": "Eyedropper",
}


def load_cursor_style():
    try:
        with open(theme_settings_path(), "r", encoding="utf-8") as stream:
            style = json.load(stream).get("cursor_style", "orange")
        return style if style in CURSOR_STYLES else "orange"
    except (OSError, ValueError, TypeError, AttributeError):
        return "orange"


def save_cursor_style(style):
    path = theme_settings_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, "r", encoding="utf-8") as stream:
            settings = json.load(stream)
    except (OSError, ValueError, TypeError):
        settings = {}
    if not isinstance(settings, dict):
        settings = {}
    settings["cursor_style"] = style if style in CURSOR_STYLES else "orange"
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as stream:
        json.dump(settings, stream, indent=2)
    os.replace(temporary, path)


ACTIVE_CURSOR_STYLE = load_cursor_style()
TEMPORARY_CURSOR_STYLE = None
_CURSOR_OVERRIDE_ACTIVE = False
_CURSOR_CACHE = {}


def _cursor_for_style(style):
    aliases = {"system": "orange", "arrow": "orange", "resize_h": "resize_h",
               "resize_v": "resize_v", "resize_diag1": "resize_diag1",
               "resize_diag2": "resize_diag2", "move": "move", "text": "text",
               "wait": "wait"}
    style = aliases.get(style, style)
    if style not in {"orange", "crosshair", "hand", "eyedropper", "resize_h", "resize_v",
                     "resize_diag1", "resize_diag2", "move", "text", "wait"}:
        style = "orange"
    cache_key = (style, ACTIVE_THEME_ID)
    if cache_key in _CURSOR_CACHE:
        return _CURSOR_CACHE[cache_key]
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    dark = QColor("#171122")
    accent = QColor(theme_color("#f17a41"))
    if style == "orange":
        path = QPainterPath(QPointF(3, 2))
        path.lineTo(4, 27)
        path.lineTo(10, 21)
        path.lineTo(15, 30)
        path.lineTo(19, 28)
        path.lineTo(14, 19)
        path.lineTo(23, 18)
        path.closeSubpath()
        painter.setPen(QPen(dark, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(accent)
        painter.drawPath(path)
        hotspot = QPoint(3, 2)
    elif style == "eyedropper":
        painter.setPen(QPen(dark, 6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawLine(8, 25, 22, 11)
        painter.setPen(QPen(accent, 3.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawLine(8, 25, 22, 11)
        painter.setPen(QPen(dark, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(QColor("#ffffff"))
        painter.drawRoundedRect(QRectF(16, 5, 10, 8), 2, 2)
        painter.drawLine(7, 26, 3, 30)
        hotspot = QPoint(3, 30)
    elif style == "crosshair":
        painter.setPen(QPen(dark, 5, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(16, 2, 16, 30)
        painter.drawLine(2, 16, 30, 16)
        painter.setPen(QPen(accent, 2.3, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(16, 2, 16, 30)
        painter.drawLine(2, 16, 30, 16)
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(QRectF(13.5, 13.5, 5, 5))
        hotspot = QPoint(16, 16)
    elif style == "hand":
        hand = QPainterPath(QPointF(10, 28))
        hand.lineTo(8, 21)
        hand.cubicTo(7, 17, 12, 15, 14, 19)
        hand.lineTo(14, 8)
        hand.cubicTo(14, 3, 20, 3, 20, 8)
        hand.lineTo(20, 16)
        hand.cubicTo(22, 12, 27, 14, 26, 18)
        hand.cubicTo(30, 16, 32, 20, 30, 24)
        hand.lineTo(27, 29)
        hand.cubicTo(25, 32, 22, 32, 18, 31)
        hand.closeSubpath()
        painter.setPen(QPen(dark, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(accent)
        painter.drawPath(hand)
        hotspot = QPoint(15, 8)
    else:
        painter.setPen(QPen(dark, 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        if style in ("resize_h", "resize_v", "resize_diag1", "resize_diag2", "move"):
            directions = {
                "resize_h": ((4, 16, 28, 16),),
                "resize_v": ((16, 4, 16, 28),),
                "resize_diag1": ((5, 5, 27, 27),),
                "resize_diag2": ((27, 5, 5, 27),),
                "move": ((16, 3, 16, 29), (3, 16, 29, 16)),
            }[style]
            for x1, y1, x2, y2 in directions:
                painter.drawLine(x1, y1, x2, y2)
            painter.setPen(QPen(accent, 2.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            for x1, y1, x2, y2 in directions:
                painter.drawLine(x1, y1, x2, y2)
                dx, dy = x2 - x1, y2 - y1
                length = max(1.0, math.hypot(dx, dy))
                ux, uy = dx / length, dy / length
                for ex, ey, sign in ((x1, y1, 1), (x2, y2, -1)):
                    bx, by = ex + sign * ux * 5, ey + sign * uy * 5
                    px, py = -uy * 3, ux * 3
                    painter.drawLine(QPointF(ex, ey), QPointF(bx + px, by + py))
                    painter.drawLine(QPointF(ex, ey), QPointF(bx - px, by - py))
            if style == "move":
                painter.setBrush(accent)
                for points in (((16, 1), (12, 8), (20, 8)), ((16, 31), (12, 24), (20, 24)),
                               ((1, 16), (8, 12), (8, 20)), ((31, 16), (24, 12), (24, 20))):
                    painter.drawPolygon(QPolygonF([QPointF(*point) for point in points]))
            hotspot = QPoint(16, 16)
        elif style == "text":
            painter.drawLine(9, 6, 23, 6)
            painter.drawLine(16, 6, 16, 27)
            painter.drawLine(9, 27, 23, 27)
            painter.setPen(QPen(accent, 2.2, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(9, 6, 23, 6)
            painter.drawLine(16, 6, 16, 27)
            painter.drawLine(9, 27, 23, 27)
            hotspot = QPoint(16, 16)
        else:  # custom wait cursor
            painter.setPen(QPen(accent, 3, Qt.SolidLine, Qt.RoundCap))
            for x, y in ((16, 3), (25, 7), (29, 16), (25, 25),
                         (16, 29), (7, 25), (3, 16), (7, 7)):
                painter.drawLine(QPointF(x, y), QPointF(16 + (x - 16) * 0.72,
                                                        16 + (y - 16) * 0.72))
            hotspot = QPoint(16, 16)
    painter.end()
    cursor = QCursor(pixmap, hotspot.x(), hotspot.y())
    _CURSOR_CACHE[cache_key] = cursor
    return cursor


def _refresh_cursor_override():
    global _CURSOR_OVERRIDE_ACTIVE
    if QApplication.instance() is None:
        return
    style = TEMPORARY_CURSOR_STYLE or ACTIVE_CURSOR_STYLE
    cursor = _cursor_for_style(style)
    if _CURSOR_OVERRIDE_ACTIVE:
        QApplication.changeOverrideCursor(cursor)
    else:
        QApplication.setOverrideCursor(cursor)
        _CURSOR_OVERRIDE_ACTIVE = True


def set_temporary_cursor(style=None):
    global TEMPORARY_CURSOR_STYLE
    TEMPORARY_CURSOR_STYLE = style
    _refresh_cursor_override()


def set_active_cursor_style(style):
    global ACTIVE_CURSOR_STYLE
    ACTIVE_CURSOR_STYLE = style if style in CURSOR_STYLES else "orange"
    _refresh_cursor_override()


APP_STYLE_BASE = """
QMainWindow, QWidget {
    background: #080610;
    color: #edf1ff;
    font-family: "Segoe UI";
    font-size: 9pt;
}
QMenuBar {
    background: #100d1b;
    color: #e8edff;
    border-bottom: 1px solid #211a31;
    padding: 3px 8px;
}
QMenuBar::item { background: transparent; padding: 7px 12px; border-radius: 5px; }
QMenuBar::item:selected { background: #1d172c; }
QMenu {
    background: #100d1b; color: #edf1ff;
    border: 1px solid #302440; padding: 5px;
}
QMenu::item { padding: 7px 28px 7px 12px; border-radius: 4px; }
QMenu::item:selected { background: #261d37; }
QLabel { color: #edf1ff; }
QLabel[muted="true"] { color: #a3afcc; }
QFrame#navRail { background: #0d0a17; border-right: 1px solid #241b32; }
QWidget#mediaPanel { background: #0a0812; border: 1px solid #241b32; border-radius: 8px; }
QWidget#mediaIntensityPanel { background: #100d1b; border-top: 1px solid #302440; }
QWidget#inspectorPanel { background: #0a0812; border-left: 1px solid #241b32; }
QWidget#projectBrandPanel, QWidget#projectListPanel { background: #0d0a17; border: 1px solid #241b32; border-radius: 12px; }
QPushButton, QToolButton {
    background: #151020; color: #edf1ff;
    border: 1px solid #2b203b; border-radius: 7px;
    padding: 7px 11px; min-height: 18px;
}
QPushButton:hover, QToolButton:hover { background: #21192f; border-color: #4a365e; }
QPushButton:pressed, QToolButton:pressed { background: #100c19; }
QToolButton#previewCard {
    background: #100d1b; color: #edf1ff; border: 1px solid #302440;
    border-radius: 8px; padding: 5px; text-align: center;
}
QToolButton#previewCard:hover { background: #1d172c; border-color: #e66b32; }
QPushButton:checked, QToolButton:checked {
    background: #d85a25; color: white; border-color: #f17a41;
}
QPushButton:disabled, QToolButton:disabled { color: #69637c; border-color: #211a30; }
QPushButton#transformTool, QPushButton#transformTool:disabled { color: #ffffff; }
QToolButton#transformHeading, QToolButton#transformHeading:disabled { color: #ffffff; }
QPushButton#primaryAction {
    background: #d85a25; color: white; border: 1px solid #f17a41;
    font-weight: 600; padding: 8px 15px;
}
QPushButton#primaryAction:hover { background: #e66b32; }
QPushButton#navButton {
    text-align: left; background: transparent; border: 1px solid transparent;
    padding: 9px 10px; min-height: 26px; color: #aaa2bd;
}
QPushButton#navButton:hover { background: #171122; color: #f4f6ff; }
QPushButton#navButton:checked {
    background: #1a1428; border-color: #3b2a4e; color: #f17a41;
}
QListWidget, QPlainTextEdit {
    background: #090711; color: #edf1ff;
    border: 1px solid #241a32; border-radius: 8px;
    selection-background-color: #2a203f;
}
QListWidget::item { padding: 6px; border-radius: 5px; }
QListWidget::item:hover { background: #151020; }
QListWidget::item:selected { background: #1d162b; border: 1px solid #d85a25; }
QGraphicsView { background: #040309; border: 1px solid #241a32; border-radius: 8px; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical, QScrollBar:horizontal {
    background: #100d1b; border: 1px solid #241b32; border-radius: 7px; margin: 3px;
}
QScrollBar:vertical { width: 15px; }
QScrollBar:horizontal { height: 15px; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #493b5e; border: 1px solid #65537c; border-radius: 6px; min-height: 30px; min-width: 30px;
}
QScrollBar::handle:hover { background: #65537c; border-color: #806b9d; }
QScrollBar::handle:pressed { background: #786394; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; border: none; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QTabBar { background: #100d1b; border: 1px solid #261c35; border-radius: 8px; }
QTabBar::tab {
    background: transparent; color: #b5aec9; padding: 9px 10px;
    min-width: 45px; border: none; border-radius: 6px; font-weight: 600;
}
QTabBar::tab:selected { background: #d85a25; color: white; }
QTabBar::tab:hover:!selected { background: #21192f; color: white; }
QSpinBox, QComboBox {
    background: #100d1b; color: #edf1ff;
    border: 1px solid #2b203b; border-radius: 6px; padding: 5px 8px;
    selection-background-color: #392b50;
}
QComboBox QAbstractItemView { background: #100d1b; color: #edf1ff; selection-background-color: #302440; }
QSlider::groove:horizontal { height: 5px; background: #30263f; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #d85a25; border-radius: 2px; }
QSlider::handle:horizontal {
    background: #e66b32; border: 1px solid #ffb28a; width: 13px;
    margin: -5px 0; border-radius: 7px;
}
QProgressBar {
    background: #100d1b; border: 1px solid #261c35; border-radius: 6px;
    color: #edf1ff; text-align: center; min-height: 16px;
}
QProgressBar::chunk { background: #d85a25; border-radius: 5px; }
QSplitter::handle { background: #120e1d; }
QSplitter::handle:hover { background: #d85a25; }
"""
APP_STYLE = theme_css(APP_STYLE_BASE)


def apply_native_titlebar(widget):
    """Ask Windows to use the active theme's title bar colors where supported."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(widget.winId())
        dwm = ctypes.windll.dwmapi
        dark = ctypes.c_int(0 if ACTIVE_THEME_IS_LIGHT else 1)
        # Windows 11 uses attribute 20; older supported builds use 19.
        for attribute in (20, 19):
            if dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(dark), ctypes.sizeof(dark)) == 0:
                break
        def colorref(value):
            color = QColor(theme_color(value))
            return ctypes.c_uint(color.red() | (color.green() << 8) | (color.blue() << 16))
        for attribute, value in ((35, colorref("#0d0a17")), (36, colorref("#edf1ff")),
                                 (34, colorref("#241b32"))):
            dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


class NotificationSoundController(QObject):
    """Play toast notifications and theme Qt message dialogs."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.enabled, self.volume = load_notification_preferences()
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        self.output.setVolume(self.volume)
        path = asset_path(os.path.join("assets", "FClipper_Notification.mp3"))
        if os.path.isfile(path):
            self.player.setSource(QUrl.fromLocalFile(path))
        self._last_play = 0.0
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(350)
        self.save_timer.timeout.connect(self.save_preferences)
        app.installEventFilter(self)
        app.aboutToQuit.connect(self.save_preferences)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Show and isinstance(watched, QDialog):
            # QMessageBox/QInputDialog convenience functions create dialogs without
            # going through our custom dialog constructors. Set their title bars
            # after Qt has created the native window handle.
            apply_native_titlebar(watched)
        return False

    def play(self):
        if not self.enabled or self.volume <= 0:
            return
        now = time.monotonic()
        if now - self._last_play < 0.2:
            return
        self._last_play = now
        self.output.setVolume(self.volume)
        self.player.stop()
        self.player.setPosition(0)
        self.player.play()

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)
        if not self.enabled:
            self.player.stop()
        self.save_preferences()

    def set_volume(self, value):
        self.volume = min(1.0, max(0.0, float(value)))
        self.output.setVolume(self.volume)
        self.save_timer.start()

    def save_preferences(self):
        self.save_timer.stop()
        try:
            save_notification_preferences(self.enabled, self.volume)
        except OSError:
            pass


NOTIFICATION_SOUND_CONTROLLER = None


def play_notification_sound():
    controller = NOTIFICATION_SOUND_CONTROLLER
    if controller is not None:
        controller.play()


CANVAS_AUTO = "Auto (match the first video)"
# Canvas menu entries: (name, (width, height)). Sizes are the usual export sizes for each use.
CANVAS_STANDARD = [
    ("16:9  Widescreen", (1920, 1080)), ("16:9  HD 720p", (1280, 720)),
    ("9:16  Vertical", (1080, 1920)), ("1:1  Square", (1080, 1080)),
    ("4:3  Classic", (1440, 1080)), ("3:4  Portrait", (1080, 1440)),
    ("4:5  Tall", (1080, 1350)), ("3:2  Photo", (1620, 1080)),
    ("2:3  Photo portrait", (1080, 1620)), ("21:9  Cinematic", (2520, 1080))]
CANVAS_SOCIAL = [
    ("YouTube video  (16:9)", (1920, 1080)), ("YouTube Shorts  (9:16)", (1080, 1920)),
    ("TikTok  (9:16)", (1080, 1920)), ("Instagram Reel / Story  (9:16)", (1080, 1920)),
    ("Instagram Post  (1:1)", (1080, 1080)), ("Instagram Portrait Post  (4:5)", (1080, 1350)),
    ("Instagram Landscape Post  (1.91:1)", (1080, 566)), ("Facebook Feed  (4:5)", (1080, 1350)),
    ("Facebook Story  (9:16)", (1080, 1920)), ("X / Twitter Video  (16:9)", (1920, 1080)),
    ("LinkedIn Video  (1:1)", (1080, 1080)), ("Pinterest Pin  (2:3)", (1000, 1500)),
    ("Snapchat  (9:16)", (1080, 1920))]
NICE_RATIOS = [(16, 9), (9, 16), (1, 1), (4, 3), (3, 4), (4, 5), (5, 4), (3, 2), (2, 3), (21, 9),
               (9, 21), (1.91, 1)]

# (menu text, seconds, short text on the button)
SNAP_UNITS = [("Microsecond  (1 \u00b5s)", 1e-6, "1 \u00b5s"), ("Millisecond  (1 ms)", 1e-3, "1 ms"),
              ("Centisecond  (10 ms)", 0.01, "10 ms"), ("Decisecond  (100 ms)", 0.1, "100 ms"),
              ("Frame  (1/30 s)", 1 / FPS, "1 frame"), ("Second  (1 s)", 1.0, "1 s"),
              ("5 seconds", 5.0, "5 s"), ("10 seconds", 10.0, "10 s"), ("Minute  (60 s)", 60.0, "1 min")]


def ratio_text(w, h):
    """'16:9', '9:16', '1.91:1' ... for a canvas size."""
    for a, b in NICE_RATIOS:
        if abs(w / h - a / b) / (a / b) < 0.005:
            return f"{a:g}:{b:g}"
    g = math.gcd(w, h)
    return f"{w // g}:{h // g}" if max(w // g, h // g) <= 32 else f"{w / h:.2f}:1"


def auto_canvas_size(m):
    """Canvas that matches a video / picture (long side at most 1920)."""
    k = min(1.0, 1920 / max(m.w, m.h))
    return round(m.w * k), round(m.h * k)


def preset_name_for(w, h):
    for name, size in CANVAS_STANDARD + CANVAS_SOCIAL:
        if size == (w, h):
            return name
    return f"Custom {w} \u00d7 {h}"


def find_ffmpeg():
    """ffmpeg.exe next to the app > bundled imageio-ffmpeg > system PATH."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.argv[0])))
    for d in (base, os.path.dirname(sys.executable)):
        p = os.path.join(d, "ffmpeg.exe")
        if os.path.isfile(p):
            return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg")


def run_hidden(args):
    kw = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
    return subprocess.run(args, capture_output=True, text=True, errors="ignore", **kw)


def probe(ffmpeg, path):
    txt = run_hidden([ffmpeg, "-hide_banner", "-i", path]).stderr
    info = {"dur": 0.0, "w": 0, "h": 0, "video": False, "audio": False}
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", txt)
    if m:
        info["dur"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    for line in txt.splitlines():
        if "Stream #" not in line:
            continue
        if "Video:" in line and "attached pic" not in line and not info["video"]:
            d = re.search(r"[\s,](\d{2,5})x(\d{2,5})[\s,\[]", line)
            if d:
                info.update(video=True, w=int(d[1]), h=int(d[2]))
        elif "Audio:" in line:
            info["audio"] = True
    r = re.search(r"rotation of (-?[\d.]+) degrees", txt)
    if r and round(abs(float(r[1]))) % 180 == 90:
        info["w"], info["h"] = info["h"], info["w"]
    return info


def fmt_t(t, nd=3):
    m = int(t // 60)
    return f"{m}:{t - 60 * m:0{nd + 3}.{nd}f}"     # minutes:seconds.fraction (3 digits = ms, 6 = microseconds)


def tempo_chain(t):
    """ffmpeg's atempo only accepts 0.5-2.0, so bigger/smaller changes are chained."""
    out = []
    while t > 2.0:
        out.append("atempo=2.0")
        t /= 2.0
    while t < 0.5:
        out.append("atempo=0.5")
        t /= 0.5
    if abs(t - 1.0) > 1e-4:
        out.append(f"atempo={t:.5f}")
    return out


def audio_fx_filters(speed, pitch, gain):
    """Audio filters for speed (keeps pitch), pitch in semitones (keeps speed) and volume gain."""
    f, r = [], 2 ** (pitch / 12)
    if abs(pitch) > 1e-6:
        f += ["aresample=44100", f"asetrate={44100 * r:.2f}", "aresample=44100"]
    f += tempo_chain(speed / r)
    if abs(gain - 1.0) > 1e-6:
        f.append(f"volume={gain:.2f}")
    if gain > 1.0:
        f.append(LIMITER)
    return f


AUDIO_EFFECTS = {
    "none": ("None", "Leave the clip audio unchanged"),
    "muffled": ("Muffled", "Warm, low-pass sound"),
    "in_call": ("In call", "Telephone band and light compression"),
    "big_hall": ("Big hall", "Long, spacious echoes"),
    "robotic": ("Robotic", "Quantized tone with a metallic pulse"),
    "alien": ("Alien", "Modulated, otherworldly voice"),
    "underwater": ("Underwater", "Dark low-pass tone with soft modulation"),
    "radio": ("Radio", "Narrow, slightly gritty broadcast sound"),
    "echo": ("Echo", "Short repeating echoes"),
    "small_room": ("Small room", "A short, close room reflection"),
    "megaphone": ("Megaphone", "Forward midrange with a compact, compressed tone"),
    "lo_fi": ("Lo-fi tape", "Soft tape-like grit with gentle high-frequency roll-off"),
}


def audio_effect_filters(key):
    """FFmpeg audio chain for a named audio preset, shared by preview and export."""
    return {
        "muffled": ["highpass=f=90", "lowpass=f=1200"],
        "in_call": ["highpass=f=320", "lowpass=f=3400",
                    "acompressor=threshold=0.12:ratio=3:attack=20:release=200"],
        "big_hall": ["aecho=0.75:0.82:90|210|370|560:0.32|0.26|0.20|0.14"],
        "robotic": ["acrusher=bits=8:mode=log:aa=1:mix=0.48",
                    "tremolo=f=30:d=0.75", "aecho=0.72:0.76:14|27:0.14|0.08"],
        "alien": ["chorus=0.7:0.9:55|60:0.4|0.32:0.25|0.30:2|2.2",
                  "aecho=0.62:0.82:70|115:0.24|0.14"],
        "underwater": ["lowpass=f=750", "chorus=0.5:0.7:35|41:0.28|0.22:0.18|0.22:1.5|1.8"],
        "radio": ["highpass=f=350", "lowpass=f=3100", "acrusher=bits=10:mode=log:aa=1:mix=0.2"],
        "echo": ["aecho=0.78:0.72:180|320:0.32|0.22"],
        "small_room": ["aecho=0.82:0.62:34|58|87:0.20|0.13|0.08"],
        "megaphone": ["highpass=f=500", "lowpass=f=2600",
                      "acompressor=threshold=0.18:ratio=3.5:attack=12:release=100"],
        "lo_fi": ["lowpass=f=8000", "acrusher=bits=12:mode=log:aa=1:mix=0.24",
                  "tremolo=f=4.5:d=0.08"],
    }.get(key, [])


def audio_noise_reduction_filter():
    """Moderate non-local means denoising that is less artifact-prone on voice and music."""
    return "anlmdn=s=0.00030:p=0.004:r=0.020:m=11"


NEW_EXT = ".fclip"
PROJECT_EXTS = (".fclip", ".sve")          # .sve = projects made by the first version
PROJECT_FILTER = "F-Clipper project (*.fclip *.sve)"
LIMITER = "alimiter=limit=0.92:level=0"    # stops loud (boosted) audio from distorting


def app_dir():
    """The folder the software lives in: next to the .exe, or next to this script."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def asset_path(name):
    """Find a bundled asset in a PyInstaller one-file build or a source checkout."""
    base = getattr(sys, "_MEIPASS", app_dir())
    return os.path.join(base, name)


def saved_dir():
    """<software folder>/Saved Projects. Falls back to Documents if that folder is read-only."""
    d = os.path.join(app_dir(), "Saved Projects")
    try:
        os.makedirs(d, exist_ok=True)
        if os.access(d, os.W_OK):
            return d
    except OSError:
        pass
    docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
    d = os.path.join(docs, APP_NAME, "Saved Projects")
    os.makedirs(d, exist_ok=True)
    return d


def processed_audio_dir():
    """Persistent per-user cache for denoised tracks referenced by saved projects."""
    base = QStandardPaths.writableLocation(QStandardPaths.GenericCacheLocation) or tempfile.gettempdir()
    path = os.path.join(base, APP_NAME, "processed_audio")
    os.makedirs(path, exist_ok=True)
    return path


def valid_processed_audio(path):
    try:
        return bool(path and os.path.isfile(path) and os.path.getsize(path) > 44)
    except OSError:
        return False


def list_projects():
    d = saved_dir()
    files = [os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith(PROJECT_EXTS)]
    return sorted(files, key=os.path.getmtime, reverse=True)


def safe_name(name):
    return re.sub(r'[\\/:*?"<>|]', "", name).strip().strip(".")


def name_taken(name):
    return any(os.path.exists(os.path.join(saved_dir(), name + e)) for e in PROJECT_EXTS)


def unique_name(name):
    n, k = name, 2
    while name_taken(n):
        n, k = f"{name} ({k})", k + 1
    return n


def read_project(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, dict) or d.get("app") not in (APP_NAME, "SimpleVideoEditor"):
        raise ValueError("this is not an F-Clipper project file")
    if d.get("version", 1) != 1:
        raise ValueError("this project was made with a newer version of F-Clipper")
    return d


def write_new_project(path):
    d = {"app": APP_NAME, "version": 1, "canvas": [1280, 720], "canvas_auto": True,
         "nlayers": 4, "playhead": 0.0, "media": [], "clips": []}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)


def make_icon(kind, color):
    """Small line icons drawn in code, so the exe needs no image files."""
    pm = QPixmap(48, 48)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(color, 3.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    if kind in ("play", "pause"):
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        if kind == "play":
            p.drawPolygon(QPolygonF([QPointF(15, 9), QPointF(38, 24), QPointF(15, 39)]))
        else:
            p.drawRoundedRect(QRectF(12, 10, 8, 28), 2, 2)
            p.drawRoundedRect(QRectF(28, 10, 8, 28), 2, 2)
    elif kind == "start":
        p.drawLine(11, 9, 11, 39)
        p.drawLine(38, 9, 38, 39)
        p.drawLine(33, 12, 18, 24)
        p.drawLine(18, 24, 33, 36)
    elif kind == "still_frame":
        p.drawRoundedRect(QRectF(7, 9, 34, 27), 3, 3)
        p.drawEllipse(QRectF(12, 14, 8, 8))
        p.drawLine(10, 32, 20, 23)
        p.drawLine(20, 23, 25, 28)
        p.drawLine(25, 28, 31, 20)
        p.drawLine(31, 20, 38, 28)
    elif kind == "transition":
        p.drawLine(5, 15, 17, 15)
        p.drawLine(5, 33, 17, 33)
        p.drawLine(31, 15, 43, 15)
        p.drawLine(31, 33, 43, 33)
        p.drawPolygon(QPolygonF([QPointF(21, 8), QPointF(28, 24), QPointF(21, 40)]))
        p.drawPolygon(QPolygonF([QPointF(27, 8), QPointF(20, 24), QPointF(27, 40)]))
    elif kind in ("split", "custom_split"):
        p.drawLine(24, 7, 24, 41)
        p.drawLine(7, 24, 17, 24)
        p.drawLine(31, 24, 41, 24)
        p.drawLine(13, 18, 19, 24)
        p.drawLine(13, 30, 19, 24)
        p.drawLine(35, 18, 29, 24)
        p.drawLine(35, 30, 29, 24)
        if kind == "custom_split":
            p.drawEllipse(QRectF(18, 18, 12, 12))
    elif kind == "center":
        p.drawRect(QRectF(6, 6, 36, 36))
        p.drawEllipse(QRectF(19, 19, 10, 10))
        for a, b, c, d in ((24, 11, 24, 17), (24, 31, 24, 37), (11, 24, 17, 24), (31, 24, 37, 24)):
            p.drawLine(a, b, c, d)
    elif kind in ("keyframe", "keyframe_active"):
        if kind == "keyframe_active":
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawPolygon(QPolygonF([QPointF(24, 5), QPointF(43, 24),
                                     QPointF(24, 43), QPointF(5, 24)]))
        else:
            p.drawPolygon(QPolygonF([QPointF(24, 6), QPointF(42, 24),
                                     QPointF(24, 42), QPointF(6, 24)]))
    elif kind == "reset":
        upper = QPainterPath(QPointF(12, 17))
        upper.cubicTo(17, 7, 31, 7, 37, 18)
        lower = QPainterPath(QPointF(36, 31))
        lower.cubicTo(30, 41, 16, 41, 11, 30)
        p.drawPath(upper)
        p.drawPath(lower)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawPolygon(QPolygonF([QPointF(36, 10), QPointF(43, 19), QPointF(33, 19)]))
        p.drawPolygon(QPolygonF([QPointF(12, 38), QPointF(5, 29), QPointF(15, 29)]))
    elif kind in ("undo", "redo"):
        path = QPainterPath()
        path.moveTo(14, 20)
        path.lineTo(32, 20)
        path.cubicTo(43, 20, 43, 37, 32, 37)
        path.lineTo(17, 37)
        if kind == "redo":
            path = QTransform(-1, 0, 0, 1, 48, 0).map(path)
        p.drawPath(path)
        ax = 14 if kind == "undo" else 34
        d = 7 if kind == "undo" else -7
        p.drawLine(ax, 20, ax + d, 13)
        p.drawLine(ax, 20, ax + d, 27)
    elif kind in ("edge", "edge_off"):
        p.drawRect(QRectF(16, 16, 24, 18))
        p.drawLine(16, 7, 16, 42)
        p.setBrush(color)
        p.drawPolygon(QPolygonF([QPointF(9, 5), QPointF(23, 5), QPointF(16, 14)]))
        p.setBrush(Qt.NoBrush)
        if kind == "edge_off":
            p.drawLine(7, 43, 41, 7)
    elif kind in ("playhead", "playhead_off"):
        p.setBrush(color)
        p.drawPolygon(QPolygonF([QPointF(13, 6), QPointF(35, 6), QPointF(24, 19)]))
        p.setBrush(Qt.NoBrush)
        p.drawLine(24, 19, 24, 40)
        p.drawLine(8, 41, 40, 41)
        for x in (8, 16, 32, 40):
            p.drawLine(x, 36, x, 41)
        if kind == "playhead_off":
            p.drawLine(7, 43, 41, 7)
    elif kind in ("magnet", "magnet_off"):
        p.drawLine(15, 8, 15, 26)
        p.drawLine(33, 8, 33, 26)
        p.drawArc(QRectF(15, 14, 18, 24), 180 * 16, 180 * 16)
        p.drawLine(10, 13, 20, 13)
        p.drawLine(28, 13, 38, 13)
        if kind == "magnet_off":
            p.drawLine(7, 41, 41, 7)
    elif kind in ("delete", "trash"):
        p.drawLine(10, 13, 38, 13)
        p.drawLine(18, 8, 30, 8)
        p.drawLine(13, 16, 15, 40)
        p.drawLine(35, 16, 33, 40)
        p.drawLine(15, 40, 33, 40)
        p.drawLine(20, 19, 20, 35)
        p.drawLine(28, 19, 28, 35)
    elif kind == "eyedropper":
        p.drawLine(12, 35, 28, 19)
        p.drawRoundedRect(QRectF(23, 8, 9, 18), 3, 3)
        p.drawLine(21, 17, 32, 28)
        p.drawLine(11, 36, 7, 41)
        p.drawLine(7, 41, 14, 39)
    elif kind in ("mask_none", "mask_square", "mask_circle", "mask_vertical", "mask_brush"):
        if kind == "mask_none":
            p.drawRoundedRect(QRectF(8, 9, 32, 30), 3, 3)
            p.drawLine(8, 40, 40, 8)
        elif kind == "mask_square":
            p.drawRoundedRect(QRectF(9, 9, 30, 30), 2, 2)
            p.drawRect(QRectF(15, 15, 18, 18))
        elif kind == "mask_circle":
            p.drawEllipse(QRectF(8, 8, 32, 32))
            p.drawEllipse(QRectF(16, 16, 16, 16))
        elif kind == "mask_vertical":
            p.drawRoundedRect(QRectF(7, 9, 34, 30), 3, 3)
            p.drawLine(24, 9, 24, 39)
            p.drawLine(16, 16, 16, 32)
            p.drawLine(32, 16, 32, 32)
        else:  # brush mask
            path = QPainterPath(QPointF(9, 34))
            path.cubicTo(15, 27, 18, 37, 24, 30)
            path.cubicTo(30, 23, 33, 34, 40, 25)
            p.drawPath(path)
            p.drawLine(12, 39, 35, 11)
            p.drawRoundedRect(QRectF(29, 7, 10, 13), 2, 2)
    else:  # "speaker" or "muted"
        p.setBrush(color)
        p.drawPolygon(QPolygonF([QPointF(6, 18), QPointF(15, 18), QPointF(26, 8),
                                 QPointF(26, 40), QPointF(15, 30), QPointF(6, 30)]))
        p.setBrush(Qt.NoBrush)
        if kind == "speaker":
            p.drawArc(QRectF(26, 16, 10, 16), -60 * 16, 120 * 16)
            p.drawArc(QRectF(26, 9, 18, 30), -60 * 16, 120 * 16)
        else:
            p.drawLine(32, 17, 43, 31)
            p.drawLine(43, 17, 32, 31)
    p.end()
    return QIcon(pm)


def _flag(f):
    return int(getattr(f, "value", f))


def text_font(c, k=1):
    f = QFont(c.font) if c.font else QFont()
    f.setPixelSize(max(4, int(round(c.font_px * k))))
    f.setBold(bool(c.bold))
    f.setItalic(bool(c.italic))
    f.setStyleStrategy(QFont.PreferAntialias if c.aa else QFont.NoAntialias)
    if c.aa:
        f.setHintingPreference(QFont.PreferNoHinting)
    return f


def render_text_image(c):
    """Draw a text clip onto a transparent image at 100% (1 font pixel = 1 canvas pixel).
    With anti-aliasing the text is drawn 3x larger and shrunk smoothly, so the edges stay soft
    and small text stays readable. Without it the edges are hard pixels."""
    k = 3 if c.aa else 1
    font = text_font(c, k)
    text = c.text if c.text.strip() else " "
    box = QFontMetricsF(font).boundingRect(QRectF(0, 0, 60000, 60000), _flag(Qt.AlignLeft), text)
    pad = (6 + c.font_px * 0.1) * k
    w, h = max(2, int(box.width() + 2 * pad + 1)), max(2, int(box.height() + 2 * pad + 1))
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, c.aa)
    p.setRenderHint(QPainter.TextAntialiasing, c.aa)
    p.setFont(font)
    p.setPen(QColor(c.color))
    p.drawText(QRectF(pad, pad, box.width() + 1, box.height() + 1), Qt.AlignHCenter | Qt.AlignTop, text)
    p.end()
    if k > 1:
        img = img.scaled(max(2, round(w / k)), max(2, round(h / k)), Qt.IgnoreAspectRatio,
                         Qt.SmoothTransformation)
    return img


def render_brush_image(strokes, width, height):
    """Rasterize canvas-coordinate brush paths over transparency."""
    img = QImage(max(2, int(width)), max(2, int(height)), QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.Antialiasing)
    for stroke in strokes:
        points = stroke.get("points", [])
        if not points:
            continue
        pen = QPen(QColor(stroke.get("color", "#ff7a32")),
                   max(1.0, float(stroke.get("width", 10))), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        painter.setPen(pen)
        if len(points) == 1:
            p = QPointF(float(points[0][0]), float(points[0][1]))
            painter.drawPoint(p)
        else:
            path = QPainterPath(QPointF(float(points[0][0]), float(points[0][1])))
            for x, y in points[1:]:
                path.lineTo(float(x), float(y))
            painter.drawPath(path)
    painter.end()
    return img


class CollapsibleSection(QWidget):
    """A titled dropdown: click the header to fold / unfold the body."""

    def __init__(self, title, expanded=True, header_action=None, header_actions=None):
        super().__init__()
        self.head = QToolButton()
        self.head.setObjectName("transformHeading")
        self.head.setText(title)
        self.head.setCheckable(True)
        self.head.setChecked(expanded)
        self.head.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.head.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
        self.head.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.head.setStyleSheet("QToolButton { border: none; font-weight: bold; padding: 4px; "
                                "text-align: left; }")
        self.body = QWidget()
        self.lay = QVBoxLayout(self.body)
        self.lay.setContentsMargins(10, 0, 0, 6)
        self.body.setVisible(expanded)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(4)
        header.addWidget(self.head, 1)
        actions = list(header_actions or [])
        if header_action is not None:
            actions.insert(0, header_action)
        for action in actions:
            header.addWidget(action)
        outer.addLayout(header)
        outer.addWidget(self.body)
        self.head.toggled.connect(self._toggle)

    def _toggle(self, on):
        self.body.setVisible(on)
        self.head.setArrowType(Qt.DownArrow if on else Qt.RightArrow)


class ClickSlider(QSlider):
    """Slider that jumps to wherever you click and follows the drag."""

    def _set_from(self, e):
        self.setValue(QStyle.sliderValueFromPosition(
            self.minimum(), self.maximum(), int(e.position().x()), max(1, self.width())))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._set_from(e)

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton:
            self._set_from(e)


class ExpandableIconButton(QPushButton):
    """Compact toolbar icon that opens to an icon + label on hover."""

    def __init__(self, icon, label, tooltip, parent=None, collapsed_width=34):
        super().__init__(parent)
        self._label = label
        self._icon = icon
        self._collapsed_width = int(collapsed_width)
        self._open_width = max(self._collapsed_width + 42,
                               self.fontMetrics().horizontalAdvance(label) + 60)
        self.setIcon(icon)
        self.setIconSize(QSize(20, 20))
        self.setToolTip(tooltip)
        self.setMinimumSize(self._collapsed_width, 34)
        self.setMaximumWidth(self._collapsed_width)
        self.setFixedHeight(34)
        self._animation = QPropertyAnimation(self, b"maximumWidth", self)
        self._animation.setDuration(170)
        self._animation.setEasingCurve(QEasingCurve.OutCubic)
        self._animation.finished.connect(self._collapse_text)

    def enterEvent(self, event):
        self.setText(self._label)
        self._animation.stop()
        self._animation.setStartValue(self.width())
        self._animation.setEndValue(self._open_width)
        self._animation.start()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._animation.stop()
        self._animation.setStartValue(self.width())
        self._animation.setEndValue(self._collapsed_width)
        self._animation.start()
        super().leaveEvent(event)

    def _collapse_text(self):
        if not self.underMouse() and self.maximumWidth() <= self._collapsed_width:
            self.setText("")


class TransitionNavigationButton(QPushButton):
    """Draw a compact transition mark and align its label with neighboring tools."""

    def __init__(self, parent=None):
        super().__init__("Transitions", parent)
        self.setObjectName("navButton")
        self.setCheckable(True)
        self.setMinimumHeight(42)
        self.setAccessibleName("Transitions")
        self.setToolTip("Add or edit a transition")
        self.setStyleSheet("QPushButton#navButton { padding-left: 30px; }")
        self._transition_icon = make_icon("transition", QColor(theme_color("#e6ebff")))

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        size = QSize(14, 14)
        pixmap = self._transition_icon.pixmap(size)
        painter.drawPixmap(9, (self.height() - size.height()) // 2, pixmap)
        painter.end()


class PetMenuBar(QMenuBar):
    """Menu bar that animates a small pixel pet between the pet menu and window edge."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pet_action = None
        self.pet_start_action = None
        self.pet_kind = ""
        self.pet_x = -1.0
        self.pet_direction = 1
        self.pet_frame = 0
        self.pet_width, self.pet_height = 44, 34
        self.pet_label = QLabel(self)
        self.pet_label.setObjectName("petSprite")
        self.pet_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.pet_label.setAlignment(Qt.AlignCenter)
        self.pet_label.setStyleSheet("background: transparent; border: none; padding: 0px;")
        self.pet_label.hide()
        # Build the movie without positional arguments: PySide overloads the
        # second positional QMovie argument as a format, not as the parent.
        self.cat_movie = QMovie()
        self.cat_movie.setParent(self)
        self.cat_movie.setFileName(asset_path(os.path.join("assets", "pet_cat.gif")))
        self.cat_movie.setCacheMode(QMovie.CacheAll)
        self.cat_movie.frameChanged.connect(self._cat_frame_changed)
        self.dog_movie = QMovie()
        self.dog_movie.setParent(self)
        self.dog_movie.setFileName(asset_path(os.path.join("assets", "pet_dog.gif")))
        self.dog_movie.setCacheMode(QMovie.CacheAll)
        self.dog_movie.frameChanged.connect(self._dog_frame_changed)
        self.walk_timer = QTimer(self)
        self.walk_timer.setInterval(90)
        self.walk_timer.timeout.connect(self._walk)
        self._resize_sync_queued = False
        self._walk_paused_for_resize = False
        self._movie_paused_for_resize = False
        self._resize_settle_timer = QTimer(self)
        self._resize_settle_timer.setSingleShot(True)
        self._resize_settle_timer.setInterval(180)
        self._resize_settle_timer.timeout.connect(self._finish_window_resize)
        if parent is not None:
            parent.installEventFilter(self)

    def _cat_frame_changed(self, _frame):
        self._update_pet_sprite()

    def _dog_frame_changed(self, _frame):
        self._update_pet_sprite()

    def set_pet(self, kind):
        self.pet_kind = kind if kind in ("cat", "dog") else ""
        self.pet_x = self._walk_bounds()[0] if self.pet_kind else -1.0
        self.pet_direction = 1
        self.pet_frame = 0
        self._resize_settle_timer.stop()
        self._walk_paused_for_resize = False
        self._movie_paused_for_resize = False
        self.walk_timer.stop()
        self.cat_movie.stop()
        self.dog_movie.stop()
        movie = self.cat_movie if self.pet_kind == "cat" else self.dog_movie if self.pet_kind == "dog" else None
        if self.pet_kind and self.isVisible():
            self.walk_timer.start()
        if movie is not None and movie.isValid() and self.isVisible():
            movie.start()
        self._update_pet_sprite()

    def _start_x(self):
        # Start beyond Help so the pet never walks over a menu label.
        if self.pet_start_action is not None:
            geometry = self.actionGeometry(self.pet_start_action)
            if geometry.isValid():
                return geometry.right() + 12
        if self.pet_action is not None:
            geometry = self.actionGeometry(self.pet_action)
            if geometry.isValid():
                return geometry.right() + 8
        return max(100, self.width() // 2)

    def _walk_bounds(self):
        pet_w, _pet_h = self._pet_size()
        bounds = self.contentsRect()
        left_edge = float(bounds.left() + 1)
        right = max(left_edge, float(bounds.right() + 1) - pet_w - 2.0)
        try:
            start = float(self._start_x())
        except (TypeError, ValueError, RuntimeError):
            start = left_edge
        if not math.isfinite(start):
            start = left_edge
        left = min(max(left_edge, start), right)
        return left, right

    def _pet_size(self):
        """Fit the sprite into the menu bar even during transient window resizes."""
        bounds = self.contentsRect()
        available_w = max(0.0, float(bounds.width()) - 2.0)
        available_h = max(0.0, float(bounds.height()) - 2.0)
        scale = min(1.0, available_w / self.pet_width if self.pet_width else 0.0,
                    available_h / self.pet_height if self.pet_height else 0.0)
        return self.pet_width * scale, self.pet_height * scale

    def _clamp_pet_to_bounds(self):
        left, right = self._walk_bounds()
        if not math.isfinite(self.pet_x):
            self.pet_x = left
            self.pet_direction = 1
        elif self.pet_x < left:
            self.pet_x = left
            self.pet_direction = 1
        elif self.pet_x > right:
            self.pet_x = right
            self.pet_direction = -1

    def _update_pet_sprite(self):
        """Position the pet as a child widget; avoid custom painting on a resizing menu bar."""
        if not self.pet_kind:
            self.pet_label.hide()
            return
        bounds = self.contentsRect()
        pet_w, pet_h = self._pet_size()
        if bounds.width() <= 0 or bounds.height() <= 0 or pet_w <= 0 or pet_h <= 0:
            self.pet_label.hide()
            return

        left, right = self._walk_bounds()
        x = min(right, max(left, self.pet_x if math.isfinite(self.pet_x) else left))
        y = float(bounds.top()) + (bounds.height() - pet_h) / 2
        px, py = int(round(x)), int(round(y))
        pw, ph = max(1, int(round(pet_w))), max(1, int(round(pet_h)))
        px = min(max(bounds.left(), px), max(bounds.left(), bounds.right() + 1 - pw))
        py = min(max(bounds.top(), py), max(bounds.top(), bounds.bottom() + 1 - ph))

        movie = self.cat_movie if self.pet_kind == "cat" else self.dog_movie
        pixmap = movie.currentPixmap() if movie.isValid() else QPixmap()
        if pixmap.isNull():
            pixmap = QPixmap.fromImage(self._sprite())
        if self.pet_direction < 0:
            pixmap = QPixmap.fromImage(pixmap.toImage().mirrored(True, False))
        pixmap = pixmap.scaled(pw, ph, Qt.KeepAspectRatio, Qt.FastTransformation)
        self.pet_label.setPixmap(pixmap)
        self.pet_label.setGeometry(px, py, pw, ph)
        self.pet_label.raise_()
        self.pet_label.show()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.pet_kind:
            self._clamp_pet_to_bounds()
            self._update_pet_sprite()

    def _queue_resize_sync(self):
        if self._resize_sync_queued:
            return
        self._resize_sync_queued = True
        QTimer.singleShot(0, self._sync_after_window_resize)

    def _sync_after_window_resize(self):
        self._resize_sync_queued = False
        if not self.pet_kind:
            return
        try:
            self._clamp_pet_to_bounds()
            self._update_pet_sprite()
        except RuntimeError:
            # The parent can be closing while a queued layout update is pending.
            return

    def _pause_for_window_resize(self):
        if not self.pet_kind:
            return
        if self.walk_timer.isActive():
            self.walk_timer.stop()
            self._walk_paused_for_resize = True
        movie = self.cat_movie if self.pet_kind == "cat" else self.dog_movie
        if movie.state() == QMovie.Running:
            movie.setPaused(True)
            self._movie_paused_for_resize = True

    def _finish_window_resize(self):
        self._sync_after_window_resize()
        window = self.parentWidget()
        if (not self.pet_kind or not self.isVisible()
                or (window is not None and window.isMinimized())):
            return
        movie = self.cat_movie if self.pet_kind == "cat" else self.dog_movie
        if self._movie_paused_for_resize:
            movie.setPaused(False)
            self._movie_paused_for_resize = False
        elif movie.isValid() and movie.state() != QMovie.Running:
            movie.start()
        if self._walk_paused_for_resize or not self.walk_timer.isActive():
            self.walk_timer.start()
        self._walk_paused_for_resize = False

    def eventFilter(self, watched, event):
        if watched is self.parentWidget():
            event_type = event.type()
            if event_type in (QEvent.Type.Resize, QEvent.Type.WindowStateChange):
                # Pause both clocks while the top-level window and its menu bar
                # are being laid out, then resume after the final geometry lands.
                self._pause_for_window_resize()
                self._queue_resize_sync()
                self._resize_settle_timer.start()
            elif event_type == QEvent.Type.Hide:
                self._resize_settle_timer.stop()
                self._pause_for_window_resize()
            elif event_type == QEvent.Type.Show:
                self._queue_resize_sync()
                self._resize_settle_timer.start()
        return super().eventFilter(watched, event)

    def _walk(self):
        if not self.pet_kind:
            return
        left, right = self._walk_bounds()
        self._clamp_pet_to_bounds()
        if right <= left:
            self.pet_x = left
            self._update_pet_sprite()
            return
        self.pet_x = min(right, max(left, self.pet_x))
        # Keep the horizontal stride in time with the walking cycle instead
        # of racing across the menu bar.
        speed = 1.5
        next_x = self.pet_x + speed * self.pet_direction
        if next_x >= right:
            self.pet_x, self.pet_direction = right, -1
        elif next_x <= left:
            self.pet_x, self.pet_direction = left, 1
        else:
            self.pet_x = next_x
        self.pet_frame = (self.pet_frame + 1) % 2
        self._update_pet_sprite()

    def _sprite(self):
        if self.pet_kind == "cat":
            rows = [".C.C....", "CCCC....", "CWCC....", "CCCC.T..",
                    ".DDDDD..", "DDDDDDDD", ".D.D.D..", ".D.D.D.."]
            palette = {"C": "#f17a41", "W": "#ffffff", "D": "#221638", "T": "#d85a25"}
        else:
            rows = ["..DD....", ".DDDD...", "DDBBDD..", "DDWWBD..",
                    ".DDDD...", ".BBBBB..", "BBBBBBBB", ".B.B.B.."]
            palette = {"D": "#36233d", "B": "#d48b54", "W": "#fff0dc"}
        image = QImage(8, 8, QImage.Format_ARGB32)
        image.fill(Qt.transparent)
        for y, row in enumerate(rows):
            for x, cell in enumerate(row):
                if cell in palette:
                    # Alternate the feet by one pixel to suggest a walking cycle.
                    if y == 7 and cell != "." and x % 2 != self.pet_frame:
                        continue
                    image.setPixelColor(x, y, QColor(palette[cell]))
        return image

# ----------------------------------------------------------------- transform keyframes
TRANSFORM_PROPERTIES = ("scale", "x", "y")


def clean_transform_tracks(tracks):
    cleaned = {}
    if not isinstance(tracks, dict):
        return cleaned
    for prop, points in tracks.items():
        if prop not in TRANSFORM_PROPERTIES or not isinstance(points, (list, tuple)):
            continue
        valid = []
        for point in points:
            try:
                if not isinstance(point, (list, tuple)) or len(point) < 2:
                    continue
                t, value = float(point[0]), float(point[1])
                if math.isfinite(t) and math.isfinite(value):
                    value = min(4.0, max(0.1, value)) if prop == "scale" else value
                    valid.append([max(0.0, t), value])
            except (TypeError, ValueError, OverflowError):
                continue
        if valid:
            cleaned[prop] = sorted(valid, key=lambda point: point[0])
    return cleaned


def keyframe_value(points, local_time, default):
    """Linearly interpolate a transform property, holding the first/last key outside its range."""
    clean = [(point[0], point[1]) for point in clean_transform_tracks({"x": points}).get("x", [])]
    if not clean:
        return float(default)
    t = float(local_time)
    if t <= clean[0][0]:
        return clean[0][1]
    for (ta, va), (tb, vb) in zip(clean, clean[1:]):
        if t <= tb:
            if tb - ta <= 1e-9:
                return vb
            mix = (t - ta) / (tb - ta)
            return va + (vb - va) * mix
    return clean[-1][1]


def set_clip_keyframe(clip, prop, local_time, value):
    if prop not in TRANSFORM_PROPERTIES:
        return
    t = max(0.0, round(float(local_time) * FPS) / FPS)
    v = float(value)
    if prop == "scale":
        v = min(4.0, max(0.1, v))
    clip.transform_keyframes = clean_transform_tracks(clip.transform_keyframes)
    points = clip.transform_keyframes.setdefault(prop, [])
    tolerance = 0.5 / FPS + 1e-8
    replace_at = next((i for i, point in enumerate(points)
                       if len(point) >= 2 and abs(float(point[0]) - t) <= tolerance), None)
    if replace_at is None:
        points.append([t, v])
    else:
        points[replace_at] = [t, v]
    points.sort(key=lambda point: float(point[0]))


MASK_KEYFRAME_LIMITS = {"x": (-0.5, 0.5), "y": (-0.5, 0.5), "size": (1.0, 150.0),
                        "rotation": (-180.0, 180.0), "feather": (0.0, 100.0)}


def clean_mask_keyframes(tracks):
    cleaned = {}
    if not isinstance(tracks, dict):
        return cleaned
    for prop, points in tracks.items():
        if prop not in MASK_KEYFRAME_LIMITS or not isinstance(points, (tuple, list)):
            continue
        low, high = MASK_KEYFRAME_LIMITS[prop]
        result = []
        for point in points:
            try:
                if len(point) < 2:
                    continue
                t, value = float(point[0]), float(point[1])
            except (TypeError, ValueError, OverflowError):
                continue
            if not math.isfinite(t) or not math.isfinite(value):
                continue
            t, value = max(0.0, t), min(high, max(low, value))
            result.append([t, value])
        result.sort(key=lambda point: point[0])
        deduped = []
        for t, value in result:
            if deduped and abs(deduped[-1][0] - t) <= 1e-6:
                deduped[-1] = [t, value]
            else:
                deduped.append([t, value])
        if deduped:
            cleaned[prop] = deduped
    return cleaned


def set_mask_keyframe(clip, prop, local_time, value):
    if prop not in MASK_KEYFRAME_LIMITS:
        return
    low, high = MASK_KEYFRAME_LIMITS[prop]
    t = max(0.0, round(float(local_time) * FPS) / FPS)
    v = min(high, max(low, float(value)))
    clip.mask_keyframes = clean_mask_keyframes(clip.mask_keyframes)
    points = clip.mask_keyframes.setdefault(prop, [])
    tolerance = 0.5 / FPS + 1e-8
    replace_at = next((index for index, point in enumerate(points)
                       if abs(float(point[0]) - t) <= tolerance), None)
    if replace_at is None:
        points.append([t, v])
    else:
        points[replace_at] = [t, v]
    points.sort(key=lambda point: point[0])


def mask_value_at(clip, prop, local_time):
    default = float(getattr(clip, f"mask_{prop}"))
    return keyframe_value(clip.mask_keyframes.get(prop, []), local_time, default)


def evaluated_mask_clip(clip, local_time):
    return dataclasses.replace(
        clip, **{f"mask_{prop}": mask_value_at(clip, prop, local_time)
                 for prop in MASK_KEYFRAME_LIMITS})


def sliced_mask_keyframes(tracks, offset, duration):
    offset, duration = float(offset), max(0.0, float(duration))
    result = {}
    for prop, points in clean_mask_keyframes(tracks).items():
        start_value = keyframe_value(points, offset, points[0][1])
        segment = [[0.0, start_value]]
        segment.extend([[time - offset, value] for time, value in points
                        if offset + 1e-8 < time < offset + duration - 1e-8])
        if duration > 1e-8:
            segment.append([duration, keyframe_value(points, offset + duration, points[-1][1])])
        deduped = []
        for time, value in sorted(segment):
            if deduped and abs(deduped[-1][0] - time) <= 1e-8:
                deduped[-1] = [time, value]
            else:
                deduped.append([time, value])
        result[prop] = deduped
    return result


def sliced_transform_keyframes(tracks, offset, duration):
    """Return keyframe tracks for a clip segment with the interpolated start value at t=0."""
    offset, duration = float(offset), max(0.0, float(duration))
    result = {}
    for prop, points in clean_transform_tracks(tracks).items():
        start_value = keyframe_value(points, offset, points[0][1])
        segment = [[0.0, start_value]]
        for t, value in sorted((float(point[0]), float(point[1])) for point in points if len(point) >= 2):
            if offset + 1e-8 < t < offset + duration - 1e-8:
                segment.append([t - offset, value])
        result[prop] = segment
    return result


def ffmpeg_keyframe_expr(points, variable="t", default=0.0):
    """Build a linear FFmpeg expression from clip-local keyframes."""
    clean = [(point[0], point[1]) for point in clean_transform_tracks({"x": points}).get("x", [])]
    if not clean:
        return f"{float(default):.8f}"

    def number(value):
        return f"{float(value):.8f}"

    expression = number(clean[-1][1])
    for index in range(len(clean) - 2, -1, -1):
        ta, va = clean[index]
        tb, vb = clean[index + 1]
        if tb <= ta + 1e-9:
            continue
        segment = f"({number(va)}+({number(vb)}-{number(va)})*({variable}-{number(ta)})/{number(tb-ta)})"
        expression = f"if(lt({variable},{number(tb)}),{segment},{expression})"
    expression = f"if(lt({variable},{number(clean[0][0])}),{number(clean[0][1])},{expression})"
    return expression


def clean_speed_keyframes(points):
    cleaned = []
    for point in points or []:
        try:
            if not isinstance(point, (list, tuple)) or len(point) < 2:
                continue
            t, value = float(point[0]), float(point[1])
            if math.isfinite(t) and math.isfinite(value):
                cleaned.append([max(0.0, t), min(4.0, max(0.25, value))])
        except (TypeError, ValueError, OverflowError):
            continue
    cleaned.sort(key=lambda item: item[0])
    unique = []
    for t, value in cleaned:
        if unique and abs(unique[-1][0] - t) < 1e-8:
            unique[-1][1] = value
        else:
            unique.append([t, value])
    return unique


def speed_keyframe_value(points, local_time, default=1.0):
    return keyframe_value(clean_speed_keyframes(points), local_time, default)


def set_speed_keyframe(clip, local_time, value):
    t = max(0.0, round(float(local_time) * FPS) / FPS)
    value = min(4.0, max(0.25, float(value)))
    clip.speed_keyframes = clean_speed_keyframes(clip.speed_keyframes)
    tolerance = 0.5 / FPS + 1e-8
    index = next((i for i, point in enumerate(clip.speed_keyframes)
                  if abs(point[0] - t) <= tolerance), None)
    if index is None:
        clip.speed_keyframes.append([t, value])
    else:
        clip.speed_keyframes[index] = [t, value]
    clip.speed_keyframes.sort(key=lambda item: item[0])


def clean_audio_keyframes(points, prop):
    limits = {"volume": (0.0, 3.0), "pitch": (-12.0, 12.0)}
    low, high = limits[prop]
    cleaned = []
    for point in points or []:
        try:
            if not isinstance(point, (list, tuple)) or len(point) < 2:
                continue
            t, value = float(point[0]), float(point[1])
            if math.isfinite(t) and math.isfinite(value):
                cleaned.append([max(0.0, t), min(high, max(low, value))])
        except (TypeError, ValueError, OverflowError):
            continue
    cleaned.sort(key=lambda item: item[0])
    unique = []
    for t, value in cleaned:
        if unique and abs(unique[-1][0] - t) < 1e-8:
            unique[-1][1] = value
        else:
            unique.append([t, value])
    return unique


def audio_keyframe_value(points, local_time, default, prop):
    return keyframe_value(clean_audio_keyframes(points, prop), local_time, default)


def audio_value_at(clip, prop, local_time):
    return audio_keyframe_value(getattr(clip, f"{prop}_keyframes"), local_time,
                                getattr(clip, prop), prop)


def set_audio_keyframe(clip, prop, local_time, value):
    attr = f"{prop}_keyframes"
    points = clean_audio_keyframes(getattr(clip, attr), prop)
    low, high = (0.0, 3.0) if prop == "volume" else (-12.0, 12.0)
    t = max(0.0, round(float(local_time) * FPS) / FPS)
    value = min(high, max(low, float(value)))
    tolerance = 0.5 / FPS + 1e-8
    index = next((i for i, point in enumerate(points) if abs(point[0] - t) <= tolerance), None)
    if index is None:
        points.append([t, value])
    else:
        points[index] = [t, value]
    points.sort(key=lambda item: item[0])
    setattr(clip, attr, points)


ADJUSTMENT_KEYFRAME_PROPERTIES = ("brightness", "contrast", "highlight", "shadow",
                                 "backlight", "saturation", "custom_color_strength")


def clean_adjustment_keyframes(tracks):
    cleaned = {}
    if not isinstance(tracks, dict):
        return cleaned
    for prop, points in tracks.items():
        if prop not in ADJUSTMENT_KEYFRAME_PROPERTIES or not isinstance(points, (list, tuple)):
            continue
        valid = []
        for point in points:
            try:
                if not isinstance(point, (list, tuple)) or len(point) < 2:
                    continue
                t, value = float(point[0]), float(point[1])
                if math.isfinite(t) and math.isfinite(value):
                    low = 0.0 if prop == "custom_color_strength" else -100.0
                    valid.append([max(0.0, t), min(100.0, max(low, value))])
            except (TypeError, ValueError, OverflowError):
                continue
        if valid:
            valid.sort(key=lambda item: item[0])
            unique = []
            for t, value in valid:
                if unique and abs(unique[-1][0] - t) < 1e-8:
                    unique[-1][1] = value
                else:
                    unique.append([t, value])
            cleaned[prop] = unique
    return cleaned


def clean_curve_keyframes(points):
    cleaned = []
    for point in points or []:
        try:
            if not isinstance(point, (list, tuple)) or len(point) < 2:
                continue
            t = float(point[0])
            curve = []
            for knot in point[1]:
                if not isinstance(knot, (list, tuple)) or len(knot) < 2:
                    continue
                x, y = float(knot[0]), float(knot[1])
                if math.isfinite(x) and math.isfinite(y):
                    curve.append([min(1.0, max(0.0, x)), min(1.0, max(0.0, y))])
            if math.isfinite(t) and len(curve) >= 2:
                curve.sort(key=lambda item: item[0])
                cleaned.append([max(0.0, t), curve])
        except (TypeError, ValueError, OverflowError):
            continue
    cleaned.sort(key=lambda item: item[0])
    unique = []
    for t, curve in cleaned:
        if unique and abs(unique[-1][0] - t) < 1e-8:
            unique[-1][1] = curve
        else:
            unique.append([t, curve])
    return unique


def clean_color_keyframes(points):
    cleaned = []
    for point in points or []:
        try:
            if not isinstance(point, (list, tuple)) or len(point) < 2:
                continue
            t, color = float(point[0]), QColor(str(point[1]))
            if math.isfinite(t) and color.isValid():
                cleaned.append([max(0.0, t), color.name()])
        except (TypeError, ValueError, OverflowError):
            continue
    cleaned.sort(key=lambda item: item[0])
    unique = []
    for t, color in cleaned:
        if unique and abs(unique[-1][0] - t) < 1e-8:
            unique[-1][1] = color
        else:
            unique.append([t, color])
    return unique


def set_adjustment_keyframe(clip, prop, local_time, value):
    if prop not in ADJUSTMENT_KEYFRAME_PROPERTIES:
        return
    tracks = clean_adjustment_keyframes(clip.adjustment_keyframes)
    points = tracks.setdefault(prop, [])
    t = max(0.0, round(float(local_time) * FPS) / FPS)
    low = 0.0 if prop == "custom_color_strength" else -100.0
    v = min(100.0, max(low, float(value)))
    tolerance = 0.5 / FPS + 1e-8
    index = next((i for i, point in enumerate(points) if abs(point[0] - t) <= tolerance), None)
    if index is None:
        points.append([t, v])
    else:
        points[index] = [t, v]
    points.sort(key=lambda item: item[0])
    clip.adjustment_keyframes = tracks


def set_curve_keyframe(clip, local_time, curve):
    points = clean_curve_keyframes(clip.light_curve_keyframes)
    t = max(0.0, round(float(local_time) * FPS) / FPS)
    value = [[float(x), float(y)] for x, y in curve]
    tolerance = 0.5 / FPS + 1e-8
    index = next((i for i, point in enumerate(points) if abs(point[0] - t) <= tolerance), None)
    if index is None:
        points.append([t, value])
    else:
        points[index] = [t, value]
    points.sort(key=lambda item: item[0])
    clip.light_curve_keyframes = points


def set_color_keyframe(clip, local_time, color):
    points = clean_color_keyframes(clip.custom_color_keyframes)
    t = max(0.0, round(float(local_time) * FPS) / FPS)
    value = QColor(color).name()
    tolerance = 0.5 / FPS + 1e-8
    index = next((i for i, point in enumerate(points) if abs(point[0] - t) <= tolerance), None)
    if index is None:
        points.append([t, value])
    else:
        points[index] = [t, value]
    points.sort(key=lambda item: item[0])
    clip.custom_color_keyframes = points


def clip_adjustment_at(clip, prop, local_time):
    default = getattr(clip, prop, 0)
    return keyframe_value(clip.adjustment_keyframes.get(prop), local_time, default)


def clip_curve_at(clip, local_time):
    points = clean_curve_keyframes(clip.light_curve_keyframes)
    if not points:
        return clip.light_curve
    t = float(local_time)
    if t <= points[0][0]:
        return points[0][1]
    for (ta, ca), (tb, cb) in zip(points, points[1:]):
        if t <= tb:
            if tb - ta <= 1e-9 or len(ca) != len(cb):
                return cb
            mix = (t - ta) / (tb - ta)
            return [[xa + (xb - xa) * mix, ya + (yb - ya) * mix]
                    for (xa, ya), (xb, yb) in zip(ca, cb)]
    return points[-1][1]


def clip_color_at(clip, local_time):
    points = clean_color_keyframes(clip.custom_color_keyframes)
    if not points:
        return clip.custom_color
    t = float(local_time)
    return next((color for when, color in reversed(points) if when <= t + 1e-8), points[0][1])


def sliced_edit_keyframes(clip, offset, duration):
    """Rebase Edit-tab automation when a clip is split or its left edge is trimmed."""
    offset, duration = max(0.0, float(offset)), max(0.0, float(duration))
    adjustments = {}
    for prop, points in clean_adjustment_keyframes(clip.adjustment_keyframes).items():
        start_value = keyframe_value(points, offset, getattr(clip, prop, 0))
        segment = [[0.0, start_value]]
        segment.extend([float(t) - offset, float(value)] for t, value in points
                       if offset + 1e-8 < t < offset + duration - 1e-8)
        adjustments[prop] = segment
    curve_keys = clean_curve_keyframes(clip.light_curve_keyframes)
    if curve_keys:
        proxy = dataclasses.replace(clip, light_curve_keyframes=curve_keys)
        curves = [[0.0, clip_curve_at(proxy, offset)]]
        curves.extend([float(t) - offset, curve] for t, curve in curve_keys
                      if offset + 1e-8 < t < offset + duration - 1e-8)
    else:
        curves = []
    color_keys = clean_color_keyframes(clip.custom_color_keyframes)
    if color_keys:
        proxy = dataclasses.replace(clip, custom_color_keyframes=color_keys)
        colors = [[0.0, clip_color_at(proxy, offset)]]
        colors.extend([float(t) - offset, color] for t, color in color_keys
                      if offset + 1e-8 < t < offset + duration - 1e-8)
    else:
        colors = []
    return adjustments, curves, colors


def sliced_audio_keyframes(points, offset, duration, default, prop):
    keys = clean_audio_keyframes(points, prop)
    if not keys:
        return []
    offset, duration = float(offset), max(0.0, float(duration))
    result = [[0.0, audio_keyframe_value(keys, offset, default, prop)]]
    result.extend([time - offset, value] for time, value in keys
                  if offset + 1e-8 < time < offset + duration - 1e-8)
    return result


def integrate_inverse_speed(points, source_time, default=1.0):
    """Legacy source-time keyframe conversion used when loading pre-ramp projects."""
    target = max(0.0, float(source_time))
    keys = clean_speed_keyframes(points)
    if not keys:
        return target / min(4.0, max(0.25, float(default)))
    value_at_zero = speed_keyframe_value(keys, 0.0, default)
    if target <= keys[0][0]:
        return target / value_at_zero
    elapsed = keys[0][0] / value_at_zero
    for (ta, va), (tb, vb) in zip(keys, keys[1:]):
        if target <= ta:
            break
        end = min(target, tb)
        span = max(0.0, end - ta)
        if span:
            slope = (vb - va) / max(tb - ta, 1e-12)
            if abs(slope) < 1e-10:
                elapsed += span / va
            else:
                elapsed += math.log(max(1e-12, va + slope * span) / va) / slope
        if target <= tb:
            return elapsed
    last_t, last_v = keys[-1]
    if target > last_t:
        elapsed += (target - last_t) / last_v
    return elapsed


def integrate_speed(points, output_time, default=1.0):
    """Map clip-local timeline seconds to consumed source seconds."""
    target = max(0.0, float(output_time))
    keys = clean_speed_keyframes(points)
    if not keys:
        return target * min(4.0, max(0.25, float(default)))
    first_speed = speed_keyframe_value(keys, 0.0, default)
    if target <= keys[0][0]:
        return target * first_speed
    source = keys[0][0] * first_speed
    for (ta, va), (tb, vb) in zip(keys, keys[1:]):
        if target <= ta:
            break
        end = min(target, tb)
        span = max(0.0, end - ta)
        if span:
            slope = (vb - va) / max(tb - ta, 1e-12)
            source += va * span + 0.5 * slope * span * span
        if target <= tb:
            return source
    last_time, last_speed = keys[-1]
    if target > last_time:
        source += (target - last_time) * last_speed
    return source


def inverse_integrate_speed(points, source_time, default=1.0):
    """Map consumed source seconds back to clip-local timeline seconds."""
    target = max(0.0, float(source_time))
    keys = clean_speed_keyframes(points)
    if not keys:
        return target / min(4.0, max(0.25, float(default)))
    first_speed = speed_keyframe_value(keys, 0.0, default)
    elapsed = 0.0
    source = 0.0
    if keys[0][0] > 1e-9:
        first_source = keys[0][0] * first_speed
        if target <= first_source:
            return target / first_speed
        source, elapsed = first_source, keys[0][0]
    for (ta, va), (tb, vb) in zip(keys, keys[1:]):
        if tb <= ta + 1e-12:
            continue
        span = tb - ta
        slope = (vb - va) / span
        segment_source = va * span + 0.5 * slope * span * span
        if target <= source + segment_source:
            distance = max(0.0, target - source)
            if abs(slope) < 1e-10:
                offset = distance / va
            else:
                discriminant = max(0.0, va * va + 2.0 * slope * distance)
                offset = (math.sqrt(discriminant) - va) / slope
            return elapsed + min(span, max(0.0, offset))
        source += segment_source
        elapsed += span
    last_time, last_speed = keys[-1]
    return last_time + max(0.0, target - source) / last_speed


def ffmpeg_output_time_expr(points, variable="T", default=1.0):
    """FFmpeg expression mapping source-local timestamps through output-time speed keys."""
    keys = clean_speed_keyframes(points)
    if not keys:
        return f"({variable})/{min(4.0, max(0.25, float(default))):.8f}"
    if keys[0][0] > 1e-8:
        keys.insert(0, [0.0, speed_keyframe_value(keys, 0.0, default)])
    else:
        keys[0][0] = 0.0

    def num(value):
        return f"{float(value):.8f}"

    cumulative = [0.0]
    for (ta, va), (tb, vb) in zip(keys, keys[1:]):
        span = tb - ta
        slope = (vb - va) / span if span > 1e-12 else 0.0
        distance = va * span + 0.5 * slope * span * span
        cumulative.append(cumulative[-1] + distance)

    expression = f"({num(keys[-1][0])}+({variable}-{num(cumulative[-1])})/{num(keys[-1][1])})"
    for index in range(len(keys) - 2, -1, -1):
        ta, va = keys[index]
        tb, vb = keys[index + 1]
        slope = (vb - va) / (tb - ta) if tb - ta > 1e-12 else 0.0
        if abs(slope) < 1e-10:
            segment = f"({num(ta)}+({variable}-{num(cumulative[index])})/{num(va)})"
        else:
            segment = (f"({num(ta)}+(sqrt(max(0,{num(va*va)}+2*{num(slope)}*"
                       f"({variable}-{num(cumulative[index])})))-{num(va)})/{num(slope)})")
        expression = f"if(lt({variable},{num(cumulative[index + 1])}),{segment},{expression})"
    return expression


def sliced_speed_keyframes(points, output_offset, output_duration):
    keys = clean_speed_keyframes(points)
    if not keys:
        return []
    output_offset, output_duration = float(output_offset), max(0.0, float(output_duration))
    result = [[0.0, speed_keyframe_value(keys, output_offset, keys[0][1])]]
    for local_time, value in keys:
        if output_offset + 1e-8 < local_time < output_offset + output_duration - 1e-8:
            result.append([local_time - output_offset, value])
    return result


def clip_source_duration(clip):
    return (clip.speed_source_duration if clip.speed_source_duration > 1e-9
            else clip.dur * clip.speed)


def clip_output_duration(clip, source_duration=None, points=None):
    source_duration = clip_source_duration(clip) if source_duration is None else source_duration
    points = clip.speed_keyframes if points is None else points
    return inverse_integrate_speed(points, source_duration, clip.speed)


def clip_source_at_output(clip, output_time):
    output_time = min(max(0.0, float(output_time)), clip.dur)
    source_duration = clip_source_duration(clip)
    if not clip.speed_keyframes:
        return min(source_duration, output_time * clip.speed)
    return min(source_duration, integrate_speed(clip.speed_keyframes, output_time, clip.speed))


def speed_at_output_time(clip, output_time):
    if not clip.speed_keyframes:
        return clip.speed
    return speed_keyframe_value(clip.speed_keyframes, output_time, clip.speed)


def speed_ramp_segments(clip, max_step=0.25, max_segments=600):
    """Approximate timeline speed and pitch curves with short source audio segments."""
    keys = clean_speed_keyframes(clip.speed_keyframes)
    pitch_keys = clean_audio_keyframes(clip.pitch_keyframes, "pitch")
    boundaries = [0.0]
    boundaries += [time for time, _ in keys if 1e-8 < time < clip.dur - 1e-8]
    boundaries += [time for time, _ in pitch_keys if 1e-8 < time < clip.dur - 1e-8]
    boundaries.append(clip.dur)
    bounds = sorted(set(boundaries))
    intervals = []
    for start, end in zip(bounds, bounds[1:]):
        if end > start + 1e-9:
            intervals.append((start, end))
    requested = sum(max(1, math.ceil((end - start) / max_step)) for start, end in intervals)
    step = max(max_step, clip.dur / max(1, max_segments)) if requested > max_segments else max_step
    segments = []
    for start, end in intervals:
        count = max(1, math.ceil((end - start) / step))
        for i in range(count):
            a = start + (end - start) * i / count
            b = start + (end - start) * (i + 1) / count
            source_a, source_b = clip_source_at_output(clip, a), clip_source_at_output(clip, b)
            source_length = max(0.0, source_b - source_a)
            output_length = b - a
            segments.append((source_a, source_length, output_length,
                             source_length / max(output_length, 1e-9),
                             audio_keyframe_value(pitch_keys, (a + b) / 2,
                                                  clip.pitch, "pitch")))
    return segments


def volume_keyframe_expr(clip, variable="t"):
    points = clean_audio_keyframes(clip.volume_keyframes, "volume")
    return ffmpeg_keyframe_expr(points, variable, clip.volume)


def clip_max_volume(clip):
    return max([clip.volume] + [value for _, value in clean_audio_keyframes(
        clip.volume_keyframes, "volume")])


def append_speed_ramp_audio(graph, input_label, output_label, clip, prefix, source_start=0.0):
    """Append the clip's pitch/speed ramps and volume automation to an FFmpeg graph."""
    segments = speed_ramp_segments(clip)
    if not segments:
        return False
    if len(segments) == 1:
        split_labels = [input_label]
    else:
        split_labels = [f"{prefix}s{i}" for i in range(len(segments))]
        graph.append(f"[{input_label}]asplit={len(segments)}" +
                     "".join(f"[{label}]" for label in split_labels))
    rendered = []
    for index, ((offset, source_length, _output_length, effective_speed, pitch), label) in enumerate(
            zip(segments, split_labels)):
        rendered_label = f"{prefix}p{index}"
        filters = [f"atrim=start={source_start + offset:.6f}:duration={source_length:.6f}",
                   "asetpts=PTS-STARTPTS"]
        filters += audio_fx_filters(effective_speed, pitch, 1.0)
        graph.append(f"[{label}]" + ",".join(filters) + f"[{rendered_label}]")
        rendered.append(f"[{rendered_label}]")
    if len(rendered) == 1:
        joined = rendered[0]
    else:
        joined = f"{prefix}joined"
        graph.append("".join(rendered) + f"concat=n={len(rendered)}:v=0:a=1[{joined}]")
        joined = f"[{joined}]"
    expression = volume_keyframe_expr(clip, "t")
    final_filters = audio_effect_filters(getattr(clip, "audio_effect", "none"))
    if getattr(clip, "audio_effect", "none") != "none":
        final_filters.append(f"atrim=duration={clip.dur:.6f}")
    final_filters.append(f"volume='max(0,min(3,{expression}))':eval=frame")
    if max([clip.volume] + [value for _, value in clip.volume_keyframes]) > 1.0:
        final_filters.append(LIMITER)
    graph.append(joined + ",".join(final_filters) + f"[{output_label}]")
    return True


def _clip_mask_spec(clip, local_time=None):
    if local_time is None:
        values = {prop: float(getattr(clip, f"mask_{prop}")) for prop in MASK_KEYFRAME_LIMITS}
    else:
        values = {prop: mask_value_at(clip, prop, local_time) for prop in MASK_KEYFRAME_LIMITS}
    return (getattr(clip, "mask_type", ""), values["x"], values["y"], values["size"],
            values["rotation"], values["feather"], bool(getattr(clip, "mask_invert", False)),
            tuple(tuple((float(point[0]), float(point[1])) for point in stroke)
                  for stroke in getattr(clip, "mask_brush", [])))


def _clip_mask_filter(clip, width, height, time_variable="T"):
    """Create an alpha mask in the scaled clip's local frame for preview/export parity."""
    kind = getattr(clip, "mask_type", "")
    if kind not in {"square", "circle", "vertical", "brush"}:
        return None
    width, height = max(2, int(width)), max(2, int(height))
    tracks = clean_mask_keyframes(getattr(clip, "mask_keyframes", {}))
    def parameter(prop):
        return ffmpeg_keyframe_expr(tracks.get(prop, []), time_variable,
                                    getattr(clip, f"mask_{prop}"))
    nx, ny = parameter("x"), parameter("y")
    size = parameter("size")
    angle = f"(({parameter('rotation')})*0.0174532925199433)"
    cosine, sine = f"cos({angle})", f"sin({angle})"
    cx, cy = f"({width}*(0.5+({nx})))", f"({height}*(0.5+({ny})))"
    dx = f"((X-({cx}))*({cosine})+(Y-({cy}))*({sine}))"
    dy = f"(-(X-({cx}))*({sine})+(Y-({cy}))*({cosine}))"
    short = min(width, height)
    if kind == "square":
        half = f"(max(1,({size})*{short}/200))"
        margin = f"min({half}-abs({dx}),{half}-abs({dy}))"
    elif kind == "circle":
        radius = f"(max(1,({size})*{short}/200))"
        margin = f"({radius}-sqrt(({dx})*({dx})+({dy})*({dy})))"
    elif kind == "vertical":
        margin = f"(-{dx})"
    else:
        segments = []
        strokes = getattr(clip, "mask_brush", [])
        for stroke in strokes:
            points = stroke if isinstance(stroke, (tuple, list)) else []
            converted = []
            for point in points:
                if len(point) < 2:
                    continue
                px, py = float(point[0]) * width, float(point[1]) * height
                xx = (f"(({cx})+({px:.5f}-({cx}))*({cosine})-"
                      f"({py:.5f}-({cy}))*({sine}))")
                yy = (f"(({cy})+({px:.5f}-({cx}))*({sine})+"
                      f"({py:.5f}-({cy}))*({cosine}))")
                converted.append((xx, yy, px, py))
            if len(converted) == 1:
                px, py, _, _ = converted[0]
                segments.append(f"sqrt((X-({px}))*(X-({px}))+(Y-({py}))*(Y-({py})))")
            for (x0, y0, px0, py0), (x1, y1, px1, py1) in zip(converted[:-1], converted[1:]):
                vx0, vy0 = px1 - px0, py1 - py0
                den = max(1e-6, vx0 * vx0 + vy0 * vy0)
                vx = f"(({vx0:.5f})*({cosine})-({vy0:.5f})*({sine}))"
                vy = f"(({vx0:.5f})*({sine})+({vy0:.5f})*({cosine}))"
                projection = f"clip(((X-({x0}))*({vx})+(Y-({y0}))*({vy}))/{den:.5f},0,1)"
                qx, qy = f"(({x0})+({projection})*({vx}))", f"(({y0})+({projection})*({vy}))"
                segments.append(f"sqrt((X-{qx})*(X-{qx})+(Y-{qy})*(Y-{qy}))")
        radius = f"(max(1,({size})*{short}/200))"
        if segments:
            nearest = segments[0]
            for segment in segments[1:]:
                nearest = f"min({nearest},{segment})"
            margin = f"({radius}-({nearest}))"
        else:
            margin = "-1000000"
    feather = f"max(0,({parameter('feather')})*{short}/100)"
    alpha = (f"clip(0.5+({margin})/max(({feather}),0.5),0,1)"
             if any(tracks.get("feather", [])) or getattr(clip, "mask_feather", 0.0) > 0.01
             else f"if(gte(({margin}),0),1,0)")
    if bool(getattr(clip, "mask_invert", False)):
        alpha = f"(1-({alpha}))"
    return ("format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':"
            f"a='a(X,Y)*({alpha})',format=rgba")


# ----------------------------------------------------------------- model
@dataclass
class Media:
    id: int
    path: str
    kind: str          # video / image / audio
    dur: float
    w: int
    h: int
    has_audio: bool
    name: str
    waveform: list = field(default_factory=list, repr=False)
    noise_reduced_path: str = ""
    noise_reduction_version: int = 0


@dataclass
class Clip:
    id: int
    media: Media
    layer: int         # 0 = top layer
    start: float       # position on the timeline (s)
    in_pt: float       # where in the source file the clip begins (s)
    dur: float
    scale: float = 1.0
    x: float = 0.0     # offset from canvas centre (canvas px)
    y: float = 0.0
    crop: tuple = None  # (x, y, w, h) in source px
    volume: float = 1.0
    muted: bool = False
    speed: float = 1.0   # 2.0 = twice as fast (clip gets shorter)
    pitch: float = 0.0   # semitones
    text: str = ""       # text clips only
    font: str = ""
    font_px: int = 72
    color: str = "#ffffff"
    bold: bool = False
    italic: bool = False
    aa: bool = True      # text anti-aliasing
    filt: str = ""       # filter: grayscale / bright / saturated / lowlight
    filt_amt: int = 100  # filter strength in percent
    brightness: int = 0  # adjustments, -100 .. 100
    contrast: int = 0
    highlight: int = 0
    shadow: int = 0
    saturation: int = 0
    backlight: int = 0
    effect_key: str = ""
    brush: list = field(default_factory=list)
    transition_next: int = 0
    transition_prev: int = 0
    transition_kind: str = ""
    transition_dur: float = 0.0
    filt_hue: int = 0       # selected hue for the Color isolation filter (degrees)
    noise_reduction: bool = False
    custom_color: str = "#ffffff"
    custom_color_strength: int = 0
    light_curve: list = field(default_factory=lambda: [list(point) for point in DEFAULT_LIGHT_CURVE])
    transform_keyframes: dict = field(default_factory=dict)
    speed_keyframes: list = field(default_factory=list)
    speed_source_duration: float = 0.0
    speed_keyframe_basis: str = "timeline"
    volume_keyframes: list = field(default_factory=list)
    pitch_keyframes: list = field(default_factory=list)
    adjustment_keyframes: dict = field(default_factory=dict)
    light_curve_keyframes: list = field(default_factory=list)
    custom_color_keyframes: list = field(default_factory=list)
    audio_effect: str = "none"
    mask_type: str = ""
    mask_x: float = 0.0
    mask_y: float = 0.0
    mask_size: float = 70.0
    mask_rotation: float = 0.0
    mask_feather: float = 0.0
    mask_invert: bool = False
    mask_brush: list = field(default_factory=list)
    mask_keyframes: dict = field(default_factory=dict)

    def transform_at(self, local_time):
        return {prop: keyframe_value(self.transform_keyframes.get(prop), local_time,
                                     getattr(self, prop)) for prop in TRANSFORM_PROPERTIES}

    @property
    def end(self):
        return self.start + self.dur


class Project:
    def __init__(self):
        self.media, self.clips = {}, []
        self.nlayers = 4
        self.cw, self.ch = 1280, 720
        self.canvas_color = "#222222"
        self._ids = itertools.count(1)

    def new_id(self):
        return next(self._ids)

    def end(self):
        return max((c.end for c in self.clips), default=0.0)

    def get(self, cid):
        return next((c for c in self.clips if c.id == cid), None)

    def overlaps(self, layer, start, dur, ignore=None):
        def linked(a, b):
            return a.transition_next == b.id or a.transition_prev == b.id
        return any(o is not ignore and o.media.kind != "transition"
            and not (ignore is not None and linked(ignore, o)) and o.layer == layer
            and start < o.end - 1e-6 and start + dur > o.start + 1e-6 for o in self.clips)

    def insert_layer(self, layer):
        if self.nlayers >= MAX_LAYERS:
            return False
        for clip in self.clips:
            if clip.layer >= layer:
                clip.layer += 1
        self.nlayers += 1
        return True

    def free_start(self, layer, start, dur):
        start = max(0.0, start)
        while True:
            hit = next((o for o in self.clips if o.media.kind != "transition" and o.layer == layer and start < o.end - 1e-6
                        and start + dur > o.start + 1e-6), None)
            if hit is None:
                return start
            start = hit.end

    def fit(self, c, scale=None):
        """Display scale: 'contain' fit of the whole source in the canvas, times clip scale."""
        m = c.media
        scale = c.scale if scale is None else float(scale)
        if m.kind == "text":
            return scale          # text is drawn at its natural pixel size, not fitted to the canvas
        if m.kind == "audio" or not m.w or not m.h:
            return 1.0
        return min(self.cw / m.w, self.ch / m.h) * scale

    def clip_rect(self, c, x=None, y=None, scale=None):
        """The visible (cropped) area of a clip in canvas pixels, optionally at another offset."""
        m, s = c.media, self.fit(c, scale)
        x, y = (c.x if x is None else x), (c.y if y is None else y)
        kx, ky, kw, kh = c.crop or (0, 0, m.w, m.h)
        return QRectF(self.cw / 2 + x - s * m.w / 2 + s * kx, self.ch / 2 + y - s * m.h / 2 + s * ky,
                      s * kw, s * kh)

    def clips_dict(self):
        out = []
        for c in self.clips:
            special = c.media.kind == "text" or c.media.kind in SYNTHETIC_KINDS
            out.append({"id": c.id, "media": None if special else c.media.id,
                        "kind": c.media.kind, "name": c.media.name,
                        "layer": c.layer, "start": c.start, "in_pt": c.in_pt,
                        "dur": c.dur, "scale": c.scale, "x": c.x, "y": c.y,
                        "crop": list(c.crop) if c.crop else None, "volume": c.volume,
                        "muted": c.muted, "speed": c.speed, "pitch": c.pitch, "text": c.text,
                        "font": c.font, "font_px": c.font_px, "color": c.color, "bold": c.bold,
                        "italic": c.italic, "aa": c.aa, "filt": c.filt, "filt_amt": c.filt_amt,
                        "brightness": c.brightness, "contrast": c.contrast, "highlight": c.highlight,
                        "shadow": c.shadow, "saturation": c.saturation, "backlight": c.backlight,
                        "effect_key": c.effect_key, "filt_hue": c.filt_hue, "brush": c.brush,
                        "noise_reduction": c.noise_reduction,
                        "custom_color": c.custom_color,
                        "custom_color_strength": c.custom_color_strength,
                        "light_curve": c.light_curve,
                        "transform_keyframes": c.transform_keyframes,
                        "speed_keyframes": c.speed_keyframes,
                        "speed_source_duration": c.speed_source_duration,
                        "speed_keyframe_basis": c.speed_keyframe_basis,
                        "volume_keyframes": c.volume_keyframes,
                        "pitch_keyframes": c.pitch_keyframes,
                        "adjustment_keyframes": c.adjustment_keyframes,
                        "light_curve_keyframes": c.light_curve_keyframes,
                        "custom_color_keyframes": c.custom_color_keyframes,
                        "audio_effect": c.audio_effect, "mask_type": c.mask_type,
                        "mask_x": c.mask_x, "mask_y": c.mask_y, "mask_size": c.mask_size,
                        "mask_rotation": c.mask_rotation, "mask_feather": c.mask_feather,
                        "mask_invert": c.mask_invert, "mask_brush": c.mask_brush,
                        "mask_keyframes": c.mask_keyframes,
                        "transition_next": c.transition_next, "transition_prev": c.transition_prev,
                        "transition_kind": c.transition_kind, "transition_dur": c.transition_dur})
        return out

    def to_dict(self):
        media = [{"id": m.id, "path": m.path, "kind": m.kind, "name": m.name,
                  "noise_reduced_path": m.noise_reduced_path,
                  "noise_reduction_version": m.noise_reduction_version}
                 for m in self.media.values() if m.kind not in SYNTHETIC_KINDS]
        return {"media": media, "clips": self.clips_dict()}

    def export_args(self, out, export_w=None, export_h=None, export_fps=FPS,
                    encoder_preset="veryfast", encoder_crf="20", encoder_audio="aac", container=None):
        total = self.end()
        cw, ch = self.cw // 2 * 2, self.ch // 2 * 2
        export_w = self.cw if export_w is None else export_w
        export_h = self.ch if export_h is None else export_h
        export_w, export_h = max(2, int(export_w) // 2 * 2), max(2, int(export_h) // 2 * 2)
        export_fps = max(1, int(export_fps))
        container = (container or os.path.splitext(out)[1].lstrip(".") or "mp4").lower()
        bg_color = self.canvas_color.lstrip("#")
        args = ["-y", "-f", "lavfi", "-i", f"color=c=0x{bg_color}:s={cw}x{ch}:r={export_fps}:d={total:.3f}"]
        idx = {}
        input_index = 1
        for c in sorted(self.clips, key=lambda c: c.id):
            m = c.media
            if m.kind in ("filter", "effect", "transition"):
                continue
            if m.kind in ("image", "text", "brush"):
                args += ["-loop", "1", "-framerate", str(export_fps), "-t", f"{c.dur:.3f}", "-i", m.path]
            elif m.kind in ("video", "audio"):
                source_path = (m.noise_reduced_path if c.noise_reduction and
                               valid_processed_audio(m.noise_reduced_path) else m.path)
                args += ["-i", source_path]
            else:
                continue
            idx[c.id] = input_index
            input_index += 1

        fc, last = [], "0:v"
        visual = sorted((c for c in self.clips if c.media.kind != "audio"), key=lambda c: (-c.layer, c.start))
        for n, c in enumerate(visual):          # bottom layer first, top layer last
            m = c.media
            if m.kind == "transition":
                continue
            if m.kind in ("filter", "effect", "custom"):
                original, source, filtered = f"orig{n}", f"fxsrc{n}", f"fx{n}"
                fc.append(f"[{last}]split={3 if m.kind == 'custom' else 2}[{original}][{source}]"
                          f"{'[ovbase' + str(n) + ']' if m.kind == 'custom' else ''}")
                fc.append(f"[{original}]format=rgba[origfmt{n}]")
                filters = ",".join(layer_effect_filters(c, cw, ch))
                fc.append(f"[{source}]format=rgba,{filters}[{filtered}]")
                active = f"gte(T,{c.start:.6f})*lt(T,{c.end:.6f})"
                if m.kind == "effect" and c.effect_key == "glow" and c.filt_amt > 0:
                    fc.append(f"[origfmt{n}][{filtered}]blend=all_mode=glow:all_opacity=0.65[glow{n}]")
                    fc.append(f"[origfmt{n}][glow{n}]blend=all_expr='if({active},B,A)'[mixed{n}]")
                else:
                    # Strength is already mapped into the filter chain. Apply it only
                    # while the layer clip is active, without squaring its intensity.
                    expression = f"if({active},B,A)"
                    fc.append(f"[origfmt{n}][{filtered}]blend=all_expr='{expression}'[mixed{n}]")
                if m.kind == "custom":
                    kx, ky, kw, kh = c.crop or (0, 0, m.w, m.h)
                    scale = self.fit(c)
                    tw, th = max(2, round(kw * scale)), max(2, round(kh * scale))
                    x = max(0, round(cw / 2 + c.x - scale * m.w / 2 + scale * kx))
                    y = max(0, round(ch / 2 + c.y - scale * m.h / 2 + scale * ky))
                    if c.transform_keyframes:
                        local_t = f"(t-{c.start:.8f})"
                        unit_scale = scale / c.scale if abs(c.scale) > 1e-9 else 1.0
                        scale_expr = ffmpeg_keyframe_expr(
                            c.transform_keyframes.get("scale"), local_t, c.scale)
                        x_value = ffmpeg_keyframe_expr(c.transform_keyframes.get("x"), local_t, c.x)
                        y_value = ffmpeg_keyframe_expr(c.transform_keyframes.get("y"), local_t, c.y)
                        region_x = (f"({cw}/2+({x_value})-{unit_scale:.8f}*({scale_expr})*{m.w}/2"
                                    f"+{unit_scale:.8f}*({scale_expr})*{kx})")
                        region_y = (f"({ch}/2+({y_value})-{unit_scale:.8f}*({scale_expr})*{m.h}/2"
                                    f"+{unit_scale:.8f}*({scale_expr})*{ky})")
                        region_w = f"{unit_scale:.8f}*({scale_expr})*{kw}"
                        region_h = f"{unit_scale:.8f}*({scale_expr})*{kh}"
                        alpha = (f"if(gte(X,{region_x})*lt(X,({region_x})+({region_w}))"
                                 f"*gte(Y,{region_y})*lt(Y,({region_y})+({region_h})),255,0)")
                        fc.append(f"[mixed{n}]format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':"
                                  f"a='{alpha}'[region{n}]")
                        fc.append(f"[ovbase{n}][region{n}]overlay=x=0:y=0:"
                                  f"enable='between(t,{c.start:.6f},{c.end:.6f})'[b{n}]")
                    else:
                        tw, th = min(tw, cw - x), min(th, ch - y)
                        if tw <= 0 or th <= 0:
                            last = f"origfmt{n}"
                            continue
                        fc.append(f"[mixed{n}]crop={tw}:{th}:{x}:{y}[region{n}]")
                        fc.append(f"[ovbase{n}][region{n}]overlay=x={x}:y={y}:"
                                  f"enable='between(t,{c.start:.6f},{c.end:.6f})'[b{n}]")
                    last = f"b{n}"
                else:
                    # The active-layer blend above already produced `mixed`. Keep it
                    # as the next compositing input; rebuilding the blend here would
                    # bypass the glow-specific pass and apply its unblurred source.
                    last = mixed
                continue
            i, s = idx[c.id], self.fit(c)
            kx, ky, kw, kh = c.crop or (0, 0, m.w, m.h)
            tw, th = max(2, round(kw * s)), max(2, round(kh * s))
            X = round(cw / 2 + c.x - s * m.w / 2 + s * kx)
            Y = round(ch / 2 + c.y - s * m.h / 2 + s * ky)
            parts = []
            if m.kind == "video":
                parts.append(f"trim=start={c.in_pt:.3f}:duration={clip_source_duration(c):.6f}")
            parts.append("setpts=PTS-STARTPTS")
            if m.kind == "video" and c.speed_keyframes:
                output_time = ffmpeg_output_time_expr(c.speed_keyframes, "T", c.speed)
                parts.append(f"setpts='{output_time}/TB'")
            elif m.kind == "video" and abs(c.speed - 1.0) > 1e-6:
                parts.append(f"setpts=(PTS-STARTPTS)/{c.speed:.5f}")
            parts.append(f"fps={export_fps}")
            if c.crop:
                parts.append(f"crop={kw}:{kh}:{kx}:{ky}")
            if c.transform_keyframes.get("scale"):
                unit_scale = s / c.scale if abs(c.scale) > 1e-9 else 1.0
                local_scale = ffmpeg_keyframe_expr(c.transform_keyframes["scale"], "t", c.scale)
                width_expr = f"max(2,round({kw}*{unit_scale:.8f}*({local_scale})/2)*2)"
                height_expr = f"max(2,round({kh}*{unit_scale:.8f}*({local_scale})/2)*2)"
                parts.append(f"scale=w='{width_expr}':h='{height_expr}':eval=frame" +
                             (":flags=neighbor" if m.kind == "text" and not c.aa else ""))
            else:
                parts.append(f"scale={tw}:{th}" + (":flags=neighbor" if m.kind == "text" and not c.aa else ""))
            parts += export_color_filters(c)
            if m.kind == "brush":
                parts.append("format=rgba")
            mask_filter = _clip_mask_filter(c, tw, th)
            if mask_filter:
                parts.append(mask_filter)
            parts.append(f"setpts=PTS+{c.start:.3f}/TB")
            fc.append(f"[{i}:v]" + ",".join(parts) + f"[v{n}]")
            if c.transform_keyframes:
                local_t = f"(t-{c.start:.8f})"
                unit_scale = s / c.scale if abs(c.scale) > 1e-9 else 1.0
                scale_expr = ffmpeg_keyframe_expr(c.transform_keyframes.get("scale"), local_t, c.scale)
                x_value = ffmpeg_keyframe_expr(c.transform_keyframes.get("x"), local_t, c.x)
                y_value = ffmpeg_keyframe_expr(c.transform_keyframes.get("y"), local_t, c.y)
                x_position = (f"({cw}/2+({x_value})-{unit_scale:.8f}*({scale_expr})*{m.w}/2"
                              f"+{unit_scale:.8f}*({scale_expr})*{kx})")
                y_position = (f"({ch}/2+({y_value})-{unit_scale:.8f}*({scale_expr})*{m.h}/2"
                              f"+{unit_scale:.8f}*({scale_expr})*{ky})")
                if c.transition_next and c.transition_kind in ("slide_left", "slide_right"):
                    d = max(0.05, c.transition_dur)
                    t0 = c.end - d
                    progress = f"min(1,max(0,(t-{t0:.6f})/{d:.6f}))"
                    sign = "-" if c.transition_kind == "slide_left" else "+"
                    x_position = f"({x_position}){sign}({cw}+overlay_w)*{progress}"
                elif c.transition_prev and c.transition_kind in ("slide_left", "slide_right"):
                    d = max(0.05, c.transition_dur)
                    progress = f"min(1,max(0,(t-{c.start:.6f})/{d:.6f}))"
                    sign = "+" if c.transition_kind == "slide_left" else "-"
                    x_position = f"({x_position}){sign}({cw}+overlay_w)*(1-{progress})"
                x_expr, y_expr = f"'{x_position}'", f"'{y_position}'"
            else:
                x_expr, y_expr = str(X), str(Y)
                if c.transition_next and c.transition_kind in ("slide_left", "slide_right"):
                    d = max(0.05, c.transition_dur)
                    t0 = c.end - d
                    progress = f"min(1,max(0,(t-{t0:.6f})/{d:.6f}))"
                    sign = "-" if c.transition_kind == "slide_left" else "+"
                    x_expr = f"'{X}{sign}({cw + tw})*{progress}'"
                elif c.transition_prev and c.transition_kind in ("slide_left", "slide_right"):
                    d = max(0.05, c.transition_dur)
                    progress = f"min(1,max(0,(t-{c.start:.6f})/{d:.6f}))"
                    sign = "+" if c.transition_kind == "slide_left" else "-"
                    x_expr = f"'{X}{sign}({cw + tw})*(1-{progress})'"
            fc.append(f"[{last}][v{n}]overlay=x={x_expr}:y={y_expr}:eof_action=pass:"
                      f"enable='between(t,{c.start:.3f},{c.end:.3f})'[b{n}]")
            last = f"b{n}"
        fc.append(f"[{last}]scale={export_w}:{export_h}:force_original_aspect_ratio=decrease,"
                  f"pad={export_w}:{export_h}:(ow-iw)/2:(oh-ih)/2:color=0x{bg_color},format=yuv420p[vout]")

        aud = []
        for c in sorted(self.clips, key=lambda c: c.id):
            m = c.media
            if (m.kind in ("video", "audio") and m.has_audio and not c.muted
                    and clip_max_volume(c) > 0):
                ms = round(c.start * 1000)
                output_label = f"a{len(aud)}"
                if c.speed_keyframes or c.pitch_keyframes:
                    ramp_label = f"aramp{c.id}"
                    append_speed_ramp_audio(fc, f"{idx[c.id]}:a", ramp_label, c,
                                            f"ar{c.id}_", c.in_pt)
                    chain = []
                    input_label = f"[{ramp_label}]"
                else:
                    chain = [f"atrim=start={c.in_pt:.3f}:duration={clip_source_duration(c):.6f}",
                             "asetpts=PTS-STARTPTS"]
                    if c.volume_keyframes:
                        chain += audio_fx_filters(c.speed, c.pitch, 1.0)
                        chain.append(f"volume='max(0,min(3,{volume_keyframe_expr(c)}))':eval=frame")
                        if clip_max_volume(c) > 1.0:
                            chain.append(LIMITER)
                    else:
                        chain += audio_fx_filters(c.speed, c.pitch, c.volume)
                    chain += audio_effect_filters(getattr(c, "audio_effect", "none"))
                    if c.audio_effect != "none":
                        chain.append(f"atrim=duration={c.dur:.6f}")
                    input_label = f"[{idx[c.id]}:a]"
                if c.transition_next and c.transition_kind in ("slide_left", "slide_right"):
                    fade = max(0.05, c.transition_dur)
                    chain.append(f"afade=t=out:st={max(0.0, c.dur - fade):.3f}:d={fade:.3f}")
                elif c.transition_prev and c.transition_kind in ("slide_left", "slide_right"):
                    fade = max(0.05, c.transition_dur)
                    chain.append(f"afade=t=in:st=0:d={fade:.3f}")
                chain.append(f"adelay={ms}:all=1")
                fc.append(input_label + ",".join(chain) + f"[{output_label}]")
                aud.append(f"[{output_label}]")
        if aud:
            boosted = any(c.volume > 1.0 for c in self.clips)
            chain = (f"{aud[0]}anull" if len(aud) == 1 else
                     "".join(aud) + f"amix=inputs={len(aud)}:duration=longest:normalize=0")
            if boosted or len(aud) > 1:
                chain += "," + LIMITER
            fc.append(chain + "[aout]")

        args += ["-filter_complex", ";".join(fc), "-map", "[vout]"]
        if aud:
            args += ["-map", "[aout]"]
        else:
            args += ["-an"]
        if container == "webm":
            args += ["-c:v", "libvpx-vp9", "-deadline", "good", "-cpu-used", "4",
                     "-crf", "32", "-b:v", "0", "-pix_fmt", "yuv420p"]
            if aud:
                args += ["-c:a", "libopus", "-b:a", "192k"]
        else:
            args += ["-c:v", "libx264", "-preset", encoder_preset,
                     "-crf", str(encoder_crf), "-pix_fmt", "yuv420p"]
            if aud:
                args += ["-c:a", encoder_audio]
        args += ["-r", str(export_fps), "-s", f"{export_w}x{export_h}", "-t", f"{total:.3f}", out]
        return args, total


# ----------------------------------------------------------------- media box
class MediaList(QListWidget):
    """Imported media. Drag an item from here onto a timeline layer."""

    def __init__(self):
        super().__init__()
        self.setViewMode(QListView.IconMode)
        self.setIconSize(QSizeF(120, 70).toSize())
        self.setGridSize(QSizeF(136, 104).toSize())
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setWordWrap(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setDefaultDropAction(Qt.CopyAction)

    def mimeTypes(self):
        return [MIME]

    def mimeData(self, items):
        md = QMimeData()
        if items:
            md.setData(MIME, str(items[0].data(Qt.UserRole)).encode())
        return md


# ----------------------------------------------------------------- timeline
class Timeline(QWidget):
    """Layers (rows). Drag clips to move, drag clip edges to trim, click ruler to seek."""
    seekRequested = Signal(float)
    selectionChanged = Signal(int)
    multiSelectionChanged = Signal(object)
    changed = Signal()
    mediaDropped = Signal(int, int, float)
    zoomChanged = Signal(float)
    contextRequested = Signal(int, int, float, QPoint)

    def __init__(self, project):
        super().__init__()
        self.p = project
        self.pps = 60.0
        self.playhead = 0.0
        self.sel = -1
        self.selected_ids = set()
        self.scroll_x = 0
        self.drag = None
        self.ghost = None
        self.snap_on = True        # clip snapping (magnet button)
        self.ph_snap_on = True     # playhead snapping (playhead button)
        self.drag_key = None
        self.edge_snap_on = True   # playhead snaps to clip starts / ends
        self.snap_note = ""
        self.snap_line_x = None
        self.high_contrast = False
        self.ph_unit = 0.001       # playhead snapping unit in seconds
        self.time_nd = 3           # digits shown after the seconds
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.refresh_size()

    # geometry
    def tx(self, t):
        return LABEL_W + t * self.pps

    def xt(self, x):
        return max(0.0, (x - LABEL_W) / self.pps)

    def row_of(self, y):
        if y < 0:
            return 0
        top = 0
        for row in range(self.p.nlayers):
            if y < top + self.row_height(row):
                return row
            top += self.row_height(row)
        return self.p.nlayers

    def row_height(self, row):
        clips = [c for c in self.p.clips if c.layer == row]
        compact = ("audio", "custom", "brush", "filter", "effect", "transition")
        if not clips or any(c.media.kind not in compact for c in clips):
            return ROW_H
        if self.drag and self.drag.get("mode") in ("box_pending", "box"):
            return AUDIO_ROW_H
        if any(c.id == self.sel or c.id in self.selected_ids for c in clips):
            return ROW_H
        return AUDIO_ROW_H

    def row_y(self, row):
        return sum(self.row_height(i) for i in range(min(row, self.p.nlayers)))

    def clip_rect(self, c):
        if c.media.kind == "transition":
            return self.transition_marker_rect(c)
        h = self.row_height(c.layer)
        return QRectF(self.tx(c.start), self.row_y(c.layer) + 3, c.dur * self.pps, h - 6)

    def transition_marker_rect(self, c):
        h = self.row_height(c.layer)
        size = min(22, h - 6)
        center = self.tx(c.start + c.dur / 2)
        return QRectF(center - size / 2, self.row_y(c.layer) + (h - size) / 2 - 1, size, size)

    def refresh_size(self):
        w = LABEL_W + max(self.p.end() + 10, 30) * self.pps
        h = sum(self.row_height(i) for i in range(self.p.nlayers)) + ROW_H + 4
        self.setMinimumSize(int(min(w, 16_000_000)), int(h))
        self.update()

    def set_high_contrast(self, enabled):
        self.high_contrast = bool(enabled)
        self.update()

    def clip_at(self, pos):
        for c in reversed(self.p.clips):
            if c.media.kind == "transition" and self.transition_marker_rect(c).contains(pos):
                return c
        for c in reversed(self.p.clips):
            if c.media.kind == "transition":
                continue
            if self.clip_rect(c).contains(pos):
                return c
        return None

    def keyframe_times(self, c):
        times = {round(float(point[0]), 5)
                 for points in c.transform_keyframes.values() for point in points
                 if len(point) >= 2 and 0 <= float(point[0]) <= c.dur}
        times.update(round(float(point[0]), 5) for point in c.speed_keyframes
                     if len(point) >= 2 and 0 <= float(point[0]) <= c.dur)
        times.update(round(float(point[0]), 5)
                     for points in (c.volume_keyframes, c.pitch_keyframes) for point in points
                     if len(point) >= 2 and 0 <= float(point[0]) <= c.dur)
        times.update(round(float(point[0]), 5)
                     for points in c.adjustment_keyframes.values() for point in points
                     if len(point) >= 2 and 0 <= float(point[0]) <= c.dur)
        times.update(round(float(point[0]), 5) for point in c.light_curve_keyframes
                     if len(point) >= 2 and 0 <= float(point[0]) <= c.dur)
        times.update(round(float(point[0]), 5) for point in c.custom_color_keyframes
                     if len(point) >= 2 and 0 <= float(point[0]) <= c.dur)
        times.update(round(float(point[0]), 5)
                     for points in c.mask_keyframes.values() for point in points
                     if len(point) >= 2 and 0 <= float(point[0]) <= c.dur)
        return sorted(times)

    def keyframe_at(self, c, pos):
        """Return the clip-local time of a keyframe diamond under the pointer."""
        if c is None or c.media.kind == "transition":
            return None
        rect = self.clip_rect(c)
        if abs(pos.y() - rect.center().y()) > 9:
            return None
        times = self.keyframe_times(c)
        if not times:
            return None
        local_time = min(times, key=lambda t: abs(self.tx(c.start + t) - pos.x()))
        return local_time if abs(self.tx(c.start + local_time) - pos.x()) <= 9 else None

    def keyframe_clip_at(self, pos):
        for c in reversed(self.p.clips):
            local_time = self.keyframe_at(c, pos)
            if local_time is not None:
                return c, local_time
        return None, None

    def begin_keyframe_drag(self, c, local_time, pos):
        snapshot = {
            "transform": json.loads(json.dumps(c.transform_keyframes)),
            "speed": json.loads(json.dumps(c.speed_keyframes)),
            "volume": json.loads(json.dumps(c.volume_keyframes)),
            "pitch": json.loads(json.dumps(c.pitch_keyframes)),
            "adjustment": json.loads(json.dumps(c.adjustment_keyframes)),
            "curve": json.loads(json.dumps(c.light_curve_keyframes)),
            "color": json.loads(json.dumps(c.custom_color_keyframes)),
            "mask": json.loads(json.dumps(c.mask_keyframes)),
        }
        tolerance = 1e-4
        refs = []
        for prop, points in snapshot["transform"].items():
            refs.extend(("transform", prop, i) for i, point in enumerate(points)
                        if len(point) >= 2 and abs(float(point[0]) - local_time) <= tolerance)
        for group in ("speed", "volume", "pitch"):
            refs.extend((group, None, i) for i, point in enumerate(snapshot[group])
                        if len(point) >= 2 and abs(float(point[0]) - local_time) <= tolerance)
        for prop, points in snapshot["adjustment"].items():
            refs.extend(("adjustment", prop, i) for i, point in enumerate(points)
                        if len(point) >= 2 and abs(float(point[0]) - local_time) <= tolerance)
        for prop, points in snapshot["mask"].items():
            refs.extend(("mask", prop, i) for i, point in enumerate(points)
                        if len(point) >= 2 and abs(float(point[0]) - local_time) <= tolerance)
        for group in ("curve", "color"):
            refs.extend((group, None, i) for i, point in enumerate(snapshot[group])
                        if len(point) >= 2 and abs(float(point[0]) - local_time) <= tolerance)
        if not refs:
            return False
        ripple_later = [(item.id, item.start) for item in self.p.clips
                        if item.id != c.id and item.layer == c.layer
                        and item.start >= c.start + c.dur - 1e-6]
        self.drag_key = f"keyframe:{c.id}"
        self.drag = {
            "mode": "keyframe", "clip": c, "origin_x": pos.x(),
            "origin_time": float(local_time), "last_time": float(local_time),
            "start": c.start, "dur": c.dur,
            "speed_source_duration": c.speed_source_duration,
            "snapshot": snapshot, "refs": refs, "ripple_later": ripple_later,
        }
        set_temporary_cursor("resize_h")
        return True

    def move_keyframe_drag(self, drag, x):
        c = drag["clip"]
        state = drag["snapshot"]
        tracks = {
            "transform": json.loads(json.dumps(state["transform"])),
            "speed": json.loads(json.dumps(state["speed"])),
            "volume": json.loads(json.dumps(state["volume"])),
            "pitch": json.loads(json.dumps(state["pitch"])),
            "adjustment": json.loads(json.dumps(state["adjustment"])),
            "curve": json.loads(json.dumps(state["curve"])),
            "color": json.loads(json.dumps(state["color"])),
            "mask": json.loads(json.dumps(state["mask"])),
        }
        target = round((self.xt(x) - drag["start"]) * FPS) / FPS
        max_time = max(0.0, math.floor(drag["dur"] * FPS + 1e-8) / FPS)
        target = min(max(0.0, target), max_time)
        lower, upper = 0.0, max_time
        frame = 1.0 / FPS
        refs_by_track = {}
        for group, prop, index in drag["refs"]:
            key = (group, prop)
            refs_by_track.setdefault(key, []).append(index)
        for (group, prop), indices in refs_by_track.items():
            points = (tracks[group].get(prop, []) if group in ("transform", "adjustment", "mask")
                      else tracks[group])
            for index in indices:
                previous = [float(point[0]) for i, point in enumerate(points)
                            if i not in indices and float(point[0]) < drag["origin_time"] - 1e-5]
                following = [float(point[0]) for i, point in enumerate(points)
                            if i not in indices and float(point[0]) > drag["origin_time"] + 1e-5]
                if previous:
                    lower = max(lower, max(previous) + frame)
                if following:
                    upper = min(upper, min(following) - frame)
        if lower > upper:
            target = drag["origin_time"]
        else:
            target = min(max(target, lower), upper)
        target = min(round(target * FPS) / FPS, max_time)
        if abs(target - drag["last_time"]) < 0.5 / FPS:
            return
        for group, prop, index in drag["refs"]:
            points = (tracks[group].get(prop, []) if group in ("transform", "adjustment", "mask")
                      else tracks[group])
            if index < len(points):
                points[index][0] = target
        c.transform_keyframes = tracks["transform"]
        c.speed_keyframes = tracks["speed"]
        c.volume_keyframes = tracks["volume"]
        c.pitch_keyframes = tracks["pitch"]
        c.adjustment_keyframes = tracks["adjustment"]
        c.light_curve_keyframes = tracks["curve"]
        c.custom_color_keyframes = tracks["color"]
        c.mask_keyframes = tracks["mask"]
        c.speed_source_duration = drag["speed_source_duration"]
        drag["last_time"] = target
        self.update()
        self.changed.emit()

    def snap(self, t, dur=0.0, ignore=None):
        """Snap a time (and optionally the clip's far edge) to the playhead / other clips."""
        self.snap_line_x = None
        if not self.snap_on:
            return t
        if isinstance(ignore, (set, list, tuple)):
            ignored = {item if isinstance(item, int) else item.id for item in ignore}
        else:
            ignored = {ignore.id} if ignore is not None else set()
        th = 8 / self.pps
        cands = [0.0, self.playhead]
        for o in self.p.clips:
            if o.id not in ignored:
                cands += [o.start, o.end]

        def mark_source(edge):
            if any(abs(edge - source) < 1e-8 for clip in self.p.clips if clip.id not in ignored
                   for source in (clip.start, clip.end)):
                self.snap_line_x = self.tx(edge)

        for cnd in cands:
            if abs(t - cnd) < th:
                mark_source(cnd)
                return cnd
            if dur and abs(t + dur - cnd) < th:
                mark_source(cnd)
                return cnd - dur
        return round(t, 3)

    def emit_seek(self, x):
        """Playhead drag / click. It sticks to the start and end of every clip (edge snapping); away
        from the edges it lands on a multiple of the snapping unit (playhead snapping)."""
        t = self.xt(x)
        self.snap_note = ""
        if self.edge_snap_on and self.p.clips:
            th = 8 / self.pps
            edges = [0.0] + [o.start for o in self.p.clips] + [o.end for o in self.p.clips]
            near = min(edges, key=lambda k: abs(k - t))
            if abs(near - t) < th:
                self.snap_note = "clip edge"
                self.seekRequested.emit(round(near, 9))
                return
        if self.ph_snap_on:
            t = round(round(t / self.ph_unit) * self.ph_unit, 9)
        self.seekRequested.emit(t)

    # painting
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W, n = self.width(), self.p.nlayers
        x0, x1 = ev.rect().left(), ev.rect().right()
        p.fillRect(self.rect(), QColor(theme_color("#090711")))
        for i in range(n):
            y, h = self.row_y(i), self.row_height(i)
            p.fillRect(QRectF(0, y, W, h - 2),
                       QColor(theme_color("#100c1b") if i % 2 == 0 else theme_color("#0d0a17")))
        p.fillRect(QRectF(0, self.row_y(n), W, ROW_H - 2), QColor(theme_color("#0d0a17")))
        p.setPen(QColor(theme_contrast_text() if self.high_contrast else theme_color("#8290b4")))
        p.drawText(QRectF(self.scroll_x + LABEL_W + 10, self.row_y(n), 400, ROW_H),
                   Qt.AlignVCenter, "Drop here to add a new layer")
        # clips
        for c in self.p.clips:
            if c.media.kind == "transition":
                r = self.transition_marker_rect(c)
                selected_color = c.id == self.sel or c.id in self.selected_ids
                color = QColor(theme_color("#ff782e") if selected_color else COLORS["transition"])
                color.setAlpha(245 if selected_color else 105)
                p.setPen(QPen(QColor(theme_color("#fff0e6")) if selected_color else QColor(theme_color("#cb8052")),
                              2 if selected_color else 1))
                p.setBrush(color)
                p.drawRoundedRect(r, 3, 3)
                p.setPen(QColor(theme_color("#ffffff")))
                p.drawText(r, Qt.AlignCenter, "←" if c.transition_kind == "slide_left" else "→")
                continue
            r, sel = self.clip_rect(c), c.id == self.sel or c.id in self.selected_ids
            col = QColor(COLORS[c.media.kind])
            p.setPen(QPen(QColor(theme_color("#ff9a52")) if sel else col.darker(150), 2 if sel else 1))
            p.setBrush(col)
            p.drawRoundedRect(r, 5, 5)
            p.save()
            if c.media.kind == "audio" and sel:
                title_rect = QRectF(r.left() + 1, r.top() + 1, max(0, r.width() - 2), 15)
                title_bg = QColor(theme_color("#11101a"))
                title_bg.setAlpha(205)
                p.setPen(Qt.NoPen)
                p.setBrush(title_bg)
                p.drawRoundedRect(title_rect, 3, 3)
                p.setClipRect(title_rect.adjusted(4, 0, -3, 0))
                p.setPen(QColor(theme_color("#f5f3ff")))
                title = ("[muted] " if c.muted else "") + c.media.name
                p.drawText(title_rect.adjusted(4, 0, -4, 0), Qt.AlignVCenter | Qt.AlignLeft, title)
            else:
                p.setClipRect(r.adjusted(5, 0, -5, 0))
                p.setPen(Qt.white)
                p.drawText(r.adjusted(8, 0, -8, 0), Qt.AlignVCenter | Qt.AlignLeft,
                           ("[muted] " if c.muted else "") + (f"{c.speed:.2f}x " if c.speed != 1 else "") + c.media.name)
            p.restore()
            if c.media.kind == "audio" and sel and c.media.waveform:
                p.save()
                p.setClipRect(r.adjusted(3, 17, -3, -2))
                samples = c.media.waveform
                rate = WAVEFORM_HZ
                src_start = max(0, int(c.in_pt * rate))
                src_end = min(len(samples), int((c.in_pt + clip_source_duration(c)) * rate))
                span = max(1, src_end - src_start)
                pixels = max(1, int(r.width() - 8))
                wave_top, wave_bottom = r.top() + 18, r.bottom() - 3
                mid_y = (wave_top + wave_bottom) / 2
                amp_h = max(2.0, (wave_bottom - wave_top) * 0.45)
                bar_step = 6
                wave_pen = QColor(theme_color("#f7f4ff"))
                wave_pen.setAlpha(245)
                p.setPen(QPen(wave_pen, 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                first_px = max(0, int((x0 - r.left() - 4) // bar_step) * bar_step)
                last_px = min(pixels, int(x1 - r.left() - 3))
                for px in range(first_px, last_px, bar_step):
                    if c.speed_keyframes:
                        output_a = c.dur * px / pixels
                        output_b = c.dur * min(pixels, px + bar_step) / pixels
                        a = src_start + int(clip_source_at_output(c, output_a) * rate)
                        b = src_start + int(clip_source_at_output(c, output_b) * rate)
                    else:
                        a = src_start + int(span * px / pixels)
                        b = src_start + max(int(span * (px + bar_step) / pixels),
                                            int(span * px / pixels) + 1)
                    b = min(src_end, max(a + 1, b))
                    peak = max(samples[a:b], default=0.0)
                    # Preserve absolute amplitude: normalizing to the clip maximum
                    # made quiet room noise look as loud as transients and beats.
                    peak = min(1.0, max(0.0, peak))
                    height = max(1.0, (peak ** 0.78) * amp_h)
                    x = r.left() + 4 + px
                    p.drawLine(QPointF(x, mid_y - height), QPointF(x, mid_y + height))
                p.restore()
            key_times = self.keyframe_times(c)
            if key_times:
                p.setPen(QPen(QColor(theme_color("#fff1e8")) if sel else QColor(theme_color("#9eabc8")),
                              1.2))
                p.setBrush(QColor(theme_color("#ff7a32")))
                cy = r.center().y()
                for local_time in key_times:
                    cx = self.tx(c.start + local_time)
                    diamond = QPolygonF([QPointF(cx, cy - 4.5), QPointF(cx + 4.5, cy),
                                         QPointF(cx, cy + 4.5), QPointF(cx - 4.5, cy)])
                    p.drawPolygon(diamond)
            if sel:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("white"))
                p.drawRect(QRectF(r.left(), r.top() + 6, 4, r.height() - 12))
                p.drawRect(QRectF(r.right() - 4, r.top() + 6, 4, r.height() - 12))
        if self.ghost:
            row, t, dur = self.ghost
            ghost_h = self.row_height(row) if row < n else ROW_H
            p.setPen(QPen(QColor(theme_color("#d85a25")), 2, Qt.DashLine))
            p.setBrush(QColor(216, 90, 37, 48))
            p.drawRect(QRectF(self.tx(t), self.row_y(row) + 3, dur * self.pps, ghost_h - 6))
        if self.drag and self.drag.get("mode") == "box" and self.drag.get("box_rect"):
            p.setPen(QPen(QColor(theme_color("#ff9a52")), 1, Qt.DashLine))
            p.setBrush(QColor(216, 90, 37, 42))
            p.drawRect(self.drag["box_rect"])
        # layer labels (stay visible while scrolling)
        for i in range(n):
            y, h = self.row_y(i), self.row_height(i)
            p.fillRect(QRectF(self.scroll_x, y, LABEL_W, h - 2), QColor(theme_color("#191326")))
            kind = next((c.media.kind for c in self.p.clips if c.layer == i), "video")
            p.fillRect(QRectF(self.scroll_x, y, 4, h - 2), QColor(COLORS[kind]))
            p.setPen(QColor(theme_color("#cbd5ee")))
            p.drawText(QRectF(self.scroll_x + 10, y, LABEL_W - 10, h - 2), Qt.AlignVCenter,
                       f"Layer {i + 1}")
        # playhead
        x = self.tx(self.playhead)
        p.setPen(QPen(QColor(theme_color("#d85a25")), 2))
        p.drawLine(int(x), 0, int(x), self.height())
        if self.snap_line_x is not None:
            guide = QPen(QColor(theme_color("#ffe08a")), 1.5, Qt.DashLine)
            guide.setCosmetic(True)
            p.setPen(guide)
            p.drawLine(int(self.snap_line_x), 0, int(self.snap_line_x), self.height())

    # mouse
    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        pos = e.position()
        if pos.x() - self.scroll_x < LABEL_W:
            return
        c, keyframe_time = self.keyframe_clip_at(pos)
        if c is not None:
            if self.sel != c.id or self.selected_ids != {c.id}:
                self.selected_ids = {c.id}
                self.selectionChanged.emit(c.id)
            self.update()
            if self.begin_keyframe_drag(c, keyframe_time, pos):
                return
        c = self.clip_at(pos)
        if c is None:
            self.drag = {"mode": "box_pending", "anchor": pos, "px": pos.x(), "py": pos.y(),
                         "old_selection": set(self.selected_ids)}
            return
        r = self.clip_rect(c)
        mode = "move"
        if r.width() > 18:
            if abs(pos.x() - r.left()) <= 6:
                mode = "trim_l"
            elif abs(pos.x() - r.right()) <= 6:
                mode = "trim_r"
        if c.media.kind == "transition" or c.transition_next or c.transition_prev:
            mode = "move"
        is_multi = c.id in self.selected_ids and len(self.selected_ids) > 1
        if is_multi:
            selected = set(self.selected_ids)
        else:
            selected = {c.id}
            self.selected_ids = selected
            self.selectionChanged.emit(c.id)
        if len(selected) > 1:
            self.multiSelectionChanged.emit(sorted(selected))
        self.update()
        self.drag_key = f"{mode}:{c.id}"
        self.drag = {"mode": mode, "clip": c, "px": pos.x(), "start": c.start, "in": c.in_pt,
                     "dur": c.dur, "layer": c.layer,
                     "keyframes": json.loads(json.dumps(c.transform_keyframes)),
                     "speed_keyframes": json.loads(json.dumps(c.speed_keyframes)),
                     "speed_source_duration": c.speed_source_duration,
                     "volume_keyframes": json.loads(json.dumps(c.volume_keyframes)),
                     "pitch_keyframes": json.loads(json.dumps(c.pitch_keyframes)),
                     "edit_keyframes": (json.loads(json.dumps(c.adjustment_keyframes)),
                                        json.loads(json.dumps(c.light_curve_keyframes)),
                                         json.loads(json.dumps(c.custom_color_keyframes))),
                      "mask_keyframes": json.loads(json.dumps(c.mask_keyframes))}
        if is_multi:
            linked, pending = set(selected), [self.p.get(cid) for cid in selected]
            pending = [item for item in pending if item is not None]
        elif mode == "move" and (c.transition_next or c.transition_prev or c.media.kind == "transition"):
            linked, pending = {c.id}, [c]
        else:
            linked, pending = {c.id}, []
        if pending:
            while pending:
                item = pending.pop()
                for partner_id in (item.transition_next, item.transition_prev):
                    partner = self.p.get(partner_id)
                    if partner and partner.id not in linked:
                        linked.add(partner.id)
                        pending.append(partner)
                for marker in self.p.clips:
                    if marker.media.kind == "transition" and item.id in (marker.transition_prev, marker.transition_next) and marker.id not in linked:
                        linked.add(marker.id)
                        pending.append(marker)
        if len(linked) > 1:
            self.drag["group"] = [(item.id, item.start, item.layer, item.dur, item.in_pt)
                                   for item in self.p.clips if item.id in linked]
            self.drag["group_keyframes"] = {
                item.id: json.loads(json.dumps(item.transform_keyframes))
                for item in self.p.clips if item.id in linked}
            self.drag["group_speed"] = {
                item.id: (json.loads(json.dumps(item.speed_keyframes)), item.speed_source_duration)
                for item in self.p.clips if item.id in linked}
            self.drag["group_audio_keys"] = {
                item.id: (json.loads(json.dumps(item.volume_keyframes)),
                          json.loads(json.dumps(item.pitch_keyframes)))
                for item in self.p.clips if item.id in linked}
            self.drag["group_edit_keys"] = {
                item.id: (json.loads(json.dumps(item.adjustment_keyframes)),
                          json.loads(json.dumps(item.light_curve_keyframes)),
                          json.loads(json.dumps(item.custom_color_keyframes)))
                for item in self.p.clips if item.id in linked}
            self.drag["group_mask_keys"] = {
                item.id: json.loads(json.dumps(item.mask_keyframes))
                for item in self.p.clips if item.id in linked}

    def mouseMoveEvent(self, e):
        pos, d = e.position(), self.drag
        if d is None:
            if self.keyframe_clip_at(pos)[0] is not None:
                set_temporary_cursor("resize_h")
                return
            c = self.clip_at(pos)
            edge = False
            if c:
                r = self.clip_rect(c)
                edge = r.width() > 18 and (abs(pos.x() - r.left()) <= 6 or abs(pos.x() - r.right()) <= 6)
            set_temporary_cursor("resize_h" if edge else None)
            return
        if d["mode"] == "seek":
            self.emit_seek(pos.x())
            return
        if d["mode"] == "box_pending":
            if (pos - d["anchor"]).manhattanLength() >= 5:
                d["mode"] = "box"
            else:
                return
        if d["mode"] == "box":
            d["box_rect"] = QRectF(d["anchor"], pos).normalized()
            rect = d["box_rect"]
            self.selected_ids = {item.id for item in self.p.clips if self.clip_rect(item).intersects(rect)}
            self.sel = next(iter(self.selected_ids)) if len(self.selected_ids) == 1 else -1
            if len(self.selected_ids) <= 1:
                self.selectionChanged.emit(self.sel)
            else:
                self.multiSelectionChanged.emit(sorted(self.selected_ids))
            self.refresh_size()
            self.update()
            return
        if d["mode"] == "keyframe":
            self.move_keyframe_drag(d, pos.x())
            return
        c, p = d["clip"], self.p
        img = c.media.kind in ("image", "text")
        extendable = c.media.kind in ("brush", "filter", "effect", "custom")
        others = [o for o in p.clips if o is not c and o.media.kind != "transition" and o.layer == c.layer]
        if d["mode"] == "move":
            ignored = {entry[0] for entry in d.get("group", [])} if d.get("group") else c
            ns = self.snap(max(0.0, d["start"] + (pos.x() - d["px"]) / self.pps), c.dur, ignored)
            ns = max(0.0, ns)
            row = max(0, self.row_of(pos.y()))
            if row >= p.nlayers and p.nlayers < MAX_LAYERS:
                p.nlayers += 1
                self.refresh_size()
            row = min(row, p.nlayers - 1)
            if d.get("group"):
                minimum_delta = max(-start for _, start, _, _, _ in d["group"])
                delta_t = max(ns - d["start"], minimum_delta)
                delta_layer = row - d["layer"]
                group = [(p.get(cid), start + delta_t, layer + delta_layer, dur, in_pt, layer)
                         for cid, start, layer, dur, in_pt in d["group"]]
                valid = all(item is not None and target_layer >= 0
                            for item, _, target_layer, _, _, _ in group)
                if valid:
                    group_ids = {g[0] for g in d["group"]}
                    conflicts = [other for item, target_start, target_layer, dur, _, _ in group
                                 for other in p.clips if other.id not in group_ids
                                 and other.media.kind != "transition" and other.layer == target_layer
                                 and target_start < other.end - 1e-6 and target_start + dur > other.start + 1e-6]
                    if conflicts and delta_layer != 0:
                        valid = p.insert_layer(min(target_layer for _, _, target_layer, _, _, _ in group))
                    elif conflicts:
                        valid = False
                    remaining_conflicts = [other for item, target_start, target_layer, dur, _, _ in group
                                           for other in p.clips if other.id not in group_ids
                                           and other.media.kind != "transition" and other.layer == target_layer
                                           and target_start < other.end - 1e-6
                                           and target_start + dur > other.start + 1e-6]
                    internal_conflicts = any(a[0].media.kind != "transition"
                                             and b[0].media.kind != "transition"
                                             and a[2] == b[2] and a[1] < b[1] + b[3] - 1e-6
                                             and a[1] + a[3] > b[1] + 1e-6
                                             for index, a in enumerate(group)
                                             for b in group[index + 1:])
                    if valid and not remaining_conflicts and not internal_conflicts:
                        for item, target_start, target_layer, _, _, _ in group:
                            item.start, item.layer = target_start, target_layer
            else:
                if p.overlaps(row, ns, c.dur, c):
                    if row != d["layer"] and p.insert_layer(row):
                        c.start, c.layer = ns, row
                else:
                    c.start, c.layer = ns, row
        elif d["mode"] in ("trim_l", "trim_r") and d.get("group"):
            self._trim_group(d, pos.x())
        elif d["mode"] == "trim_l":
            lo = max([o.end for o in others if o.start < d["start"] + d["dur"] - 1e-6
                      and o.end <= d["start"] + d["dur"] + 1e-6] + [0.0])
            if d.get("speed_keyframes"):
                lo = max(lo, d["start"])
            elif not img and not extendable:
                lo = max(lo, d["start"] - d["in"] / c.speed)
            ns = min(max(self.snap(self.xt(pos.x()), ignore=c), lo), d["start"] + d["dur"] - 0.1)
            new_duration = d["dur"] - (ns - d["start"])
            c.dur = new_duration
            if d.get("speed_keyframes"):
                original = dataclasses.replace(
                    c, start=d["start"], in_pt=d["in"], dur=d["dur"],
                    speed_keyframes=d["speed_keyframes"],
                    speed_source_duration=d["speed_source_duration"])
                source_offset = clip_source_at_output(original, ns - d["start"])
                source_duration = max(0.0, clip_source_duration(original) - source_offset)
                c.in_pt = d["in"] + source_offset
                c.speed_source_duration = source_duration
                c.speed_keyframes = sliced_speed_keyframes(
                    d["speed_keyframes"], ns - d["start"], new_duration)
            else:
                c.in_pt = 0.0 if img or extendable else d["in"] + (ns - d["start"]) * c.speed
                c.speed_source_duration = 0.0
                c.speed_keyframes = []
            c.start = ns
            c.transform_keyframes = sliced_transform_keyframes(
                d.get("keyframes", {}), ns - d["start"], c.dur)
            c.mask_keyframes = sliced_mask_keyframes(
                d.get("mask_keyframes", {}), ns - d["start"], c.dur)
            c.volume_keyframes = sliced_audio_keyframes(
                d.get("volume_keyframes", []), ns - d["start"], c.dur, c.volume, "volume")
            c.pitch_keyframes = sliced_audio_keyframes(
                d.get("pitch_keyframes", []), ns - d["start"], c.dur, c.pitch, "pitch")
            edit_tracks = d.get("edit_keyframes", ({}, [], []))
            proxy = dataclasses.replace(c, adjustment_keyframes=edit_tracks[0],
                                        light_curve_keyframes=edit_tracks[1],
                                        custom_color_keyframes=edit_tracks[2])
            c.adjustment_keyframes, c.light_curve_keyframes, c.custom_color_keyframes = \
                sliced_edit_keyframes(proxy, ns - d["start"], c.dur)
        else:  # trim_r
            hi = min([o.start for o in others if o.end > d["start"] + 1e-6]
                     + [float("inf")])
            original_speed = None
            if d.get("speed_keyframes"):
                source_available = max(0.0, c.media.dur - d["in"])
                available_output = clip_output_duration(c, source_available, d["speed_keyframes"])
                original_speed = dataclasses.replace(
                    c, start=d["start"], in_pt=d["in"], dur=available_output,
                    speed_keyframes=d["speed_keyframes"],
                    speed_source_duration=source_available)
                hi = min(hi, d["start"] + available_output)
            elif not img and not extendable:
                hi = min(hi, c.start + (c.media.dur - c.in_pt) / c.speed)
            ne = max(min(self.snap(self.xt(pos.x()), ignore=c), hi), c.start + 0.1)
            c.dur = ne - c.start
            if extendable:
                c.in_pt = 0.0
            if original_speed is not None:
                source_duration = clip_source_at_output(original_speed, c.dur)
                c.speed_source_duration = source_duration
                c.speed_keyframes = sliced_speed_keyframes(
                    d["speed_keyframes"], 0.0, c.dur)
            c.transform_keyframes = sliced_transform_keyframes(d.get("keyframes", {}), 0.0, c.dur)
            c.mask_keyframes = sliced_mask_keyframes(d.get("mask_keyframes", {}), 0.0, c.dur)
            c.volume_keyframes = sliced_audio_keyframes(
                d.get("volume_keyframes", []), 0.0, c.dur, c.volume, "volume")
            c.pitch_keyframes = sliced_audio_keyframes(
                d.get("pitch_keyframes", []), 0.0, c.dur, c.pitch, "pitch")
            edit_tracks = d.get("edit_keyframes", ({}, [], []))
            proxy = dataclasses.replace(c, adjustment_keyframes=edit_tracks[0],
                                        light_curve_keyframes=edit_tracks[1],
                                        custom_color_keyframes=edit_tracks[2])
            c.adjustment_keyframes, c.light_curve_keyframes, c.custom_color_keyframes = \
                sliced_edit_keyframes(proxy, 0.0, c.dur)
        self.update()
        self.changed.emit()

    def _trim_group(self, drag, x):
        group_ids = {g[0] for g in drag["group"]}
        items = [(self.p.get(cid), start, layer, dur, in_pt,
                  *drag.get("group_speed", {}).get(cid, ([], 0.0)),
                  *drag.get("group_audio_keys", {}).get(cid, ([], [])))
                 for cid, start, layer, dur, in_pt in drag["group"]]
        if any(item is None for item, *_ in items):
            return
        requested = self.xt(x) - drag["start"]
        if drag["mode"] == "trim_l":
            low, high = -float("inf"), float("inf")
            for item, start, layer, dur, in_pt, speed_keys, source_duration, volume_keys, pitch_keys in items:
                previous = max((o.end for o in self.p.clips if o.id not in group_ids
                                and o.layer == layer and o.media.kind != "transition"
                                and o.start < start + dur - 1e-6 and o.end <= start + dur + 1e-6), default=0.0)
                low = max(low, previous - start)
                high = min(high, dur - 0.1)
                if speed_keys:
                    low = max(low, 0.0)
                elif item.media.kind not in ("image", "text", "brush", "filter", "effect", "custom"):
                    low = max(low, -in_pt / item.speed)
            delta = min(max(requested, low), high)
            candidates = []
            for item, start, _layer, dur, in_pt, speed_keys, source_duration, volume_keys, pitch_keys in items:
                if speed_keys:
                    original = dataclasses.replace(item, start=start, in_pt=in_pt, dur=dur,
                                                   speed_keyframes=speed_keys,
                                                   speed_source_duration=source_duration)
                    source_offset = clip_source_at_output(original, delta)
                    new_source_duration = max(0.0, clip_source_duration(original) - source_offset)
                    new_keys = sliced_speed_keyframes(speed_keys, delta, dur - delta)
                    new_in = in_pt + source_offset
                else:
                    new_source_duration, new_keys = 0.0, []
                    new_in = (0.0 if item.media.kind in ("image", "text", "brush", "filter", "effect", "custom")
                              else in_pt + delta * item.speed)
                candidates.append((item, start + delta, dur - delta, new_in,
                                   new_source_duration, new_keys,
                                   sliced_audio_keyframes(volume_keys, delta, dur - delta,
                                                          item.volume, "volume"),
                                   sliced_audio_keyframes(pitch_keys, delta, dur - delta,
                                                          item.pitch, "pitch")))
        else:
            low, high = -float("inf"), float("inf")
            for item, start, layer, dur, in_pt, speed_keys, _source_duration, _volume_keys, _pitch_keys in items:
                following = min((o.start for o in self.p.clips if o.id not in group_ids
                                 and o.layer == layer and o.media.kind != "transition"
                                 and o.end > start + 1e-6), default=float("inf"))
                low = max(low, 0.1 - dur)
                high = min(high, following - (start + dur))
                if speed_keys:
                    available = max(0.0, item.media.dur - in_pt)
                    available_output = clip_output_duration(item, available, speed_keys)
                    high = min(high, available_output - dur)
                elif item.media.kind not in ("image", "text", "brush", "filter", "effect", "custom"):
                    high = min(high, (item.media.dur - in_pt) / item.speed - dur)
            delta = min(max(requested, low), high)
            candidates = []
            for item, start, _layer, dur, in_pt, speed_keys, source_duration, volume_keys, pitch_keys in items:
                new_duration = dur + delta
                if speed_keys:
                    available = max(0.0, item.media.dur - in_pt)
                    original = dataclasses.replace(item, in_pt=in_pt, dur=clip_output_duration(item, available, speed_keys),
                                                   speed_keyframes=speed_keys, speed_source_duration=available)
                    new_source_duration = clip_source_at_output(original, new_duration)
                    new_keys = sliced_speed_keyframes(speed_keys, 0.0, new_duration)
                else:
                    new_source_duration, new_keys = 0.0, []
                candidates.append((item, start, new_duration, in_pt, new_source_duration, new_keys,
                                   sliced_audio_keyframes(volume_keys, 0.0, new_duration,
                                                          item.volume, "volume"),
                                   sliced_audio_keyframes(pitch_keys, 0.0, new_duration,
                                                          item.pitch, "pitch")))
        for item, start, dur, _in_pt, _source_duration, _speed_keys, _volume_keys, _pitch_keys in candidates:
            if dur < 0.1 - 1e-6:
                return
            if any(o.id not in group_ids and o.media.kind != "transition" and o.layer == item.layer
                   and start < o.end - 1e-6 and start + dur > o.start + 1e-6 for o in self.p.clips):
                return
        for item, start, dur, in_pt, source_duration, speed_keys, volume_keys, pitch_keys in candidates:
            item.start, item.dur, item.in_pt = start, dur, in_pt
            item.speed_keyframes = speed_keys
            item.speed_source_duration = source_duration
            item.volume_keyframes = volume_keys
            item.pitch_keyframes = pitch_keys
            original_tracks = drag.get("group_keyframes", {}).get(item.id, {})
            offset = start - next(entry[1] for entry in drag["group"] if entry[0] == item.id)
            item.transform_keyframes = sliced_transform_keyframes(
                original_tracks, offset if drag["mode"] == "trim_l" else 0.0, dur)
            edit_tracks = drag.get("group_edit_keys", {}).get(item.id, ({}, [], []))
            proxy = dataclasses.replace(item, adjustment_keyframes=edit_tracks[0],
                                        light_curve_keyframes=edit_tracks[1],
                                        custom_color_keyframes=edit_tracks[2])
            item.adjustment_keyframes, item.light_curve_keyframes, item.custom_color_keyframes = \
                sliced_edit_keyframes(proxy, offset if drag["mode"] == "trim_l" else 0.0, dur)
            mask_tracks = drag.get("group_mask_keys", {}).get(item.id, item.mask_keyframes)
            item.mask_keyframes = sliced_mask_keyframes(
                mask_tracks, offset if drag["mode"] == "trim_l" else 0.0, dur)

    def mouseReleaseEvent(self, e):
        if self.drag and self.drag.get("mode") == "box_pending":
            self.selected_ids.clear()
            self.sel = -1
            self.selectionChanged.emit(-1)
            self.refresh_size()
            self.emit_seek(e.position().x())
        elif self.drag and self.drag.get("mode") == "box":
            ids = sorted(self.selected_ids)
            self.sel = ids[0] if len(ids) == 1 else -1
            if len(ids) <= 1:
                self.selectionChanged.emit(self.sel)
            else:
                self.multiSelectionChanged.emit(ids)
            self.refresh_size()
        self.snap_line_x = None
        self.drag = None
        self.refresh_size()
        self.update()

    def contextMenuEvent(self, e):
        pos = e.pos()
        if pos.x() - self.scroll_x < LABEL_W:
            return
        c = self.clip_at(QPointF(pos))
        row = min(max(0, self.row_of(pos.y())), self.p.nlayers - 1)
        if c:
            if c.id in self.selected_ids and len(self.selected_ids) > 1:
                self.multiSelectionChanged.emit(sorted(self.selected_ids))
            else:
                self.selected_ids = {c.id}
                self.selectionChanged.emit(c.id)
        self.contextRequested.emit(c.id if c else -1, row, self.xt(pos.x()), e.globalPos())

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.pps = min(20000.0, max(10.0, self.pps * (1.15 if e.angleDelta().y() > 0 else 1 / 1.15)))
            self.refresh_size()
            self.zoomChanged.emit(self.pps)
            e.accept()
        else:
            e.ignore()

    # drops from the media box
    def _drop_info(self, e):
        if not e.mimeData().hasFormat(MIME):
            return None
        m = self.p.media.get(int(bytes(e.mimeData().data(MIME)).decode()))
        if not m:
            return None
        pos = e.position()
        return m, max(0, self.row_of(pos.y())), self.xt(pos.x())

    def dragEnterEvent(self, e):
        if self._drop_info(e):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        info = self._drop_info(e)
        if info:
            m, row, t = info
            self.ghost = (row, t, m.dur)
            self.update()
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self.ghost = None
        self.update()

    def dropEvent(self, e):
        self.ghost = None
        info = self._drop_info(e)
        if info:
            m, row, t = info
            self.mediaDropped.emit(m.id, row, t)
            e.acceptProposedAction()
        self.update()

    def leaveEvent(self, event):
        set_temporary_cursor(None)
        super().leaveEvent(event)


class TimelineRuler(QWidget):
    """Pinned time ruler that stays above the vertically scrolling layer rows."""

    def __init__(self, timeline, scroll):
        super().__init__()
        self.timeline = timeline
        self.scroll = scroll
        self.dragging = False
        self.setFixedHeight(RULER_H)
        self.setMouseTracking(True)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        tl = self.timeline
        scroll_x = self.scroll.horizontalScrollBar().value()
        visible_width = min(self.width(), self.scroll.viewport().width())
        p.fillRect(self.rect(), QColor(theme_color("#151020")))
        p.setPen(QPen(QColor(theme_color("#302440")), 1))
        p.drawLine(0, self.height() - 1, visible_width, self.height() - 1)
        step = next((s for s in (0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5,
                                1, 2, 5, 10, 15, 30, 60, 120, 300, 600)
                     if s * tl.pps >= 70), 600)
        doc_left = scroll_x + LABEL_W
        doc_right = scroll_x + visible_width
        k = max(0, int((doc_left - LABEL_W) / tl.pps / step) - 1)
        while tl.tx(k * step) <= doc_right + 80:
            t = k * step
            x = tl.tx(t) - scroll_x
            if LABEL_W <= x <= visible_width:
                p.setPen(QColor(theme_contrast_text() if tl.high_contrast else theme_color("#9ba9ca")))
                p.drawLine(int(x), self.height() - 8, int(x), self.height() - 1)
                label = fmt_t(t, tl.time_nd) if step < 1 else f"{int(t // 60)}:{int(t % 60):02d}"
                p.drawText(int(x) + 3, 15, label)
            k += 1
        if tl.ph_snap_on and tl.ph_unit * tl.pps >= 6:
            p.setPen(QColor(theme_color("#ff9a52")))
            first = max(0, int((doc_left - LABEL_W) / tl.pps / tl.ph_unit))
            last = int((doc_right - LABEL_W) / tl.pps / tl.ph_unit) + 2
            for index in range(first, last):
                x = int(tl.tx(index * tl.ph_unit) - scroll_x)
                if LABEL_W <= x <= visible_width:
                    p.drawLine(x, self.height() - 5, x, self.height() - 1)
        x = tl.tx(tl.playhead) - scroll_x
        if LABEL_W <= x <= visible_width:
            p.setPen(QPen(QColor(theme_color("#d85a25")), 2))
            p.drawLine(int(x), 0, int(x), self.height())
            p.setPen(QPen(QColor(theme_color("#ffd0ad")), 1))
            p.setBrush(QColor(theme_color("#d85a25")))
            p.drawPolygon(QPolygonF([QPointF(x - 6, 0), QPointF(x + 6, 0), QPointF(x, 10)]))
            if self.dragging:
                text = fmt_t(tl.playhead, tl.time_nd)
                if tl.snap_note:
                    text += f" ({tl.snap_note})"
                text_w = p.fontMetrics().horizontalAdvance(text) + 14
                bx = min(max(LABEL_W + 2, x + 8), visible_width - text_w - 2)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(20, 20, 20, 235))
                p.drawRoundedRect(QRectF(bx, 1, text_w, self.height() - 3), 4, 4)
                p.setPen(QColor(theme_color("#ffae69")))
                p.drawText(QRectF(bx + 3, 1, text_w - 6, self.height() - 3), Qt.AlignCenter, text)
        p.fillRect(QRectF(0, 0, min(LABEL_W, visible_width), self.height()), QColor(theme_color("#151020")))
        p.end()

    def _seek(self, event):
        x = event.position().x() + self.scroll.horizontalScrollBar().value()
        self.timeline.emit_seek(x)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and event.position().x() >= LABEL_W:
            self.dragging = True
            self._seek(event)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.dragging and event.buttons() & Qt.LeftButton:
            self._seek(event)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.dragging = False
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def enterEvent(self, event):
        set_temporary_cursor("hand")
        super().enterEvent(event)

    def leaveEvent(self, event):
        set_temporary_cursor(None)
        super().leaveEvent(event)


# ----------------------------------------------------------------- preview
FILTERS = {   # key: (label, brightness offset, contrast factor, saturation factor, red/green/blue gains)
    "grayscale": ("Grayscale", 0.0, 1.0, 0.0, (1.0, 1.0, 1.0)),
    "bright": ("Bright", 0.12, 1.06, 1.12, (1.0, 1.0, 1.0)),
    "saturated": ("Saturated", 0.0, 1.08, 1.7, (1.0, 1.0, 1.0)),
    "lowlight": ("Low light", -0.20, 1.12, 0.82, (0.94, 0.98, 1.08)),
    "warm": ("Warm", 0.025, 1.04, 1.12, (1.12, 1.025, 0.90)),
    "cool": ("Cool", 0.0, 1.02, 1.06, (0.91, 1.0, 1.14)),
    "vintage": ("Vintage / Sepia", 0.02, 0.96, 0.78, (1.14, 1.0, 0.78)),
    "teal_orange": ("Teal & Orange", 0.0, 1.05, 1.12, (1.04, 1.02, 1.04)),
    "fade": ("Fade / Matte", 0.045, 0.82, 0.88, (1.02, 1.02, 1.03)),
    "noir": ("Noir", -0.015, 1.22, 0.0, (1.0, 1.0, 1.0)),
    "dreamy": ("Dreamy", 0.035, 0.91, 0.88, (1.03, 1.01, 1.05)),
    "duotone": ("Duotone", 0.0, 1.0, 1.0, (1.0, 1.0, 1.0)),
    "color_isolation": ("Color isolation", 0.0, 1.0, 1.0, (1.0, 1.0, 1.0)),
    "bleach_bypass": ("Bleach bypass", 0.0, 1.0, 1.0, (1.0, 1.0, 1.0)),
    "thermal": ("Infrared / thermal", 0.0, 1.0, 1.0, (1.0, 1.0, 1.0)),
    "night_vision": ("Night vision", 0.0, 1.0, 1.0, (1.0, 1.0, 1.0)),
    "golden_hour": ("Golden hour", 0.035, 1.06, 1.18, (1.14, 1.035, 0.86)),
    "arctic": ("Arctic", 0.0, 1.08, 1.06, (0.86, 1.00, 1.18)),
    "pastel": ("Pastel", 0.045, 0.84, 0.84, (1.04, 1.02, 1.00)),
    "autumn": ("Autumn", 0.015, 1.08, 1.18, (1.15, 1.02, 0.80)),
    "moonlight": ("Moonlight", -0.085, 1.10, 0.80, (0.83, 1.00, 1.20)),
    "emerald": ("Emerald", 0.0, 1.06, 1.12, (0.90, 1.13, 0.94)),
    "rose_gold": ("Rose gold", 0.025, 1.04, 1.08, (1.12, 0.95, 1.00)),
    "sun_faded": ("Sun-faded", 0.065, 0.80, 0.80, (1.08, 1.04, 0.94)),
    "cobalt_pop": ("Cobalt pop", -0.015, 1.12, 1.30, (0.88, 0.98, 1.20)),
    "olive": ("Olive", 0.0, 1.04, 0.98, (1.03, 1.06, 0.87)),
}
EFFECTS = {
    "pixelate": "Pixelate",
    "blur": "Blur",
    "vignette": "Vignette",
    "sharpen": "Sharpen",
    "film_grain": "Film grain",
    "glow": "Glow",
    "vhs": "VHS",
    "chromatic_aberration": "Chromatic aberration",
    "barrel": "Barrel distortion",
    "fisheye": "Fisheye",
    "light_leak": "Light leak",
    "tilt_shift": "Tilt shift",
    "radial_blur": "Radial / zoom blur",
    "camera_shake": "Camera shake",
    "digital_glitch": "Digital glitch",
    "echo_trails": "Echo trails",
    "halftone": "Halftone",
    "posterize": "Posterize",
    "invert": "Invert",
    "solarize": "Solarize",
    "motion_blur": "Motion blur",
    "mirror": "Mirror blend",
    "scanlines": "Scanlines",
    "wave_warp": "Wave warp",
}
SPECIAL_FILTERS = {"duotone", "color_isolation", "bleach_bypass", "thermal", "night_vision"}
ANIMATED_EFFECTS = {"light_leak", "camera_shake", "digital_glitch"}
FILTER_HUES = (("Red", 0), ("Orange", 30), ("Yellow", 60), ("Green", 120),
               ("Cyan", 180), ("Blue", 220), ("Purple", 270), ("Magenta", 300))
ADJUST_COLOR_PRESETS = (("Red", "#ff2020"), ("Orange", "#ff7a20"),
                        ("Yellow", "#ffd52a"), ("Green", "#35d05b"),
                        ("Cyan", "#21d3d5"), ("Blue", "#3478ff"),
                        ("Purple", "#9c4dff"), ("Magenta", "#ed3fba"))
DEFAULT_LIGHT_CURVE = ((0.0, 0.0), (0.25, 0.25), (0.5, 0.5), (0.75, 0.75), (1.0, 1.0))
LIGHT_ADJUSTMENTS = [("brightness", "Brightness"), ("contrast", "Contrast"),
                     ("highlight", "Highlight"), ("shadow", "Shadow"),
                     ("backlight", "Backlight")]
COLOR_ADJUSTMENTS = [("saturation", "Saturation")]
ADJUSTMENTS = LIGHT_ADJUSTMENTS + COLOR_ADJUSTMENTS


def pchip(points):
    """Smooth monotone curve through (x, y) points; the same kind of curve ffmpeg's `curves` uses."""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    n = len(xs)
    h = [xs[i + 1] - xs[i] for i in range(n - 1)]
    d = [(ys[i + 1] - ys[i]) / h[i] for i in range(n - 1)]
    m = [0.0] * n
    if n == 2:
        m = [d[0], d[0]]
    else:
        for i in range(1, n - 1):
            if d[i - 1] * d[i] > 0:
                w1, w2 = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
                m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i])

        def end(h0, h1, d0, d1):
            v = ((2 * h0 + h1) * d0 - h0 * d1) / (h0 + h1)
            if v * d0 <= 0:
                return 0.0
            if d0 * d1 <= 0 and abs(v) > 3 * abs(d0):
                return 3 * d0
            return v
        m[0] = end(h[0], h[1], d[0], d[1])
        m[-1] = end(h[-1], h[-2], d[-1], d[-2])

    def f(x):
        if x <= xs[0]:
            return ys[0]
        if x >= xs[-1]:
            return ys[-1]
        i = max(j for j in range(n - 1) if xs[j] <= x)
        t = (x - xs[i]) / h[i]
        t2, t3 = t * t, t * t * t
        return ((2 * t3 - 3 * t2 + 1) * ys[i] + (t3 - 2 * t2 + t) * h[i] * m[i]
                + (-2 * t3 + 3 * t2) * ys[i + 1] + (t3 - t2) * h[i] * m[i + 1])
    return f


def _adjust_curve(c):
    """Tone controls and the editable light curve as one function."""
    b, k = c.brightness / 100, c.contrast / 100
    hi, sh, bl = c.highlight / 100, c.shadow / 100, c.backlight / 100
    base = None
    if hi or sh or bl:
        ys = [0.0, 0.25 + 0.15 * sh + 0.22 * bl, 0.5 + 0.10 * bl, 0.75 + 0.15 * hi + 0.04 * bl, 1.0]
        prev = 0.0
        for i in range(5):
            ys[i] = min(1.0, max(prev, ys[i]))
            prev = ys[i]
        ys[0], ys[4] = 0.0, 1.0
        base = pchip(list(zip((0.0, 0.25, 0.5, 0.75, 1.0), ys)))
    points = getattr(c, "light_curve", DEFAULT_LIGHT_CURVE)
    curve_active = (len(points) >= 3 and
                    any(abs(float(x) - float(y)) > 1e-5 for x, y in points))
    custom_curve = pchip(points) if curve_active else None
    if not (b or k or base or custom_curve):
        return None
    off, gain = 0.30 * b, 1 + 0.6 * k

    def f(x):
        y = min(1.0, max(0.0, (x - 0.5) * gain + 0.5 + off)) if b or k else x
        y = base(y) if base else y
        return min(1.0, max(0.0, custom_curve(y))) if custom_curve else y
    return f


def tone_function(c):
    """x (0..1) -> y for the clip's adjustments and filter, or None if the tone is unchanged."""
    f_adj = _adjust_curve(c)
    flt, amt = FILTERS.get(c.filt), c.filt_amt / 100
    fo, fk = (flt[1] * amt, 1 + (flt[2] - 1) * amt) if flt else (0.0, 1.0)
    if f_adj is None and abs(fo) < 1e-6 and abs(fk - 1) < 1e-6:
        return None

    def f(x):
        y = f_adj(x) if f_adj else x
        if fo or fk != 1:
            y = min(1.0, max(0.0, (y - 0.5) * fk + 0.5 + fo))
        return y
    return f


def saturation_of(c):
    sat = 1 + c.saturation / 100
    flt = FILTERS.get(c.filt)
    if flt:
        sat *= 1 + (flt[3] - 1) * c.filt_amt / 100
    return min(3.0, max(0.0, sat))


def gains_of(c):
    flt = FILTERS.get(c.filt)
    if not flt:
        return None
    g = tuple(1 + (v - 1) * c.filt_amt / 100 for v in flt[4])
    return g if any(abs(v - 1) > 1e-3 for v in g) else None


def color_neutral(c):
    filter_neutral = (c.filt_amt <= 0 if c.filt in SPECIAL_FILTERS else
                      tone_function(c) is None and gains_of(c) is None
                      and abs(saturation_of(c) - 1) < 1e-3)
    return filter_neutral and int(getattr(c, "custom_color_strength", 0)) == 0


def _geq_rgb_filter(red, green, blue):
    """Build a quoted FFmpeg RGB pixel transform, preserving full-frame effect semantics."""
    return ("format=gbrp,geq="
            f"r='{red}':g='{green}':b='{blue}',format=rgba")


def _piecewise_rgb_expr(value, anchors, channel):
    """A piecewise-linear RGB lookup expressed with FFmpeg's geq expression language."""
    points = [(x, rgb[channel]) for x, rgb in anchors]
    expression = f"{points[-1][1]:.4f}"
    for (x0, y0), (x1, y1) in reversed(list(zip(points[:-1], points[1:]))):
        slope = (y1 - y0) / (x1 - x0)
        segment = f"{y0:.4f}+({slope:.7f})*(({value})-{x0})"
        expression = f"if(lt(({value}),{x1}),{segment},{expression})"
    return expression


def _special_filter_ffmpeg(c):
    """FFmpeg treatment for non-simple looks; the same formulas are used for previews."""
    amount = max(0, min(100, int(c.filt_amt))) / 100.0
    if amount <= 0:
        return ["null"]
    r, g, b = "r(X,Y)", "g(X,Y)", "b(X,Y)"
    lum = f"(0.2126*{r}+0.7152*{g}+0.0722*{b})"
    if c.filt == "duotone":
        shadow, highlight = (14, 22, 56), (252, 187, 119)
        mapped = [f"({lo}+(({lum})/255)*({hi-lo}))" for lo, hi in zip(shadow, highlight)]
        return [_geq_rgb_filter(*(f"({src}*(1-{amount:.5f})+{dst}*{amount:.5f})"
                                  for src, dst in zip((r, g, b), mapped)))]
    if c.filt == "color_isolation":
        hue = int(c.filt_hue) % 360
        target = QColor.fromHsv(hue, 255, 255).getRgb()[:3]
        target_lum = sum(x * y for x, y in zip(target, (0.2126, 0.7152, 0.0722)))
        tr, tg, tb = (target[0] - target_lum, target[1] - target_lum, target[2] - target_lum)
        cr, cg, cb = f"({r}-{lum})", f"({g}-{lum})", f"({b}-{lum})"
        norm_sq = f"(({cr})*({cr})+({cg})*({cg})+({cb})*({cb}))"
        dot = f"(({cr})*{tr:.5f}+({cg})*{tg:.5f}+({cb})*{tb:.5f})"
        target_norm = math.sqrt(tr * tr + tg * tg + tb * tb)
        cosine = f"(({dot})/max(1,sqrt({norm_sq})*{target_norm:.5f}))"
        mask = (f"(clip((({cosine})-0.68)/0.32,0,1)*"
                f"clip(sqrt({norm_sq})/72,0,1))")
        factor = f"(1-{amount:.5f}+{amount:.5f}*{mask})"
        return [_geq_rgb_filter(*(f"({lum}+({src}-{lum})*{factor})" for src in (r, g, b)))]
    if c.filt == "bleach_bypass":
        mapped = [f"clip((({lum}+({src}-{lum})*0.38)-128)*1.45+128,0,255)"
                  for src in (r, g, b)]
        return [_geq_rgb_filter(*(f"({src}*(1-{amount:.5f})+{dst}*{amount:.5f})"
                                  for src, dst in zip((r, g, b), mapped)))]
    if c.filt == "thermal":
        anchors = ((0, (20, 0, 58)), (64, (20, 40, 190)), (128, (0, 210, 215)),
                   (192, (255, 220, 40)), (255, (255, 255, 245)))
        mapped = [_piecewise_rgb_expr(lum, anchors, ch) for ch in range(3)]
        return [_geq_rgb_filter(*(f"({src}*(1-{amount:.5f})+({dst})*{amount:.5f})"
                                  for src, dst in zip((r, g, b), mapped)))]
    if c.filt == "night_vision":
        value = f"clip((({lum})-15)*1.18,0,255)"
        mapped = (f"({value}*0.16)", value, f"({value}*0.12)")
        return [_geq_rgb_filter(*(f"({src}*(1-{amount:.5f})+({dst})*{amount:.5f})"
                                  for src, dst in zip((r, g, b), mapped)))]
    return ["null"]


def color_filters(c):
    """ffmpeg filters for a clip's filter and adjustments (empty list = nothing to do)."""
    if c.filt in SPECIAL_FILTERS:
        parts = _special_filter_ffmpeg(c)
    else:
        parts = []
        f = tone_function(c)
        if f:
            pts = " ".join(f"{i / 8:.4f}/{min(1.0, max(0.0, f(i / 8))):.4f}" for i in range(9))
            parts.append(f"curves=interp=pchip:master='{pts}'")
        g = gains_of(c)
        if g:
            parts.append(f"colorchannelmixer=rr={g[0]:.3f}:gg={g[1]:.3f}:bb={g[2]:.3f}")
        if c.filt == "teal_orange":
            amount = max(0, min(100, c.filt_amt)) / 100
            parts.append("colorbalance=" + ":".join((
                f"rs={-0.08 * amount:.3f}", f"gs={0.015 * amount:.3f}", f"bs={0.09 * amount:.3f}",
                f"rh={0.09 * amount:.3f}", f"gh={0.025 * amount:.3f}", f"bh={-0.08 * amount:.3f}")))
        sat = saturation_of(c)
        if abs(sat - 1) > 1e-3:
            parts.append(f"eq=saturation={sat:.3f}")
    strength = int(getattr(c, "custom_color_strength", 0))
    if strength and QColor(getattr(c, "custom_color", "#ffffff")).isValid():
        if parts == ["null"]:
            parts.clear()
        parts.extend(_selected_color_ffmpeg(c.custom_color, strength))
    return parts


def _ffmpeg_piecewise_curve(value, samples):
    """Piecewise-linear FFmpeg expression through normalized (x, y-expression) samples."""
    expression = samples[-1][1]
    for (x0, y0), (x1, y1) in reversed(list(zip(samples[:-1], samples[1:]))):
        segment = f"(({y0})+(({y1})-({y0}))*(({value})-{x0:.6f})/{x1-x0:.6f})"
        expression = f"if(lt(({value}),{x1:.6f}),{segment},{expression})"
    return expression


def _ffmpeg_curve_samples(clip, time_variable="T"):
    keys = clean_curve_keyframes(clip.light_curve_keyframes)
    positions = [i / 8 for i in range(9)]
    if not keys:
        curve = [tuple(point) for point in clip.light_curve]
        function = pchip(curve) if len(curve) >= 2 else (lambda x: x)
        return [(x, f"{min(1.0, max(0.0, function(x))):.8f}") for x in positions]
    samples = []
    for x in positions:
        points = []
        for t, curve in keys:
            function = pchip([tuple(knot) for knot in curve]) if len(curve) >= 2 else (lambda value: value)
            points.append([t, min(1.0, max(0.0, function(x)))])
        samples.append((x, ffmpeg_keyframe_expr(points, time_variable, points[0][1])))
    return samples


def _ffmpeg_edit_adjustment_filter(clip, timeline_offset=0.0):
    """Render animated Edit-tab tone controls with frame-evaluated RGB expressions."""
    has_tracks = bool(clip.adjustment_keyframes or clip.light_curve_keyframes or
                      clip.custom_color_keyframes)
    if not has_tracks:
        return []
    time_variable = f"(T-{float(timeline_offset):.8f})" if timeline_offset else "T"
    expressions = {prop: ffmpeg_keyframe_expr(clip.adjustment_keyframes.get(prop, []), time_variable,
                                              getattr(clip, prop, 0))
                   for prop in ("brightness", "contrast", "highlight", "shadow",
                                "backlight", "saturation")}
    brightness = f"(({expressions['brightness']})/100)"
    contrast = f"(({expressions['contrast']})/100)"
    highlight = f"(({expressions['highlight']})/100)"
    shadow = f"(({expressions['shadow']})/100)"
    backlight = f"(({expressions['backlight']})/100)"
    saturation = f"(1+({expressions['saturation']})/100)"

    y1 = f"clip(0.25+0.15*({shadow})+0.22*({backlight}),0,1)"
    y2 = f"clip(0.5+0.10*({backlight}),({y1}),1)"
    y3 = f"clip(0.75+0.15*({highlight})+0.04*({backlight}),({y2}),1)"

    def transform(source):
        x = f"(({source})/255)"
        x = f"clip(({x}-0.5)*(1+0.6*({contrast}))+0.5+0.3*({brightness}),0,1)"
        base = (f"if(lt({x},0.25),({x})*({y1})/0.25,"
                f"if(lt({x},0.5),({y1})+(({x})-0.25)*(({y2})-({y1}))/0.25,"
                f"if(lt({x},0.75),({y2})+(({x})-0.5)*(({y3})-({y2}))/0.25,"
                f"({y3})+(({x})-0.75)*(1-({y3}))/0.25)))")
        curve = _ffmpeg_piecewise_curve(base, _ffmpeg_curve_samples(clip, time_variable))
        return f"clip(({curve})*255,0,255)"

    red, green, blue = (transform(channel) for channel in ("r(X,Y)", "g(X,Y)", "b(X,Y)"))
    luma = f"(0.2126*({red})+0.7152*({green})+0.0722*({blue}))"
    red = f"clip(({luma})+(({red})-({luma}))*({saturation}),0,255)"
    green = f"clip(({luma})+(({green})-({luma}))*({saturation}),0,255)"
    blue = f"clip(({luma})+(({blue})-({luma}))*({saturation}),0,255)"
    return [_geq_rgb_filter(red, green, blue)]


def _ffmpeg_hold_color_expr(points, channel, default, time_variable="T"):
    keys = clean_color_keyframes(points)
    if not keys:
        return str(QColor(default).getRgb()[channel])
    expression = str(QColor(keys[-1][1]).getRgb()[channel])
    for index in range(len(keys) - 2, -1, -1):
        next_time, _ = keys[index + 1]
        value = QColor(keys[index][1]).getRgb()[channel]
        expression = f"if(lt({time_variable},{next_time:.8f}),{value},{expression})"
    return expression


def _ffmpeg_selected_color_keyframes(clip, time_variable="T"):
    strength_points = clean_adjustment_keyframes(clip.adjustment_keyframes).get(
        "custom_color_strength", [])
    if not strength_points and not clip.custom_color_keyframes:
        return _selected_color_ffmpeg(clip.custom_color, clip.custom_color_strength)
    strength = ffmpeg_keyframe_expr(strength_points, time_variable, clip.custom_color_strength)
    target = [_ffmpeg_hold_color_expr(clip.custom_color_keyframes, i, clip.custom_color, time_variable)
              for i in range(3)]
    tr, tg, tb = (f"({target[i]}-(0.2126*({target[0]})+0.7152*({target[1]})+0.0722*({target[2]})))"
                  for i in range(3))
    red, green, blue = "r(X,Y)", "g(X,Y)", "b(X,Y)"
    lum = f"(0.2126*{red}+0.7152*{green}+0.0722*{blue})"
    cr, cg, cb = f"({red}-{lum})", f"({green}-{lum})", f"({blue}-{lum})"
    norm = f"sqrt(({cr})*({cr})+({cg})*({cg})+({cb})*({cb}))"
    target_norm = f"sqrt(({tr})*({tr})+({tg})*({tg})+({tb})*({tb}))"
    dot = f"(({cr})*({tr})+({cg})*({tg})+({cb})*({tb}))"
    similarity = f"(({dot})/max(1,({norm})*({target_norm})))"
    mask = f"(clip((({similarity})-0.78)/0.22,0,1)*clip(({norm})/56,0,1))"
    factor = f"clip(1+(({strength})/100)*{mask},0,2)"
    return [_geq_rgb_filter(*(f"({lum}+({src}-{lum})*{factor})" for src in (red, green, blue)))]


def export_color_filters(clip, timeline_offset=0.0):
    """Include Edit-tab keyframe animation in render output while preserving static filters."""
    animated = bool(clip.adjustment_keyframes or clip.light_curve_keyframes or clip.custom_color_keyframes)
    if not animated:
        return color_filters(clip)
    time_variable = f"(T-{float(timeline_offset):.8f})" if timeline_offset else "T"
    result = _ffmpeg_edit_adjustment_filter(clip, timeline_offset)
    base = dataclasses.replace(
        clip, brightness=0, contrast=0, highlight=0, shadow=0, backlight=0, saturation=0,
        custom_color_strength=0, light_curve=[list(point) for point in DEFAULT_LIGHT_CURVE],
        adjustment_keyframes={}, light_curve_keyframes=[], custom_color_keyframes=[])
    result.extend(color_filters(base))
    if (clip.custom_color_keyframes or
            clean_adjustment_keyframes(clip.adjustment_keyframes).get("custom_color_strength")):
        result.extend(_ffmpeg_selected_color_keyframes(clip, time_variable))
    elif clip.custom_color_strength:
        result.extend(_selected_color_ffmpeg(clip.custom_color, clip.custom_color_strength))
    return result


def _selected_color_ffmpeg(color, strength):
    """Boost or mute chroma close to a sampled color's hue without tinting other hues."""
    rgb = QColor(color).getRgb()[:3]
    lum = sum(channel * weight for channel, weight in zip(rgb, (0.2126, 0.7152, 0.0722)))
    tr, tg, tb = (rgb[0] - lum, rgb[1] - lum, rgb[2] - lum)
    target_norm = math.sqrt(tr * tr + tg * tg + tb * tb)
    if target_norm < 1:
        return []
    r, g, b = "r(X,Y)", "g(X,Y)", "b(X,Y)"
    y = f"(0.2126*{r}+0.7152*{g}+0.0722*{b})"
    cr, cg, cb = f"({r}-{y})", f"({g}-{y})", f"({b}-{y})"
    norm = f"sqrt(({cr})*({cr})+({cg})*({cg})+({cb})*({cb}))"
    dot = f"(({cr})*{tr:.5f}+({cg})*{tg:.5f}+({cb})*{tb:.5f})"
    similarity = f"(({dot})/max(1,({norm})*{target_norm:.5f}))"
    mask = f"(clip((({similarity})-0.78)/0.22,0,1)*clip(({norm})/56,0,1))"
    factor = f"clip(1+({int(strength) / 100:.5f})*{mask},0,2)"
    return [_geq_rgb_filter(*(f"({y}+({src}-{y})*{factor})" for src in (r, g, b)))]


def _effect_geq(red, green, blue):
    return _geq_rgb_filter(red, green, blue)


def _ffmpeg_light_leak(amount):
    cx = "(0.18+0.64*(0.5+0.5*sin(T*1.1)))"
    leak = f"({amount:.5f}*0.62*exp(-2.2*(((X/W-{cx})/0.34)^2+((Y/H-0.40)/0.66)^2)))"
    return _effect_geq(f"(r(X,Y)+(255-r(X,Y))*{leak})",
                       f"(g(X,Y)+(128-g(X,Y))*{leak})",
                       f"(b(X,Y)+(48-b(X,Y))*{leak})")


def _ffmpeg_tilt_shift(amount, width, height):
    offset = max(1, round(min(width, height) * 0.045 * amount))
    mask = f"(clip((abs(Y/H-0.5)-0.16)/0.30,0,1)*{amount:.5f})"
    channels = []
    for channel in ("r", "g", "b"):
        src = f"{channel}(X,Y)"
        blur = (f"(0.40*{src}+0.15*({channel}(clip(X-{offset},0,W-1),Y)+"
                f"{channel}(clip(X+{offset},0,W-1),Y)+"
                f"{channel}(X,clip(Y-{offset},0,H-1))+"
                f"{channel}(X,clip(Y+{offset},0,H-1))))")
        channels.append(f"({src}*(1-{mask})+{blur}*{mask})")
    return _effect_geq(*channels)


def _ffmpeg_radial_blur(amount):
    radius = 0.032 * amount
    channels = []
    for channel in ("r", "g", "b"):
        samples = []
        for factor, weight in ((-2.0, 0.12), (-1.0, 0.20), (0.0, 0.36),
                               (1.0, 0.20), (2.0, 0.12)):
            x = f"clip(X+(X-W/2)*({factor * radius:.6f}),0,W-1)"
            y = f"clip(Y+(Y-H/2)*({factor * radius:.6f}),0,H-1)"
            samples.append(f"{weight:.2f}*{channel}({x},{y})")
        channels.append("(" + "+".join(samples) + ")")
    return _effect_geq(*channels)


def _ffmpeg_digital_glitch(amount):
    offset = f"if(lt(mod(floor(Y/16)+N*3,17),3),W*{0.10 * amount:.5f},0)"
    neg_offset = f"if(lt(mod(floor(Y/16)+N*3,17),3),-W*{0.10 * amount:.5f},0)"
    return _effect_geq(f"r(clip(X+{offset},0,W-1),Y)", "g(X,Y)",
                       f"b(clip(X+{neg_offset},0,W-1),Y)")


def _ffmpeg_halftone(amount):
    cell = 10.0
    dx, dy = f"(mod(X,{cell})-{cell/2})", f"(mod(Y,{cell})-{cell/2})"
    lum = "(0.2126*r(X,Y)+0.7152*g(X,Y)+0.0722*b(X,Y))"
    radius = f"((1-{lum}/255)*(3.6+1.1*{amount:.5f}))"
    mask = f"if(lt(sqrt({dx}*{dx}+{dy}*{dy}),{radius}),{1.0-0.82*amount:.5f},1)"
    return _effect_geq(*(f"({channel}(X,Y)*{mask})" for channel in ("r", "g", "b")))


def layer_effect_filters(c, canvas_w, canvas_h):
    """FFmpeg filters used by a full-frame filter/effect layer."""
    strength = max(0, min(100, int(c.filt_amt)))
    if c.media.kind == "filter":
        return export_color_filters(c, timeline_offset=c.start) or ["null"]
    if c.media.kind == "effect" and strength == 0:
        return ["null"]
    effect_filters = []
    if c.effect_key == "pixelate":
        block = max(2, 2 + round(strength * 0.32))
        effect_filters = [f"scale={max(2, canvas_w // block)}:{max(2, canvas_h // block)}:flags=neighbor",
                          f"scale={canvas_w}:{canvas_h}:flags=neighbor"]
    elif c.effect_key == "blur":
        radius = max(1, round(strength * 0.12))
        chroma = max(1, radius // 2)
        effect_filters = [f"boxblur=luma_radius={radius}:luma_power=2:chroma_radius={chroma}:chroma_power=2"]
    elif c.effect_key == "vignette":
        angle = 0.12 + strength * 0.0105
        effect_filters = [f"vignette=angle={angle:.3f}"]
    elif c.effect_key == "sharpen":
        amount = strength * 0.023
        effect_filters = [f"unsharp=5:5:{amount:.3f}:5:5:0"]
    elif c.effect_key == "film_grain":
        noise = strength * 0.25
        effect_filters = [f"noise=alls={noise:.2f}:allf=t+u:c3s=0"]
    elif c.effect_key == "glow":
        sigma = max(0.1, strength * 0.055)
        effect_filters = [f"gblur=sigma={sigma:.2f}:steps=2", "eq=brightness=0.035:contrast=0.98"]
    elif c.effect_key == "vhs":
        shift = max(1, round(strength * 0.035))
        noise = 3 + strength * 0.20
        effect_filters = [f"rgbashift=rh={shift}:bh={-shift}:edge=smear",
                          "drawgrid=x=0:y=0:w=iw:h=4:t=1:c=black@0.18",
                          f"noise=alls={noise:.2f}:allf=t+u:c3s=0"]
    elif c.effect_key == "chromatic_aberration":
        shift = max(1, round(strength * 0.12))
        effect_filters = [f"rgbashift=rh={shift}:bh={-shift}:edge=smear"]
    elif c.effect_key in ("barrel", "fisheye"):
        coefficient = -(0.035 + strength * (0.00115 if c.effect_key == "barrel" else 0.0021))
        effect_filters = [f"lenscorrection=cx=0.5:cy=0.5:k1={coefficient:.4f}:k2=0"]
    elif c.effect_key == "light_leak":
        effect_filters = [_ffmpeg_light_leak(strength / 100.0)]
    elif c.effect_key == "tilt_shift":
        effect_filters = [_ffmpeg_tilt_shift(strength / 100.0, canvas_w, canvas_h)]
    elif c.effect_key == "radial_blur":
        effect_filters = [_ffmpeg_radial_blur(strength / 100.0)]
    elif c.effect_key == "camera_shake":
        amount = strength / 100.0
        zoom = 1.0 + 0.045 * amount
        effect_filters = [
            f"crop=w=iw/{zoom:.6f}:h=ih/{zoom:.6f}:"
            f"x=(iw-ow)/2+sin(t*18)*iw*{0.012*amount:.6f}:"
            f"y=(ih-oh)/2+sin(t*15+1.4)*ih*{0.010*amount:.6f}:exact=1",
            f"scale=w=iw*{zoom:.6f}:h=ih*{zoom:.6f}:flags=bicubic"]
    elif c.effect_key == "digital_glitch":
        effect_filters = [_ffmpeg_digital_glitch(strength / 100.0)]
    elif c.effect_key == "echo_trails":
        amount = strength / 100.0
        weights = (1.0 - 0.45 * amount, 0.27 * amount, 0.18 * amount, 0.0)
        effect_filters = [f"tmix=frames=4:weights='{weights[0]:.4f} {weights[1]:.4f} "
                          f"{weights[2]:.4f} {weights[3]:.4f}':scale=1"]
    elif c.effect_key == "halftone":
        effect_filters = [_ffmpeg_halftone(strength / 100.0)]
    elif c.effect_key == "invert":
        amount = strength / 100.0
        effect_filters = [_effect_geq(*(f"({channel}(X,Y)*(1-{amount:.5f})+"
                                         f"(255-{channel}(X,Y))*{amount:.5f})"
                                         for channel in ("r", "g", "b")))]
    elif c.effect_key == "posterize":
        levels = max(4, round(32 - strength * 0.28))
        step = 255.0 / (levels - 1)
        effect_filters = [_effect_geq(*(f"(floor({channel}(X,Y)/{step:.5f}+0.5)*{step:.5f})"
                                         for channel in ("r", "g", "b")))]
    elif c.effect_key == "solarize":
        amount = strength / 100.0
        threshold = 235 - 135 * amount
        effect_filters = [_effect_geq(*(f"({channel}(X,Y)*(1-{amount:.5f})+"
                                         f"(if(gt({channel}(X,Y),{threshold:.3f}),"
                                         f"255-{channel}(X,Y),{channel}(X,Y)))*{amount:.5f})"
                                         for channel in ("r", "g", "b")))]
    elif c.effect_key == "motion_blur":
        amount = strength / 100.0
        weights = (1.0 - 0.75 * amount, 0.35 * amount, 0.22 * amount, 0.18 * amount)
        effect_filters = [f"tmix=frames=4:weights='{weights[0]:.4f} {weights[1]:.4f} "
                          f"{weights[2]:.4f} {weights[3]:.4f}':scale=1"]
    elif c.effect_key == "mirror":
        amount = strength / 100.0
        effect_filters = [_effect_geq(*(f"({channel}(X,Y)*(1-{amount:.5f})+"
                                          f"{channel}(W-1-X,Y)*{amount:.5f})"
                                          for channel in ("r", "g", "b")))]
    elif c.effect_key == "scanlines":
        amount = strength / 100.0
        dim = f"if(eq(mod(Y,4),0),1-{0.48 * amount:.5f},1)"
        effect_filters = [_effect_geq(*(f"({channel}(X,Y)*{dim})"
                                          for channel in ("r", "g", "b")))]
    elif c.effect_key == "wave_warp":
        amount = min(24.0, canvas_w * 0.035) * strength / 100.0
        offset = f"(sin(Y/14)*{amount:.4f})"
        effect_filters = [_effect_geq(*(f"{channel}(clip(X+{offset},0,W-1),Y)"
                                          for channel in ("r", "g", "b")))]
    if c.media.kind == "custom":
        if strength == 0:
            return ["null"]
        return (export_color_filters(c, timeline_offset=c.start) or []) + effect_filters or ["null"]
    if effect_filters:
        return effect_filters
    return ["null"]


def color_luts(c):
    """(3 x 256 lookup table, saturation) for the live preview, or None when nothing changes."""
    if np is None or c.filt in SPECIAL_FILTERS or color_neutral(c):
        return None
    f = tone_function(c) or (lambda x: x)
    g = gains_of(c) or (1.0, 1.0, 1.0)
    base = [f(i / 255) for i in range(256)]
    lut = np.array([[min(255, max(0, round(v * gc * 255))) for v in base] for gc in g], dtype=np.uint8)
    return lut, saturation_of(c)


def _qimage_blur(image, radius):
    """Return a softly blurred copy using Qt's graphics effect."""
    w, h = image.width(), image.height()
    scene = QGraphicsScene()
    scene.setSceneRect(0, 0, w, h)
    item = scene.addPixmap(QPixmap.fromImage(image))
    blur = QGraphicsBlurEffect()
    blur.setBlurRadius(max(1.0, float(radius)))
    blur.setBlurHints(QGraphicsBlurEffect.BlurHint.QualityHint)
    item.setGraphicsEffect(blur)
    softened = QImage(w, h, QImage.Format_RGBA8888)
    softened.fill(Qt.transparent)
    painter = QPainter(softened)
    scene.render(painter, QRectF(0, 0, w, h), QRectF(0, 0, w, h), Qt.IgnoreAspectRatio)
    painter.end()
    return softened


def _clip_mask_image(image, spec):
    """Apply a feathered CapCut-style reveal mask to a clip preview image."""
    if image.isNull() or not spec or spec[0] not in {"square", "circle", "vertical", "brush"}:
        return image
    image = image.convertToFormat(QImage.Format_RGBA8888)
    width, height = image.width(), image.height()
    kind, nx, ny, size, angle, feather, invert, strokes = spec
    short = min(width, height)
    center_x, center_y = width * (0.5 + nx), height * (0.5 + ny)
    mask = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    mask.fill(QColor("white") if invert else Qt.transparent)
    painter = QPainter(mask)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("white"))
    if invert:
        painter.setCompositionMode(QPainter.CompositionMode_Clear)
    shape = QPainterPath()
    if kind == "square":
        half = short * max(1.0, size) / 200.0
        shape.addRect(QRectF(center_x - half, center_y - half, half * 2, half * 2))
    elif kind == "circle":
        radius = short * max(1.0, size) / 200.0
        shape.addEllipse(QRectF(center_x - radius, center_y - radius, radius * 2, radius * 2))
    elif kind == "vertical":
        line_x = width * (0.5 + nx)
        shape.addRect(QRectF(0, 0, line_x, height))
    else:
        brush_width = max(1.0, short * max(1.0, size) / 100.0)
        pen = QPen(QColor("white"), brush_width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        if invert:
            pen.setColor(Qt.transparent)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.translate(center_x, center_y)
        painter.rotate(float(angle))
        painter.translate(-center_x, -center_y)
        for stroke in strokes:
            points = [QPointF(float(x) * width, float(y) * height) for x, y in stroke]
            if not points:
                continue
            if len(points) == 1:
                painter.drawPoint(points[0])
            else:
                path = QPainterPath(points[0])
                for point in points[1:]:
                    path.lineTo(point)
                painter.drawPath(path)
    if kind != "brush":
        transform = QTransform()
        if kind == "vertical":
            transform.translate(width * (0.5 + nx), center_y)
        else:
            transform.translate(center_x, center_y)
        transform.rotate(float(angle))
        if kind == "vertical":
            transform.translate(-width * (0.5 + nx), -center_y)
        else:
            transform.translate(-center_x, -center_y)
        painter.setTransform(transform, True)
        painter.drawPath(shape)
    painter.end()
    if feather > 0:
        mask = _qimage_blur(mask, min(80.0, short * float(feather) / 400.0))
    result = QImage(image)
    output = QPainter(result)
    output.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    output.drawImage(0, 0, mask)
    output.end()
    return result


def _numpy_special_filter_image(image, key, strength, hue=0):
    """Pixel-accurate live treatment for the five non-standard filter looks."""
    if np is None or strength <= 0 or key not in SPECIAL_FILTERS:
        return image
    image = image.convertToFormat(QImage.Format_RGBA8888)
    w, h = image.width(), image.height()
    if not w or not h:
        return image
    arr = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(
        h, image.bytesPerLine())[:, :w * 4].reshape(h, w, 4)
    original = arr[..., :3].astype(np.float32)
    alpha = arr[..., 3].copy()
    amount = max(0.0, min(1.0, float(strength) / 100.0))
    lum = (original[..., 0] * 0.2126 + original[..., 1] * 0.7152
           + original[..., 2] * 0.0722)

    if key == "duotone":
        shadow = np.array((14.0, 22.0, 56.0), dtype=np.float32)
        highlight = np.array((252.0, 187.0, 119.0), dtype=np.float32)
        mapped = shadow + (lum[..., None] / 255.0) * (highlight - shadow)
        result = original * (1.0 - amount) + mapped * amount
    elif key == "color_isolation":
        target_color = np.array(QColor.fromHsv(int(hue) % 360, 255, 255).getRgb()[:3], dtype=np.float32)
        target_lum = float(np.dot(target_color, (0.2126, 0.7152, 0.0722)))
        target_chroma = target_color - target_lum
        chroma = original - lum[..., None]
        dot = np.sum(chroma * target_chroma, axis=2)
        chroma_norm = np.sqrt(np.sum(chroma * chroma, axis=2))
        target_norm = float(np.sqrt(np.sum(target_chroma * target_chroma)))
        similarity = dot / np.maximum(1.0, chroma_norm * target_norm)
        hue_mask = np.clip((similarity - 0.68) / 0.32, 0.0, 1.0)
        saturation_mask = np.clip(chroma_norm / 72.0, 0.0, 1.0)
        mask = (hue_mask * saturation_mask)[..., None]
        isolated = lum[..., None] + chroma * mask
        result = original * (1.0 - amount) + isolated * amount
    elif key == "bleach_bypass":
        reduced = lum[..., None] + (original - lum[..., None]) * 0.38
        mapped = np.clip((reduced - 128.0) * 1.45 + 128.0, 0.0, 255.0)
        result = original * (1.0 - amount) + mapped * amount
    elif key == "thermal":
        stops = np.array((0, 64, 128, 192, 255), dtype=np.float32)
        colors = np.array(((20, 0, 58), (20, 40, 190), (0, 210, 215),
                           (255, 220, 40), (255, 255, 245)), dtype=np.float32)
        mapped = np.stack([np.interp(lum, stops, colors[:, channel]) for channel in range(3)], axis=2)
        result = original * (1.0 - amount) + mapped * amount
    else:  # night vision
        value = np.clip((lum - 15.0) * 1.18, 0.0, 255.0)
        mapped = np.stack((value * 0.16, value, value * 0.12), axis=2)
        result = original * (1.0 - amount) + mapped * amount

    out = np.empty((h, w, 4), dtype=np.uint8)
    out[..., :3] = np.clip(result, 0.0, 255.0).astype(np.uint8)
    out[..., 3] = alpha
    return QImage(out.data, w, h, w * 4, QImage.Format_RGBA8888).copy()


def _numpy_selected_color_image(image, color, strength):
    """Adjust saturation only for pixels near the hue sampled from the preview."""
    if np is None or not strength or not QColor(color).isValid():
        return image
    image = image.convertToFormat(QImage.Format_RGBA8888)
    w, h = image.width(), image.height()
    if not w or not h:
        return image
    raw = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(h, image.bytesPerLine())
    rgba = raw[:, :w * 4].reshape(h, w, 4)
    original = rgba[..., :3].astype(np.float32)
    alpha = rgba[..., 3].copy()
    target_rgb = np.array(QColor(color).getRgb()[:3], dtype=np.float32)
    target_lum = float(np.dot(target_rgb, (0.2126, 0.7152, 0.0722)))
    target_chroma = target_rgb - target_lum
    target_norm = float(np.sqrt(np.sum(target_chroma * target_chroma)))
    if target_norm < 1:
        return image
    lum = (original[..., 0] * 0.2126 + original[..., 1] * 0.7152
           + original[..., 2] * 0.0722)
    chroma = original - lum[..., None]
    chroma_norm = np.sqrt(np.sum(chroma * chroma, axis=2))
    similarity = np.sum(chroma * target_chroma, axis=2) / np.maximum(1.0, chroma_norm * target_norm)
    hue_mask = np.clip((similarity - 0.78) / 0.22, 0.0, 1.0)
    chroma_mask = np.clip(chroma_norm / 56.0, 0.0, 1.0)
    mask = (hue_mask * chroma_mask)[..., None]
    factor = np.clip(1.0 + (float(strength) / 100.0) * mask, 0.0, 2.0)
    result = lum[..., None] + chroma * factor
    out = np.empty((h, w, 4), dtype=np.uint8)
    out[..., :3] = np.clip(result, 0.0, 255.0).astype(np.uint8)
    out[..., 3] = alpha
    return QImage(out.data, w, h, w * 4, QImage.Format_RGBA8888).copy()


def _numpy_effect_image(image, kind, strength, timestamp=0.0):
    """Live preview for effects that are easier to express as pixel operations."""
    if np is None or strength <= 0:
        return image
    image = image.convertToFormat(QImage.Format_RGBA8888)
    w, h = image.width(), image.height()
    if not w or not h:
        return image
    raw = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(h, image.bytesPerLine())
    rgba = raw[:, :w * 4].reshape(h, w, 4)
    rgb = rgba[..., :3].astype(np.float32)
    alpha = rgba[..., 3].copy()
    amount = max(0.0, min(1.0, float(strength) / 100.0))

    if kind == "vignette":
        yy, xx = np.ogrid[:h, :w]
        nx = (xx - (w - 1) / 2) / max(1.0, w * 0.5)
        ny = (yy - (h - 1) / 2) / max(1.0, h * 0.5)
        radius = np.sqrt(nx * nx + ny * ny)
        edge = np.clip((radius - 0.12) / 1.18, 0.0, 1.0)
        rgb *= (1.0 - amount * 0.76 * edge[..., None] ** 1.4)
    elif kind == "sharpen":
        padded = np.pad(rgb, ((1, 1), (1, 1), (0, 0)), mode="edge")
        softened = (padded[1:-1, 1:-1] * 4 + padded[:-2, 1:-1] + padded[2:, 1:-1]
                    + padded[1:-1, :-2] + padded[1:-1, 2:]) / 8.0
        rgb += (rgb - softened) * (amount * 2.0)
    elif kind == "film_grain":
        rng = np.random.default_rng((w * 73856093 + h * 19349663) & 0xFFFFFFFF)
        grain = rng.normal(0.0, 1.5 + amount * 18.0, (h, w, 1)).astype(np.float32)
        rgb += grain
    elif kind == "glow":
        softened = _qimage_blur(image, max(1.0, 1.5 + amount * 7.0))
        braw = np.frombuffer(softened.constBits(), dtype=np.uint8).reshape(h, softened.bytesPerLine())
        bloom = braw[:, :w * 4].reshape(h, w, 4)[..., :3].astype(np.float32)
        luma = (rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722) / 255.0
        highlights = np.clip((luma - 0.43) / 0.57, 0.0, 1.0)[..., None]
        screen = 255.0 - ((255.0 - rgb) * (255.0 - bloom) / 255.0)
        mix = highlights * (0.78 * amount)
        rgb = rgb * (1.0 - mix) + screen * mix
    elif kind in ("vhs", "chromatic_aberration"):
        max_shift = max(1, int(round(amount * (4 if kind == "vhs" else 12))))
        shift = min(max_shift, max(1, w // 10))
        padded = np.pad(rgb, ((0, 0), (shift, shift), (0, 0)), mode="edge")
        rgb = rgb.copy()
        rgb[..., 0] = padded[:, shift - shift:shift - shift + w, 0]
        rgb[..., 2] = padded[:, shift + shift:shift + shift + w, 2]
        if kind == "vhs":
            rgb[::3] *= (1.0 - amount * 0.22)
            rng = np.random.default_rng((w * 83492791 + h * 2971215073) & 0xFFFFFFFF)
            rgb += rng.normal(0.0, 1.0 + amount * 13.0, rgb.shape).astype(np.float32)
    elif kind in ("barrel", "fisheye"):
        yy, xx = np.indices((h, w), dtype=np.float32)
        nx = (xx - (w - 1) / 2) / max(1.0, w * 0.5)
        ny = (yy - (h - 1) / 2) / max(1.0, h * 0.5)
        radius_sq = nx * nx + ny * ny
        distortion = (0.12 if kind == "barrel" else 0.23) * amount
        factor = 1.0 - distortion * radius_sq
        sx = np.rint((nx * factor + 1.0) * (w - 1) * 0.5).astype(np.int32)
        sy = np.rint((ny * factor + 1.0) * (h - 1) * 0.5).astype(np.int32)
        inside = (sx >= 0) & (sx < w) & (sy >= 0) & (sy < h)
        sx, sy = np.clip(sx, 0, w - 1), np.clip(sy, 0, h - 1)
        sampled = rgb[sy, sx]
        rgb = np.where(inside[..., None], sampled, 0.0)
    elif kind == "light_leak":
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        cx = 0.18 + 0.64 * (0.5 + 0.5 * math.sin(float(timestamp) * 1.1))
        nx, ny = xx / max(1, w - 1), yy / max(1, h - 1)
        leak = amount * 0.62 * np.exp(-2.2 * (((nx - cx) / 0.34) ** 2
                                                 + ((ny - 0.40) / 0.66) ** 2))
        tint = np.array((255.0, 128.0, 48.0), dtype=np.float32)
        rgb += (tint - rgb) * leak[..., None]
    elif kind == "tilt_shift":
        radius = max(1, round(min(w, h) * 0.045 * amount))
        padded = np.pad(rgb, ((radius, radius), (radius, radius), (0, 0)), mode="edge")
        center = padded[radius:radius + h, radius:radius + w]
        blurred = center * 0.40
        blurred += (padded[radius:radius + h, :w]
                    + padded[radius:radius + h, 2 * radius:2 * radius + w]
                    + padded[:h, radius:radius + w]
                    + padded[2 * radius:2 * radius + h, radius:radius + w]) * 0.15
        yy = np.arange(h, dtype=np.float32)[:, None] / max(1.0, h - 1)
        mask = np.clip((np.abs(yy - 0.5) - 0.16) / 0.30, 0.0, 1.0) * amount
        rgb = center * (1.0 - mask[..., None]) + blurred * mask[..., None]
    elif kind == "radial_blur":
        yy, xx = np.indices((h, w), dtype=np.float32)
        radius = 0.032 * amount
        blurred = np.zeros_like(rgb)
        for factor, weight in ((-2.0, 0.12), (-1.0, 0.20), (0.0, 0.36), (1.0, 0.20), (2.0, 0.12)):
            sx = np.clip(np.rint(w / 2 + (xx - w / 2) * (1.0 + factor * radius)), 0, w - 1).astype(np.int32)
            sy = np.clip(np.rint(h / 2 + (yy - h / 2) * (1.0 + factor * radius)), 0, h - 1).astype(np.int32)
            blurred += rgb[sy, sx] * weight
        rgb = blurred
    elif kind == "camera_shake":
        yy, xx = np.indices((h, w), dtype=np.float32)
        zoom = 1.0 + 0.045 * amount
        dx = w * 0.012 * amount * math.sin(float(timestamp) * 18.0)
        dy = h * 0.010 * amount * math.sin(float(timestamp) * 15.0 + 1.4)
        sx = np.clip(np.rint((xx - w / 2) / zoom + w / 2 + dx), 0, w - 1).astype(np.int32)
        sy = np.clip(np.rint((yy - h / 2) / zoom + h / 2 + dy), 0, h - 1).astype(np.int32)
        rgb = rgb[sy, sx]
    elif kind == "digital_glitch":
        rgb = rgb.copy()
        band_h = max(4, h // 9)
        phase = int(float(timestamp) * 12.0)
        for band in range(1, 9):
            if (band * 7 + phase * 3) % 17 < 4:
                y0 = min(h, band * band_h)
                y1 = min(h, y0 + max(2, band_h // 2))
                shift = int(round((0.045 + 0.06 * ((band + phase) % 2)) * amount * w))
                if y0 < y1 and shift:
                    rgb[y0:y1] = np.roll(rgb[y0:y1], shift if band % 2 else -shift, axis=1)
                    rgb[y0:y1, :, 0] = np.roll(rgb[y0:y1, :, 0], -max(1, shift // 3), axis=1)
    elif kind == "echo_trails":
        pad = max(1, w // 14)
        padded = np.pad(rgb, ((0, 0), (pad, pad), (0, 0)), mode="edge")
        result = rgb * (1.0 - 0.45 * amount)
        for distance, weight in ((max(1, pad // 2), 0.27), (pad, 0.18)):
            ghost = padded[:, pad - distance:pad - distance + w]
            result += ghost * (weight * amount)
        rgb = result
    elif kind == "halftone":
        yy, xx = np.indices((h, w), dtype=np.float32)
        cell = 10.0
        gx, gy = np.mod(xx, cell) - cell / 2, np.mod(yy, cell) - cell / 2
        lum = rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722
        dot_radius = (1.0 - lum / 255.0) * (3.6 + 1.1 * amount)
        dots = ((gx * gx + gy * gy) < dot_radius * dot_radius)
        rgb *= np.where(dots, 1.0 - 0.82 * amount, 1.0)[..., None]
    elif kind == "invert":
        rgb = rgb * (1.0 - amount) + (255.0 - rgb) * amount
    elif kind == "posterize":
        levels = max(4, round(32 - amount * 28))
        step = 255.0 / (levels - 1)
        rgb = np.round(rgb / step) * step
    elif kind == "solarize":
        threshold = 235.0 - 135.0 * amount
        solar = np.where(rgb > threshold, 255.0 - rgb, rgb)
        rgb = rgb * (1.0 - amount) + solar * amount
    elif kind == "motion_blur":
        shift = max(1, round(min(w, 12) * amount))
        padded = np.pad(rgb, ((0, 0), (shift * 3, 0), (0, 0)), mode="edge")
        blurred = rgb * (1.0 - 0.75 * amount)
        for distance, weight in ((1, 0.35), (2, 0.22), (3, 0.18)):
            start = shift * 3 - distance * shift
            blurred += padded[:, start:start + w] * (amount * weight)
        rgb = blurred
    elif kind == "mirror":
        rgb = rgb * (1.0 - amount) + rgb[:, ::-1] * amount
    elif kind == "scanlines":
        rgb = rgb.copy()
        rgb[::4] *= 1.0 - 0.48 * amount
    elif kind == "wave_warp":
        max_shift = int(math.ceil(min(24.0, w * 0.035) * amount))
        padded = np.pad(rgb, ((0, 0), (max_shift, max_shift), (0, 0)), mode="edge")
        warped = np.empty_like(rgb)
        for y in range(h):
            shift = int(round(math.sin(y / 14.0) * min(24.0, w * 0.035) * amount))
            start = max_shift + shift
            warped[y] = padded[y, start:start + w]
        rgb = warped
    else:
        return image

    out = np.empty((h, w, 4), dtype=np.uint8)
    out[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    out[..., 3] = alpha
    return QImage(out.data, w, h, w * 4, QImage.Format_RGBA8888).copy()


def _numpy_color_image(image, lut, sat, teal_orange_strength=0):
    """Apply a filter's live-preview color treatment to an image."""
    if np is None or lut is None:
        return image
    image = image.convertToFormat(QImage.Format_RGBA8888)
    w, h = image.width(), image.height()
    if not w or not h:
        return image
    arr = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(
        h, image.bytesPerLine())[:, :w * 4].reshape(h, w, 4)
    r, g, b = (lut[i][arr[..., i]] for i in range(3))
    if abs(sat - 1) > 1e-3:
        r, g, b = (x.astype(np.int32) for x in (r, g, b))
        gray = (r * 54 + g * 183 + b * 19) >> 8
        k = int(sat * 256)
        r, g, b = (np.clip(gray + (((x - gray) * k) >> 8), 0, 255) for x in (r, g, b))
    mix = max(0.0, min(1.0, float(teal_orange_strength) / 100.0))
    if mix:
        lum = (r.astype(np.float32) * 0.2126 + g.astype(np.float32) * 0.7152
               + b.astype(np.float32) * 0.0722) / 255.0
        shadows, highlights = (1.0 - lum) ** 2, lum ** 2
        r = np.clip(r.astype(np.float32) + mix * (-shadows * 20.0 + highlights * 23.0), 0, 255)
        g = np.clip(g.astype(np.float32) + mix * (shadows * 4.0 + highlights * 6.0), 0, 255)
        b = np.clip(b.astype(np.float32) + mix * (shadows * 23.0 - highlights * 20.0), 0, 255)
    out = np.empty((h, w, 4), dtype=np.uint8)
    out[..., 0], out[..., 1], out[..., 2], out[..., 3] = r, g, b, arr[..., 3]
    return QImage(out.data, w, h, w * 4, QImage.Format_RGBA8888).copy()


def _preview_crop(image, width=100, height=100):
    """Scale a supplied sample image into a consistent square card thumbnail."""
    if image.isNull():
        return QImage()
    scaled = image.scaled(width, height, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    x, y = max(0, (scaled.width() - width) // 2), max(0, (scaled.height() - height) // 2)
    return scaled.copy(x, y, min(width, scaled.width()), min(height, scaled.height()))


def _filter_preview_image(source, key, hue=0):
    """Render a filter thumbnail using the same LUT and color treatment as the canvas."""
    image = _preview_crop(source)
    if np is None or image.isNull():
        return image
    if key in SPECIAL_FILTERS:
        return _numpy_special_filter_image(image, key, 100, hue)
    media = Media(-1, "", "image", 1.0, image.width(), image.height(), False, "Filter preview")
    clip = Clip(-1, media, 0, 0.0, 0.0, 1.0, filt=key, filt_amt=100)
    treatment = color_luts(clip)
    if treatment:
        lut, sat = treatment
        return _numpy_color_image(image, lut, sat, 100 if key == "teal_orange" else 0)
    return image


def _effect_preview_image(source, key):
    """Render an effect thumbnail at full strength, matching the live canvas preview."""
    image = _preview_crop(source)
    if image.isNull():
        return image
    if key == "pixelate":
        w, h = image.width(), image.height()
        # Keep the thumbnail recognizable; the actual timeline effect remains stronger.
        block = 9
        small = image.scaled(max(1, w // block), max(1, h // block),
                             Qt.IgnoreAspectRatio, Qt.FastTransformation)
        return small.scaled(w, h, Qt.IgnoreAspectRatio, Qt.FastTransformation)
    if key == "blur":
        return _qimage_blur(image, 22.0)
    return _numpy_effect_image(image, key, 100, 0.18) if np is not None else image


def _preview_card(label, image, tooltip):
    """Build an image-first tool button for filter and effect selection."""
    button = QToolButton()
    button.setObjectName("previewCard")
    button.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
    button.setText(label)
    button.setIcon(QIcon(QPixmap.fromImage(image)) if not image.isNull() else QIcon())
    button.setIconSize(QSize(96, 96))
    button.setMinimumHeight(130)
    button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    button.setToolTip(tooltip)
    button.setAccessibleName(label + " preview")
    return button


class ColorEffect(QGraphicsEffect):
    """Apply per-clip and layer effects to one preview item."""

    def __init__(self, steps, timestamp=0.0):
        super().__init__()
        self.steps = steps
        self.timestamp = float(timestamp)

    def set_params(self, steps, timestamp=None):
        self.steps = steps
        if timestamp is not None:
            self.timestamp = float(timestamp)
        self.update()

    def draw(self, painter):
        pix = self.sourcePixmap(Qt.DeviceCoordinates)
        if pix.isNull():
            return
        dev = painter.worldTransform().mapRect(self.boundingRect()).toAlignedRect()
        img = pix.toImage().convertToFormat(QImage.Format_RGBA8888)
        for step in self.steps:
            kind, value = step[:2]
            mask = step[2] if len(step) > 2 else None
            if mask is None:
                region = img.rect()
            else:
                device_mask = painter.worldTransform().mapRect(mask).toAlignedRect()
                device_mask.translate(-dev.x(), -dev.y())
                region = device_mask.intersected(img.rect())
            if region.isEmpty():
                continue
            piece = img.copy(region)
            w, h = piece.width(), piece.height()
            if kind == "color" and np is not None:
                lut, sat = value
                teal_orange = step[4] if len(step) > 4 and step[3] == "teal_orange" else 0
                piece = _numpy_color_image(piece, lut, sat, teal_orange)
            elif kind == "special_color" and np is not None:
                filter_key, strength, hue = value
                piece = _numpy_special_filter_image(piece, filter_key, strength, hue)
            elif kind == "selected_color" and np is not None:
                color, strength = value
                piece = _numpy_selected_color_image(piece, color, strength)
            elif kind == "clip_mask":
                piece = _clip_mask_image(piece, value)
            elif kind == "pixelate":
                block = max(2, 2 + round(float(value) * 0.32))
                small = piece.scaled(max(1, w // block), max(1, h // block),
                                     Qt.IgnoreAspectRatio, Qt.FastTransformation)
                piece = small.scaled(w, h, Qt.IgnoreAspectRatio, Qt.FastTransformation)
            elif kind == "blur":
                piece = _qimage_blur(piece, max(1.0, float(value) * 0.22))
            elif kind in EFFECTS:
                if np is not None:
                    piece = _numpy_effect_image(piece, kind, float(value), self.timestamp)
            qp = QPainter(img)
            qp.drawImage(region.topLeft(), piece)
            qp.end()
        painter.save()
        painter.setWorldTransform(QTransform())
        painter.drawImage(dev.topLeft(), img)
        painter.restore()


class ToneCurveWidget(QWidget):
    """Interactive input-to-output light curve with draggable control points."""
    changed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.points = [list(point) for point in DEFAULT_LIGHT_CURVE]
        self.drag_index = -1
        self.setMinimumSize(190, 205)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)

    def plot_rect(self):
        return QRectF(24, 8, max(1, self.width() - 36), max(1, self.height() - 34))

    def to_pixel(self, point):
        rect = self.plot_rect()
        return QPointF(rect.left() + point[0] * rect.width(), rect.bottom() - point[1] * rect.height())

    def from_pixel(self, point):
        rect = self.plot_rect()
        x = min(1.0, max(0.0, (point.x() - rect.left()) / rect.width()))
        y = min(1.0, max(0.0, (rect.bottom() - point.y()) / rect.height()))
        return x, y

    def set_points(self, points):
        self.points = [list(point) for point in points] if points else [list(p) for p in DEFAULT_LIGHT_CURVE]
        self.update()

    def curve_value(self, x):
        return pchip(self.points)(x)

    def nearest_point(self, point):
        return min(range(1, len(self.points) - 1),
                   key=lambda i: math.hypot(point.x() - self.to_pixel(self.points[i]).x(),
                                            point.y() - self.to_pixel(self.points[i]).y()),
                   default=-1)

    def nearest_curve_x(self, point):
        rect = self.plot_rect()
        return min(1.0, max(0.0, (point.x() - rect.left()) / rect.width()))

    def insert_at(self, point):
        x, y = self.from_pixel(point)
        if x <= 0.025 or x >= 0.975 or any(abs(x - p[0]) < 0.035 for p in self.points):
            return -1
        y = self.curve_value(x)
        self.points.append([x, y])
        self.points.sort(key=lambda p: p[0])
        self.drag_index = next(i for i, p in enumerate(self.points) if abs(p[0] - x) < 1e-7)
        self.emit_change()
        return self.drag_index

    def emit_change(self):
        self.changed.emit([tuple(point) for point in self.points])
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor(theme_color("#090711")))
        rect = self.plot_rect()
        painter.setPen(QPen(QColor(theme_color("#302440")), 1))
        painter.setBrush(QColor(theme_color("#100d1b")))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 6, 6)
        painter.fillRect(rect, QColor(theme_color("#0c0914")))
        painter.setPen(QPen(QColor(theme_color("#322944")), 1, Qt.DotLine))
        for step in range(1, 4):
            x = rect.left() + rect.width() * step / 4
            y = rect.top() + rect.height() * step / 4
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
        painter.setPen(QPen(QColor(theme_color("#716684")), 1, Qt.DashLine))
        painter.drawLine(self.to_pixel((0, 0)), self.to_pixel((1, 1)))
        painter.setPen(QPen(QColor(theme_color("#ff873b")), 2.5))
        curve = pchip(self.points)
        previous = self.to_pixel((0, curve(0)))
        for step in range(1, 121):
            x = step / 120
            current = self.to_pixel((x, curve(x)))
            painter.drawLine(previous, current)
            previous = current
        for index, point in enumerate(self.points):
            pixel = self.to_pixel(point)
            painter.setPen(QPen(QColor(theme_color("#fff1e7")), 1.5))
            painter.setBrush(QColor(theme_color("#f17a41") if index == self.drag_index
                                    else theme_color("#1c1528")))
            painter.drawEllipse(pixel, 5, 5)
        painter.setPen(QColor(theme_color("#9ba8c9")))
        painter.drawText(QRectF(rect.left(), rect.bottom() + 4, rect.width(), 20),
                         Qt.AlignCenter, "Input light  →  Output light")

    def mousePressEvent(self, event):
        point = event.position()
        if event.button() == Qt.RightButton:
            index = self.nearest_point(point)
            if len(self.points) > 3 and index >= 0 and math.hypot(
                    point.x() - self.to_pixel(self.points[index]).x(),
                                         point.y() - self.to_pixel(self.points[index]).y()) <= 13:
                self.points.pop(index)
                self.drag_index = -1
                self.emit_change()
            return
        if event.button() != Qt.LeftButton:
            return
        index = self.nearest_point(point)
        if index >= 0 and math.hypot(point.x() - self.to_pixel(self.points[index]).x(),
                                     point.y() - self.to_pixel(self.points[index]).y()) <= 13:
            self.drag_index = index
        else:
            self.drag_index = -1
        self.update()

    def mouseDoubleClickEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        point = event.position()
        index = self.nearest_point(point)
        near_existing = (index >= 0 and math.hypot(
            point.x() - self.to_pixel(self.points[index]).x(),
            point.y() - self.to_pixel(self.points[index]).y()) <= 13)
        if not near_existing:
            self.drag_index = self.insert_at(point)
        self.update()
        event.accept()

    def mouseMoveEvent(self, event):
        if self.drag_index < 1 or self.drag_index >= len(self.points) - 1:
            return
        x, y = self.from_pixel(event.position())
        left_x = self.points[self.drag_index - 1][0] + 0.025
        right_x = self.points[self.drag_index + 1][0] - 0.025
        if left_x <= right_x:
            self.points[self.drag_index] = [min(right_x, max(left_x, x)), y]
            self.points.sort(key=lambda point: point[0])
            self.emit_change()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_index = -1
            self.update()


class ClipView:
    """Scene items + players for one clip."""

    def __init__(self, ed, clip):
        m = clip.media
        self.kick = self.fkick = 0.0
        self.fx = self.fx_out = self.fx_key = None
        self.color_fx = self.color_key = None
        self.player = self.audio = self.content = None
        self.container = QGraphicsRectItem()
        self.container.setPen(QPen(Qt.NoPen))
        self.container.setBrush(Qt.NoBrush)
        self.container.setFlag(QGraphicsItem.ItemClipsChildrenToShape, True)
        if m.kind == "text":
            self.content = QGraphicsPixmapItem(QPixmap.fromImage(render_text_image(clip)), self.container)
            self.content.setTransformationMode(Qt.SmoothTransformation if clip.aa else Qt.FastTransformation)
        elif m.kind == "brush":
            self.content = QGraphicsPixmapItem(
                QPixmap.fromImage(render_brush_image(clip.brush, m.w, m.h)), self.container)
            self.content.setTransformationMode(Qt.SmoothTransformation)
        elif m.kind == "image":
            self.content = QGraphicsPixmapItem(QPixmap(m.path), self.container)
            self.content.setTransformationMode(Qt.SmoothTransformation)
        elif m.kind in ("filter", "effect", "custom", "transition"):
            pass
        else:
            if m.kind == "video":
                self.content = QGraphicsVideoItem(self.container)
                self.content.setSize(QSizeF(m.w, m.h))
            self.player = QMediaPlayer()
            self.audio = QAudioOutput()
            self.player.setAudioOutput(self.audio)
            if self.content is not None:
                self.player.setVideoOutput(self.content)
            self.player.setSource(QUrl.fromLocalFile(m.path))
            self.player.mediaStatusChanged.connect(lambda _s: ed.sync())
            if m.kind == "video":
                self.player.play()
                self.player.pause()  # show first frame
        self.container.setParentItem(ed.bg)      # a child of the canvas, so it is clipped to it

    def set_fx(self, path, key):
        """Second player that plays a pre-rendered copy of the clip's audio with the effects applied."""
        if self.fx is None:
            self.fx = QMediaPlayer()
            self.fx_out = QAudioOutput()
            self.fx.setAudioOutput(self.fx_out)
        self.fx.setSource(QUrl.fromLocalFile(path))
        self.fx_key, self.fkick = key, 0.0

    def stop_players(self):
        for pl in (self.player, self.fx):
            if pl:
                pl.stop()
                pl.setSource(QUrl())

    def destroy(self, ed):
        self.stop_players()
        ed.scene.removeItem(self.container)


class PreviewView(QGraphicsView):
    """Move mode: drag a clip to reposition it. Crop mode: drag a crop box on the selected clip."""
    MIN = 8

    def __init__(self, ed):
        super().__init__(ed.scene)
        self.ed = ed
        self.setBackgroundBrush(QColor(ed.p.canvas_color))
        self.mode = "move"
        self.state = None
        self.guides = []
        self.setBackgroundBrush(QColor(theme_color("#222222")))
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        self.setMinimumSize(180, 64)
        self.setMouseTracking(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setAcceptDrops(False)
        self.viewport().setAcceptDrops(False)
        self.viewport().installEventFilter(self)

    def fit(self):
        if not self.sceneRect().isEmpty():
            self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()

    def eventFilter(self, watched, event):
        if watched is self.viewport():
            if event.type() == QEvent.Enter:
                if self.ed.adjust_eyedropper:
                    set_temporary_cursor("eyedropper")
                elif self.ed.mask_edit_mode or self.ed.brush_mode:
                    set_temporary_cursor("crosshair")
            elif event.type() == QEvent.Leave and not self.ed.adjust_eyedropper:
                set_temporary_cursor(None)
        return super().eventFilter(watched, event)

    # crop helpers (all in the clip's source-pixel coordinates)
    def _crop_ctx(self):
        c = self.ed.selected_clip()
        if not c or c.media.kind in ("audio", "text", "filter", "effect") or c.id not in self.ed.views:
            return None
        v = self.ed.views[c.id]
        full = QRectF(0, 0, c.media.w, c.media.h)
        cur = QRectF(*c.crop) if c.crop else QRectF(full)
        return c, v, full, cur

    def _hit(self, lp, cur, full, v):
        s = self.transform().m11() * v.container.scale()
        m = 10 / s if s > 0 else 10
        near_y = cur.top() - m <= lp.y() <= cur.bottom() + m
        near_x = cur.left() - m <= lp.x() <= cur.right() + m
        edges = ""
        if near_y and abs(lp.x() - cur.left()) <= m:
            edges += "l"
        elif near_y and abs(lp.x() - cur.right()) <= m:
            edges += "r"
        if near_x and abs(lp.y() - cur.top()) <= m:
            edges += "t"
        elif near_x and abs(lp.y() - cur.bottom()) <= m:
            edges += "b"
        if edges:
            return edges
        if cur == full:
            return "new"
        return "move" if cur.contains(lp) else "new"

    CURSORS = {"l": "resize_h", "r": "resize_h", "t": "resize_v", "b": "resize_v",
               "lt": "resize_diag1", "rb": "resize_diag1", "rt": "resize_diag2",
               "lb": "resize_diag2", "move": "move", "new": "crosshair"}

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        if self.ed.adjust_eyedropper:
            self.ed.sample_adjust_color(e.position().toPoint())
            e.accept()
            return
        pt = self.mapToScene(e.position().toPoint())
        if self.ed.brush_mode:
            if self.sceneRect().contains(pt):
                self.ed.brush_current = {"points": [[pt.x(), pt.y()]],
                                         "color": self.ed.brush_color.name(),
                                         "width": self.ed.brush_width.value()}
                self.viewport().update()
            e.accept()
            return
        if self.ed.mask_edit_mode and self.ed.start_mask_drag(pt):
            e.accept()
            return
        if self.mode == "move":
            cid = self.ed.pick(pt)
            if cid is not None:
                self.ed.select(cid)
                c0 = self.ed.p.get(cid)
                transform = c0.transform_at(max(0.0, self.ed.t - c0.start))
                self.state = ("drag", pt, transform["x"], transform["y"])
            return
        ctx = self._crop_ctx()
        if ctx:
            c, v, full, cur = ctx
            lp = v.container.mapFromScene(pt)
            self.state = (self._hit(lp, cur, full, v), lp, QRectF(cur))

    def mouseMoveEvent(self, e):
        pt = self.mapToScene(e.position().toPoint())
        if self.ed.adjust_eyedropper:
            set_temporary_cursor("eyedropper")
            return
        if self.ed.mask_drag:
            self.ed.move_mask_drag(pt)
            e.accept()
            return
        if self.ed.brush_mode:
            if self.ed.brush_current and e.buttons() & Qt.LeftButton and self.sceneRect().contains(pt):
                points = self.ed.brush_current["points"]
                if not points or math.hypot(pt.x() - points[-1][0], pt.y() - points[-1][1]) >= 1.5:
                    points.append([pt.x(), pt.y()])
                self.viewport().update()
            else:
                set_temporary_cursor("crosshair")
            e.accept()
            return
        if self.ed.mask_edit_mode:
            set_temporary_cursor("crosshair")
            return
        st = self.state
        if st is None:
            if self.mode == "crop":
                ctx = self._crop_ctx()
                if ctx:
                    c, v, full, cur = ctx
                    set_temporary_cursor(self.CURSORS.get(
                        self._hit(v.container.mapFromScene(pt), cur, full, v)))
            else:
                set_temporary_cursor("move" if self.ed.pick(pt) is not None else None)
            return
        if st[0] == "drag":
            self.ed.move_selected(st[2] + pt.x() - st[1].x(), st[3] + pt.y() - st[1].y())
            return
        ctx = self._crop_ctx()
        if not ctx:
            return
        c, v, full, _ = ctx
        mode, anchor, orig = st
        lp = v.container.mapFromScene(pt)
        if mode == "new":
            r = QRectF(anchor, lp).normalized()
        elif mode == "move":
            r = orig.translated(lp - anchor)
            r.moveLeft(max(0, min(r.left(), full.width() - r.width())))
            r.moveTop(max(0, min(r.top(), full.height() - r.height())))
        else:
            r = QRectF(orig)
            if "l" in mode:
                r.setLeft(lp.x())
            if "r" in mode:
                r.setRight(lp.x())
            if "t" in mode:
                r.setTop(lp.y())
            if "b" in mode:
                r.setBottom(lp.y())
            r = r.normalized()
        r = r.intersected(full)
        if r.width() < self.MIN or r.height() < self.MIN:
            return
        self.ed.set_crop(c, (round(r.x()), round(r.y()), round(r.width()), round(r.height())))

    def mouseReleaseEvent(self, e):
        if self.ed.finish_mask_drag():
            e.accept()
            return
        if self.ed.brush_mode:
            if self.ed.brush_current:
                self.ed.brush_strokes.append(self.ed.brush_current)
                self.ed.brush_current = None
                self.viewport().update()
            e.accept()
            return
        self.state = None
        if self.guides:
            self.guides = []
            self.viewport().update()

    def drawForeground(self, painter, _rect):
        if self.guides:
            gp = QPen(QColor(theme_color("#ff4fd8")), 1.5, Qt.DashLine)
            gp.setCosmetic(True)
            painter.save()
            painter.setPen(gp)
            sr = self.sceneRect()
            for kind, g in self.guides:
                if kind == "v":
                    painter.drawLine(QPointF(g, 0), QPointF(g, sr.height()))
                else:
                    painter.drawLine(QPointF(0, g), QPointF(sr.width(), g))
            painter.restore()
        brush_strokes = list(self.ed.brush_strokes)
        if self.ed.brush_current:
            brush_strokes.append(self.ed.brush_current)
        if brush_strokes:
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            for stroke in brush_strokes:
                points = stroke.get("points", [])
                if not points:
                    continue
                pen = QPen(QColor(stroke.get("color", "#ff7a32")),
                           max(1.0, float(stroke.get("width", 10))), Qt.SolidLine,
                           Qt.RoundCap, Qt.RoundJoin)
                painter.setPen(pen)
                if len(points) == 1:
                    painter.drawPoint(QPointF(*points[0]))
                else:
                    path = QPainterPath(QPointF(*points[0]))
                    for point in points[1:]:
                        path.lineTo(QPointF(*point))
                    painter.drawPath(path)
            painter.restore()
        c = self.ed.selected_clip()
        if not c or c.media.kind == "audio" or c.id not in self.ed.views:
            return
        v = self.ed.views[c.id]
        if not v.container.isVisible() and c.media.kind != "custom":
            return
        pen = QPen(QColor(theme_color("#00e5ff")), 2)
        pen.setCosmetic(True)
        painter.save()
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        if self.mode == "crop" and c.media.kind != "text":
            painter.setTransform(v.container.sceneTransform(), True)
            full = QRectF(0, 0, c.media.w, c.media.h)
            cur = QRectF(*c.crop) if c.crop else full
            if cur != full:
                outer, inner = QPainterPath(), QPainterPath()
                outer.addRect(full)
                inner.addRect(cur)
                painter.fillPath(outer.subtracted(inner), QColor(0, 0, 0, 150))
            painter.drawRect(cur)
            s = 4 / max(self.transform().m11() * v.container.scale(), 0.01)
            painter.setBrush(QColor(theme_color("#00e5ff")))
            for x in (cur.left(), cur.center().x(), cur.right()):
                for y in (cur.top(), cur.center().y(), cur.bottom()):
                    if (x, y) != (cur.center().x(), cur.center().y()):
                        painter.drawRect(QRectF(x - s, y - s, 2 * s, 2 * s))
        else:
            painter.drawRect(v.container.mapRectToScene(v.container.rect()))
        if self.ed.mask_edit_mode and c.mask_type:
            mask_clip = evaluated_mask_clip(c, max(0.0, self.ed.t - c.start))
            rect = v.container.rect()
            painter.save()
            painter.setWorldTransform(v.container.sceneTransform(), True)
            orange = QColor(theme_color("#f17a41"))
            mask_pen = QPen(orange, 2, Qt.DashLine, Qt.RoundCap, Qt.RoundJoin)
            mask_pen.setCosmetic(True)
            painter.setPen(mask_pen)
            painter.setBrush(Qt.NoBrush)
            if mask_clip.mask_type in ("square", "circle"):
                cx, cy = rect.left() + rect.width() * (0.5 + mask_clip.mask_x), \
                         rect.top() + rect.height() * (0.5 + mask_clip.mask_y)
                side = min(rect.width(), rect.height()) * max(1.0, mask_clip.mask_size) / 100.0
                angle = math.radians(mask_clip.mask_rotation)
                shape = QRectF(cx - side / 2, cy - side / 2, side, side)
                painter.translate(cx, cy)
                painter.rotate(mask_clip.mask_rotation)
                painter.translate(-cx, -cy)
                if mask_clip.mask_type == "circle":
                    painter.drawEllipse(shape)
                else:
                    painter.drawRect(shape)
                painter.translate(cx, cy)
                painter.rotate(-mask_clip.mask_rotation)
                painter.translate(-cx, -cy)
                radius = 6 / max(self.transform().m11() * v.container.scale(), 0.01)
                if mask_clip.mask_type == "circle":
                    anchors = ((0, -side / 2), (side / 2, 0), (0, side / 2), (-side / 2, 0))
                else:
                    anchors = ((-side / 2, -side / 2), (side / 2, -side / 2),
                               (side / 2, side / 2), (-side / 2, side / 2))
                painter.setPen(QPen(orange, 1.5, Qt.SolidLine))
                painter.setBrush(QColor("#ffffff"))
                cosine, sine = math.cos(angle), math.sin(angle)
                for ox, oy in anchors:
                    hx, hy = cx + ox * cosine - oy * sine, cy + ox * sine + oy * cosine
                    painter.drawEllipse(QPointF(hx, hy), radius, radius)
            elif mask_clip.mask_type == "vertical":
                line_x = rect.left() + rect.width() * (0.5 + mask_clip.mask_x)
                pivot_y = rect.top() + rect.height() * (0.5 + mask_clip.mask_y)
                painter.translate(line_x, pivot_y)
                painter.rotate(mask_clip.mask_rotation)
                painter.translate(-line_x, -pivot_y)
                painter.drawLine(QPointF(line_x, rect.top()), QPointF(line_x, rect.bottom()))
                painter.translate(line_x, pivot_y)
                painter.rotate(-mask_clip.mask_rotation)
                painter.translate(-line_x, -pivot_y)
                radius = 6 / max(self.transform().m11() * v.container.scale(), 0.01)
                painter.setPen(QPen(orange, 1.5, Qt.SolidLine))
                painter.setBrush(QColor("#ffffff"))
                painter.drawEllipse(QPointF(line_x, pivot_y), radius, radius)
            elif mask_clip.mask_type == "brush":
                short = min(rect.width(), rect.height())
                mask_pen.setWidthF(max(1.0, short * max(1.0, mask_clip.mask_size) / 100.0))
                painter.setPen(mask_pen)
                pivot_x = rect.left() + rect.width() * (0.5 + mask_clip.mask_x)
                pivot_y = rect.top() + rect.height() * (0.5 + mask_clip.mask_y)
                painter.translate(pivot_x, pivot_y)
                painter.rotate(mask_clip.mask_rotation)
                painter.translate(-pivot_x, -pivot_y)
                for stroke in mask_clip.mask_brush:
                    points = [QPointF(rect.left() + float(x) * rect.width(),
                                      rect.top() + float(y) * rect.height()) for x, y in stroke]
                    if len(points) == 1:
                        painter.drawPoint(points[0])
                    elif len(points) > 1:
                        path = QPainterPath(points[0])
                        for point in points[1:]:
                            path.lineTo(point)
                        painter.drawPath(path)
                painter.translate(pivot_x, pivot_y)
                painter.rotate(-mask_clip.mask_rotation)
                painter.translate(-pivot_x, -pivot_y)
                last_stroke = next((stroke for stroke in reversed(mask_clip.mask_brush) if stroke), [])
                if last_stroke:
                    end_x = rect.left() + float(last_stroke[-1][0]) * rect.width()
                    end_y = rect.top() + float(last_stroke[-1][1]) * rect.height()
                    dx, dy = end_x - pivot_x, end_y - pivot_y
                    end_x = pivot_x + dx * math.cos(math.radians(mask_clip.mask_rotation)) \
                        - dy * math.sin(math.radians(mask_clip.mask_rotation))
                    end_y = pivot_y + dx * math.sin(math.radians(mask_clip.mask_rotation)) \
                        + dy * math.cos(math.radians(mask_clip.mask_rotation))
                    radius = short * max(1.0, mask_clip.mask_size) / 200.0
                    handle_x = end_x + radius
                    handle_r = 6 / max(self.transform().m11() * v.container.scale(), 0.01)
                    handle_pen = QPen(orange, 1.5, Qt.SolidLine)
                    handle_pen.setCosmetic(True)
                    painter.setPen(handle_pen)
                    painter.setBrush(QColor("#ffffff"))
                    painter.drawLine(QPointF(end_x, end_y), QPointF(handle_x, end_y))
                    painter.drawEllipse(QPointF(handle_x, end_y), handle_r, handle_r)
            painter.restore()
        painter.restore()


class ExportSettingsDialog(QDialog):
    """Choose output dimensions and frame rate for one export."""

    PRESETS = [
        ("Match project canvas", None),
        ("4K UHD  (3840 × 2160)", (3840, 2160)),
        ("Full HD  (1920 × 1080)", (1920, 1080)),
        ("HD  (1280 × 720)", (1280, 720)),
        ("Vertical  (1080 × 1920)", (1080, 1920)),
        ("Square  (1080 × 1080)", (1080, 1080)),
        ("Custom size…", "custom"),
    ]

    def __init__(self, canvas_w, canvas_h, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export settings")
        apply_native_titlebar(self)
        form = QFormLayout(self)
        self.resolution = QComboBox()
        for label, size in self.PRESETS:
            self.resolution.addItem(label, size)
        self.resolution.setItemText(0, f"Match project canvas  ({canvas_w} × {canvas_h})")
        self.width_box = QSpinBox()
        self.height_box = QSpinBox()
        for control, value in ((self.width_box, canvas_w), (self.height_box, canvas_h)):
            control.setRange(2, 7680)
            control.setSingleStep(2)
            control.setValue(value // 2 * 2)
            control.setSuffix(" px")
        self.custom_row = QWidget()
        custom_layout = QHBoxLayout(self.custom_row)
        custom_layout.setContentsMargins(0, 0, 0, 0)
        custom_layout.addWidget(self.width_box)
        custom_layout.addWidget(QLabel("×"))
        custom_layout.addWidget(self.height_box)
        self.custom_row.setVisible(False)
        self.fps = QComboBox()
        for rate in (12, 24, 30, 60):
            self.fps.addItem(f"{rate} fps", rate)
        self.fps.setCurrentIndex(self.fps.findData(FPS))
        self.container = QComboBox()
        for label, extension in (("MP4  (.mp4)", "mp4"), ("MKV  (.mkv)", "mkv"),
                                 ("MOV  (.mov)", "mov"), ("WebM  (.webm)", "webm")):
            self.container.addItem(label, extension)
        form.addRow("Resolution", self.resolution)
        form.addRow("Custom dimensions", self.custom_row)
        form.addRow("Frame rate", self.fps)
        form.addRow("Format", self.container)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok)
        buttons.button(QDialogButtonBox.Ok).setText("Continue")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.resolution.currentIndexChanged.connect(self._toggle_custom)

    def _toggle_custom(self, index):
        self.custom_row.setVisible(self.resolution.itemData(index) == "custom")

    def settings(self, canvas_w, canvas_h):
        size = self.resolution.currentData()
        if size == "custom":
            width, height = self.width_box.value(), self.height_box.value()
        elif size is None:
            width, height = canvas_w, canvas_h
        else:
            width, height = size
        return width, height, int(self.fps.currentData()), str(self.container.currentData())


class HotkeyMapDialog(QDialog):
    """Tabbed reference for keyboard shortcuts and timeline mouse gestures."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("F-Clipper shortcuts")
        self.resize(560, 490)
        apply_native_titlebar(self)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)

        def table(rows):
            widget = QTableWidget(len(rows), 2)
            widget.setHorizontalHeaderLabels(("Shortcut", "Action"))
            widget.setEditTriggers(QAbstractItemView.NoEditTriggers)
            widget.setSelectionBehavior(QAbstractItemView.SelectRows)
            widget.setSelectionMode(QAbstractItemView.SingleSelection)
            widget.verticalHeader().hide()
            widget.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
            widget.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
            for row, (key, action) in enumerate(rows):
                widget.setItem(row, 0, QTableWidgetItem(key))
                widget.setItem(row, 1, QTableWidgetItem(action))
            return widget

        keyboard = [
            ("Space", "Play or pause"), ("Delete", "Delete selected clip(s)"),
            ("Ctrl + Left", "Move back by one playhead snap unit"),
            ("Ctrl + Right", "Move forward by one playhead snap unit"),
            ("Ctrl + Z", "Undo"), ("Ctrl + Shift + Z", "Redo"), ("Ctrl + Y", "Redo"),
            ("Ctrl + C", "Copy selected clip"), ("Ctrl + V", "Paste copied clip on another layer"),
            ("Ctrl + D", "Duplicate selected clip on another layer"),
            ("Ctrl + S", "Save project"), ("Ctrl + Shift + S", "Save project as"),
            ("Ctrl + I", "Import media"),
        ]
        gestures = [
            ("Click timeline", "Seek to that time"),
            ("Drag playhead", "Scrub through the project"),
            ("Drag a clip", "Move it along the timeline or to another layer"),
            ("Drag a clip edge", "Trim the clip"),
            ("Drag across empty timeline", "Select multiple clips"),
            ("Ctrl + mouse wheel", "Zoom the timeline"),
            ("Double-click media", "Add media at the playhead"),
            ("Right-click a clip", "Open clip actions"),
        ]
        tabs.addTab(table(keyboard), "Keyboard")
        tabs.addTab(table(gestures), "Timeline mouse")
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)


# ----------------------------------------------------------------- custom split dialog
class CustomSplitDialog(QDialog):
    """Choose the time unit used to divide the selected timeline clip."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Custom split")
        apply_native_titlebar(self)
        form = QFormLayout(self)
        self.unit = QComboBox()
        for label, seconds in (("1 second", 1), ("5 seconds", 5), ("10 seconds", 10),
                               ("30 seconds", 30), ("1 minute", 60)):
            self.unit.addItem(label, seconds)
        form.addRow("Split every", self.unit)
        form.addRow(QLabel("The final segment keeps any remaining duration."))
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel | QDialogButtonBox.Ok)
        buttons.button(QDialogButtonBox.Ok).setText("Split")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


# ----------------------------------------------------------------- main window
class Editor(QMainWindow):
    closed = Signal()   # the editor window was closed -> the project manager comes back

    def __init__(self, path, data):
        super().__init__()
        self.setStyleSheet(APP_STYLE)
        self.setMenuBar(PetMenuBar(self))
        self.setWindowIcon(QIcon(asset_path(os.path.join("assets", "f_clipper.ico"))))
        apply_native_titlebar(self)
        self.path = os.path.abspath(path)
        self.pending_theme_id = ACTIVE_THEME_ID
        self.dirty = False
        self.closing = False
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setAcceptDrops(True)
        self.p = Project()
        self.ffmpeg = find_ffmpeg()
        self.views = {}
        self.sel = -1
        self.multi_sel = set()
        self.t = self.t0 = self.wall0 = 0.0
        self.playing = False
        self.canvas_auto = True
        self.canvas_name = CANVAS_AUTO
        self.snap_on = True
        self.ph_snap_on = True
        self.ph_unit = 0.001
        self.edge_snap_on = True
        self.proc = None
        self.out = ""
        self.log = ""
        self.total = 1.0
        self.tmp = tempfile.mkdtemp(prefix="fclipper_")
        self.jobs, self.fx_pending = set(), set()
        self.mp3_jobs = {}
        self.noise_jobs = {}
        self.compound_job = None
        self.compound_context = None
        self.fx_n = 0
        self.undo_stack, self.redo_stack = [], []
        self.cur_snap, self.last_key, self.last_rec = "", None, 0.0
        self.restoring, self.loading = False, True
        self.media_reg, self.thumbs = {}, {}       # every media ever imported (for undo) + its thumbnail
        self.clipboard = None
        self.clipboard_origin_id = None
        self.brush_mode = False
        self.adjust_eyedropper = False
        self.mask_edit_mode = False
        self.mask_drag = None
        self.brush_strokes = []
        self.brush_current = None
        self.brush_color = QColor(theme_color("#ff7a32"))
        self.fx_timer = QTimer(self)
        self.fx_timer.setSingleShot(True)
        self.fx_timer.setInterval(450)
        self.fx_timer.timeout.connect(self.run_fx_jobs)
        self.toast_label = None
        self.toast_animation = None
        self.toast_timer = QTimer(self)
        self.toast_timer.setSingleShot(True)
        self.toast_timer.timeout.connect(self.hide_toast)

        self.scene = QGraphicsScene()
        self.bg = self.scene.addRect(0, 0, 1, 1, QPen(Qt.NoPen), QBrush(QColor(self.p.canvas_color)))
        self.bg.setZValue(-100)
        self.bg.setFlag(QGraphicsItem.ItemClipsChildrenToShape, True)   # nothing outside the canvas shows
        self.view = PreviewView(self)
        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self.tick)

        # --- branded navigation rail and media library (left)
        self.media_list = MediaList()
        self.media_filter_kind = None
        self.media_list.setIconSize(QSize(104, 64))
        self.media_panel_stack = QStackedWidget()
        library_page = QWidget()
        left = QVBoxLayout(library_page)
        left.setContentsMargins(12, 12, 12, 10)
        left.setSpacing(10)
        b_import = QPushButton("Import")
        b_remove = QPushButton("Remove")
        b_text = QPushButton("Add text")
        b_import.setObjectName("primaryAction")
        row = QHBoxLayout()
        row.addWidget(b_import)
        row.addWidget(b_text)
        row.addWidget(b_remove)
        media_heading = QLabel("Media Library")
        media_heading.setStyleSheet("font-size: 12pt; font-weight: 700; color: #f4f6ff;")
        left.addWidget(media_heading)
        left.addLayout(row)
        left.addWidget(self.media_list, 1)
        tip = QLabel("Drag items onto a layer.\nDouble-click = add at playhead.\n"
                     "You can also drop files here.")
        tip.setStyleSheet("color: #98a6c7;")
        left.addWidget(tip)
        self.media_panel_stack.addWidget(library_page)

        self.brush_page = QWidget()
        brush_layout = QVBoxLayout(self.brush_page)
        brush_layout.setContentsMargins(14, 14, 14, 14)
        brush_layout.setSpacing(10)
        brush_title = QLabel("Brush layer")
        brush_title.setStyleSheet("font-size: 12pt; font-weight: 700;")
        brush_layout.addWidget(brush_title)
        brush_layout.addWidget(QLabel("Draw directly over the preview. Finish to add your strokes as a timeline overlay."))
        brush_layout.addWidget(QLabel("Brush color"))
        self.brush_color_btn = QPushButton("Choose color")
        self.brush_color_btn.setStyleSheet("background-color: #ff7a32; color: white;")
        brush_layout.addWidget(self.brush_color_btn)
        self.brush_width = QSpinBox()
        self.brush_width.setRange(1, 200)
        self.brush_width.setValue(12)
        self.brush_width.setSuffix(" px")
        self.brush_width_preset = QComboBox()
        for value in (4, 8, 12, 20, 32, 48, 64):
            self.brush_width_preset.addItem(f"{value} px", value)
        self.brush_width_preset.addItem("Custom…", None)
        self.brush_width_preset.setCurrentIndex(self.brush_width_preset.findData(12))
        self.brush_width_preset.setMaximumWidth(112)
        self.brush_width_preset.currentIndexChanged.connect(
            lambda index: self.brush_width.setValue(self.brush_width_preset.itemData(index))
            if self.brush_width_preset.itemData(index) is not None else None)
        self.brush_width.valueChanged.connect(
            lambda value: self.brush_width_preset.setCurrentIndex(
                self.brush_width_preset.findData(value) if self.brush_width_preset.findData(value) >= 0
                else self.brush_width_preset.count() - 1))
        self.brush_duration = QSpinBox()
        self.brush_duration.setRange(1, 120)
        self.brush_duration.setValue(5)
        self.brush_duration.setSuffix(" sec")
        self.brush_duration_preset = QComboBox()
        for value in (1, 3, 5, 10, 30, 60, 120):
            self.brush_duration_preset.addItem(f"{value} sec", value)
        self.brush_duration_preset.addItem("Custom…", None)
        self.brush_duration_preset.setCurrentIndex(self.brush_duration_preset.findData(5))
        self.brush_duration_preset.setMaximumWidth(112)
        self.brush_duration_preset.currentIndexChanged.connect(
            lambda index: self.brush_duration.setValue(self.brush_duration_preset.itemData(index))
            if self.brush_duration_preset.itemData(index) is not None else None)
        self.brush_duration.valueChanged.connect(
            lambda value: self.brush_duration_preset.setCurrentIndex(
                self.brush_duration_preset.findData(value) if self.brush_duration_preset.findData(value) >= 0
                else self.brush_duration_preset.count() - 1))
        brush_layout.addWidget(QLabel("Stroke size"))
        width_row = QHBoxLayout()
        width_row.addWidget(self.brush_width_preset, 1)
        width_row.addWidget(self.brush_width)
        brush_layout.addLayout(width_row)
        brush_layout.addWidget(QLabel("Overlay duration"))
        duration_row = QHBoxLayout()
        duration_row.addWidget(self.brush_duration_preset, 1)
        duration_row.addWidget(self.brush_duration)
        brush_layout.addLayout(duration_row)
        brush_layout.addStretch(1)
        self.brush_finish_btn = QPushButton("Finish brush")
        self.brush_finish_btn.setObjectName("primaryAction")
        self.brush_cancel_btn = QPushButton("Cancel")
        brush_layout.addWidget(self.brush_finish_btn)
        brush_layout.addWidget(self.brush_cancel_btn)
        self.media_panel_stack.addWidget(self.brush_page)
        left_w = QWidget()
        left_w.setObjectName("mediaPanel")
        panel_layout = QVBoxLayout(left_w)
        panel_layout.setContentsMargins(1, 1, 1, 1)
        media_scroll = QScrollArea()
        media_scroll.setWidgetResizable(True)
        media_scroll.setFrameShape(QFrame.NoFrame)
        media_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        media_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        media_scroll.setMinimumSize(0, 0)
        self.media_panel_stack.setMinimumSize(0, 0)
        self.media_panel_stack.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        media_scroll.setWidget(self.media_panel_stack)
        panel_layout.addWidget(media_scroll, 1)
        left_w.setFixedWidth(290)

        nav_w = QFrame()
        nav_w.setObjectName("navRail")
        nav_w.setFixedWidth(122)
        nav = QVBoxLayout(nav_w)
        nav.setContentsMargins(8, 10, 8, 10)
        nav.setSpacing(7)
        nav.addSpacing(8)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)

        def nav_button(label):
            button = QPushButton(label)
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.setMinimumHeight(42)
            self.nav_group.addButton(button)
            nav.addWidget(button)
            return button

        self.nav_media = nav_button("▦  Media")
        self.nav_text = nav_button("T  Text")
        self.nav_effects = nav_button("✦  Effects")
        self.nav_filters = nav_button("◐  Filters")
        self.nav_custom = nav_button("▣  Custom Edit")
        self.nav_brush = nav_button("✎  Brush")
        self.nav_transitions = TransitionNavigationButton()
        self.nav_group.addButton(self.nav_transitions)
        nav.addWidget(self.nav_transitions)
        self.nav_audio = nav_button("♫  Audio")
        self.nav_media.setChecked(True)
        nav.addStretch(1)
        nav_scroll = QScrollArea()
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.NoFrame)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        nav_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        nav_scroll.setFixedWidth(122)
        nav_scroll.setMinimumSize(0, 0)
        nav_scroll.setWidget(nav_w)

        # --- preview + transport (centre)
        self.btn_start = QPushButton()
        self.btn_start.setFixedSize(40, 40)
        self.btn_start.setIcon(make_icon("start", QColor(theme_color("#e6ebff"))))
        self.btn_start.setIconSize(QSize(22, 22))
        self.btn_start.setAccessibleName("Go to beginning")
        self.btn_start.setToolTip("Go to beginning")
        self.btn_play = QPushButton()
        self.btn_play.setObjectName("primaryAction")
        self.btn_play.setFixedSize(40, 40)
        self.btn_play.setIconSize(QSize(22, 22))
        self.btn_play.setAccessibleName("Play")
        self.btn_play.setToolTip("Play")
        self.btn_play.setIcon(make_icon("play", QColor(theme_color("#ffffff"))))
        self.btn_still = ExpandableIconButton(
            make_icon("still_frame", QColor(theme_color("#e6ebff"))), "Still frame",
            "Preview and export a still image of the current playhead frame",
            collapsed_width=40)
        self.btn_still.setFixedHeight(40)
        self.btn_still.setIconSize(QSize(22, 22))
        for transport_button in (self.btn_start, self.btn_play, self.btn_still):
            transport_button.setStyleSheet("padding: 4px;")
        self.time_lbl = QLabel("0:00.0 / 0:00.0")
        self.time_lbl.setStyleSheet("font-size: 10pt; font-weight: 600; color: #f4f6ff;")
        self.canvas_btn = QToolButton()
        self.canvas_btn.setPopupMode(QToolButton.InstantPopup)
        self.canvas_btn.setToolTip("Change the canvas size / aspect ratio (same as the Canvas menu on top)")
        self.canvas_btn.setText("Canvas")
        preview_header = QHBoxLayout()
        preview_title = QLabel("Preview")
        preview_title.setStyleSheet("font-size: 12pt; font-weight: 700;")
        preview_header.addWidget(preview_title)
        preview_header.addStretch(1)
        self.preview_state = QLabel("READY")
        self.preview_state.setStyleSheet("color: #ff9a52; font-size: 8pt; font-weight: 700;")
        preview_header.addWidget(self.preview_state)
        tr = QHBoxLayout()
        tr.setContentsMargins(0, 8, 0, 0)
        tr.addWidget(self.btn_start)
        tr.addWidget(self.btn_play)
        tr.addWidget(self.btn_still)
        tr.addWidget(self.time_lbl)
        tr.addStretch(1)
        tr.addWidget(self.canvas_btn)
        centre = QVBoxLayout()
        centre.setContentsMargins(8, 12, 8, 10)
        centre.setSpacing(8)
        centre.addLayout(preview_header)
        centre.addWidget(self.view, 1)
        centre.addLayout(tr)
        centre_w = QWidget()
        centre_w.setLayout(centre)

        # --- clip options (right): themed tab bar  Video | Audio | Filter | Edit
        self.sel_lbl = QLabel("Click a clip in the timeline or preview")
        self.sel_lbl.setWordWrap(True)
        self.scale_sl, self.vol_sl = ClickSlider(Qt.Horizontal), ClickSlider(Qt.Horizontal)
        self.pitch_sl, self.speed_sl = ClickSlider(Qt.Horizontal), ClickSlider(Qt.Horizontal)
        self.scale_sl.setRange(10, 400)
        self.vol_sl.setRange(0, 300)
        self.pitch_sl.setRange(-12, 12)
        self.speed_sl.setRange(0, 200)
        self.speed_sl.setValue(100)
        self.scale_lbl, self.vol_lbl = QLabel("100%"), QLabel("100%")
        self.pitch_lbl = QLabel("0 st")
        self.noise_reduce_chk = QCheckBox("Reduce background noise")
        self.noise_reduce_chk.setToolTip("Reduce steady background noise in this clip's audio.")
        self.noise_reduce_spinner = QProgressBar()
        self.noise_reduce_spinner.setRange(0, 0)
        self.noise_reduce_spinner.setTextVisible(False)
        self.noise_reduce_spinner.setFixedSize(76, 16)
        self.noise_reduce_spinner.setToolTip("Removing background noise…")
        self.noise_reduce_spinner.hide()
        for lbl in (self.scale_lbl, self.vol_lbl, self.pitch_lbl):
            lbl.setMinimumWidth(44)
        self.icon_color = QColor(theme_color("#e6ebff"))
        self.keyframe_icons = {
            False: make_icon("keyframe", self.icon_color),
            True: make_icon("keyframe_active", QColor(theme_color("#ff7a32"))),
        }
        self.keyframe_buttons = {}

        def small_icon_button(kind, tip, accessible=None):
            button = QToolButton()
            button.setFixedSize(24, 24)
            button.setIconSize(QSize(16, 16))
            button.setAutoRaise(True)
            button.setStyleSheet(
                "QToolButton { background: transparent; border: none; padding: 0; }"
                "QToolButton:hover, QToolButton:pressed, QToolButton:disabled "
                "{ background: transparent; border: none; }")
            button.setIcon(make_icon(kind, self.icon_color))
            button.setToolTip(tip)
            button.setAccessibleName(accessible or tip)
            return button

        self.btn_mute = self.icon_button("speaker", "Mute clip", checkable=True)
        self.btn_center = self.icon_button("center", "Center on canvas")
        self.btn_move = QPushButton("Move")
        self.btn_crop = QPushButton("Crop")
        for b in (self.btn_move, self.btn_crop):
            b.setObjectName("transformTool")
            b.setCheckable(True)
            b.setFixedHeight(34)
        self.btn_move.setChecked(True)
        self.btn_reset_crop = small_icon_button("reset", "Reset crop")

        def row(*widgets):
            r = QHBoxLayout()
            for k, w in enumerate(widgets):
                r.addWidget(w, 1 if k == 0 else 0)
            return r

        def note(text):
            lbl = QLabel(text)
            lbl.setStyleSheet("color: #98a6c7;")
            lbl.setWordWrap(True)
            return lbl

        # Video tab: Transform dropdown (text, move, crop, size, position) + Speed
        def spin(lo, hi, suffix, fixed=True):
            sp = QSpinBox()
            sp.setRange(lo, hi)
            sp.setSuffix(suffix)
            sp.setKeyboardTracking(False)       # applies when you press Enter or click an arrow
            if fixed:
                sp.setFixedWidth(104)            # same width for Size / X / Y so the bars line up
            return sp

        self.scale_spin = spin(10, 400, " %")
        self.x_sl, self.y_sl = ClickSlider(Qt.Horizontal), ClickSlider(Qt.Horizontal)
        self.x_spin, self.y_spin = spin(-2560, 2560, " px"), spin(-1440, 1440, " px")
        self.x_sl.setRange(-1280, 1280)
        self.y_sl.setRange(-720, 720)
        self.x_spin.setToolTip("Horizontal position (0 = centered). Type a value or use the arrows: 1 px per step")
        self.y_spin.setToolTip("Vertical position (0 = centered). Type a value or use the arrows: 1 px per step")
        self.scale_spin.setToolTip("Size in percent. Type a value or use the arrows: 1 % per step")

        self.text_edit = QPlainTextEdit()
        self.text_edit.setFixedHeight(46)
        self.text_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.text_edit.setPlaceholderText("Type your text here")
        self.font_box = QFontComboBox()
        self.font_box.setToolTip("Every font installed on this computer")
        self.font_box.setFixedHeight(30)
        self.font_box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.chk_aa = QCheckBox("Smooth text (anti-aliasing)")
        self.chk_aa.setChecked(True)
        self.chk_aa.setToolTip("Smooths the edges so small text stays readable instead of looking jagged")
        self.font_px = spin(8, 600, " px", fixed=False)
        self.font_px.setToolTip("Text size")
        self.btn_color = QPushButton()
        self.btn_bold, self.btn_italic = QPushButton("B"), QPushButton("I")
        for b, tip in ((self.btn_color, "Text color"), (self.btn_bold, "Bold"), (self.btn_italic, "Italic")):
            b.setFixedSize(30, 30)
            b.setToolTip(tip)
        for b in (self.btn_bold, self.btn_italic):
            b.setCheckable(True)
        bf = QFont()
        bf.setBold(True)
        self.btn_bold.setFont(bf)
        itf = QFont()
        itf.setItalic(True)
        self.btn_italic.setFont(itf)
        self.text_box = QWidget()
        tbl = QVBoxLayout(self.text_box)
        tbl.setContentsMargins(0, 0, 0, 6)
        tbl.setSpacing(8)
        tbl.addWidget(QLabel("<b>Text</b>"))
        tbl.addWidget(self.text_edit)
        tbl.addWidget(self.font_box)
        trow = QHBoxLayout()
        trow.addWidget(self.font_px, 1)
        for b in (self.btn_color, self.btn_bold, self.btn_italic):
            trow.addWidget(b)
        tbl.addLayout(trow)
        tbl.addWidget(self.chk_aa)
        self.text_box.setMinimumHeight(self.text_box.sizeHint().height())    # never squeezed: no overlap
        self.text_box.setVisible(False)

        def labelled(name, slider, box, extra=None, reset=None):
            control = QWidget()
            outer = QVBoxLayout(control)
            outer.setContentsMargins(0, 1, 0, 1)
            outer.setSpacing(2)
            lab = QLabel(name)
            lab.setStyleSheet("font-weight: 700;")
            outer.addWidget(lab)
            outer.addLayout(property_row(slider, box, extra, reset))
            return control

        def property_row(slider, box, extra=None, reset=None):
            r = QHBoxLayout()
            r.setContentsMargins(0, 0, 0, 0)
            r.setSpacing(3)
            r.addWidget(slider, 1)
            if extra is not None:
                r.addWidget(extra)
            if reset is not None:
                r.addWidget(reset)
            r.addWidget(box)
            return r

        def keyframe_button(label, prop, callback=None):
            button = small_icon_button("keyframe", f"Add {label} keyframe at the playhead",
                                       f"{label} keyframe")
            button.setIcon(self.keyframe_icons[False])
            if callback is None:
                button.clicked.connect(lambda _=False, key=prop: self.toggle_transform_keyframe(key))
            else:
                button.clicked.connect(lambda _=False, cb=callback: cb())
            return button

        self.transform_keyframe_btn = keyframe_button("Transform", None)
        self.transform_keyframe_btn.setToolTip("Add Scale, X, and Y keyframes at the playhead")
        self.keyframe_buttons = {prop: keyframe_button(label, prop)
                                 for prop, label in (("scale", "Scale"), ("x", "Position X"), ("y", "Position Y"))}
        self.adj_keyframe_buttons = {
            prop: keyframe_button(label, prop, lambda key=prop: self.toggle_adjustment_keyframe(key))
            for prop, label in (("brightness", "Brightness"), ("contrast", "Contrast"),
                                ("highlight", "Highlight"), ("shadow", "Shadow"),
                                ("backlight", "Backlight"), ("saturation", "Saturation"),
                                ("custom_color_strength", "Color intensity"))}
        self.color_keyframe_btn = keyframe_button("Color", "custom_color", self.toggle_color_keyframe)
        self.curve_keyframe_btn = keyframe_button("Light curve", "light_curve", self.toggle_curve_keyframe)
        self.btn_reset_transform = small_icon_button("reset", "Reset all transform values")
        self.btn_reset_scale = small_icon_button("reset", "Reset scale to 100%")
        self.btn_reset_x = small_icon_button("reset", "Reset horizontal position")
        self.btn_reset_y = small_icon_button("reset", "Reset vertical position")
        self.speed_keyframe_btn = keyframe_button("Speed", None, self.toggle_speed_keyframe)
        self.speed_reset_btn = small_icon_button("reset", "Reset speed to 1.00×")
        self.speed_spin = QDoubleSpinBox()
        self.speed_spin.setRange(0.25, 4.0)
        self.speed_spin.setDecimals(2)
        self.speed_spin.setValue(1.0)
        self.speed_spin.setSingleStep(0.1)
        self.speed_spin.setSuffix("×")
        self.speed_spin.setFixedWidth(self.y_spin.minimumWidth())
        self.speed_spin.setKeyboardTracking(False)
        self.speed_spin.setToolTip("Type a playback speed from 0.25× to 4.00×")
        self.speed_sl.setMinimumWidth(0)
        transform = CollapsibleSection("Transform", header_actions=[self.btn_reset_transform,
                                                                      self.transform_keyframe_btn])
        mrow = QHBoxLayout()
        mrow.addWidget(self.btn_move)
        mrow.addWidget(self.btn_crop)
        mrow.addWidget(self.btn_center)
        mrow.addWidget(self.btn_reset_crop)
        transform.lay.addWidget(self.text_box)
        transform.lay.addWidget(QLabel("Tool (drag on the video)"))
        transform.lay.addLayout(mrow)
        transform.lay.addWidget(labelled("Scale", self.scale_sl, self.scale_spin,
                                          self.keyframe_buttons["scale"], self.btn_reset_scale))
        transform.lay.addWidget(labelled("X", self.x_sl, self.x_spin,
                                          self.keyframe_buttons["x"], self.btn_reset_x))
        transform.lay.addWidget(labelled("Y", self.y_sl, self.y_spin,
                                          self.keyframe_buttons["y"], self.btn_reset_y))
        self.transform_box = transform
        video_page = QWidget()
        vl = QVBoxLayout(video_page)
        vl.addWidget(transform)
        speed_section = CollapsibleSection("Speed")
        speed_section.lay.addLayout(property_row(self.speed_sl, self.speed_spin,
                                                  self.speed_keyframe_btn, self.speed_reset_btn))
        speed_section.lay.addWidget(note("Faster makes the clip shorter, slower makes it longer. The pitch of "
                                         "the sound stays the same."))
        self.speed_section = speed_section
        vl.addWidget(speed_section)
        vl.addStretch(1)

        # Audio tab: Volume + Pitch
        audio_page = QWidget()
        al = QVBoxLayout(audio_page)
        al.addWidget(QLabel("<b>Volume</b>  (over 100% = louder than the original)"))
        self.volume_keyframe_btn = keyframe_button("Volume", "volume",
                                                   lambda: self.toggle_audio_keyframe("volume"))
        self.pitch_keyframe_btn = keyframe_button("Pitch", "pitch",
                                                  lambda: self.toggle_audio_keyframe("pitch"))
        self.volume_reset_btn = small_icon_button("reset", "Reset volume to 100%")
        self.pitch_reset_btn = small_icon_button("reset", "Reset pitch to 0 semitones")
        al.addLayout(row(self.vol_sl, self.vol_lbl, self.volume_keyframe_btn,
                         self.volume_reset_btn, self.btn_mute))
        al.addWidget(QLabel("<b>Pitch</b>  (semitones)"))
        al.addLayout(row(self.pitch_sl, self.pitch_lbl, self.pitch_keyframe_btn,
                         self.pitch_reset_btn))
        al.addWidget(note("Pitch changes how high or low the sound is without changing the speed."))
        noise_row = QHBoxLayout()
        noise_row.addWidget(self.noise_reduce_chk, 1)
        noise_row.addWidget(self.noise_reduce_spinner)
        al.addLayout(noise_row)
        al.addWidget(note("The full audio track is processed before it is used in preview or export. It targets steady background noise."))
        al.addStretch(1)

        # Filter and effect layers live in the left-side tool pages.
        self.filter_btns = {}
        self.filter_preview_source = QImage(asset_path(os.path.join("assets", "filter_preview_source.jpg")))
        self.filter_hue_combo = QComboBox()
        for hue_name, hue_value in FILTER_HUES:
            self.filter_hue_combo.addItem(hue_name, hue_value)
        fgrid = QGridLayout()
        fgrid.setContentsMargins(0, 4, 0, 4)
        fgrid.setHorizontalSpacing(8)
        fgrid.setVerticalSpacing(8)
        for i, (key, values) in enumerate(FILTERS.items()):
            label = values[0]
            preview = _filter_preview_image(self.filter_preview_source, key,
                                            int(self.filter_hue_combo.currentData() or 0))
            b = _preview_card(label, preview, f"Preview {label}; click to add this filter layer.")
            b.clicked.connect(lambda _=False, k=key: self.on_filter(k))
            self.filter_btns[key] = b
            fgrid.addWidget(b, i // 2, i % 2)
        self.filt_sl = ClickSlider(Qt.Horizontal)
        self.filt_sl.setRange(0, 100)
        self.filt_sl.setValue(100)
        self.filt_spin = spin(0, 100, " %")
        filter_page = QWidget()
        fl = QVBoxLayout(filter_page)
        fl.addWidget(QLabel("<b>Filters</b>"))
        fl.addWidget(note("Choose a filter to add it as a clip above the footage."))
        hue_row = QHBoxLayout()
        hue_row.addWidget(QLabel("Color isolation hue"))
        hue_row.addWidget(self.filter_hue_combo, 1)
        fl.addLayout(hue_row)
        fl.addLayout(fgrid)
        fl.addStretch(1)
        self.media_panel_stack.addWidget(filter_page)
        self.filter_hue_combo.currentIndexChanged.connect(self.on_filter_hue_changed)
        self.filt_sl.valueChanged.connect(self.on_filter_amt)
        self.filt_spin.valueChanged.connect(self.on_filter_amt)

        self.effect_sl = ClickSlider(Qt.Horizontal)
        self.effect_sl.setRange(0, 100)
        self.effect_sl.setValue(100)
        self.effect_spin = spin(0, 100, " %")
        effect_page = QWidget()
        efl = QVBoxLayout(effect_page)
        efl.addWidget(QLabel("<b>Effects</b>"))
        efl.addWidget(note("Effects are timeline layers. Move or trim them to control where they apply; intensity sets the effect strength."))
        self.effect_btns = {}
        self.effect_preview_source = QImage(asset_path(os.path.join("assets", "effect_preview_source.jpg")))
        egrid = QGridLayout()
        egrid.setContentsMargins(0, 4, 0, 4)
        egrid.setHorizontalSpacing(8)
        egrid.setVerticalSpacing(8)
        for i, (key, label) in enumerate(EFFECTS.items()):
            preview = _effect_preview_image(self.effect_preview_source, key)
            b = _preview_card(label, preview, f"Preview {label}; click to add this effect layer.")
            b.clicked.connect(lambda _=False, k=key: self.apply_effect_tool(k))
            self.effect_btns[key] = b
            egrid.addWidget(b, i // 2, i % 2)
        efl.addLayout(egrid)
        efl.addStretch(1)
        self.media_panel_stack.addWidget(effect_page)
        self.effect_sl.valueChanged.connect(self.on_effect_strength)
        self.effect_spin.valueChanged.connect(self.on_effect_strength)

        def intensity_group(title, slider, value):
            group = QWidget(left_w)
            group.setObjectName("mediaIntensityPanel")
            layout = QVBoxLayout(group)
            layout.setContentsMargins(12, 4, 12, 8)
            layout.setSpacing(3)
            heading = QLabel(title)
            heading.setStyleSheet("font-weight: 700;")
            layout.addWidget(heading)
            layout.addLayout(row(slider, value))
            group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            group.hide()
            return group

        self.filter_intensity_group = intensity_group("Selected filter intensity", self.filt_sl, self.filt_spin)
        self.effect_intensity_group = intensity_group("Selected effect strength", self.effect_sl, self.effect_spin)
        panel_layout.addWidget(self.filter_intensity_group)
        panel_layout.addWidget(self.effect_intensity_group)
        self.media_panel_stack.currentChanged.connect(self.update_preview_intensity_visibility)
        self.update_preview_intensity_visibility()

        custom_page = QWidget()
        cl = QVBoxLayout(custom_page)
        cl.addWidget(QLabel("<b>Custom edit</b>"))
        cl.addWidget(note("Add a small timeline layer, crop it in the preview, then set its filter, effect, and adjustments. It applies to the footage below it."))
        self.custom_add_btn = QPushButton("Add custom edit layer")
        self.custom_add_btn.setObjectName("primaryAction")
        cl.addWidget(self.custom_add_btn)
        cl.addWidget(note("Select a custom layer and use the Filters, Effects, and Inspector Edit controls to change it."))
        cl.addStretch(1)
        self.media_panel_stack.addWidget(custom_page)

        transition_page = QWidget()
        tl = QVBoxLayout(transition_page)
        tl.addWidget(QLabel("<b>Transitions</b>"))
        tl.addWidget(note("Select the outgoing video clip. Slide left connects it to the next video on the same layer."))
        self.transition_duration = spin(1, 3000, " ms")
        self.transition_duration.setValue(500)
        tl.addWidget(QLabel("Duration"))
        tl.addWidget(self.transition_duration)
        self.slide_left_btn = QPushButton("Slide to the left")
        self.slide_left_btn.setObjectName("primaryAction")
        tl.addWidget(self.slide_left_btn)
        self.slide_right_btn = QPushButton("Slide to the right")
        tl.addWidget(self.slide_right_btn)
        tl.addStretch(1)
        self.media_panel_stack.addWidget(transition_page)

        # Edit tab: adjustments
        self.adj_sl, self.adj_spin = {}, {}
        edit_page = QWidget()
        el = QVBoxLayout(edit_page)
        adjust_heading = QHBoxLayout()
        adjust_heading.addWidget(QLabel("<b>Adjust</b>"))
        adjust_heading.addStretch(1)
        self.btn_reset_adjust = small_icon_button("reset", "Reset all adjustments")
        adjust_heading.addWidget(self.btn_reset_adjust)
        el.addLayout(adjust_heading)

        self.btn_reset_color = small_icon_button("reset", "Reset color adjustment")
        color_section = CollapsibleSection("Color adjustment", header_action=self.btn_reset_color)
        self.adjust_color_combo = QComboBox()
        for label, color in ADJUST_COLOR_PRESETS:
            swatch = QPixmap(18, 18)
            swatch.fill(QColor(color))
            self.adjust_color_combo.addItem(QIcon(swatch), label, color)
        self.adjust_color_combo.addItem("Custom color…", None)
        color_section.lay.addWidget(QLabel("Color to boost"))
        color_section.lay.addWidget(self.adjust_color_combo)
        self.adjust_color_btn = QPushButton("Choose color")
        self.adjust_color_btn.setFixedHeight(30)
        self.adjust_color_btn.setToolTip("Set the hue to adjust")
        self.sample_color_btn = QToolButton()
        self.sample_color_btn.setIcon(make_icon("eyedropper", self.icon_color))
        self.sample_color_btn.setIconSize(QSize(20, 20))
        self.sample_color_btn.setFixedSize(34, 34)
        self.sample_color_btn.setAccessibleName("Pick color from preview")
        self.sample_color_btn.setToolTip("Click this, then click a color in the video preview")
        color_tools = QHBoxLayout()
        color_tools.addWidget(self.adjust_color_btn, 1)
        color_tools.addWidget(self.sample_color_btn)
        color_tools.addWidget(self.color_keyframe_btn)
        color_section.lay.addLayout(color_tools)
        color_section.lay.addWidget(note("Choose a preset, pick a custom color, or sample the preview."))
        self.color_strength_sl = ClickSlider(Qt.Horizontal)
        self.color_strength_sl.setRange(0, 100)
        self.color_strength_spin = spin(0, 100, " %")
        self.color_strength_keyframe_btn = self.adj_keyframe_buttons["custom_color_strength"]
        color_section.lay.addWidget(QLabel("Color intensity"))
        color_section.lay.addLayout(row(self.color_strength_sl, self.color_strength_keyframe_btn,
                                         self.color_strength_spin))
        self.color_section = color_section

        self.btn_reset_light = small_icon_button("reset", "Reset light adjustments")
        light_section = CollapsibleSection("Light adjustment", header_action=self.btn_reset_light)
        for key, label in ADJUSTMENTS:
            sl = ClickSlider(Qt.Horizontal)
            sl.setRange(-100, 100)
            sp = spin(-100, 100, "")
            self.adj_sl[key], self.adj_spin[key] = sl, sp
            row_widget = QWidget()
            row_layout = QVBoxLayout(row_widget)
            row_layout.setContentsMargins(0, 1, 0, 1)
            row_layout.setSpacing(2)
            lab = QLabel(label)
            row_layout.addWidget(lab)
            controls = QHBoxLayout()
            controls.setContentsMargins(0, 0, 0, 0)
            controls.setSpacing(3)
            controls.addWidget(sl, 1)
            controls.addWidget(self.adj_keyframe_buttons[key])
            controls.addWidget(sp)
            row_layout.addLayout(controls)
            (color_section.lay if key in {"saturation"} else light_section.lay).addWidget(row_widget)
            sl.valueChanged.connect(lambda v, k=key: self.on_adjust(k, v))
            sp.valueChanged.connect(lambda v, k=key: self.on_adjust(k, v))
        light_section.lay.addWidget(note("0 = no change. Type a value or drag the bar."))
        self.light_section = light_section
        el.addWidget(color_section)
        el.addWidget(light_section)
        el.addStretch(1)
        self.btn_reset_curve = small_icon_button("reset", "Reset light curve")
        self.curve_widget = ToneCurveWidget()
        curve_page = QWidget()
        curve_layout = QVBoxLayout(curve_page)
        curve_heading = QHBoxLayout()
        curve_heading.addWidget(QLabel("<b>Light curve</b>"))
        curve_heading.addStretch(1)
        curve_heading.addWidget(self.curve_keyframe_btn)
        curve_heading.addWidget(self.btn_reset_curve)
        curve_layout.addLayout(curve_heading)
        curve_layout.addWidget(note("Drag a point to remap dark and bright tones. Double-click the line to add a point; right-click a point to remove it."))
        curve_layout.addWidget(self.curve_widget)
        curve_layout.addStretch(1)

        masking_page = QWidget()
        masking_layout = QVBoxLayout(masking_page)
        masking_layout.setContentsMargins(4, 4, 4, 4)
        masking_layout.setSpacing(8)
        masking_layout.addWidget(note("Choose a mask, then drag it over the preview. The mask follows the clip."))
        self.mask_buttons = {}
        self.mask_button_group = QButtonGroup(self)
        self.mask_button_group.setExclusive(True)
        mask_grid = QGridLayout()
        mask_grid.setContentsMargins(0, 0, 0, 0)
        mask_grid.setSpacing(5)
        for index, (kind, label, icon_kind) in enumerate((
                ("", "No mask", "mask_none"), ("square", "Square mask", "mask_square"),
                ("circle", "Circle mask", "mask_circle"),
                ("vertical", "Vertical line mask", "mask_vertical"),
                ("brush", "Brush mask", "mask_brush"))):
            button = QPushButton()
            button.setCheckable(True)
            button.setIcon(make_icon(icon_kind, self.icon_color))
            button.setIconSize(QSize(30, 30))
            button.setFixedSize(54, 54)
            button.setToolTip(label)
            button.setAccessibleName(label)
            self.mask_button_group.addButton(button)
            button.clicked.connect(lambda _checked=False, value=kind: self.set_mask_type(value))
            self.mask_buttons[kind] = button
            mask_grid.addWidget(button, index // 3, index % 3)
        masking_layout.addLayout(mask_grid)

        self.mask_sliders, self.mask_spins = {}, {}
        self.mask_keyframe_buttons = {}
        self.mask_size_label = None
        mask_rows = (
            ("size", "Mask / brush size", 1, 150, "%", 70),
            ("x", "Position X", -50, 50, "%", 0),
            ("y", "Position Y", -50, 50, "%", 0),
            ("rotation", "Rotation", -180, 180, "°", 0),
            ("feather", "Feather", 0, 100, "%", 0),
        )
        for prop, label, low, high, suffix, initial in mask_rows:
            row_widget = QWidget()
            row_layout = QVBoxLayout(row_widget)
            row_layout.setContentsMargins(0, 1, 0, 1)
            row_layout.setSpacing(2)
            row_label = QLabel(label)
            row_layout.addWidget(row_label)
            if prop == "size":
                self.mask_size_label = row_label
            controls = QHBoxLayout()
            controls.setContentsMargins(0, 0, 0, 0)
            controls.setSpacing(3)
            slider = ClickSlider(Qt.Horizontal)
            slider.setRange(low, high)
            value_box = spin(low, high, suffix)
            value_box.setValue(initial)
            controls.addWidget(slider, 1)
            key_button = small_icon_button("keyframe", f"Add {label} keyframe at the playhead")
            key_button.setIcon(self.keyframe_icons[False])
            key_button.clicked.connect(lambda _=False, key=prop: self.toggle_mask_keyframe(key))
            controls.addWidget(key_button)
            controls.addWidget(value_box)
            row_layout.addLayout(controls)
            masking_layout.addWidget(row_widget)
            self.mask_sliders[prop], self.mask_spins[prop] = slider, value_box
            self.mask_keyframe_buttons[prop] = key_button
            slider.valueChanged.connect(lambda value, key=prop: self.on_mask_control(key, value))
            value_box.valueChanged.connect(lambda value, key=prop: self.on_mask_control(key, value))
            slider.sliderReleased.connect(lambda key=prop: self.commit_mask_control(key))
        self.mask_invert_chk = QCheckBox("Invert mask")
        self.mask_reset_btn = small_icon_button("reset", "Reset mask settings")
        self.mask_clear_brush_btn = QPushButton("Clear brush strokes")
        mask_actions = QHBoxLayout()
        mask_actions.addWidget(self.mask_invert_chk)
        mask_actions.addStretch(1)
        mask_actions.addWidget(self.mask_clear_brush_btn)
        mask_actions.addWidget(self.mask_reset_btn)
        masking_layout.addLayout(mask_actions)
        self.mask_invert_chk.toggled.connect(self.on_mask_invert)
        self.mask_reset_btn.clicked.connect(self.reset_mask)
        self.mask_clear_brush_btn.clicked.connect(self.clear_mask_brush)
        masking_layout.addStretch(1)
        animation_page = QWidget()
        animation_layout = QVBoxLayout(animation_page)
        animation_layout.addWidget(QLabel("<b>Animation</b>"))
        animation_layout.addWidget(note("Choose which part of the clip an animation will affect."))
        animation_mode_group = QButtonGroup(animation_page)
        animation_mode_group.setExclusive(True)
        animation_mode_row = QHBoxLayout()
        self.animation_mode_buttons = {}
        self.animation_mode_note = QLabel()
        for index, mode in enumerate(("In", "Out", "In & Out")):
            button = QPushButton(mode)
            button.setCheckable(True)
            button.setMinimumHeight(38)
            button.setAccessibleName(f"{mode} animations")
            animation_mode_group.addButton(button, index)
            animation_mode_row.addWidget(button)
            self.animation_mode_buttons[mode] = button
        self.animation_mode_buttons["In"].setChecked(True)
        animation_layout.addLayout(animation_mode_row)
        self.animation_mode_note.setWordWrap(True)
        self.animation_mode_note.setText("In animations will be added here later.")
        animation_layout.addWidget(self.animation_mode_note)
        animation_mode_group.idClicked.connect(
            lambda index: self.animation_mode_note.setText(
                f"{('In', 'Out', 'In & Out')[index]} animations will be added here later."))
        animation_layout.addStretch(1)
        def coming_soon(text):
            page = QWidget()
            pl_ = QVBoxLayout(page)
            pl_.addWidget(note(text))
            pl_.addStretch(1)
            return page

        def scrolled(page):
            """Each tab page scrolls when it is taller than the panel, so nothing gets squeezed."""
            sa = QScrollArea()
            sa.setWidgetResizable(True)
            sa.setFrameShape(QFrame.NoFrame)
            sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            sa.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            sa.setMinimumSize(0, 0)
            sa.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            page.setMinimumSize(0, 0)
            page.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            sa.setWidget(page)
            return sa

        self.stack = QStackedWidget()
        self.stack.setMinimumSize(0, 0)
        self.stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        audio_effects_page = QWidget()
        audio_effects_layout = QVBoxLayout(audio_effects_page)
        audio_effects_layout.setContentsMargins(4, 4, 4, 4)
        audio_effects_layout.setSpacing(8)
        audio_effects_layout.addWidget(note("Select a video or audio clip with sound, then choose a preset."))
        self.audio_effect_buttons = {}
        audio_effect_grid = QGridLayout()
        audio_effect_grid.setContentsMargins(0, 0, 0, 0)
        audio_effect_grid.setSpacing(6)
        for index, (key, (label, description)) in enumerate(AUDIO_EFFECTS.items()):
            button = QPushButton(label)
            button.setCheckable(True)
            button.setMinimumHeight(42)
            button.setToolTip(description)
            button.clicked.connect(lambda _checked=False, value=key: self.set_audio_effect(value))
            self.audio_effect_buttons[key] = button
            audio_effect_grid.addWidget(button, index // 2, index % 2)
        audio_effects_layout.addLayout(audio_effect_grid)
        audio_effects_layout.addStretch(1)
        for page in (video_page, audio_page, edit_page, audio_effects_page,
                     masking_page, animation_page, curve_page):
            self.stack.addWidget(scrolled(page))
        self.tabs = QTabBar()
        for name in ("Video", "Audio", "Edit", "Audio Effects"):
            self.tabs.addTab(name)
        self.tabs.setExpanding(True)
        self.tabs.setDrawBase(False)
        self.tabs.setStyleSheet(
            "QTabBar { background: #100d1b; border: 1px solid #261c35; border-radius: 8px; }"
            "QTabBar::tab { background: transparent; color: #b5aec9; padding: 9px 8px; min-width: 45px;"
            " border: none; border-radius: 6px; font-weight: 600; }"
            "QTabBar::tab:selected { background: #d85a25; color: white; }"
            "QTabBar::tab:hover:!selected { background: #21192f; color: white; }")
        self.tabs.currentChanged.connect(self.select_main_inspector)
        self.more_tabs = QTabBar()
        for name in ("Masking", "Animation", "Graphs"):
            self.more_tabs.addTab(name)
        self.more_tabs.setExpanding(True)
        self.more_tabs.setDrawBase(False)
        self.more_tabs.setStyleSheet(self.tabs.styleSheet())
        self.more_tabs.currentChanged.connect(self.select_extra_inspector)
        # QTabBar may select its first tab automatically while tabs are added.
        # Start with no extra page selected so the first click always switches
        # the inspector to Masking (or whichever extra tab the user picks).
        self.more_tabs.setCurrentIndex(-1)
        self.more_inspector_btn = QToolButton()
        self.more_inspector_btn.setText("›")
        self.more_inspector_btn.setFixedSize(24, 30)
        self.more_inspector_btn.setAutoRaise(True)
        self.more_inspector_btn.setStyleSheet(
            "QToolButton { background: transparent; border: none; padding: 0; font-size: 18pt; }"
            "QToolButton:hover, QToolButton:pressed, QToolButton:checked "
            "{ background: transparent; border: none; }")
        self.more_inspector_btn.setAccessibleName("Show additional inspector options")
        self.more_inspector_btn.setToolTip("Show Masking, Animation, and Graphs")
        self.more_inspector_btn.clicked.connect(self.toggle_more_inspector)
        self.inspector_tabs_stack = QStackedWidget()
        self.inspector_tabs_stack.setMinimumSize(0, 0)
        self.inspector_tabs_stack.addWidget(self.tabs)
        self.inspector_tabs_stack.addWidget(self.more_tabs)
        inspector_tabs_row = QHBoxLayout()
        inspector_tabs_row.setContentsMargins(0, 0, 0, 0)
        inspector_tabs_row.setSpacing(5)
        inspector_tabs_row.addWidget(self.inspector_tabs_stack, 1)
        inspector_tabs_row.addWidget(self.more_inspector_btn)
        self.prop_box = self.stack
        panel = QWidget()
        panel.setObjectName("inspectorPanel")
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(12, 12, 12, 10)
        pl.setSpacing(10)
        inspector_title = QLabel("Inspector")
        inspector_title.setStyleSheet("font-size: 12pt; font-weight: 700;")
        pl.addWidget(inspector_title)
        pl.addLayout(inspector_tabs_row)
        pl.addWidget(self.sel_lbl)
        pl.addWidget(self.stack, 1)
        panel.setFixedWidth(350)
        panel.setMinimumHeight(0)
        panel.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        top.addWidget(nav_scroll)
        top.addWidget(left_w)
        top.addWidget(centre_w, 1)
        top.addWidget(panel)
        top_w = QWidget()
        top_w.setMinimumHeight(0)
        top_w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        top_w.setLayout(top)

        # --- timeline (bottom)
        self.timeline = Timeline(self.p)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.timeline)
        self.scroll.setWidgetResizable(True)
        self.timeline_ruler = TimelineRuler(self.timeline, self.scroll)
        self.scroll.viewport().installEventFilter(self)
        self.btn_undo = self.expandable_icon_button("undo", "Undo", "Undo  (Ctrl+Z)")
        self.btn_redo = self.expandable_icon_button("redo", "Redo", "Redo  (Ctrl+Shift+Z)")
        self.btn_undo.setEnabled(False)
        self.btn_redo.setEnabled(False)
        self.btn_snap = self.expandable_icon_button(
            "magnet", "Clip snap", "Clip snapping is on - click to turn it off", checkable=True)
        self.btn_snap.setChecked(True)
        self.btn_ph = self.expandable_icon_button(
            "playhead", "Playhead", "Playhead snapping is on - click to turn it off", checkable=True)
        self.btn_ph.setChecked(True)
        self.unit_btn = QToolButton()
        self.unit_btn.setPopupMode(QToolButton.InstantPopup)
        self.unit_btn.setFixedHeight(34)
        self.unit_btn.setMinimumWidth(86)
        self.unit_btn.setText("1 ms")
        self.unit_btn.setToolTip("Playhead snapping unit: the playhead jumps in steps of this size.\n"
                                 "Ctrl+Left / Ctrl+Right move it one step.")
        unit_menu = QMenu(self.unit_btn)
        self.unit_group = QActionGroup(self)
        for label, secs, short in SNAP_UNITS:
            act = unit_menu.addAction(label)
            act.setCheckable(True)
            act.setData([secs, short])
            act.setChecked(secs == 0.001)
            self.unit_group.addAction(act)
        self.unit_btn.setMenu(unit_menu)
        self.btn_edge = self.expandable_icon_button(
            "edge", "Edge", "Playhead snaps to the start and end of clips - click to turn it off",
            checkable=True)
        self.btn_edge.setChecked(True)
        self.btn_add_layer = QPushButton("+ Layer")
        self.btn_del_layer = QPushButton("- Layer")
        self.btn_split = self.expandable_icon_button("split", "Split", "Split the selected clip at the playhead")
        self.btn_custom_split = self.expandable_icon_button("custom_split", "Custom split",
                                                            "Split the selected clip into equal time units")
        self.btn_delete = self.expandable_icon_button(
            "delete", "Delete", "Delete the selected clip or clips")
        for b in (self.btn_add_layer, self.btn_del_layer):
            b.setFixedHeight(34)
        self.zoom = ClickSlider(Qt.Horizontal)
        self.zoom.setRange(0, 100)
        self.zoom.setValue(24)
        self.zoom.setToolTip("Zoom the timeline (fully zoomed in = about 50 microseconds per pixel)")
        self.zoom.setFixedWidth(160)
        tb = QHBoxLayout()
        tb.setContentsMargins(12, 8, 12, 6)
        tb.setSpacing(8)
        tb.addWidget(self.btn_undo)
        tb.addWidget(self.btn_redo)
        tb.addWidget(self.btn_ph)
        tb.addWidget(self.unit_btn)
        tb.addWidget(self.btn_edge)
        for b in (self.btn_add_layer, self.btn_del_layer, self.btn_split, self.btn_custom_split, self.btn_delete):
            tb.addWidget(b)
        zoom_label = QLabel("Zoom")
        tr.insertWidget(tr.indexOf(self.canvas_btn), self.btn_snap)
        bottom = QVBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.setSpacing(0)
        bottom.addLayout(tb)
        bottom.addWidget(self.timeline_ruler)
        bottom.addWidget(self.scroll, 1)
        bottom_w = QWidget()
        bottom_w.setLayout(bottom)

        self.btn_export = QPushButton("Export video...")
        self.btn_export.setObjectName("primaryAction")
        self.btn_export.setMinimumWidth(132)
        self.btn_export.setFixedHeight(26)
        self.btn_export.setStyleSheet("padding: 2px 10px; font-size: 8pt;")
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setMaximumHeight(10)
        self.progress.setTextVisible(False)
        self.progress.setStyleSheet(
            "QProgressBar { background: #100d1b; border: 1px solid #261c35; border-radius: 4px; "
            "min-height: 8px; max-height: 10px; padding: 0; }"
            "QProgressBar::chunk { background: #d85a25; border-radius: 3px; }")
        erow = QHBoxLayout()
        erow.setContentsMargins(12, 0, 12, 1)
        erow.setSpacing(8)
        erow.addWidget(self.btn_export)
        erow.addWidget(self.progress, 1)
        erow.addSpacing(10)
        erow.addWidget(zoom_label)
        erow.addSpacing(4)
        erow.addWidget(self.zoom)
        hint = QLabel("Timeline: click to seek | drag clips to move (also between layers) | drag clip "
                      "edges to trim | Ctrl+wheel to zoom")
        hint.setStyleSheet("color: #8190b5; font-size: 7pt; padding: 0; margin: 0;")

        split = QSplitter(Qt.Vertical)
        split.setHandleWidth(5)
        split.addWidget(top_w)
        split.addWidget(bottom_w)
        split.setSizes([350, 470])
        split.setChildrenCollapsible(False)
        split.setCollapsible(0, False)
        split.setCollapsible(1, False)
        root = QVBoxLayout()
        root.setContentsMargins(8, 6, 8, 4)
        root.setSpacing(6)
        root.addWidget(split, 1)
        root.addLayout(erow)
        root.addWidget(hint)
        central = QWidget()
        central.setLayout(root)
        self.setCentralWidget(central)

        # --- wiring
        b_import.clicked.connect(self.import_dialog)
        b_text.clicked.connect(self.add_text)
        b_remove.clicked.connect(self.remove_media)
        self.nav_media.clicked.connect(self.show_library)
        self.nav_audio.clicked.connect(self.show_audio_library)
        self.nav_text.clicked.connect(self.add_text)
        self.nav_effects.clicked.connect(lambda: self.show_tool_page(3))
        self.nav_filters.clicked.connect(lambda: self.show_tool_page(2))
        self.nav_custom.clicked.connect(lambda: self.show_tool_page(4))
        self.nav_brush.clicked.connect(self.begin_brush)
        self.nav_transitions.clicked.connect(lambda: self.show_tool_page(5))
        self.media_list.itemDoubleClicked.connect(self.quick_add)
        self.btn_start.clicked.connect(lambda: self.seek(0.0))
        self.btn_play.clicked.connect(self.toggle_play)
        self.btn_still.clicked.connect(self.export_still_frame)
        self.timeline.seekRequested.connect(self.seek)
        self.timeline.selectionChanged.connect(self.select)
        self.timeline.multiSelectionChanged.connect(self.select_multiple)
        self.timeline.changed.connect(self.on_timeline_changed)
        self.timeline.contextRequested.connect(self.on_timeline_context)
        self.timeline.mediaDropped.connect(self.add_clip)
        self.scroll.horizontalScrollBar().valueChanged.connect(self.on_hscroll)
        self.zoom.valueChanged.connect(self.on_zoom)
        self.timeline.zoomChanged.connect(self.on_wheel_zoom)
        self.btn_snap.toggled.connect(self.on_snap_toggled)
        self.btn_ph.toggled.connect(self.on_ph_toggled)
        self.btn_edge.toggled.connect(self.on_edge_toggled)
        self.unit_group.triggered.connect(self.on_unit_chosen)
        self.pitch_sl.valueChanged.connect(self.on_pitch)
        self.noise_reduce_chk.toggled.connect(self.on_noise_reduction)
        self.adjust_color_combo.currentIndexChanged.connect(self.on_adjust_color_preset)
        self.adjust_color_btn.clicked.connect(self.choose_adjust_color)
        self.sample_color_btn.clicked.connect(self.arm_adjust_eyedropper)
        self.color_strength_sl.valueChanged.connect(self.on_color_strength)
        self.color_strength_spin.valueChanged.connect(self.on_color_strength)
        self.btn_reset_color.clicked.connect(self.reset_color_adjust)
        self.btn_reset_light.clicked.connect(self.reset_light_adjust)
        self.btn_reset_adjust.clicked.connect(self.reset_adjust)
        self.curve_widget.changed.connect(self.on_light_curve_changed)
        self.btn_reset_curve.clicked.connect(self.reset_light_curve)
        self.scale_spin.valueChanged.connect(self.on_scale)
        self.x_sl.valueChanged.connect(self.on_x)
        self.x_spin.valueChanged.connect(self.on_x)
        self.y_sl.valueChanged.connect(self.on_y)
        self.y_spin.valueChanged.connect(self.on_y)
        self.text_edit.textChanged.connect(self.on_text_changed)
        self.font_box.currentFontChanged.connect(self.on_font_changed)
        self.font_px.valueChanged.connect(self.on_font_px)
        self.btn_color.clicked.connect(self.on_color_clicked)
        self.btn_bold.toggled.connect(lambda on: self.edit_text_prop("bold", on))
        self.btn_italic.toggled.connect(lambda on: self.edit_text_prop("italic", on))
        self.chk_aa.toggled.connect(lambda on: self.edit_text_prop("aa", on))
        self.btn_undo.clicked.connect(self.undo)
        self.btn_redo.clicked.connect(self.redo)
        self.speed_sl.valueChanged.connect(self.on_speed)
        self.speed_spin.valueChanged.connect(self.on_speed_spin)
        self.speed_reset_btn.clicked.connect(self.reset_speed)
        self.volume_reset_btn.clicked.connect(self.reset_volume)
        self.pitch_reset_btn.clicked.connect(self.reset_pitch)
        self.on_zoom(self.zoom.value())
        self.btn_add_layer.clicked.connect(self.add_layer)
        self.btn_del_layer.clicked.connect(self.del_layer)
        self.btn_split.clicked.connect(self.split_clip)
        self.btn_custom_split.clicked.connect(self.custom_split_clip)
        self.btn_delete.clicked.connect(self.delete_clip)
        self.scale_sl.valueChanged.connect(self.on_scale)
        self.vol_sl.valueChanged.connect(self.on_volume)
        self.btn_mute.toggled.connect(self.on_mute)
        self.btn_center.clicked.connect(self.center_clip)
        self.btn_move.clicked.connect(lambda: self.set_mode("move"))
        self.btn_crop.clicked.connect(lambda: self.set_mode("crop"))
        self.btn_reset_crop.clicked.connect(self.reset_crop)
        self.btn_reset_transform.clicked.connect(self.reset_transform)
        self.btn_reset_scale.clicked.connect(lambda: self.reset_transform_prop("scale"))
        self.btn_reset_x.clicked.connect(lambda: self.reset_transform_prop("x"))
        self.btn_reset_y.clicked.connect(lambda: self.reset_transform_prop("y"))
        self.brush_color_btn.clicked.connect(self.choose_brush_color)
        self.brush_finish_btn.clicked.connect(self.finish_brush)
        self.brush_cancel_btn.clicked.connect(self.cancel_brush)
        self.custom_add_btn.clicked.connect(self.add_custom_edit)
        self.slide_left_btn.clicked.connect(self.add_slide_left_transition)
        self.slide_right_btn.clicked.connect(self.add_slide_right_transition)
        self.btn_export.clicked.connect(self.export)
        QShortcut(QKeySequence(Qt.Key_Space), self, activated=self.toggle_play)
        QShortcut(QKeySequence(Qt.Key_Delete), self, activated=self.delete_clip)
        QShortcut(QKeySequence("Ctrl+Left"), self, activated=lambda: self.step_playhead(-1))
        QShortcut(QKeySequence("Ctrl+Right"), self, activated=lambda: self.step_playhead(1))
        QShortcut(QKeySequence("Ctrl+Z"), self, activated=self.undo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, activated=self.redo)
        QShortcut(QKeySequence("Ctrl+Y"), self, activated=self.redo)
        QShortcut(QKeySequence("Ctrl+C"), self, activated=self.copy_clip)
        QShortcut(QKeySequence("Ctrl+V"), self, activated=self.paste_clip)
        QShortcut(QKeySequence("Ctrl+D"), self, activated=self.duplicate_clip)

        self.build_menu()
        set_active_cursor_style(ACTIVE_CURSOR_STYLE)
        self.set_canvas(1280, 720)
        self.update_panel()
        self.load_data(data)
        apply_theme_to_widget_styles(self)

    # ----- project file
    def project_name(self):
        return os.path.splitext(os.path.basename(self.path))[0]

    def update_title(self):
        self.setWindowTitle(f"{'* ' if self.dirty else ''}{self.project_name()} - " + APP_NAME)

    def mark_dirty(self):
        if not self.dirty:
            self.dirty = True
            self.update_title()

    def build_menu(self):
        bar = self.menuBar()
        brand = QWidget()
        brand_layout = QHBoxLayout(brand)
        brand_layout.setContentsMargins(10, 1, 16, 1)
        brand_layout.setSpacing(8)
        logo = QLabel()
        logo.setPixmap(QPixmap(asset_path(os.path.join("assets", "f_clipper_logo.png")))
                       .scaled(28, 28, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        brand_layout.addWidget(logo)
        name = QLabel(APP_NAME)
        name.setStyleSheet("font-size: 10pt; font-weight: 700; color: #f5f6ff;")
        brand_layout.addWidget(name)
        bar.setCornerWidget(brand, Qt.TopLeftCorner)
        file_menu = bar.addMenu("&File")
        for text, key, fn in (("Save", QKeySequence.Save, self.save_project),
                              ("Save as...", QKeySequence("Ctrl+Shift+S"), self.save_as),
                              ("Import media...", QKeySequence("Ctrl+I"), self.import_dialog),
                              (None, None, None),
                              ("Close project (back to the project manager)", None, self.close_to_manager)):
            if text is None:
                file_menu.addSeparator()
                continue
            act = QAction(text, self)
            if key is not None:
                act.setShortcut(key)
            act.triggered.connect(lambda _=False, f=fn: f())
            file_menu.addAction(act)
        window_menu = bar.addMenu("&Window")
        self.high_contrast_action = window_menu.addAction("High contrast texts")
        self.high_contrast_action.setCheckable(True)
        self.high_contrast_action.toggled.connect(self.set_high_contrast_texts)
        notification_menu = window_menu.addMenu("Notification sound")
        sound_controller = NOTIFICATION_SOUND_CONTROLLER
        self.notification_sound_action = notification_menu.addAction("Play notification sound")
        self.notification_sound_action.setCheckable(True)
        self.notification_sound_action.setChecked(
            sound_controller.enabled if sound_controller is not None else True)
        if sound_controller is not None:
            self.notification_sound_action.toggled.connect(sound_controller.set_enabled)
        volume_widget = QWidget(notification_menu)
        volume_layout = QHBoxLayout(volume_widget)
        volume_layout.setContentsMargins(10, 3, 10, 3)
        volume_layout.setSpacing(8)
        volume_layout.addWidget(QLabel("Volume", volume_widget))
        self.notification_volume_slider = QSlider(Qt.Horizontal, volume_widget)
        self.notification_volume_slider.setRange(0, 100)
        self.notification_volume_slider.setFixedWidth(110)
        initial_volume = sound_controller.volume if sound_controller is not None else 0.65
        self.notification_volume_slider.setValue(round(initial_volume * 100))
        self.notification_volume_slider.setToolTip("Notification sound volume")
        volume_layout.addWidget(self.notification_volume_slider, 1)
        self.notification_volume_label = QLabel(f"{round(initial_volume * 100)}%", volume_widget)
        self.notification_volume_label.setMinimumWidth(34)
        volume_layout.addWidget(self.notification_volume_label)
        volume_action = QWidgetAction(notification_menu)
        volume_action.setDefaultWidget(volume_widget)
        notification_menu.addAction(volume_action)
        if sound_controller is not None:
            self.notification_volume_slider.valueChanged.connect(
                lambda value: self.notification_volume_label.setText(f"{value}%"))
            self.notification_volume_slider.valueChanged.connect(
                lambda value: sound_controller.set_volume(value / 100))
        theme_menu = window_menu.addMenu("Theme")
        self.theme_action_group = QActionGroup(self)
        self.theme_action_group.setExclusive(True)
        self.theme_actions = {}
        for theme_id, label in THEME_NAMES.items():
            action = theme_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(theme_id == self.pending_theme_id)
            self.theme_action_group.addAction(action)
            self.theme_actions[theme_id] = action
            action.triggered.connect(lambda _checked=False, key=theme_id: self.choose_theme(key))
        cursor_menu = window_menu.addMenu("Cursor")
        self.cursor_action_group = QActionGroup(self)
        self.cursor_action_group.setExclusive(True)
        self.cursor_actions = {}
        for cursor_id, label in CURSOR_STYLES.items():
            action = cursor_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(cursor_id == ACTIVE_CURSOR_STYLE)
            self.cursor_action_group.addAction(action)
            self.cursor_actions[cursor_id] = action
            action.triggered.connect(lambda _checked=False, key=cursor_id: self.choose_cursor_style(key))
        self.build_canvas_menu(bar.addMenu("&Canvas"))
        pet_menu = bar.addMenu("&Pet")
        self.menuBar().pet_action = pet_menu.menuAction()
        self.pet_group = QActionGroup(self)
        self.pet_group.setExclusive(True)
        for label, kind in (("Disable pets", ""), ("Cat", "cat"), ("Dog", "dog")):
            action = pet_menu.addAction(label)
            action.setCheckable(True)
            action.setData(kind)
            self.pet_group.addAction(action)
            action.toggled.connect(lambda checked, k=kind: self.menuBar().set_pet(k) if checked else None)
            if not kind:
                action.setChecked(True)
        self.menuBar().set_pet("")
        help_menu = bar.addMenu("&Help")
        self.menuBar().pet_start_action = help_menu.menuAction()
        hotkeys = help_menu.addAction("Keyboard shortcuts…")
        hotkeys.triggered.connect(self.show_hotkey_map)
        self.canvas_btn.setMenu(self.canvas_menu)

    def choose_cursor_style(self, cursor_id):
        try:
            save_cursor_style(cursor_id)
        except (OSError, TypeError, ValueError) as ex:
            QMessageBox.warning(self, "Could not save cursor", str(ex))
            self.cursor_actions[ACTIVE_CURSOR_STYLE].setChecked(True)
            return
        set_active_cursor_style(cursor_id)
        self.show_toast(f"Cursor: {CURSOR_STYLES.get(cursor_id, CURSOR_STYLES['orange'])}", True)

    def show_hotkey_map(self):
        dialog = HotkeyMapDialog(self)
        dialog.exec()

    def choose_theme(self, theme_id):
        if theme_id == self.pending_theme_id:
            return
        try:
            save_theme_id(theme_id)
        except (OSError, TypeError, ValueError) as ex:
            QMessageBox.warning(self, "Could not save theme", str(ex))
            self.theme_actions[self.pending_theme_id].setChecked(True)
            return
        self.pending_theme_id = theme_id
        restart_now = QMessageBox.question(
            self, "Theme selected",
            f"{THEME_NAMES[theme_id]} is selected. Restart F-Clipper now to apply it?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if restart_now != QMessageBox.Yes:
            self.show_toast(f"{THEME_NAMES[theme_id]} will apply the next time F-Clipper starts", True)
            return
        decision = QMessageBox(self)
        decision.setIcon(QMessageBox.Question)
        decision.setWindowTitle("Restart F-Clipper")
        decision.setText(f"Save changes to \"{self.project_name()}\" before restarting?")
        save_button = decision.addButton("Save project", QMessageBox.AcceptRole)
        discard_button = decision.addButton("Restart without saving", QMessageBox.DestructiveRole)
        cancel_button = decision.addButton(QMessageBox.Cancel)
        decision.setDefaultButton(save_button)
        decision.exec()
        selected = decision.clickedButton()
        if selected == cancel_button:
            return
        unsaved_before = self.dirty
        discarded = False
        if selected == save_button:
            if not self.save_project():
                return
        elif selected == discard_button:
            self.dirty = False
            discarded = True
        else:
            return
        self.launcher.request_restart(self.path)
        if not self.close():
            self.launcher.cancel_restart()
            if discarded:
                self.dirty = unsaved_before
                self.update_title()

    def set_high_contrast_texts(self, enabled):
        def contrast(style):
            return re.sub(r"(?i)(?<![-\w])color\s*:\s*[^;}]+",
                          f"color: {theme_contrast_text()}", style)

        if enabled:
            if not hasattr(self, "_contrast_widget_styles"):
                self._contrast_widget_styles = {}
            self.setStyleSheet(contrast(APP_STYLE))
            if hasattr(self, "timeline"):
                self.timeline.set_high_contrast(True)
                self.update_timeline_ruler()
            for widget in self.findChildren(QWidget):
                style = widget.styleSheet()
                if style and widget not in self._contrast_widget_styles:
                    self._contrast_widget_styles[widget] = style
                if style:
                    widget.setStyleSheet(contrast(style))
        else:
            self.setStyleSheet(APP_STYLE)
            if hasattr(self, "timeline"):
                self.timeline.set_high_contrast(False)
                self.update_timeline_ruler()
            for widget, style in getattr(self, "_contrast_widget_styles", {}).items():
                try:
                    widget.setStyleSheet(style)
                except RuntimeError:
                    pass
            self._contrast_widget_styles = {}

    def build_canvas_menu(self, menu):
        self.canvas_actions = {}
        self.canvas_menu = menu

        def add(target, name, size, text):
            act = target.addAction(text)
            act.setCheckable(True)
            act.triggered.connect(lambda _=False, n=name, sz=size: self.choose_canvas(n, sz))
            self.canvas_actions[name] = act

        add(menu, CANVAS_AUTO, None, CANVAS_AUTO)
        menu.addSeparator()
        for name, (w, h) in CANVAS_STANDARD:
            add(menu, name, (w, h), f"{name}\t{w} \u00d7 {h}")
        menu.addSeparator()
        social = menu.addMenu("Social media")
        for name, (w, h) in CANVAS_SOCIAL:
            add(social, name, (w, h), f"{name}\t{w} \u00d7 {h}")
        menu.addSeparator()
        menu.addAction("Custom size...").triggered.connect(lambda _=False: self.custom_canvas())
        menu.addSeparator()
        menu.addAction("Canvas color...").triggered.connect(self.choose_canvas_color)
        menu.addAction("Default color").triggered.connect(lambda: self.set_canvas_color("#222222"))

    def choose_canvas_color(self):
        color = QColorDialog.getColor(QColor(self.p.canvas_color), self, "Canvas color")
        if color.isValid():
            self.set_canvas_color(color.name())

    def set_canvas_color(self, color):
        color = QColor(color)
        if not color.isValid():
            return
        value = color.name()
        if value == self.p.canvas_color:
            return
        self.p.canvas_color = value
        self.bg.setBrush(color)
        self.view.setBackgroundBrush(color)
        self.mark_dirty()
        self.record("canvas-color")

    def refresh_canvas_ui(self):
        for name, act in getattr(self, "canvas_actions", {}).items():
            act.setChecked(name == self.canvas_name)
        if hasattr(self, "canvas_btn"):
            w, h = self.p.cw, self.p.ch
            if self.canvas_name == CANVAS_AUTO:
                label = f"Auto  {w} \u00d7 {h}  ({ratio_text(w, h)})"
            elif self.canvas_name.startswith("Custom"):
                label = f"{w} \u00d7 {h}  ({ratio_text(w, h)})"
            else:
                label = f"{self.canvas_name.replace('  ', ' ')}  {w} \u00d7 {h}"
            self.canvas_btn.setText("Canvas:  " + label)

    def choose_canvas(self, name, size):
        """Resize the canvas. Clips keep their layout (positions scale with the canvas) and
        videos and pictures are fitted inside the new canvas."""
        if size is None:                                    # Auto: match the first video / picture
            self.canvas_auto, self.canvas_name = True, CANVAS_AUTO
            first = next((c for c in sorted(self.p.clips, key=lambda c: c.start)
                          if c.media.kind in ("video", "image")), None)
            size = auto_canvas_size(first.media) if first else (self.p.cw, self.p.ch)
        else:
            self.canvas_auto, self.canvas_name = False, name
        w, h = size[0] // 2 * 2, size[1] // 2 * 2
        fx, fy = w / self.p.cw, h / self.p.ch
        for c in self.p.clips:
            c.x, c.y = c.x * fx, c.y * fy
            c.transform_keyframes["x"] = [[t, value * fx]
                                            for t, value in c.transform_keyframes.get("x", [])]
            c.transform_keyframes["y"] = [[t, value * fy]
                                            for t, value in c.transform_keyframes.get("y", [])]
            if not c.transform_keyframes["x"]:
                c.transform_keyframes.pop("x", None)
            if not c.transform_keyframes["y"]:
                c.transform_keyframes.pop("y", None)
        self.set_canvas(w, h)
        self.update_panel()
        self.mark_dirty()
        self.record()

    def ask_custom_size(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Custom canvas size")
        apply_native_titlebar(dlg)
        form = QFormLayout(dlg)
        wb, hb = QSpinBox(), QSpinBox()
        for b, val in ((wb, self.p.cw), (hb, self.p.ch)):
            b.setRange(100, 7680)
            b.setSuffix(" px")
            b.setValue(val)
        form.addRow("Width", wb)
        form.addRow("Height", hb)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        return (wb.value(), hb.value()) if dlg.exec() == QDialog.Accepted else None

    def custom_canvas(self):
        size = self.ask_custom_size()
        if size:
            w, h = size[0] // 2 * 2, size[1] // 2 * 2
            self.choose_canvas(f"Custom {w} \u00d7 {h}", (w, h))

    def save_project(self):
        d = {"app": APP_NAME, "version": 1, "canvas": [self.p.cw, self.p.ch],
             "canvas_auto": self.canvas_auto, "canvas_name": self.canvas_name,
             "canvas_color": self.p.canvas_color,
             "nlayers": self.p.nlayers, "playhead": self.t,
             "ph_snap": {"on": self.ph_snap_on, "unit": self.ph_unit, "edges": self.edge_snap_on}, **self.p.to_dict()}
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, indent=1)
            os.replace(tmp, self.path)
        except OSError as ex:
            QMessageBox.critical(self, "Save failed", str(ex))
            return False
        self.dirty = False
        self.update_title()
        return True

    def save_as(self):
        name, ok = QInputDialog.getText(self, "Save project as", "Project name:",
                                        text=self.project_name())
        name = safe_name(name) if ok else ""
        if not name:
            return False
        path = os.path.join(saved_dir(), name + NEW_EXT)
        same = os.path.normcase(os.path.abspath(path)) == os.path.normcase(self.path)
        if not same and name_taken(name):
            if QMessageBox.question(self, "Replace project?",
                                    f'A project named "{name}" already exists. Replace it?'
                                    ) != QMessageBox.Yes:
                return False
        self.path = os.path.abspath(path)
        return self.save_project()

    def close_to_manager(self):
        self.close()

    def load_data(self, d):
        p = self.p
        p.canvas_color = QColor(d.get("canvas_color", "#222222")).name()
        self.bg.setBrush(QColor(p.canvas_color))
        self.view.setBackgroundBrush(QColor(p.canvas_color))
        p.nlayers = max(1, min(MAX_LAYERS, int(d.get("nlayers", 4))))
        self.canvas_auto = bool(d.get("canvas_auto", True))
        cw, ch = d.get("canvas", [1280, 720])
        self.canvas_name = d.get("canvas_name") or (
            CANVAS_AUTO if self.canvas_auto else preset_name_for(cw, ch))
        self.set_canvas(cw, ch)
        ph = d.get("ph_snap", {})
        self.set_ph(bool(ph.get("on", True)), float(ph.get("unit", 0.001)), bool(ph.get("edges", True)))
        skipped = []
        for md in d.get("media", []):
            path = md["path"]
            if not os.path.exists(path):
                alt = os.path.join(os.path.dirname(self.path), os.path.basename(path))
                if os.path.exists(alt):
                    path = alt
                else:
                    ans = QMessageBox.question(self, "Missing file",
                                               f"Can't find this media file:\n{path}\n\nLocate it now?")
                    path = ""
                    if ans == QMessageBox.Yes:
                        path, _ = QFileDialog.getOpenFileName(self, f"Locate {md['name']}", "",
                                                              MEDIA_FILTER)
                    if not path:
                        skipped.append(md["name"])
                        continue
            try:
                self.add_media(path, md["id"])
                loaded = self.p.media.get(md["id"])
                if loaded is not None:
                    cached = md.get("noise_reduced_path", "")
                    version = int(md.get("noise_reduction_version", 0))
                    loaded.noise_reduced_path = (cached if version >= 3 and
                                                  valid_processed_audio(cached) else "")
                    loaded.noise_reduction_version = version if loaded.noise_reduced_path else 0
            except Exception as ex:
                skipped.append(f"{md['name']} ({ex})")
        ids = [md["id"] for md in d.get("media", [])] + [cd["id"] for cd in d.get("clips", [])]
        p._ids = itertools.count(max(ids + [0]) + 1)
        for cd in d.get("clips", []):
            c = self.clip_from_dict(cd)
            if c:
                if c.noise_reduction and not valid_processed_audio(c.media.noise_reduced_path):
                    c.noise_reduction = False
                p.clips.append(c)
        marker_pairs = {(c.transition_prev, c.transition_next) for c in p.clips
                        if c.media.kind == "transition"}
        for outgoing in list(p.clips):
            if not outgoing.transition_next:
                continue
            incoming = p.get(outgoing.transition_next)
            if not incoming or (outgoing.id, incoming.id) in marker_pairs:
                continue
            duration = max(0.1, outgoing.transition_dur)
            media = Media(p.new_id(), "", "transition", duration, 0, 0, False,
                          "Slide to the right" if outgoing.transition_kind == "slide_right" else "Slide to the left")
            p.clips.append(Clip(p.new_id(), media, outgoing.layer, incoming.start, 0.0, duration,
                                transition_prev=outgoing.id, transition_next=incoming.id,
                                transition_kind=outgoing.transition_kind, transition_dur=duration))
        self.after_edit()
        self.seek(float(d.get("playhead", 0.0)))
        self.dirty = False
        self.update_title()
        self.loading = False
        self.cur_snap = self.snapshot()
        self.update_undo_buttons()
        if skipped:
            QMessageBox.warning(self, "Some media could not be loaded",
                                "These files were skipped (their clips are left out, and saving "
                                "will remove them from the project):\n\n" + "\n".join(skipped))

    def icon_button(self, kind, tip, checkable=False):
        b = QPushButton()
        b.setFixedSize(34, 34)
        b.setIconSize(QSize(22, 22))
        b.setIcon(make_icon(kind, self.icon_color))
        b.setToolTip(tip)
        b.setCheckable(checkable)
        return b

    def expandable_icon_button(self, kind, label, tip, checkable=False):
        b = ExpandableIconButton(make_icon(kind, self.icon_color), label, tip)
        b.setCheckable(checkable)
        return b

    def refresh_mute_button(self, muted):
        self.btn_mute.setIcon(make_icon("muted" if muted else "speaker", self.icon_color))
        self.btn_mute.setToolTip("Unmute clip" if muted else "Mute clip")

    # ----- audio effects preview (volume above 100%, pitch, speed)
    def fx_needed(self, c):
        """Audio processing key for gain, speed/pitch ramps and optional denoising."""
        m = c.media
        if m.kind == "image" or not m.has_audio:
            return None
        ramp = tuple((round(t, 5), round(speed, 4)) for t, speed in c.speed_keyframes)
        pitch_ramp = tuple((round(t, 5), round(pitch, 3)) for t, pitch in c.pitch_keyframes)
        volume_ramp = tuple((round(t, 5), round(volume, 3)) for t, volume in c.volume_keyframes)
        source_duration = round(clip_source_duration(c), 5) if ramp or pitch_ramp else 0.0
        volume_baked = bool(volume_ramp) and clip_max_volume(c) > 1.0
        key = (round(max(c.volume, 1.0), 2), round(c.speed, 3), round(c.pitch, 2),
               bool(c.noise_reduction), ramp, source_duration, pitch_ramp, volume_ramp,
               volume_baked, getattr(c, "audio_effect", "none"))
        needs_curve = bool(ramp or pitch_ramp or volume_baked)
        needs_effect = key[-1] != "none"
        return None if key[:4] == (1.0, 1.0, 0.0, False) and not needs_curve and not needs_effect else key

    def schedule_fx(self, cid):
        self.fx_pending.add(cid)
        self.fx_timer.start()

    def run_fx_jobs(self):
        pending, self.fx_pending = list(self.fx_pending), set()
        for cid in pending:
            self.start_fx(cid)

    def start_fx(self, cid):
        c, v = self.p.get(cid), self.views.get(cid)
        key = self.fx_needed(c) if c else None
        if not key or not v or c.muted or v.fx_key == key:
            return
        (gain, speed, pitch, noise_reduction, ramp, _source_duration, pitch_ramp,
         volume_ramp, volume_baked, audio_effect) = key
        if noise_reduction and not valid_processed_audio(c.media.noise_reduced_path):
            return
        source = c.media.noise_reduced_path if noise_reduction else c.media.path
        if c.speed_keyframes or c.pitch_keyframes:
            if not self.ffmpeg:
                return
            self.fx_n += 1
            out = os.path.join(self.tmp, f"fx_{cid}_{self.fx_n}.wav")
            graph = []
            append_speed_ramp_audio(graph, "0:a", "processed", c, f"fx{cid}_", c.in_pt)
            job = QProcess(self)
            job.finished.connect(lambda code, _s, j=job: self.fx_done(cid, key, out, code, j))
            self.jobs.add(job)
            self.statusBar().showMessage("Preparing the audio preview...")
            job.start(self.ffmpeg, ["-y", "-v", "error", "-i", source, "-filter_complex",
                                    ";".join(graph), "-map", "[processed]", "-ar", "44100",
                                    "-ac", "2", out])
            return
        filters = audio_fx_filters(speed, pitch, 1.0 if volume_baked else gain)
        filters += audio_effect_filters(audio_effect)
        if volume_baked:
            local_time = f"(t-{c.in_pt / max(c.speed, 0.25):.8f})"
            expression = volume_keyframe_expr(c, local_time)
            filters.append(f"volume='max(0,min(3,{expression}))':eval=frame")
            if clip_max_volume(c) > 1.0:
                filters.append(LIMITER)
        if not filters:
            # Noise-only processing has already been rendered to this WAV. Use it
            # directly; launching FFmpeg with an empty -af fails and leaves the
            # original clip audio audible. Avoid keeping an unstarted job alive.
            v.set_fx(source, key)
            self.sync()
            return
        if not self.ffmpeg:
            return
        self.fx_n += 1
        out = os.path.join(self.tmp, f"fx_{cid}_{self.fx_n}.wav")
        job = QProcess(self)
        job.finished.connect(lambda code, _s, j=job: self.fx_done(cid, key, out, code, j))
        self.jobs.add(job)
        self.statusBar().showMessage("Preparing the audio preview...")
        job.start(self.ffmpeg, ["-y", "-v", "error", "-i", source, "-vn", "-af",
                                ",".join(filters),
                                "-ar", "44100", "-ac", "2", out])

    def fx_done(self, cid, key, out, code, job):
        self.jobs.discard(job)
        job.deleteLater()
        if self.closing:
            return
        if not self.jobs:
            self.statusBar().clearMessage()
        c, v = self.p.get(cid), self.views.get(cid)
        if code == 0 and c and v and self.fx_needed(c) == key:
            v.set_fx(out, key)
            self.sync()

    # ----- canvas
    def set_canvas(self, w, h):
        old_w, old_h = self.p.cw, self.p.ch
        self.p.cw, self.p.ch = w // 2 * 2, h // 2 * 2
        for c in self.p.clips:
            if c.media.kind == "brush" and old_w and old_h:
                sx, sy = self.p.cw / old_w, self.p.ch / old_h
                for stroke in c.brush:
                    stroke["points"] = [[x * sx, y * sy] for x, y in stroke.get("points", [])]
                    stroke["width"] = float(stroke.get("width", 10)) * (sx + sy) / 2
            if c.media.kind in SYNTHETIC_KINDS:
                c.media.w, c.media.h = self.p.cw, self.p.ch
        self.scene.setSceneRect(0, 0, self.p.cw, self.p.ch)
        self.bg.setRect(0, 0, self.p.cw, self.p.ch)
        self.view.fit()
        self.layout_all()
        self.refresh_canvas_ui()
        for sl, sp, lim in ((self.x_sl, self.x_spin, self.p.cw), (self.y_sl, self.y_spin, self.p.ch)):
            for w, k in ((sl, 1), (sp, 2)):
                w.blockSignals(True)
                w.setRange(-lim * k, lim * k)
                w.blockSignals(False)

    # ----- importing
    def import_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Import media", "", MEDIA_FILTER)
        if paths:
            self.import_files(paths)

    def show_media_kind(self, kind=None):
        """Show all imported media or narrow the library to one media type."""
        self.media_filter_kind = kind
        for i in range(self.media_list.count()):
            item = self.media_list.item(i)
            media = self.p.media.get(item.data(Qt.UserRole))
            item.setHidden(bool(kind and (media is None or media.kind != kind)))

    def show_library(self):
        self.brush_mode = False
        self.brush_current = None
        self.media_panel_stack.setCurrentIndex(0)
        self.show_media_kind(None)
        if not self.adjust_eyedropper and not self.mask_edit_mode:
            set_temporary_cursor(None)
            set_temporary_cursor(None)
        self.view.viewport().update()

    def show_audio_library(self):
        self.media_panel_stack.setCurrentIndex(0)
        self.show_media_kind("audio")

    def show_tool_page(self, index):
        self.brush_mode = False
        self.brush_current = None
        self.media_panel_stack.setCurrentIndex(index)
        if not self.adjust_eyedropper and not self.mask_edit_mode:
            set_temporary_cursor(None)
            set_temporary_cursor(None)
        self.view.viewport().update()

    def set_audio_effect(self, key):
        clip = self.selected_clip()
        if (clip is None or clip.media.kind not in ("video", "audio")
                or not clip.media.has_audio or key not in AUDIO_EFFECTS):
            return
        if clip.audio_effect == key:
            self.sync_audio_effect_widgets(clip)
            return
        clip.audio_effect = key
        self.mark_dirty()
        self.schedule_fx(clip.id)
        self.sync_audio_effect_widgets(clip)
        self.record(f"audio-effect-{key}:{clip.id}")
        self.sync()

    def sync_audio_effect_widgets(self, clip):
        enabled = bool(clip and clip.media.kind in ("video", "audio") and clip.media.has_audio
                       and len(self.multi_sel) <= 1)
        selected = getattr(clip, "audio_effect", "none") if enabled else "none"
        for key, button in self.audio_effect_buttons.items():
            button.blockSignals(True)
            button.setChecked(key == selected)
            button.setEnabled(enabled)
            button.blockSignals(False)

    def update_preview_intensity_visibility(self, _index=None):
        if not hasattr(self, "filter_intensity_group"):
            return
        page = self.media_panel_stack.currentIndex()
        self.filter_intensity_group.setVisible(page == 2)
        self.effect_intensity_group.setVisible(page == 3)

    def begin_brush(self):
        if self.playing:
            self.pause()
        self.brush_mode = True
        self.brush_strokes = []
        self.brush_current = None
        self.media_panel_stack.setCurrentIndex(1)
        set_temporary_cursor("crosshair" if self.view.viewport().underMouse() else None)
        self.view.viewport().update()
        self.statusBar().showMessage("Draw on the preview, then choose Finish brush to add the overlay to the timeline.")

    def choose_brush_color(self):
        color = QColorDialog.getColor(self.brush_color, self, "Brush color")
        if color.isValid():
            self.brush_color = color
            self.brush_color_btn.setStyleSheet(f"background-color: {color.name()}; color: white;")

    def cancel_brush(self):
        self.brush_mode = False
        self.brush_current = None
        self.brush_strokes = []
        self.nav_media.setChecked(True)
        self.media_panel_stack.setCurrentIndex(0)
        set_temporary_cursor(None)
        set_temporary_cursor(None)
        self.view.viewport().update()
        self.statusBar().clearMessage()

    def finish_brush(self):
        if self.brush_current:
            self.brush_strokes.append(self.brush_current)
            self.brush_current = None
        if not self.brush_strokes:
            self.statusBar().showMessage("Draw at least one stroke on the preview first.", 3500)
            return
        strokes = json.loads(json.dumps(self.brush_strokes))
        duration = float(self.brush_duration.value())
        self.brush_mode = False
        self.brush_strokes = []
        self.brush_current = None
        self.nav_media.setChecked(True)
        self.media_panel_stack.setCurrentIndex(0)
        set_temporary_cursor(None)
        set_temporary_cursor(None)
        self.view.viewport().update()
        self.add_layer_effect("brush", "brush", brush=strokes, duration=duration)

    def add_layer_effect(self, kind, key, brush=None, duration=None, filt_hue=None):
        start = self.t
        base = next((c for c in sorted(self.p.clips, key=lambda c: c.layer)
                     if c.media.kind not in ("audio", "filter", "effect", "brush")
                     and c.start <= start < c.end), None)
        if duration is None:
            duration = min(5.0, max(0.1, base.end - start)) if base else 5.0
        layer = self.insert_overlay_layer(start, duration)
        if layer is None:
            QMessageBox.warning(self, "Layer limit", "There is no free layer above the active video. Add a layer or move an existing clip.")
            return
        names = {"filter": FILTERS.get(key, (key.title(),))[0], **EFFECTS,
                 "brush": "Brush video"}
        name = names.get(key, key.title())
        media = Media(self.p.new_id(), "", kind, duration, self.p.cw, self.p.ch, False, name)
        clip = Clip(self.p.new_id(), media, layer, start, 0.0, duration,
                    filt=key if kind == "filter" else "", filt_amt=100,
                    effect_key=key if kind == "effect" else "", brush=brush or [],
                    filt_hue=int(self.filter_hue_combo.currentData() or 0) if filt_hue is None else int(filt_hue))
        self.p.clips.append(clip)
        self.after_edit(select=clip.id)

    def add_custom_edit(self):
        start = self.t
        base = next((c for c in sorted(self.p.clips, key=lambda c: c.layer)
                     if c.media.kind not in ("audio", "filter", "effect", "brush", "custom")
                     and c.start <= start < c.end), None)
        duration = min(5.0, max(0.1, base.end - start)) if base else 5.0
        layer = self.insert_overlay_layer(start, duration)
        if layer is None:
            QMessageBox.warning(self, "Layer limit", "There is no free layer for a custom edit. Add a layer or move an existing clip.")
            return
        m = Media(self.p.new_id(), "", "custom", duration, self.p.cw, self.p.ch, False, "Custom edit")
        c = Clip(self.p.new_id(), m, layer, start, 0.0, duration)
        self.p.clips.append(c)
        self.nav_custom.setChecked(True)
        self.media_panel_stack.setCurrentIndex(4)
        self.after_edit(select=c.id)

    def add_slide_left_transition(self):
        self.add_slide_transition("slide_left")

    def add_slide_right_transition(self):
        self.add_slide_transition("slide_right")

    def add_slide_transition(self, transition_kind):
        direction = "left" if transition_kind == "slide_left" else "right"
        outgoing = self.selected_clip()
        if not outgoing or outgoing.media.kind != "video":
            QMessageBox.information(self, "Slide transition", "Select the outgoing video clip first.")
            return
        if outgoing.transition_next:
            QMessageBox.information(self, "Slide transition", "This clip already has a transition to the next video.")
            return
        incoming = min((c for c in self.p.clips if c.layer == outgoing.layer
                        and c.media.kind == "video" and c is not outgoing
                        and c.start >= outgoing.start + 0.1),
                       key=lambda c: c.start, default=None)
        if incoming is None:
            QMessageBox.information(self, "Slide transition", "Add a second video after this clip on the same layer.")
            return
        if incoming.transition_prev:
            QMessageBox.information(self, "Slide transition", "The next video is already connected to another transition.")
            return
        duration = min(self.transition_duration.value() / 1000, outgoing.dur - 0.1, incoming.dur - 0.1)
        if duration < 0.1:
            QMessageBox.warning(self, "Slide transition", "Both clips need at least 0.2 seconds for a transition.")
            return
        new_start = max(outgoing.start + 0.1, outgoing.end - duration)
        for other in self.p.clips:
            if other in (outgoing, incoming) or other.layer != outgoing.layer:
                continue
            if new_start < other.end - 1e-6 and new_start + incoming.dur > other.start + 1e-6:
                QMessageBox.warning(self, "Slide transition", "There is another clip in the way on this layer.")
                return
        incoming.start = new_start
        outgoing.transition_next = incoming.id
        outgoing.transition_kind = transition_kind
        outgoing.transition_dur = duration
        incoming.transition_prev = outgoing.id
        incoming.transition_kind = transition_kind
        incoming.transition_dur = duration
        mid = self.p.new_id()
        marker_media = Media(mid, "", "transition", duration, 0, 0, False,
                             f"Slide to the {direction}")
        marker = Clip(self.p.new_id(), marker_media, outgoing.layer, new_start, 0.0, duration,
                      transition_prev=outgoing.id, transition_next=incoming.id,
                      transition_kind=transition_kind, transition_dur=duration)
        self.p.clips.append(marker)
        self.after_edit(select=marker.id, key=f"transition:{outgoing.id}:{incoming.id}")

    def insert_overlay_layer(self, start, duration):
        if self.p.insert_layer(0):
            return 0
        base_layers = [c.layer for c in self.p.clips
                       if c.media.kind not in ("audio", "filter", "effect", "brush", "custom")
                       and c.start < start + duration and c.end > start]
        ceiling = min(base_layers, default=self.p.nlayers)
        return next((layer for layer in range(ceiling)
                     if not self.p.overlaps(layer, start, duration)), None)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.import_files([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def import_files(self, paths):
        if not self.ffmpeg:
            QMessageBox.critical(self, "ffmpeg not found",
                                 "Put ffmpeg.exe next to this program or install ffmpeg.")
            return
        bad = []
        for path in paths:
            try:
                self.add_media(path)
            except Exception as ex:
                bad.append(f"{os.path.basename(path)}: {ex}")
        if bad:
            QMessageBox.warning(self, "Some files could not be imported", "\n".join(bad))

    def read_audio_waveform(self, path):
        """Decode a lightweight mono envelope for selected-audio timeline previews."""
        if not self.ffmpeg:
            return []
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        samples_per_bin = 20
        command = [self.ffmpeg, "-v", "error", "-i", path, "-map", "0:a:0", "-vn",
                   "-ac", "1", "-ar", str(WAVEFORM_HZ * samples_per_bin),
                   "-f", "f32le", "pipe:1"]
        try:
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    creationflags=flags, timeout=180, check=False)
            if result.returncode != 0:
                return []
            values = array.array("f")
            values.frombytes(result.stdout[:len(result.stdout) - len(result.stdout) % values.itemsize])
            if sys.byteorder != "little":
                values.byteswap()
            envelope = []
            for start in range(0, len(values), samples_per_bin):
                block = values[start:start + samples_per_bin]
                if not block:
                    continue
                energy = sum(float(sample) * float(sample) for sample in block) / len(block)
                envelope.append(min(1.0, math.sqrt(energy) * 2.0))
            return envelope
        except (OSError, subprocess.SubprocessError, ValueError):
            return []

    def add_media(self, path, mid=None):
        ext = os.path.splitext(path)[1].lower()
        name, mid = os.path.basename(path), mid or self.p.new_id()
        if ext in IMAGE_EXT:
            img = QImage(path)
            if img.isNull():
                raise ValueError("unreadable image")
            m = Media(mid, path, "image", 5.0, img.width(), img.height(), False, name)
            pix = QPixmap.fromImage(img).scaled(120, 70, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        else:
            info = probe(self.ffmpeg, path)
            if info["dur"] <= 0:
                raise ValueError("could not read duration")
            if info["video"]:
                m = Media(mid, path, "video", info["dur"], info["w"], info["h"], info["audio"], name)
                out = os.path.join(self.tmp, f"thumb{mid}.png")
                run_hidden([self.ffmpeg, "-y", "-v", "error", "-ss", f"{min(1.0, info['dur'] / 2):.2f}",
                            "-i", path, "-frames:v", "1", "-vf", "scale=120:-2", out])
                pix = QPixmap(out) if os.path.exists(out) else QPixmap(120, 70)
            elif info["audio"]:
                m = Media(mid, path, "audio", info["dur"], 0, 0, True, name)
                m.waveform = self.read_audio_waveform(path)
                pix = QPixmap(120, 70)
                pix.fill(QColor(COLORS["audio"]))
                qp = QPainter(pix)
                qp.setPen(Qt.white)
                qp.drawText(pix.rect(), Qt.AlignCenter, "AUDIO")
                qp.end()
            else:
                raise ValueError("no video or audio found")
        self.p.media[mid] = m
        self.media_reg[mid] = m
        self.thumbs[mid] = pix
        item = QListWidgetItem(QIcon(pix), name)
        item.setData(Qt.UserRole, mid)
        item.setToolTip(f"{m.kind}  {fmt_t(m.dur) if m.kind != 'image' else ''}")
        self.media_list.addItem(item)
        item.setHidden(bool(self.media_filter_kind and m.kind != self.media_filter_kind))
        self.mark_dirty()

    def remove_media(self):
        for item in self.media_list.selectedItems():
            mid = item.data(Qt.UserRole)
            for clip in [c for c in self.p.clips if c.media.id == mid]:
                self.unlink_transitions(clip)
            self.p.clips = [c for c in self.p.clips if c.media.id != mid]
            self.p.media.pop(mid, None)
            self.media_list.takeItem(self.media_list.row(item))
        if self.selected_clip() is None:
            self.sel = -1
        self.after_edit()

    def quick_add(self, item):
        mid = item.data(Qt.UserRole)
        m = self.p.media[mid]
        for layer in reversed(range(self.p.nlayers)):
            if not self.p.overlaps(layer, self.t, m.dur):
                self.add_clip(mid, layer, self.t)
                return
        self.add_clip(mid, self.p.nlayers, self.t)

    # ----- clips
    def selected_clip(self):
        return self.p.get(self.sel)

    def add_clip(self, mid, row, t):
        m = self.p.media.get(mid)
        if not m:
            return
        if row >= self.p.nlayers:
            self.p.nlayers = min(MAX_LAYERS, row + 1)
        row = min(row, self.p.nlayers - 1)
        if (self.canvas_auto and m.kind != "audio"
                and not any(o.media.kind not in ("audio", "text") for o in self.p.clips)):
            self.set_canvas(*auto_canvas_size(m))
        occupied = any(o.layer == row and o.media.kind != "transition"
                       and t < o.end - 1e-6 and t + m.dur > o.start + 1e-6 for o in self.p.clips)
        if occupied:
            if not self.p.insert_layer(row):
                QMessageBox.warning(self, "Layer limit", "There is no room to insert another layer here. Move or remove a clip, then try again.")
                return
        c = Clip(self.p.new_id(), m, row, max(0.0, t), 0.0, m.dur)
        self.p.clips.append(c)
        self.after_edit(select=c.id)

    # ----- text clips
    def measure_text(self, c):
        """Render the text once to learn its size and name; returns the image."""
        img = render_text_image(c)
        c.media.w, c.media.h = img.width(), img.height()
        first = c.text.strip().split("\n")[0] if c.text.strip() else "Text"
        c.media.name = first[:40]
        return img

    def refresh_text(self, c):
        img = self.measure_text(c)
        v = self.views.get(c.id)
        if v is not None and v.content is not None:
            v.content.setPixmap(QPixmap.fromImage(img))
            v.content.setTransformationMode(Qt.SmoothTransformation if c.aa else Qt.FastTransformation)
        self.layout_clip(c)
        self.timeline.update()
        self.view.viewport().update()

    def add_text(self):
        dur = 5.0
        layer = next((i for i in range(self.p.nlayers) if not self.p.overlaps(i, self.t, dur)), 0)
        m = Media(self.p.new_id(), "", "text", dur, 2, 2, False, "Text")
        c = Clip(self.p.new_id(), m, layer, self.p.free_start(layer, self.t, dur), 0.0, dur,
                 text="Text", font=QFont().family(), font_px=max(24, self.p.ch // 10))
        self.measure_text(c)
        self.p.clips.append(c)
        self.tabs.setCurrentIndex(0)
        self.after_edit(select=c.id)

    def edit_text_prop(self, attr, value, key=None):
        c = self.selected_clip()
        if c and c.media.kind == "text" and getattr(c, attr) != value:
            setattr(c, attr, value)
            self.mark_dirty()
            self.refresh_text(c)
            self.record(key)

    def on_text_changed(self):
        c = self.selected_clip()
        if c:
            self.edit_text_prop("text", self.text_edit.toPlainText(), f"text:{c.id}")
            self.update_panel_title(c)

    def update_panel_title(self, c):
        self.sel_lbl.setText(f"{c.media.name}  -  {c.media.kind}, {fmt_t(c.dur)}")

    def on_font_changed(self, font):
        self.edit_text_prop("font", font.family())

    def on_font_px(self, v):
        c = self.selected_clip()
        if c:
            self.edit_text_prop("font_px", int(v), f"fpx:{c.id}")

    def update_color_button(self, c):
        self.btn_color.setStyleSheet(f"background-color: {c.color}; border: 1px solid #666; "
                                     f"border-radius: 3px;")

    def on_color_clicked(self):
        c = self.selected_clip()
        if c and c.media.kind == "text":
            col = QColorDialog.getColor(QColor(c.color), self, "Text color")
            if col.isValid():
                self.edit_text_prop("color", col.name())
                self.update_color_button(c)

    # ----- undo / redo (Ctrl+Z, Ctrl+Shift+Z)
    def snapshot(self):
        d = {"canvas": [self.p.cw, self.p.ch], "auto": self.canvas_auto, "cname": self.canvas_name, "nlayers": self.p.nlayers,
             "canvas_color": self.p.canvas_color, "clips": self.p.clips_dict()}
        return json.dumps(d, sort_keys=True)

    def record(self, key=None):
        """Called after every change. Changes with the same key in quick succession (a drag, a
        slider, typing) are merged into a single undo step."""
        if self.restoring or self.loading:
            return
        new = self.snapshot()
        if new == self.cur_snap:
            return
        now = time.monotonic()
        if not (key is not None and key == self.last_key and now - self.last_rec < 0.7):
            self.undo_stack.append(self.cur_snap)
            del self.undo_stack[:-200]
        self.redo_stack.clear()
        self.cur_snap, self.last_key, self.last_rec = new, key, now
        self.update_undo_buttons()

    def update_undo_buttons(self):
        self.btn_undo.setEnabled(bool(self.undo_stack))
        self.btn_redo.setEnabled(bool(self.redo_stack))

    def undo(self):
        if self.undo_stack:
            self.redo_stack.append(self.cur_snap)
            self.cur_snap = self.undo_stack.pop()
            self.apply_snapshot(self.cur_snap)

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append(self.cur_snap)
            self.cur_snap = self.redo_stack.pop()
            self.apply_snapshot(self.cur_snap)

    def apply_snapshot(self, snap):
        d = json.loads(snap)
        self.restoring = True
        try:
            self.last_key = None
            self.p.nlayers = d["nlayers"]
            self.canvas_auto = d["auto"]
            self.canvas_name = d.get("cname") or (
                CANVAS_AUTO if self.canvas_auto else preset_name_for(*d["canvas"]))
            self.p.canvas_color = QColor(d.get("canvas_color", "#222222")).name()
            self.bg.setBrush(QColor(self.p.canvas_color))
            self.view.setBackgroundBrush(QColor(self.p.canvas_color))
            self.set_canvas(*d["canvas"])
            clips = [c for c in (self.clip_from_dict(cd) for cd in d["clips"]) if c]
            for c in clips:
                self.ensure_listed(c.media)
            self.p.clips = clips
            self.after_edit()
            for c in clips:
                if c.media.kind == "text":
                    self.refresh_text(c)
                self.schedule_fx(c.id)
        finally:
            self.restoring = False
        self.update_undo_buttons()
        self.mark_dirty()

    def ensure_listed(self, m):
        """A removed media file comes back into the media box when undo restores its clips."""
        if m.kind in SYNTHETIC_KINDS or m.kind == "text" or m.id in self.p.media:
            return
        self.p.media[m.id] = m
        item = QListWidgetItem(QIcon(self.thumbs[m.id]) if m.id in self.thumbs else QIcon(), m.name)
        item.setData(Qt.UserRole, m.id)
        item.setToolTip(f"{m.kind}  {fmt_t(m.dur) if m.kind != 'image' else ''}")
        self.media_list.addItem(item)

    def clip_from_dict(self, cd):
        p = self.p
        kind = cd.get("kind", "text")
        if kind == "text" or kind in SYNTHETIC_KINDS or cd.get("media") is None:
            if kind not in ({"text"} | SYNTHETIC_KINDS):
                kind = "text"
            names = {"text": "Text", "filter": "Filter", "effect": "Effect", "brush": "Brush",
                     "custom": "Custom edit", "transition": "Transition"}
            m = Media(p.new_id(), "", kind, cd["dur"], p.cw, p.ch, False,
                      cd.get("name", names[kind]))
        else:
            m = self.media_reg.get(cd["media"]) or p.media.get(cd["media"])
            if m is None:
                return None
        c = Clip(cd["id"], m, min(cd["layer"], p.nlayers - 1), cd["start"], cd["in_pt"], cd["dur"],
                 cd.get("scale", 1.0), cd.get("x", 0.0), cd.get("y", 0.0),
                 tuple(cd["crop"]) if cd.get("crop") else None, cd.get("volume", 1.0),
                 cd.get("muted", False), cd.get("speed", 1.0), cd.get("pitch", 0.0),
                 cd.get("text", ""), cd.get("font", ""), cd.get("font_px", 72),
                 cd.get("color", "#ffffff"), cd.get("bold", False), cd.get("italic", False),
                 cd.get("aa", True), filt=cd.get("filt", ""), filt_amt=cd.get("filt_amt", 100),
                 brightness=cd.get("brightness", 0), contrast=cd.get("contrast", 0),
                 highlight=cd.get("highlight", 0), shadow=cd.get("shadow", 0),
                 saturation=cd.get("saturation", 0), backlight=cd.get("backlight", 0),
                 effect_key=cd.get("effect_key", ""), filt_hue=cd.get("filt_hue", 0),
                 brush=cd.get("brush", []), noise_reduction=cd.get("noise_reduction", False),
                 audio_effect=cd.get("audio_effect", "none") if cd.get("audio_effect", "none") in AUDIO_EFFECTS else "none",
                 mask_type=cd.get("mask_type", "") if cd.get("mask_type", "") in
                 {"", "square", "circle", "vertical", "brush"} else "",
                 mask_x=float(cd.get("mask_x", 0.0)),
                 mask_y=float(cd.get("mask_y", 0.0)), mask_size=float(cd.get("mask_size", 70.0)),
                 mask_rotation=float(cd.get("mask_rotation", 0.0)),
                 mask_feather=float(cd.get("mask_feather", 0.0)),
                 mask_invert=bool(cd.get("mask_invert", False)),
                 mask_brush=cd.get("mask_brush", []),
                  mask_keyframes=clean_mask_keyframes(cd.get("mask_keyframes", {})),
                 custom_color=cd.get("custom_color", "#ffffff"),
                 custom_color_strength=cd.get("custom_color_strength", 0),
                 light_curve=cd.get("light_curve", [list(point) for point in DEFAULT_LIGHT_CURVE]),
                 transform_keyframes=clean_transform_tracks(cd.get("transform_keyframes", {})))
        stored_speed_keys = clean_speed_keyframes(cd.get("speed_keyframes", []))
        c.speed_source_duration = float(cd.get(
            "speed_source_duration", (cd.get("dur", 0.0) * cd.get("speed", 1.0)
                                      if stored_speed_keys else 0.0)))
        if stored_speed_keys and cd.get("speed_keyframe_basis", "source") != "timeline":
            c.speed_keyframes = [[integrate_inverse_speed(stored_speed_keys, source_time, c.speed), value]
                                 for source_time, value in stored_speed_keys]
        else:
            c.speed_keyframes = stored_speed_keys
        c.speed_keyframe_basis = "timeline"
        c.volume_keyframes = clean_audio_keyframes(cd.get("volume_keyframes", []), "volume")
        c.pitch_keyframes = clean_audio_keyframes(cd.get("pitch_keyframes", []), "pitch")
        c.adjustment_keyframes = clean_adjustment_keyframes(cd.get("adjustment_keyframes", {}))
        c.light_curve_keyframes = clean_curve_keyframes(cd.get("light_curve_keyframes", []))
        c.custom_color_keyframes = clean_color_keyframes(cd.get("custom_color_keyframes", []))
        if m.kind == "text":
            self.measure_text(c)
        c.transition_next = cd.get("transition_next", 0)
        c.transition_prev = cd.get("transition_prev", 0)
        c.transition_kind = cd.get("transition_kind", "")
        c.transition_dur = cd.get("transition_dur", 0.0)
        return c

    # ----- copy / duplicate / paste (right-click a clip in the timeline)
    def clone_clip(self, c, **changes):
        d = dataclasses.replace(c, id=self.p.new_id(), **changes)
        d.transform_keyframes = json.loads(json.dumps(c.transform_keyframes))
        d.speed_keyframes = json.loads(json.dumps(c.speed_keyframes))
        d.volume_keyframes = json.loads(json.dumps(c.volume_keyframes))
        d.pitch_keyframes = json.loads(json.dumps(c.pitch_keyframes))
        d.adjustment_keyframes = json.loads(json.dumps(c.adjustment_keyframes))
        d.light_curve_keyframes = json.loads(json.dumps(c.light_curve_keyframes))
        d.custom_color_keyframes = json.loads(json.dumps(c.custom_color_keyframes))
        d.mask_brush = json.loads(json.dumps(c.mask_brush))
        d.mask_keyframes = json.loads(json.dumps(c.mask_keyframes))
        d.transition_next = d.transition_prev = 0
        d.transition_kind = ""
        d.transition_dur = 0.0
        if c.media.kind == "text":
            d.media = dataclasses.replace(c.media, id=self.p.new_id())
        if c.media.kind == "brush" and "brush" not in changes:
            d.brush = json.loads(json.dumps(c.brush))
        return d

    def copy_clip(self, cid=None):
        c = self.p.get(self.sel if cid is None else cid)
        if c and c.media.kind != "transition":
            self.clipboard = self.clone_clip(c)
            self.clipboard_origin_id = c.id

    def duplicate_clip(self, cid=None):
        """The copy goes on the layer directly above the original, at the same time, so it stacks
        on top. If that layer is busy (or the original is on the top layer) a new layer is made."""
        c = self.p.get(self.sel if cid is None else cid)
        if not c or c.media.kind == "transition":
            return
        above = c.layer - 1
        if above < 0 or self.p.overlaps(above, c.start, c.dur):
            if self.p.nlayers < MAX_LAYERS:
                for o in self.p.clips:             # make room: everything from this layer down moves down
                    if o.layer >= c.layer:
                        o.layer += 1
                self.p.nlayers += 1
                above = c.layer - 1                # the new empty layer, just above the original
            else:
                above = max(0, above)
        d = self.clone_clip(c, layer=above, start=self.p.free_start(above, c.start, c.dur))
        self.p.clips.append(d)
        self.after_edit(select=d.id)

    def paste_clip(self, layer=None, t=None):
        src = self.clipboard
        if src is None:
            return
        t = self.t if t is None else t
        origin = self.p.get(self.clipboard_origin_id) if self.clipboard_origin_id is not None else None
        origin_layer = origin.layer if origin is not None else src.layer
        requested = min(max(0, layer), self.p.nlayers - 1) if layer is not None else origin_layer - 1
        candidates = []
        if requested is not None and 0 <= requested < self.p.nlayers:
            candidates.append(requested)
        candidates.extend(sorted((row for row in range(self.p.nlayers) if row != origin_layer),
                                 key=lambda row: (abs(row - origin_layer), row)))
        target = next((row for row in dict.fromkeys(candidates)
                       if row != origin_layer and not self.p.overlaps(row, t, src.dur)), None)
        if target is None:
            if self.p.nlayers >= MAX_LAYERS or not self.p.insert_layer(0):
                QMessageBox.information(self, "Paste", "There is no free layer for the pasted clip.")
                return
            target = 0
        d = self.clone_clip(src, layer=target, start=t)
        self.ensure_listed(d.media)
        self.p.clips.append(d)
        self.after_edit(select=d.id)

    def create_compound_clip(self, clip_ids=None):
        """Render a multi-selection into one reusable video clip and replace its sources."""
        ids = set(self.multi_sel if clip_ids is None else clip_ids)
        sources = [c for c in self.p.clips if c.id in ids and c.media.kind != "transition"]
        if len(sources) < 2:
            QMessageBox.information(self, "Compound clip", "Select at least two media clips first.")
            return
        if not self.ffmpeg:
            QMessageBox.critical(self, "Compound clip", "Put ffmpeg.exe next to this program or install ffmpeg.")
            return
        if self.playing:
            self.pause()
        first, last = min(c.start for c in sources), max(c.end for c in sources)
        if last - first <= 0:
            return
        try:
            cache = processed_audio_dir()
        except OSError as ex:
            QMessageBox.warning(self, "Compound clip", f"Could not open the processed media cache:\n{ex}")
            return
        output = os.path.join(cache, f"compound_{time.time_ns()}.mkv")
        compound_project = Project()
        compound_project.cw, compound_project.ch = self.p.cw, self.p.ch
        compound_project.canvas_color = self.p.canvas_color
        compound_project.nlayers = self.p.nlayers
        source_ids = {c.id for c in sources}
        copies = []
        for source in sources:
            clone = dataclasses.replace(source, start=source.start - first)
            if clone.transition_next not in source_ids:
                clone.transition_next = 0
            if clone.transition_prev not in source_ids:
                clone.transition_prev = 0
            if not clone.transition_next and not clone.transition_prev:
                clone.transition_kind, clone.transition_dur = "", 0.0
            if source.media.kind == "text":
                image_path = os.path.join(self.tmp, f"compound_text_{source.id}.png")
                if not render_text_image(clone).save(image_path, "PNG"):
                    QMessageBox.critical(self, "Compound clip", f"Could not render text '{source.media.name}'.")
                    return
                clone.media = dataclasses.replace(source.media, path=image_path)
            elif source.media.kind == "brush":
                image_path = os.path.join(self.tmp, f"compound_brush_{source.id}.png")
                if not render_brush_image(source.brush, self.p.cw, self.p.ch).save(image_path, "PNG"):
                    QMessageBox.critical(self, "Compound clip", f"Could not render brush '{source.media.name}'.")
                    return
                clone.media = dataclasses.replace(source.media, path=image_path)
            copies.append(clone)
        # Include only transition markers whose two connected clips are in the selection.
        for marker in self.p.clips:
            if marker.media.kind == "transition" and marker.transition_prev in source_ids \
                    and marker.transition_next in source_ids:
                copies.append(dataclasses.replace(marker, start=marker.start - first))
        compound_project.clips = copies
        # Lossless H.264 and FLAC avoid a quality hit when the compound is later
        # exported. The ultrafast preset reduces encoding time; its cache file is larger.
        args, duration = compound_project.export_args(
            output, self.p.cw, self.p.ch, FPS, encoder_preset="ultrafast",
            encoder_crf="0", encoder_audio="flac")
        process = QProcess(self)
        self.compound_job = process
        self.compound_context = {"ids": source_ids, "first": first, "duration": duration,
                                 "layer": min(c.layer for c in sources), "output": output}
        self.timeline.setEnabled(False)
        self.btn_export.setEnabled(False)
        process.setProcessChannelMode(QProcess.MergedChannels)
        process.finished.connect(lambda code, _status, job=process: self.compound_clip_done(code, job))
        process.errorOccurred.connect(lambda _error, job=process: self.compound_clip_failed_to_start(job))
        self.statusBar().showMessage("Rendering selected clips into one compound clip…")
        process.start(self.ffmpeg, args)

    def compound_clip_failed_to_start(self, job):
        if self.compound_job is job and job.state() == QProcess.NotRunning:
            self.compound_clip_done(-1, job)

    def compound_clip_done(self, code, job):
        if self.compound_job is not job:
            return
        context = self.compound_context or {}
        self.compound_job = None
        self.compound_context = None
        job.deleteLater()
        self.timeline.setEnabled(True)
        self.btn_export.setEnabled(True)
        self.statusBar().clearMessage()
        output = context.get("output", "")
        if code != 0 or not os.path.isfile(output) or os.path.getsize(output) <= 0:
            self.show_toast("Could not create the compound clip", False)
            return
        try:
            self.add_media(output)
        except Exception as ex:
            self.show_toast("Could not import the compound clip", False)
            QMessageBox.warning(self, "Compound clip", str(ex))
            return
        media = next((m for m in self.p.media.values() if m.path == output), None)
        if media is None:
            self.show_toast("Could not import the compound clip", False)
            return
        ids, start, duration, layer = (context["ids"], context["first"],
                                       context["duration"], context["layer"])
        # Detach any remaining transition partner before removing selected clips.
        for clip in self.p.clips:
            if clip.id in ids:
                continue
            if clip.transition_next in ids:
                clip.transition_next = 0
            if clip.transition_prev in ids:
                clip.transition_prev = 0
            if not clip.transition_next and not clip.transition_prev:
                clip.transition_kind, clip.transition_dur = "", 0.0
        self.p.clips = [clip for clip in self.p.clips
                        if clip.id not in ids and not
                        (clip.media.kind == "transition" and
                         (clip.transition_prev in ids or clip.transition_next in ids))]
        layer = min(max(0, layer), self.p.nlayers - 1)
        if self.p.overlaps(layer, start, duration) and not self.p.insert_layer(layer):
            layer = self.p.nlayers - 1
        compound = Clip(self.p.new_id(), media, layer, start, 0.0, duration)
        self.p.clips.append(compound)
        self.after_edit(select=compound.id)
        self.show_toast("Compound clip created", True)

    def build_clip_menu(self, cid, row, t):
        menu = QMenu(self)
        selected = [self.p.get(k) for k in self.multi_sel]
        selected = [clip for clip in selected if clip and clip.media.kind != "transition"]
        if len(selected) > 1:
            action = menu.addAction("Create compound clip")
            action.triggered.connect(lambda: self.create_compound_clip([clip.id for clip in selected]))
            menu.addSeparator()
        if cid >= 0:
            c = self.p.get(cid)
            if c and c.media.kind == "transition":
                menu.addAction("Delete transition").triggered.connect(self.delete_clip)
                return menu
            menu.addAction("Copy").triggered.connect(lambda: self.copy_clip(cid))
            menu.addAction("Duplicate").triggered.connect(lambda: self.duplicate_clip(cid))
            if c and c.media.kind == "video":
                menu.addAction("Export audio as MP3…").triggered.connect(
                    lambda _=False, clip_id=cid: self.export_clip_audio_mp3(clip_id))
            paste = menu.addAction("Paste")
        else:
            paste = menu.addAction("Paste here")
        paste.triggered.connect(lambda: self.paste_clip(row, t))
        paste.setEnabled(self.clipboard is not None)
        return menu

    def on_timeline_context(self, cid, row, t, gpos):
        self.build_clip_menu(cid, row, t).exec(gpos)

    def export_clip_audio_mp3(self, cid):
        c = self.p.get(cid)
        if not c or c.media.kind != "video":
            return
        if not c.media.has_audio:
            QMessageBox.information(self, "Export audio", "This video clip does not contain an audio stream.")
            return
        if not self.ffmpeg:
            QMessageBox.critical(self, "Export audio", "Put ffmpeg.exe next to this program or install ffmpeg.")
            return
        source = (c.media.noise_reduced_path if c.noise_reduction and
                  valid_processed_audio(c.media.noise_reduced_path) else c.media.path)
        base = os.path.splitext(c.media.name)[0] or "audio"
        out, _ = QFileDialog.getSaveFileName(self, "Export clip audio as MP3", base + ".mp3",
                                             "MP3 audio (*.mp3)")
        if not out:
            return
        if os.path.splitext(out)[1].lower() != ".mp3":
            out = os.path.splitext(out)[0] + ".mp3"
        if os.path.abspath(out) == os.path.abspath(source):
            QMessageBox.warning(self, "Export audio", "Choose a different file name than the source video.")
            return
        graph = []
        if c.speed_keyframes or c.pitch_keyframes:
            append_speed_ramp_audio(graph, "0:a", "mp3audio", c, f"mp3{c.id}_", c.in_pt)
        else:
            filters = [f"atrim=start={c.in_pt:.6f}:duration={clip_source_duration(c):.6f}",
                       "asetpts=PTS-STARTPTS"]
            if c.volume_keyframes:
                filters += audio_fx_filters(c.speed, c.pitch, 1.0)
                filters.append(f"volume='max(0,min(3,{volume_keyframe_expr(c)}))':eval=frame")
                if clip_max_volume(c) > 1.0:
                    filters.append(LIMITER)
            else:
                filters += audio_fx_filters(c.speed, c.pitch, c.volume)
            filters += audio_effect_filters(getattr(c, "audio_effect", "none"))
            if c.audio_effect != "none":
                filters.append(f"atrim=duration={c.dur:.6f}")
            graph.append("[0:a]" + ",".join(filters) + "[mp3audio]")
        args = ["-y", "-hide_banner", "-v", "error", "-i", source,
                "-filter_complex", ";".join(graph), "-map", "[mp3audio]", "-vn",
                "-codec:a", "libmp3lame", "-q:a", "2", out]
        job = QProcess(self)
        job.setProcessChannelMode(QProcess.MergedChannels)
        self.mp3_jobs[job] = out
        self.jobs.add(job)
        job.finished.connect(lambda code, _status, process=job: self.mp3_export_done(process, code))
        job.errorOccurred.connect(lambda _error, process=job: self.mp3_export_done(process, -1))
        self.statusBar().showMessage("Exporting clip audio as MP3…")
        job.start(self.ffmpeg, args)

    def mp3_export_done(self, job, code):
        if job not in self.mp3_jobs:
            return
        out = self.mp3_jobs.pop(job, "")
        self.jobs.discard(job)
        log = bytes(job.readAll()).decode(errors="replace")
        job.deleteLater()
        if not self.mp3_jobs:
            self.statusBar().clearMessage()
        if code == 0 and out and os.path.isfile(out) and os.path.getsize(out) > 0:
            self.show_toast("Audio exported as MP3", True)
        else:
            QMessageBox.warning(self, "Export audio", log[-1200:] or "Could not export the MP3 audio.")

    def on_timeline_changed(self):
        drag = self.timeline.drag
        if drag and drag.get("mode") == "keyframe":
            c = self.p.get(drag["clip"].id)
            if c is not None and any(group == "speed" for group, _prop, _index in drag["refs"]):
                source_duration = drag["speed_source_duration"]
                c.speed_source_duration = source_duration
                c.dur = max(0.001, clip_output_duration(c, source_duration))
                # Keep moved speed keys inside the clip if a faster ramp shortens it.
                for _ in range(3):
                    clamped = False
                    last_frame = max(0.0, math.floor(c.dur * FPS + 1e-8) / FPS)
                    for group, _prop, index in drag["refs"]:
                        if group == "speed" and index < len(c.speed_keyframes):
                            if c.speed_keyframes[index][0] > c.dur + 1e-8:
                                c.speed_keyframes[index][0] = last_frame
                                clamped = True
                    if not clamped:
                        break
                    c.dur = max(0.001, clip_output_duration(c, source_duration))
                base_end = drag["start"] + drag["dur"]
                later = []
                for cid, start in drag["ripple_later"]:
                    item = self.p.get(cid)
                    if item is not None:
                        item.start = start
                        later.append((item, start))
                delta = c.dur - drag["dur"]
                new_end = drag["start"] + c.dur
                if delta > 1e-6 and any(start < new_end - 1e-6 and item.end > base_end + 1e-6
                                        for item, start in later):
                    for item, start in later:
                        item.start = start + delta
            self.after_edit(key=self.timeline.drag_key)
            if c is not None and self.fx_needed(c):
                self.schedule_fx(c.id)
            return
        self.after_edit(key=self.timeline.drag_key)

    def unlink_transitions(self, c):
        if c.media.kind == "transition":
            outgoing, incoming = self.p.get(c.transition_prev), self.p.get(c.transition_next)
            partners = (outgoing, incoming)
            if outgoing and incoming and outgoing.transition_next == incoming.id:
                incoming.start = outgoing.end
            for partner in partners:
                if partner:
                    if partner.transition_next in (c.transition_prev, c.transition_next):
                        partner.transition_next = 0
                    if partner.transition_prev in (c.transition_prev, c.transition_next):
                        partner.transition_prev = 0
                    if not partner.transition_next and not partner.transition_prev:
                        partner.transition_kind = ""
                        partner.transition_dur = 0.0
            c.transition_next = c.transition_prev = 0
            c.transition_kind = ""
            c.transition_dur = 0.0
            return
        if c.transition_next:
            incoming = self.p.get(c.transition_next)
            if incoming:
                incoming.start = c.end
        elif c.transition_prev:
            outgoing = self.p.get(c.transition_prev)
            if outgoing:
                c.start = outgoing.end
        for partner_id in (c.transition_next, c.transition_prev):
            partner = self.p.get(partner_id)
            if partner:
                if partner.transition_next == c.id:
                    partner.transition_next = 0
                if partner.transition_prev == c.id:
                    partner.transition_prev = 0
                if not partner.transition_next and not partner.transition_prev:
                    partner.transition_kind = ""
                    partner.transition_dur = 0.0
        c.transition_next = c.transition_prev = 0
        c.transition_kind = ""
        c.transition_dur = 0.0
        for marker in [m for m in self.p.clips if m.media.kind == "transition"
                       and c.id in (m.transition_prev, m.transition_next)]:
            self.p.clips.remove(marker)

    def split_clip(self):
        c, t = self.selected_clip(), self.t
        if not c or c.media.kind == "transition" or not (c.start + 0.1 < t < c.end - 0.1):
            return
        if c.transition_next or c.transition_prev:
            self.unlink_transitions(c)
        split_offset, right_dur = t - c.start, c.end - t
        original_tracks = json.loads(json.dumps(c.transform_keyframes))
        original_speed_keys = json.loads(json.dumps(c.speed_keyframes))
        original_volume_keys = json.loads(json.dumps(c.volume_keyframes))
        original_pitch_keys = json.loads(json.dumps(c.pitch_keyframes))
        original_edit_keys = (json.loads(json.dumps(c.adjustment_keyframes)),
                              json.loads(json.dumps(c.light_curve_keyframes)),
                              json.loads(json.dumps(c.custom_color_keyframes)))
        original_mask_keys = json.loads(json.dumps(c.mask_keyframes))
        original_source_duration = clip_source_duration(c)
        source_offset = (clip_source_at_output(c, split_offset)
                         if c.media.kind in ("video", "audio") else 0.0)
        d = self.clone_clip(c, start=t, dur=c.end - t,
                            in_pt=0.0 if c.media.kind in ("image", "text") else c.in_pt + source_offset)
        c.dur = split_offset
        c.transform_keyframes = sliced_transform_keyframes(original_tracks, 0.0, split_offset)
        d.transform_keyframes = sliced_transform_keyframes(original_tracks, split_offset, right_dur)
        c.mask_keyframes = sliced_mask_keyframes(original_mask_keys, 0.0, split_offset)
        d.mask_keyframes = sliced_mask_keyframes(original_mask_keys, split_offset, right_dur)
        if original_speed_keys:
            c.speed_source_duration = source_offset
            c.speed_keyframes = sliced_speed_keyframes(original_speed_keys, 0.0, split_offset)
            d.speed_source_duration = original_source_duration - source_offset
            d.speed_keyframes = sliced_speed_keyframes(
                original_speed_keys, split_offset, right_dur)
        else:
            c.speed_source_duration = d.speed_source_duration = 0.0
            c.speed_keyframes = d.speed_keyframes = []
        c.volume_keyframes = sliced_audio_keyframes(original_volume_keys, 0.0, split_offset,
                                                    c.volume, "volume")
        d.volume_keyframes = sliced_audio_keyframes(original_volume_keys, split_offset, right_dur,
                                                    c.volume, "volume")
        c.pitch_keyframes = sliced_audio_keyframes(original_pitch_keys, 0.0, split_offset,
                                                   c.pitch, "pitch")
        d.pitch_keyframes = sliced_audio_keyframes(original_pitch_keys, split_offset, right_dur,
                                                   c.pitch, "pitch")
        edit_source = dataclasses.replace(c, adjustment_keyframes=original_edit_keys[0],
                                          light_curve_keyframes=original_edit_keys[1],
                                          custom_color_keyframes=original_edit_keys[2])
        c.adjustment_keyframes, c.light_curve_keyframes, c.custom_color_keyframes = \
            sliced_edit_keyframes(edit_source, 0.0, split_offset)
        d.adjustment_keyframes, d.light_curve_keyframes, d.custom_color_keyframes = \
            sliced_edit_keyframes(edit_source, split_offset, right_dur)
        self.p.clips.append(d)
        self.after_edit(select=d.id)

    def custom_split_clip(self):
        c = self.selected_clip()
        if c is None or c.media.kind == "transition":
            QMessageBox.information(self, "Custom split", "Select one media clip in the timeline first.")
            return
        dialog = CustomSplitDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        interval = float(dialog.unit.currentData())
        count = max(1, math.ceil(c.dur / interval - 1e-10))
        if count > 5000:
            QMessageBox.warning(self, "Too many segments",
                                "That unit would create more than 5,000 clips. Choose seconds or minutes instead.")
            return
        if c.transition_next or c.transition_prev:
            self.unlink_transitions(c)
        original = dataclasses.replace(c)
        original.transform_keyframes = json.loads(json.dumps(c.transform_keyframes))
        original.speed_keyframes = json.loads(json.dumps(c.speed_keyframes))
        original.volume_keyframes = json.loads(json.dumps(c.volume_keyframes))
        original.pitch_keyframes = json.loads(json.dumps(c.pitch_keyframes))
        original.adjustment_keyframes = json.loads(json.dumps(c.adjustment_keyframes))
        original.light_curve_keyframes = json.loads(json.dumps(c.light_curve_keyframes))
        original.custom_color_keyframes = json.loads(json.dumps(c.custom_color_keyframes))
        pieces = []
        elapsed = 0.0
        for index in range(count):
            duration = min(interval, max(0.0, original.dur - elapsed))
            if duration <= 1e-8:
                break
            source_offset = (clip_source_at_output(original, elapsed)
                             if original.media.kind in ("video", "audio") else 0.0)
            source_end = (clip_source_at_output(original, elapsed + duration)
                          if original.media.kind in ("video", "audio") else 0.0)
            piece_source_duration = max(0.0, source_end - source_offset)
            source_in = original.in_pt + source_offset if original.media.kind in ("video", "audio") else 0.0
            if index == 0:
                piece = c
                piece.start, piece.dur, piece.in_pt = original.start + elapsed, duration, source_in
            else:
                piece = self.clone_clip(original, start=original.start + elapsed,
                                        dur=duration, in_pt=source_in)
                self.p.clips.append(piece)
            piece.transform_keyframes = sliced_transform_keyframes(
                original.transform_keyframes, elapsed, duration)
            piece.mask_keyframes = sliced_mask_keyframes(
                original.mask_keyframes, elapsed, duration)
            if original.speed_keyframes:
                piece.speed_source_duration = piece_source_duration
                piece.speed_keyframes = sliced_speed_keyframes(
                    original.speed_keyframes, elapsed, duration)
            else:
                piece.speed_source_duration = 0.0
                piece.speed_keyframes = []
            piece.volume_keyframes = sliced_audio_keyframes(
                original.volume_keyframes, elapsed, duration, original.volume, "volume")
            piece.pitch_keyframes = sliced_audio_keyframes(
                original.pitch_keyframes, elapsed, duration, original.pitch, "pitch")
            piece.adjustment_keyframes, piece.light_curve_keyframes, piece.custom_color_keyframes = \
                sliced_edit_keyframes(original, elapsed, duration)
            pieces.append(piece)
            elapsed += duration
        if pieces:
            self.after_edit(select=pieces[-1].id)

    def delete_clip(self):
        selected_ids = {cid for cid in self.multi_sel if self.p.get(cid) is not None}
        if not selected_ids and self.sel >= 0 and self.p.get(self.sel) is not None:
            selected_ids.add(self.sel)
        if not selected_ids:
            return
        doomed = [self.p.get(cid) for cid in selected_ids]
        doomed = [clip for clip in doomed if clip is not None]
        for clip in doomed:
            self.unlink_transitions(clip)
        doomed_ids = {clip.id for clip in doomed}
        self.p.clips = [clip for clip in self.p.clips if clip.id not in doomed_ids]
        self.sel = -1
        self.multi_sel.difference_update(doomed_ids)
        self.after_edit()

    def add_layer(self):
        if self.p.nlayers < MAX_LAYERS:
            self.p.nlayers += 1
            self.after_edit()

    def del_layer(self):
        n = self.p.nlayers
        if n > 1 and not any(c.layer == n - 1 for c in self.p.clips):
            self.p.nlayers -= 1
            self.after_edit()

    def after_edit(self, select=None, key=None):
        self.mark_dirty()
        live = {c.id for c in self.p.clips}
        for cid in [k for k in self.views if k not in live]:
            self.views.pop(cid).destroy(self)
        if select is not None:
            self.sel = select
            self.multi_sel = {select}
        else:
            self.multi_sel.intersection_update(live)
        if len(self.multi_sel) > 1:
            self.sel = -1
        elif len(self.multi_sel) == 1:
            self.sel = next(iter(self.multi_sel))
        elif self.sel not in live:
            self.sel = -1
        self.timeline.selected_ids = set(self.multi_sel)
        self.timeline.sel = self.sel
        self.timeline.refresh_size()
        self.layout_all()
        self.update_panel()
        self.sync()
        self.update_time()
        self.view.viewport().update()
        self.record(key)

    def select(self, cid):
        if cid == self.sel and len(self.multi_sel) <= 1:
            return
        old = self.sel
        self.sel = cid
        self.multi_sel = {cid} if cid >= 0 else set()
        self.timeline.selected_ids = set(self.multi_sel)
        self.timeline.sel = cid
        self.timeline.refresh_size()
        self.timeline.update()
        self.update_panel()
        if self.view.mode == "crop":
            for k in (old, cid):
                c = self.p.get(k)
                if c:
                    self.layout_clip(c)
        self.view.viewport().update()

    def select_multiple(self, ids):
        ids = {int(cid) for cid in ids if self.p.get(int(cid)) is not None}
        if len(ids) <= 1:
            self.select(next(iter(ids)) if ids else -1)
            return
        self.multi_sel = ids
        self.sel = -1
        self.timeline.selected_ids = set(ids)
        self.timeline.sel = -1
        self.timeline.refresh_size()
        self.timeline.update()
        self.update_panel()
        self.view.viewport().update()

    # ----- scene layout
    def view_for(self, c):
        if c.id not in self.views:
            self.views[c.id] = ClipView(self, c)
            if self.fx_needed(c):
                self.schedule_fx(c.id)
        return self.views[c.id]

    def layout_all(self):
        for c in self.p.clips:
            self.layout_clip(c)
            self.apply_color(c)

    def layout_clip(self, c):
        v, m = self.view_for(c), c.media
        if m.kind in ("audio", "filter", "effect", "transition"):
            return
        if m.kind == "brush" and v.content.pixmap().size() != QSize(m.w, m.h):
            v.content.setPixmap(QPixmap.fromImage(render_brush_image(c.brush, m.w, m.h)))
        transform = c.transform_at(max(0.0, self.t - c.start))
        s = self.p.fit(c, transform["scale"])
        crop_mode = self.view.mode == "crop" and c.id == self.sel
        region = (0, 0, m.w, m.h) if crop_mode else (c.crop or (0, 0, m.w, m.h))
        v.container.setRect(*region)
        v.container.setScale(s)
        v.container.setPos(self.p.cw / 2 + transform["x"] - s * m.w / 2,
                           self.p.ch / 2 + transform["y"] - s * m.h / 2)
        v.container.setZValue(self.p.nlayers - c.layer)

    def pick(self, pt):
        """Topmost visible clip under a scene point."""
        selected = self.p.get(self.sel)
        if selected and selected.media.kind == "custom":
            view = self.views.get(selected.id)
            if view and view.container.mapRectToScene(
                    view.container.rect()).intersected(self.scene.sceneRect()).contains(pt):
                return selected.id
        for c in sorted(self.p.clips, key=lambda c: c.layer):
            v = self.views.get(c.id)
            if v and c.media.kind not in ("audio", "filter", "effect", "custom") and c.start <= self.t < c.end:
                if (v.container.mapRectToScene(v.container.rect())
                        .intersected(self.scene.sceneRect()).contains(pt)):
                    return c.id
        return None

    def snap_position(self, c, x, y):
        """Snap a dragged clip to the canvas edges / middle and to other clips. Returns x, y, guides."""
        if not self.snap_on:
            return x, y, []
        th = 8 / max(self.view.transform().m11(), 0.01)
        cw, ch = self.p.cw, self.p.ch
        tx, ty = [0, cw / 2, cw], [0, ch / 2, ch]
        for o in self.p.clips:
            if o is not c and o.media.kind not in ("audio", "filter", "effect") and o.start <= self.t < o.end:
                current = o.transform_at(max(0.0, self.t - o.start))
                r = self.p.clip_rect(o, current["x"], current["y"], current["scale"])
                tx += [r.left(), r.center().x(), r.right()]
                ty += [r.top(), r.center().y(), r.bottom()]
        current = c.transform_at(max(0.0, self.t - c.start))
        r = self.p.clip_rect(c, x, y, current["scale"])
        guides, out = [], []
        for feats, targets, kind in (([r.left(), r.center().x(), r.right()], tx, "v"),
                                     ([r.top(), r.center().y(), r.bottom()], ty, "h")):
            best = min(((g - f, g) for f in feats for g in targets), key=lambda d: abs(d[0]))
            if abs(best[0]) <= th:
                out.append(best[0])
                guides.append((kind, best[1]))
            else:
                out.append(0.0)
        return x + out[0], y + out[1], guides

    def move_selected(self, x, y):
        c = self.selected_clip()
        if c:
            x, y, self.view.guides = self.snap_position(c, x, y)
            self.set_transform_value(c, "x", x)
            self.set_transform_value(c, "y", y)
            self.mark_dirty()
            self.layout_clip(c)
            self.sync_pos_widgets(c)
            self.update_transform_keyframe_buttons(c)
            self.view.viewport().update()
            self.record(f"pos:{c.id}")

    def nudge(self, dx, dy):
        c = self.selected_clip()
        if c:
            current = c.transform_at(max(0.0, self.t - c.start))
            self.set_transform_value(c, "x", current["x"] + dx)
            self.set_transform_value(c, "y", current["y"] + dy)
            self.mark_dirty()
            self.layout_clip(c)
            self.sync_pos_widgets(c)
            self.update_transform_keyframe_buttons(c)
            self.view.viewport().update()
            self.record(f"pos:{c.id}")

    def set_crop(self, c, crop):
        c.crop = None if crop == (0, 0, c.media.w, c.media.h) else crop
        self.mark_dirty()
        self.record(f"crop:{c.id}")
        self.layout_clip(c)
        self.view.viewport().update()

    def reset_crop(self):
        c = self.selected_clip()
        if c:
            self.set_crop(c, (0, 0, c.media.w, c.media.h))

    def reset_transform_prop(self, prop):
        c = self.selected_clip()
        if not c or prop not in TRANSFORM_PROPERTIES:
            return
        setattr(c, prop, 1.0 if prop == "scale" else 0.0)
        c.transform_keyframes.pop(prop, None)
        self.mark_dirty()
        self.layout_clip(c)
        self.sync_transform_widgets(c)
        self.timeline.update()
        self.view.viewport().update()
        self.record(f"reset-{prop}:{c.id}")

    def reset_transform(self):
        c = self.selected_clip()
        if not c:
            return
        c.scale, c.x, c.y = 1.0, 0.0, 0.0
        c.crop = None
        c.transform_keyframes.clear()
        self.mark_dirty()
        self.layout_clip(c)
        self.sync_transform_widgets(c)
        self.timeline.update()
        self.view.viewport().update()
        self.record(f"reset-transform:{c.id}")

    def set_mode(self, mode):
        self.view.mode = mode
        self.btn_move.setChecked(mode == "move")
        self.btn_crop.setChecked(mode == "crop")
        self.layout_all()
        self.view.viewport().update()

    # ----- clip options panel
    def update_panel(self):
        self.noise_reduce_spinner.hide()
        self.btn_crop.setVisible(True)
        self.btn_reset_crop.setVisible(True)
        c = self.selected_clip()
        self.sync_mask_widgets(c)
        self.sync_audio_effect_widgets(c)
        if c and c.filt == "color_isolation":
            self.filter_hue_combo.blockSignals(True)
            hue_index = self.filter_hue_combo.findData(int(c.filt_hue) % 360)
            self.filter_hue_combo.setCurrentIndex(max(0, hue_index))
            self.filter_hue_combo.blockSignals(False)
        # Keep the stack and its scrollbars active even without a selected clip.
        # Disable editing controls individually so a short inspector can still scroll.
        self.prop_box.setEnabled(True)
        self.tabs.setEnabled(len(self.multi_sel) < 2)
        self.more_tabs.setEnabled(len(self.multi_sel) < 2)
        self.more_inspector_btn.setEnabled(len(self.multi_sel) < 2)
        property_controls = (self.scale_sl, self.scale_spin, self.x_sl, self.x_spin, self.y_sl, self.y_spin,
                             self.btn_center, self.btn_move, self.btn_crop, self.btn_reset_crop,
                             self.btn_reset_transform, self.btn_reset_scale, self.btn_reset_x, self.btn_reset_y,
                             self.transform_keyframe_btn, *self.keyframe_buttons.values(), self.speed_sl,
                             self.speed_spin,
                             self.speed_keyframe_btn, self.speed_reset_btn,
                             self.vol_sl, self.volume_keyframe_btn, self.volume_reset_btn,
                             self.btn_mute, self.pitch_sl, self.pitch_keyframe_btn, self.pitch_reset_btn,
                             self.noise_reduce_chk,
                             self.adjust_color_combo, self.adjust_color_btn, self.sample_color_btn,
                              *self.mask_buttons.values(), *self.mask_sliders.values(), *self.mask_spins.values(),
                              *self.mask_keyframe_buttons.values(),
                             self.mask_invert_chk, self.mask_reset_btn, self.mask_clear_brush_btn,
                             *self.audio_effect_buttons.values(),
                             self.color_keyframe_btn, self.curve_keyframe_btn,
                             *self.adj_keyframe_buttons.values(),
                             self.color_strength_sl, self.color_strength_spin,
                             self.btn_reset_color, self.btn_reset_light, self.btn_reset_adjust,
                             self.curve_widget, self.btn_reset_curve,
                             self.filt_sl, self.filt_spin,
                             self.effect_sl, self.effect_spin, self.text_edit,
                             self.font_box, self.font_px, self.btn_color, self.btn_bold, self.btn_italic,
                             self.chk_aa, *self.adj_sl.values(), *self.adj_spin.values())
        if len(self.multi_sel) > 1:
            self.sel_lbl.setText(f"{len(self.multi_sel)} clips selected — move or trim them together in the timeline")
            self.text_box.setVisible(False)
            self.noise_reduce_spinner.hide()
            for w in property_controls:
                w.setEnabled(False)
            self.update_transform_keyframe_buttons(None)
            self.update_audio_keyframe_buttons(None)
            self.update_adjustment_keyframe_buttons(None)
            return
        if not c:
            self.sel_lbl.setText("Click a clip in the timeline or preview")
            self.text_box.setVisible(False)
            self.noise_reduce_spinner.hide()
            for w in property_controls:
                w.setEnabled(False)
            self.update_transform_keyframe_buttons(None)
            self.update_audio_keyframe_buttons(None)
            self.update_adjustment_keyframe_buttons(None)
            return
        m = c.media
        if m.kind in ("filter", "effect"):
            for w in property_controls:
                w.setEnabled(False)
            self.update_transform_keyframe_buttons(None)
            self.update_audio_keyframe_buttons(None)
            self.update_adjustment_keyframe_buttons(None)
            self.text_box.setVisible(False)
            self.sel_lbl.setText(f"{m.name}  -  timeline layer, {fmt_t(c.dur)}")
            if m.kind == "filter":
                self.filt_sl.setEnabled(True)
                self.filt_spin.setEnabled(True)
                self.set_quiet(self.filt_sl, c.filt_amt)
                self.set_quiet(self.filt_spin, c.filt_amt)
            else:
                self.effect_sl.setEnabled(True)
                self.effect_spin.setEnabled(True)
                self.set_quiet(self.effect_sl, c.filt_amt)
                self.set_quiet(self.effect_spin, c.filt_amt)
            return
        is_text = m.kind == "text"
        visual, croppable = m.kind not in ("audio", "transition"), m.kind in ("video", "image", "custom")
        if not croppable and self.view.mode == "crop":
            self.set_mode("move")
        speedable = m.kind in ("video", "audio")
        audible = speedable and m.has_audio
        self.sel_lbl.setText(f"{m.name}  -  {m.kind}, {fmt_t(c.dur)}")
        self.text_box.setVisible(is_text)
        transform_allowed = visual and c.start <= self.t < c.end
        for w in (self.scale_sl, self.scale_spin, self.x_sl, self.x_spin, self.y_sl, self.y_spin,
                  self.btn_center, self.btn_move, self.transform_keyframe_btn,
                  *self.keyframe_buttons.values()):
            w.setEnabled(transform_allowed)
        for w in (self.btn_reset_transform, self.btn_reset_scale, self.btn_reset_x, self.btn_reset_y):
            w.setEnabled(visual)
        for w in (self.btn_crop, self.btn_reset_crop):
            w.setVisible(croppable)
            w.setEnabled(croppable)
        speed_edit_allowed = speedable and c.start <= self.t < c.end
        for w in (self.speed_sl, self.speed_spin, self.speed_keyframe_btn, self.speed_reset_btn):
            w.setEnabled(speed_edit_allowed)
        self.filt_sl.setEnabled(False)
        self.filt_spin.setEnabled(False)
        self.effect_sl.setEnabled(False)
        self.effect_spin.setEnabled(False)
        if m.kind == "custom":
            self.filt_sl.setEnabled(True)
            self.filt_spin.setEnabled(True)
            self.effect_sl.setEnabled(True)
            self.effect_spin.setEnabled(True)
            self.set_quiet(self.filt_sl, c.filt_amt)
            self.set_quiet(self.filt_spin, c.filt_amt)
            self.set_quiet(self.effect_sl, c.filt_amt)
            self.set_quiet(self.effect_spin, c.filt_amt)
        for w in ([self.btn_reset_light, self.btn_reset_color, self.color_strength_sl,
                   self.color_strength_spin, self.btn_reset_adjust] +
                  list(self.adj_sl.values()) + list(self.adj_spin.values())):
            w.setEnabled(visual)
        for w in (*self.adj_keyframe_buttons.values(), self.color_keyframe_btn,
                  self.curve_keyframe_btn):
            w.setEnabled(visual and c.start <= self.t < c.end)
        self.curve_widget.setEnabled(visual)
        self.btn_reset_curve.setEnabled(visual)
        self.adjust_color_combo.setEnabled(visual)
        self.adjust_color_btn.setEnabled(visual)
        self.sample_color_btn.setEnabled(visual)
        for w in (self.vol_sl, self.btn_mute, self.pitch_sl,
                  self.volume_reset_btn, self.pitch_reset_btn):
            w.setEnabled(audible)
        noise_busy = m.id in self.noise_jobs
        self.noise_reduce_spinner.setVisible(noise_busy)
        self.noise_reduce_chk.setEnabled(audible and not noise_busy)
        self.noise_reduce_chk.blockSignals(True)
        self.noise_reduce_chk.setChecked(bool(c.noise_reduction))
        self.noise_reduce_chk.blockSignals(False)
        self.sync_speed_widgets(c)
        current_transform = c.transform_at(max(0.0, self.t - c.start))
        for w, val in ((self.scale_sl, round(current_transform["scale"] * 100)),
                       (self.scale_spin, round(current_transform["scale"] * 100))):
            self.set_quiet(w, val)
        self.sync_pos_widgets(c)
        self.update_transform_keyframe_buttons(c)
        self.sync_color_widgets(c)
        self.sync_audio_widgets(c)
        self.btn_mute.blockSignals(True)
        self.btn_mute.setChecked(c.muted)
        self.btn_mute.blockSignals(False)
        self.refresh_mute_button(c.muted)
        if is_text:
            for w in (self.text_edit, self.font_box, self.font_px, self.btn_color,
                      self.btn_bold, self.btn_italic, self.chk_aa):
                w.setEnabled(True)
            if self.text_edit.toPlainText() != c.text:
                self.set_quiet(self.text_edit, c.text)
            self.font_box.blockSignals(True)
            self.font_box.setCurrentFont(QFont(c.font) if c.font else QFont())
            self.font_box.blockSignals(False)
            self.set_quiet(self.font_px, c.font_px)
            for b, on in ((self.btn_bold, c.bold), (self.btn_italic, c.italic), (self.chk_aa, c.aa)):
                b.blockSignals(True)
                b.setChecked(on)
                b.blockSignals(False)
            self.update_color_button(c)

    # ----- filters and adjustments
    def refresh_filter_previews(self):
        hue = int(self.filter_hue_combo.currentData() or 0)
        for key, button in self.filter_btns.items():
            image = _filter_preview_image(self.filter_preview_source, key, hue)
            button.setIcon(QIcon(QPixmap.fromImage(image)) if not image.isNull() else QIcon())

    def select_main_inspector(self, index):
        if index < 0:
            return
        self.last_main_inspector = index
        self.more_tabs.blockSignals(True)
        self.more_tabs.setCurrentIndex(-1)
        self.more_tabs.blockSignals(False)
        self.inspector_tabs_stack.setCurrentIndex(0)
        self.stack.setCurrentIndex(index)
        self.more_inspector_btn.setText("›")
        self.more_inspector_btn.setAccessibleName("Show additional inspector options")
        self.more_inspector_btn.setToolTip("Show Masking, Animation, and Graphs")
        self.sync_mask_widgets(self.selected_clip())

    def select_extra_inspector(self, index):
        if index < 0:
            return
        self.inspector_tabs_stack.setCurrentIndex(1)
        self.more_inspector_btn.setText("‹")
        self.more_inspector_btn.setAccessibleName("Return to main inspector options")
        self.more_inspector_btn.setToolTip("Return to Video, Audio, Edit, and Audio Effects")
        self.stack.setCurrentIndex(4 + index)
        self.sync_mask_widgets(self.selected_clip())

    @staticmethod
    def maskable_clip(clip):
        return bool(clip and clip.media.kind not in
                    ("audio", "filter", "effect", "custom", "transition"))

    def sync_mask_widgets(self, clip):
        allowed = self.maskable_clip(clip) and len(self.multi_sel) <= 1
        in_clip = bool(clip and clip.start <= self.t < clip.end)
        local_time = max(0.0, self.t - clip.start) if in_clip else None
        kind = getattr(clip, "mask_type", "") if allowed else ""
        if self.mask_size_label is not None:
            self.mask_size_label.setText({"brush": "Brush width", "vertical": "Line position"}.get(
                kind, "Mask size"))
        for kind, button in self.mask_buttons.items():
            button.blockSignals(True)
            button.setChecked(bool(allowed and getattr(clip, "mask_type", "") == kind))
            button.setEnabled(allowed)
            button.blockSignals(False)
        values = {prop: round(mask_value_at(clip, prop, local_time)
                              if clip and local_time is not None
                              else getattr(clip, f"mask_{prop}", 70.0 if prop == "size" else 0.0))
                  for prop in MASK_KEYFRAME_LIMITS}
        values["x"] = round(values["x"] * 100)
        values["y"] = round(values["y"] * 100)
        for prop, value in values.items():
            self.set_quiet(self.mask_sliders[prop], value)
            self.set_quiet(self.mask_spins[prop], value)
            keyed = bool(clip and clip.mask_keyframes.get(prop))
            enabled = (allowed and (not keyed or in_clip)
                       and not (prop == "size" and getattr(clip, "mask_type", "") == "vertical"))
            self.mask_sliders[prop].setEnabled(enabled)
            self.mask_spins[prop].setEnabled(enabled)
            key_button = self.mask_keyframe_buttons[prop]
            points = clip.mask_keyframes.get(prop, []) if clip else []
            tolerance = 0.5 / FPS + 1e-8
            active_key = bool(in_clip and any(abs(point[0] - local_time) <= tolerance for point in points))
            key_button.setIcon(self.keyframe_icons[active_key])
            key_button.setToolTip(
                f"{'Remove' if active_key else 'Add'} mask {prop.replace('_', ' ')} keyframe at the playhead")
            key_button.setEnabled(allowed and in_clip and bool(getattr(clip, "mask_type", "")))
        self.mask_invert_chk.blockSignals(True)
        self.mask_invert_chk.setChecked(bool(allowed and clip.mask_invert))
        self.mask_invert_chk.setEnabled(allowed)
        self.mask_invert_chk.blockSignals(False)
        self.mask_reset_btn.setEnabled(allowed)
        self.mask_clear_brush_btn.setEnabled(allowed and getattr(clip, "mask_type", "") == "brush")
        page_active = self.stack.currentIndex() == 4
        active = bool(page_active and allowed and getattr(clip, "mask_type", "")
                      and in_clip)
        self.mask_edit_mode = active
        if (not self.adjust_eyedropper and self.view.viewport().underMouse()
                and (active or self.brush_mode)):
            set_temporary_cursor("crosshair")
        elif not self.adjust_eyedropper and TEMPORARY_CURSOR_STYLE == "crosshair":
            set_temporary_cursor(None)
        self.view.viewport().update()

    def _apply_mask_update(self, clip, label, record=True):
        if clip is None:
            return
        self.mark_dirty()
        view = self.views.get(clip.id)
        if view:
            view.color_key = None
        self.apply_color(clip)
        self.view.viewport().update()
        if record:
            self.record(f"{label}:{clip.id}")

    def set_mask_type(self, kind):
        clip = self.selected_clip()
        if not self.maskable_clip(clip):
            return
        clip.mask_type = kind if kind in {"square", "circle", "vertical", "brush"} else ""
        if clip.mask_type == "brush" and clip.mask_size == 70.0:
            clip.mask_size = 10.0
        elif clip.mask_type in {"square", "circle"} and clip.mask_size == 10.0:
            clip.mask_size = 70.0
        if not clip.mask_type:
            clip.mask_brush.clear()
        self._apply_mask_update(clip, f"mask-type-{clip.mask_type or 'none'}")
        self.sync_mask_widgets(clip)

    def on_mask_control(self, prop, value):
        clip = self.selected_clip()
        if not self.maskable_clip(clip):
            return
        if prop in clip.mask_keyframes and not clip.start <= self.t < clip.end:
            return
        if prop == "size":
            result = float(value)
        elif prop in ("x", "y"):
            result = max(-0.5, min(0.5, float(value) / 100.0))
        elif prop == "rotation":
            result = float(value)
        elif prop == "feather":
            result = float(value)
        if clip.mask_keyframes.get(prop):
            set_mask_keyframe(clip, prop, max(0.0, self.t - clip.start), result)
        else:
            setattr(clip, f"mask_{prop}", result)
        self.set_quiet(self.mask_sliders[prop], int(value))
        self.set_quiet(self.mask_spins[prop], int(value))
        self._apply_mask_update(clip, f"mask-{prop}", record=False)
        self.sync_mask_widgets(clip)
        if not self.mask_sliders[prop].isSliderDown():
            self.record(f"mask-{prop}:{clip.id}")

    def toggle_mask_keyframe(self, prop):
        clip = self.selected_clip()
        if (not self.maskable_clip(clip) or prop not in MASK_KEYFRAME_LIMITS
                or not clip.mask_type or not clip.start <= self.t < clip.end):
            return
        local_time = max(0.0, self.t - clip.start)
        points = clean_mask_keyframes(clip.mask_keyframes).get(prop, [])
        tolerance = 0.5 / FPS + 1e-8
        index = next((i for i, point in enumerate(points)
                      if abs(point[0] - local_time) <= tolerance), None)
        if index is not None:
            points.pop(index)
            if points:
                clip.mask_keyframes[prop] = points
            else:
                clip.mask_keyframes.pop(prop, None)
        else:
            current = mask_value_at(clip, prop, local_time)
            if not points and local_time > tolerance:
                set_mask_keyframe(clip, prop, 0.0, getattr(clip, f"mask_{prop}"))
            set_mask_keyframe(clip, prop, local_time, current)
        self._apply_mask_update(clip, f"mask-keyframe-{prop}", record=False)
        self.sync_mask_widgets(clip)
        self.record(f"mask-keyframe:{prop}:{clip.id}")

    def commit_mask_control(self, prop):
        clip = self.selected_clip()
        if self.maskable_clip(clip):
            self.mark_dirty()
            self.record(f"mask-{prop}:{clip.id}")

    def on_mask_invert(self, checked):
        clip = self.selected_clip()
        if not self.maskable_clip(clip):
            return
        clip.mask_invert = bool(checked)
        self._apply_mask_update(clip, "mask-invert")

    def reset_mask(self):
        clip = self.selected_clip()
        if not self.maskable_clip(clip):
            return
        clip.mask_type = ""
        clip.mask_x = clip.mask_y = clip.mask_rotation = clip.mask_feather = 0.0
        clip.mask_size, clip.mask_invert, clip.mask_brush = 70.0, False, []
        clip.mask_keyframes.clear()
        self._apply_mask_update(clip, "mask-reset")
        self.sync_mask_widgets(clip)

    def clear_mask_brush(self):
        clip = self.selected_clip()
        if not self.maskable_clip(clip) or clip.mask_type != "brush":
            return
        clip.mask_brush.clear()
        self._apply_mask_update(clip, "mask-brush-clear")

    def start_mask_drag(self, scene_point):
        clip = self.selected_clip()
        if (not self.mask_edit_mode or not self.maskable_clip(clip)
                or not clip.start <= self.t < clip.end or clip.id not in self.views):
            return False
        view = self.views[clip.id]
        rect = view.container.rect()
        if rect.width() <= 0 or rect.height() <= 0:
            return False
        local = view.container.mapFromScene(scene_point)
        current = evaluated_mask_clip(clip, max(0.0, self.t - clip.start))
        px = max(0.0, min(1.0, (local.x() - rect.left()) / rect.width()))
        py = max(0.0, min(1.0, (local.y() - rect.top()) / rect.height()))
        if current.mask_type in ("square", "circle"):
            cx = rect.left() + rect.width() * (0.5 + current.mask_x)
            cy = rect.top() + rect.height() * (0.5 + current.mask_y)
            side = min(rect.width(), rect.height()) * max(1.0, current.mask_size) / 100.0
            angle = math.radians(current.mask_rotation)
            cosine, sine = math.cos(angle), math.sin(angle)
            if current.mask_type == "circle":
                anchors = ((0, -side / 2), (side / 2, 0), (0, side / 2), (-side / 2, 0))
            else:
                anchors = ((-side / 2, -side / 2), (side / 2, -side / 2),
                           (side / 2, side / 2), (-side / 2, side / 2))
            scale = self.transform().m11() * view.container.scale()
            hit_radius = 10.0 / max(0.01, scale)
            for ox, oy in anchors:
                hx, hy = cx + ox * cosine - oy * sine, cy + ox * sine + oy * cosine
                if math.hypot(local.x() - hx, local.y() - hy) <= hit_radius:
                    self.mask_drag = {"id": clip.id, "kind": f"resize_{current.mask_type}",
                                      "center": (cx, cy), "rotation": current.mask_rotation}
                    return True
        elif current.mask_type == "brush" and current.mask_brush:
            stroke = next((points for points in reversed(current.mask_brush) if points), [])
            if stroke:
                end_x = rect.left() + float(stroke[-1][0]) * rect.width()
                end_y = rect.top() + float(stroke[-1][1]) * rect.height()
                pivot_x = rect.left() + rect.width() * (0.5 + current.mask_x)
                pivot_y = rect.top() + rect.height() * (0.5 + current.mask_y)
                angle = math.radians(current.mask_rotation)
                dx, dy = end_x - pivot_x, end_y - pivot_y
                endpoint = (pivot_x + dx * math.cos(angle) - dy * math.sin(angle),
                            pivot_y + dx * math.sin(angle) + dy * math.cos(angle))
                radius = min(rect.width(), rect.height()) * current.mask_size / 200.0
                handle = (endpoint[0] + radius, endpoint[1])
                scale = self.transform().m11() * view.container.scale()
                if math.hypot(local.x() - handle[0], local.y() - handle[1]) <= 10 / max(0.01, scale):
                    self.mask_drag = {"id": clip.id, "kind": "resize_brush", "anchor": endpoint}
                    return True
        if not rect.contains(local):
            return False
        if current.mask_type == "brush":
            if sum(len(stroke) for stroke in clip.mask_brush) >= 256:
                self.statusBar().showMessage("This brush mask has reached its 256 point limit.", 3000)
                return True
            if len(clip.mask_brush) >= 48:
                clip.mask_brush.pop(0)
            clip.mask_brush.append([[px, py]])
            self.mask_drag = {"id": clip.id, "kind": "brush"}
        else:
            self.mask_drag = {"id": clip.id, "kind": current.mask_type,
                              "anchor": (px, py), "origin": (current.mask_x, current.mask_y)}
        self._apply_mask_update(clip, "mask-drag", record=False)
        return True

    def move_mask_drag(self, scene_point):
        if not self.mask_drag:
            return False
        clip = self.p.get(self.mask_drag["id"])
        view = self.views.get(self.mask_drag["id"])
        if not clip or not view:
            return True
        rect = view.container.rect()
        local = view.container.mapFromScene(scene_point)
        px = max(0.0, min(1.0, (local.x() - rect.left()) / max(1.0, rect.width())))
        py = max(0.0, min(1.0, (local.y() - rect.top()) / max(1.0, rect.height())))
        state = self.mask_drag
        local_time = max(0.0, self.t - clip.start)
        if state["kind"] in ("resize_square", "resize_circle", "resize_brush"):
            short = max(1.0, min(rect.width(), rect.height()))
            if state["kind"] == "resize_brush":
                cx, cy = state["anchor"]
                size = 2.0 * math.hypot(local.x() - cx, local.y() - cy) / short * 100.0
            else:
                cx, cy = state["center"]
                dx, dy = local.x() - cx, local.y() - cy
                angle = math.radians(float(state["rotation"]))
                rx = dx * math.cos(angle) + dy * math.sin(angle)
                ry = -dx * math.sin(angle) + dy * math.cos(angle)
            if state["kind"] == "resize_circle":
                size = 2.0 * math.hypot(rx, ry) / short * 100.0
            elif state["kind"] == "resize_square":
                size = 2.0 * max(abs(rx), abs(ry)) / short * 100.0
            self._set_mask_value(clip, "size", min(150.0, max(1.0, size)), local_time)
        elif state["kind"] == "brush":
            points = clip.mask_brush[-1] if clip.mask_brush else []
            if sum(len(stroke) for stroke in clip.mask_brush) < 256 and (
                    not points or math.hypot(px - points[-1][0], py - points[-1][1]) >= 0.003):
                points.append([px, py])
        else:
            ax, ay = state["anchor"]
            ox, oy = state["origin"]
            self._set_mask_value(clip, "x", max(-0.5, min(0.5, ox + px - ax)), local_time)
            if state["kind"] != "vertical":
                self._set_mask_value(clip, "y", max(-0.5, min(0.5, oy + py - ay)), local_time)
        view.color_key = None
        self.apply_color(clip)
        self.view.viewport().update()
        return True

    def _set_mask_value(self, clip, prop, value, local_time):
        if clip.mask_keyframes.get(prop):
            set_mask_keyframe(clip, prop, local_time, value)
        else:
            setattr(clip, f"mask_{prop}", value)

    def finish_mask_drag(self):
        if not self.mask_drag:
            return False
        clip = self.p.get(self.mask_drag["id"])
        self.mask_drag = None
        if clip:
            self.mark_dirty()
            self.sync_mask_widgets(clip)
            self.record(f"mask-drag:{clip.id}")
        return True

    def toggle_more_inspector(self):
        if self.inspector_tabs_stack.currentIndex() == 0:
            # Flip the control immediately, then switch both the tab strip and page.
            self.more_inspector_btn.setText("‹")
            self.more_inspector_btn.setAccessibleName("Return to main inspector options")
            self.more_inspector_btn.setToolTip("Return to Video, Audio, Edit, and Audio Effects")
            self.more_tabs.blockSignals(True)
            self.more_tabs.setCurrentIndex(-1)
            self.inspector_tabs_stack.setCurrentIndex(1)
            self.more_tabs.setCurrentIndex(0)
            self.more_tabs.blockSignals(False)
            self.stack.setCurrentIndex(4)
            self.sync_mask_widgets(self.selected_clip())
            return
        index = max(0, min(3, getattr(self, "last_main_inspector", 0)))
        self.more_tabs.blockSignals(True)
        self.more_tabs.setCurrentIndex(-1)
        self.more_tabs.blockSignals(False)
        self.inspector_tabs_stack.setCurrentIndex(0)
        self.more_inspector_btn.setText("›")
        self.more_inspector_btn.setAccessibleName("Show additional inspector options")
        self.more_inspector_btn.setToolTip("Show Masking, Animation, and Graphs")
        if self.tabs.currentIndex() != index:
            self.tabs.blockSignals(True)
            self.tabs.setCurrentIndex(index)
            self.tabs.blockSignals(False)
        self.stack.setCurrentIndex(index)
        self.sync_mask_widgets(self.selected_clip())

    def on_adjust_color_preset(self, index):
        if index < 0:
            return
        color = self.adjust_color_combo.itemData(index)
        if color is None:
            self.choose_adjust_color()
            return
        self.set_adjust_color(self.selected_clip(), color)

    def on_filter_hue_changed(self, *_):
        self.refresh_filter_previews()
        clip = self.selected_clip()
        hue = int(self.filter_hue_combo.currentData() or 0)
        if clip and clip.media.kind in ("filter", "custom") and clip.filt == "color_isolation" \
                and clip.filt_hue != hue:
            clip.filt_hue = hue
            self.mark_dirty()
            self.sync()
            self.record(f"filter-hue:{clip.id}")

    def apply_color(self, c):
        """Attach own adjustments and active filter/effect/custom layers to visible footage."""
        v = self.views.get(c.id)
        if v is None or c.media.kind in ("audio", "filter", "effect", "custom", "transition"):
            return
        local = max(0.0, self.t - c.start)
        rendered = dataclasses.replace(
            c, **{key: round(clip_adjustment_at(c, key, local)) for key, _ in ADJUSTMENTS},
            **{f"mask_{prop}": mask_value_at(c, prop, local) for prop in MASK_KEYFRAME_LIMITS},
            custom_color=clip_color_at(c, local),
            custom_color_strength=round(clip_adjustment_at(c, "custom_color_strength", local)),
            light_curve=clip_curve_at(c, local))
        target = v.container
        layer_effects = sorted((fx for fx in self.p.clips
                                if fx.media.kind in ("filter", "effect", "custom") and fx.layer < c.layer
                                and fx.start <= self.t < fx.end), key=lambda fx: -fx.layer)
        animated = any(fx.media.kind in ("effect", "custom") and fx.effect_key in ANIMATED_EFFECTS
                       and fx.filt_amt > 0 for fx in layer_effects)
        evaluated_fx = [(fx, dataclasses.replace(
            fx, **{key: round(clip_adjustment_at(fx, key, max(0.0, self.t - fx.start)))
                   for key, _ in ADJUSTMENTS},
            custom_color=clip_color_at(fx, max(0.0, self.t - fx.start)),
            custom_color_strength=round(clip_adjustment_at(
                fx, "custom_color_strength", max(0.0, self.t - fx.start))),
            light_curve=clip_curve_at(fx, max(0.0, self.t - fx.start)))) for fx in layer_effects]
        key = ((rendered.filt, rendered.filt_amt, rendered.brightness, rendered.contrast, rendered.highlight,
                rendered.shadow, rendered.saturation, rendered.backlight, rendered.effect_key, rendered.filt_hue,
                rendered.custom_color, rendered.custom_color_strength, tuple(map(tuple, rendered.light_curve)),
                _clip_mask_spec(rendered)),
               tuple((fx.id, state.media.kind, state.effect_key, state.filt, state.filt_amt,
                      state.brightness, state.contrast, state.highlight, state.shadow,
                      state.saturation, state.backlight, state.crop, state.filt_hue,
                      state.custom_color, state.custom_color_strength,
                      tuple(map(tuple, state.light_curve)),
                      tuple(sorted(fx.transform_at(max(0.0, self.t - fx.start)).items()))
                      if fx.media.kind == "custom" else None) for fx, state in evaluated_fx),
               round(self.t, 2) if animated else None)
        if v.color_key == key:
            return
        v.color_key = key
        steps = []
        if rendered.mask_type:
            steps.append(("clip_mask", _clip_mask_spec(rendered)))
        own_tables = color_luts(rendered)
        if rendered.filt in SPECIAL_FILTERS and rendered.filt_amt > 0:
            steps.append(("special_color", (rendered.filt, rendered.filt_amt, rendered.filt_hue)))
        elif own_tables is not None:
            steps.append(("color", own_tables, None, rendered.filt, rendered.filt_amt))
        if rendered.custom_color_strength:
            steps.append(("selected_color", (rendered.custom_color, rendered.custom_color_strength)))
        if np is None and not color_neutral(rendered):
            self.statusBar().showMessage("The live color preview needs numpy (pip install numpy). "
                                         "Exports still apply the filter.", 8000)
        for fx, state in evaluated_fx:
            if state.filt_amt <= 0:
                continue
            if fx.media.kind == "custom":
                transform = fx.transform_at(max(0.0, self.t - fx.start))
                region = self.p.clip_rect(fx, transform["x"], transform["y"], transform["scale"])
                mask = target.mapRectFromScene(region).normalized()
            else:
                mask = None
            if fx.media.kind in ("filter", "custom"):
                tables = color_luts(state)
                if state.filt in SPECIAL_FILTERS and state.filt_amt > 0:
                    steps.append(("special_color", (state.filt, state.filt_amt, state.filt_hue), mask))
                elif tables is not None:
                    steps.append(("color", tables, mask, state.filt, state.filt_amt))
                elif np is None:
                    self.statusBar().showMessage("The live filter preview needs numpy (pip install numpy). "
                                                 "Exports still apply the filter.", 8000)
                if state.custom_color_strength:
                    steps.append(("selected_color", (state.custom_color, state.custom_color_strength), mask))
            if fx.media.kind == "effect":
                steps.append((state.effect_key, state.filt_amt))
            elif fx.media.kind == "custom" and state.effect_key:
                steps.append((state.effect_key, state.filt_amt, mask))
        if np is None and any(step[0] in EFFECTS and step[0] not in ("pixelate", "blur") for step in steps):
            self.statusBar().showMessage("Some live effect previews need numpy (pip install numpy). "
                                         "Exports still apply the effects.", 8000)
        if not steps:
            if v.color_fx is not None:
                target.setGraphicsEffect(None)
                v.color_fx = None
        elif v.color_fx is None:
            v.color_fx = ColorEffect(steps, self.t)
            target.setGraphicsEffect(v.color_fx)
        else:
            v.color_fx.set_params(steps, self.t)
        self.view.viewport().update()

    def sync_color_widgets(self, c):
        if c is None:
            self.update_adjustment_keyframe_buttons(None)
            return
        local = max(0.0, self.t - c.start)
        for key, _ in ADJUSTMENTS:
            value = round(clip_adjustment_at(c, key, local))
            self.set_quiet(self.adj_sl[key], value)
            self.set_quiet(self.adj_spin[key], value)
        strength = round(clip_adjustment_at(c, "custom_color_strength", local))
        self.set_quiet(self.color_strength_sl, strength)
        self.set_quiet(self.color_strength_spin, strength)
        active_color = clip_color_at(c, local)
        preset_index = self.adjust_color_combo.findData(active_color)
        if preset_index < 0:
            preset_index = self.adjust_color_combo.count() - 1
        self.adjust_color_combo.blockSignals(True)
        self.adjust_color_combo.setCurrentIndex(preset_index)
        self.adjust_color_combo.blockSignals(False)
        picked = QColor(active_color)
        text_color = "#100d1b" if picked.lightness() > 145 else "#ffffff"
        self.adjust_color_btn.setStyleSheet(
            f"background-color: {picked.name()}; color: {text_color};"
            f"border: 1px solid {theme_color('#5a4b70')}; border-radius: 5px; padding: 4px 8px;")
        self.curve_widget.set_points(clip_curve_at(c, local))
        self.update_adjustment_keyframe_buttons(c, local)

    def update_adjustment_keyframe_buttons(self, c, local_time=None):
        active = c is not None and c.media.kind not in ("audio", "filter", "effect", "transition") \
            and c.start <= self.t < c.end
        if active:
            local_time = max(0.0, self.t - c.start) if local_time is None else local_time
            local_time = round(local_time * FPS) / FPS
        for prop, button in self.adj_keyframe_buttons.items():
            points = c.adjustment_keyframes.get(prop, []) if c else []
            selected = bool(active and any(abs(point[0] - local_time) <= 0.5 / FPS + 1e-8
                                           for point in points))
            button.setIcon(self.keyframe_icons[selected])
            button.setToolTip(f"{'Remove' if selected else 'Add'} {prop.replace('_', ' ')} keyframe at the playhead")
            button.setEnabled(bool(active))
        for button, points, label in (
                (self.curve_keyframe_btn, c.light_curve_keyframes if c else [], "light curve"),
                (self.color_keyframe_btn, c.custom_color_keyframes if c else [], "color")):
            selected = bool(active and any(abs(point[0] - local_time) <= 0.5 / FPS + 1e-8
                                           for point in points))
            button.setIcon(self.keyframe_icons[selected])
            button.setToolTip(f"{'Remove' if selected else 'Add'} {label} keyframe at the playhead")
            button.setEnabled(bool(active))

    def choose_adjust_color(self):
        c = self.selected_clip()
        if not c or c.media.kind == "audio":
            return
        color = QColorDialog.getColor(QColor(clip_color_at(c, max(0.0, self.t - c.start))),
                                      self, "Sampled color")
        if color.isValid():
            self.set_adjust_color(c, color.name())
        else:
            self.sync_color_widgets(c)

    def arm_adjust_eyedropper(self):
        c = self.selected_clip()
        if not c or c.media.kind == "audio":
            return
        self.adjust_eyedropper = True
        set_temporary_cursor("eyedropper")
        self.statusBar().showMessage("Click a color in the video preview to sample its hue.")

    def sample_adjust_color(self, point):
        image = self.view.viewport().grab().toImage()
        x, y = int(point.x()), int(point.y())
        self.adjust_eyedropper = False
        set_temporary_cursor(None)
        set_temporary_cursor(None)
        self.statusBar().clearMessage()
        if image.isNull() or not (0 <= x < image.width() and 0 <= y < image.height()):
            self.show_toast("Could not sample a color from the preview", False)
            return
        self.set_adjust_color(self.selected_clip(), image.pixelColor(x, y).name())

    def set_adjust_color(self, c, color):
        if not c or not QColor(color).isValid():
            return
        value = QColor(color).name()
        local_time = max(0.0, self.t - c.start)
        if c.custom_color_keyframes and c.start <= self.t < c.end:
            set_color_keyframe(c, local_time, value)
        else:
            c.custom_color = value
        active_color = clip_color_at(c, local_time)
        index = self.adjust_color_combo.findData(active_color)
        if index < 0:
            index = self.adjust_color_combo.count() - 1
        self.adjust_color_combo.blockSignals(True)
        self.adjust_color_combo.setCurrentIndex(index)
        self.adjust_color_combo.blockSignals(False)
        self.sync_color_widgets(c)
        self.mark_dirty()
        self.sync() if c.media.kind == "custom" else self.apply_color(c)
        self.record(f"sampled-color:{c.id}")

    def on_light_curve_changed(self, points):
        c = self.selected_clip()
        if not c or c.media.kind == "audio":
            return
        local_time = max(0.0, self.t - c.start)
        value = [[float(x), float(y)] for x, y in points]
        if c.light_curve_keyframes and c.start <= self.t < c.end:
            set_curve_keyframe(c, local_time, value)
        else:
            c.light_curve = value
        self.mark_dirty()
        self.sync() if c.media.kind == "custom" else self.apply_color(c)
        self.record(f"curve:{c.id}")

    def reset_light_curve(self):
        c = self.selected_clip()
        if not c or c.media.kind == "audio":
            return
        c.light_curve = [list(point) for point in DEFAULT_LIGHT_CURVE]
        c.light_curve_keyframes.clear()
        self.curve_widget.set_points(c.light_curve)
        self.mark_dirty()
        self.timeline.update()
        self.sync() if c.media.kind == "custom" else self.apply_color(c)
        self.record(f"curve:{c.id}")

    def on_filter(self, key):
        c = self.selected_clip()
        if c and c.media.kind == "custom":
            c.filt = key
            if key == "color_isolation":
                c.filt_hue = int(self.filter_hue_combo.currentData() or 0)
            self.set_quiet(self.filt_sl, c.filt_amt)
            self.set_quiet(self.filt_spin, c.filt_amt)
            self.mark_dirty()
            self.sync()
            self.record(f"custom-filter:{c.id}")
            return
        self.add_layer_effect("filter", key,
                              filt_hue=int(self.filter_hue_combo.currentData() or 0))

    def apply_effect_tool(self, key):
        c = self.selected_clip()
        if c and c.media.kind == "custom":
            c.effect_key = key
            self.set_quiet(self.effect_sl, c.filt_amt)
            self.set_quiet(self.effect_spin, c.filt_amt)
            self.mark_dirty()
            self.sync()
            self.record(f"custom-effect:{c.id}")
            return
        self.add_layer_effect("effect", key)

    def on_filter_amt(self, v):
        c = self.selected_clip()
        self.set_quiet(self.filt_sl, v)
        self.set_quiet(self.filt_spin, v)
        if c and c.media.kind in ("filter", "custom"):
            if c.media.kind == "custom":
                self.set_quiet(self.effect_sl, v)
                self.set_quiet(self.effect_spin, v)
            c.filt_amt = int(v)
            self.mark_dirty()
            self.sync()
            self.record(f"famt:{c.id}")

    def on_effect_strength(self, v):
        c = self.selected_clip()
        self.set_quiet(self.effect_sl, v)
        self.set_quiet(self.effect_spin, v)
        if c and c.media.kind in ("effect", "custom"):
            if c.media.kind == "custom":
                self.set_quiet(self.filt_sl, v)
                self.set_quiet(self.filt_spin, v)
            c.filt_amt = int(v)
            self.mark_dirty()
            self.sync()
            self.record(f"effect:{c.id}")

    def on_adjust(self, key, v):
        c = self.selected_clip()
        if c and c.media.kind != "audio":
            local_time = max(0.0, self.t - c.start)
            if c.adjustment_keyframes.get(key) and c.start <= self.t < c.end:
                set_adjustment_keyframe(c, key, local_time, int(v))
            else:
                setattr(c, key, int(v))
            self.mark_dirty()
            self.set_quiet(self.adj_sl[key], int(v))
            self.set_quiet(self.adj_spin[key], int(v))
            self.sync() if c.media.kind == "custom" else self.apply_color(c)
            self.record(f"adj:{key}:{c.id}")

    def on_color_strength(self, value):
        c = self.selected_clip()
        self.set_quiet(self.color_strength_sl, int(value))
        self.set_quiet(self.color_strength_spin, int(value))
        if c and c.media.kind != "audio":
            local_time = max(0.0, self.t - c.start)
            if c.adjustment_keyframes.get("custom_color_strength") and c.start <= self.t < c.end:
                set_adjustment_keyframe(c, "custom_color_strength", local_time, int(value))
            else:
                c.custom_color_strength = int(value)
            self.mark_dirty()
            self.sync() if c.media.kind == "custom" else self.apply_color(c)
            self.record(f"color-strength:{c.id}")

    def _toggle_edit_keyframe(self, prop, getter, setter, track_getter, track_setter, label):
        c = self.selected_clip()
        if (c is None or c.media.kind in ("audio", "filter", "effect", "transition")
                or not c.start <= self.t < c.end):
            return
        local_time = round(max(0.0, self.t - c.start) * FPS) / FPS
        points = track_getter(c)
        tolerance = 0.5 / FPS + 1e-8
        index = next((i for i, point in enumerate(points)
                      if abs(float(point[0]) - local_time) <= tolerance), None)
        current = getter(c, local_time)
        if index is not None:
            points.pop(index)
            track_setter(c, points)
            if not points:
                setter(c, current)
        else:
            if not points and local_time > tolerance:
                seed = getter(c, 0.0)
                if prop == "adjustment":
                    set_adjustment_keyframe(c, label, 0.0, seed)
                elif prop == "curve":
                    set_curve_keyframe(c, 0.0, seed)
                else:
                    set_color_keyframe(c, 0.0, seed)
            if prop == "adjustment":
                set_adjustment_keyframe(c, label, local_time, current)
            elif prop == "curve":
                set_curve_keyframe(c, local_time, current)
            else:
                set_color_keyframe(c, local_time, current)
        self.mark_dirty()
        self.sync_color_widgets(c)
        self.timeline.update()
        self.sync()
        self.record(f"edit-keyframe:{label}:{c.id}")

    def toggle_adjustment_keyframe(self, prop):
        if prop not in ADJUSTMENT_KEYFRAME_PROPERTIES:
            return
        self._toggle_edit_keyframe(
            "adjustment",
            lambda c, t: round(clip_adjustment_at(c, prop, t)),
            lambda c, value: setattr(c, prop, int(round(value))),
            lambda c: list(c.adjustment_keyframes.get(prop, [])),
            lambda c, points: c.adjustment_keyframes.__setitem__(prop, points) if points
            else c.adjustment_keyframes.pop(prop, None), prop)

    def toggle_curve_keyframe(self):
        self._toggle_edit_keyframe(
            "curve", clip_curve_at, lambda c, value: setattr(c, "light_curve", value),
            lambda c: list(c.light_curve_keyframes),
            lambda c, points: setattr(c, "light_curve_keyframes", points), "light_curve")

    def toggle_color_keyframe(self):
        self._toggle_edit_keyframe(
            "color", clip_color_at, lambda c, value: setattr(c, "custom_color", value),
            lambda c: list(c.custom_color_keyframes),
            lambda c, points: setattr(c, "custom_color_keyframes", points), "custom_color")

    def reset_color_adjust(self):
        c = self.selected_clip()
        if not c or c.media.kind == "audio":
            return
        for key, _ in COLOR_ADJUSTMENTS:
            setattr(c, key, 0)
            c.adjustment_keyframes.pop(key, None)
        c.custom_color = "#ffffff"
        c.custom_color_strength = 0
        c.adjustment_keyframes.pop("custom_color_strength", None)
        c.custom_color_keyframes.clear()
        self.sync_color_widgets(c)
        self.mark_dirty()
        self.timeline.update()
        self.sync() if c.media.kind == "custom" else self.apply_color(c)
        self.record(f"color-reset:{c.id}")

    def reset_light_adjust(self):
        c = self.selected_clip()
        if not c or c.media.kind == "audio":
            return
        for key, _ in LIGHT_ADJUSTMENTS:
            setattr(c, key, 0)
            c.adjustment_keyframes.pop(key, None)
        self.sync_color_widgets(c)
        self.mark_dirty()
        self.timeline.update()
        self.sync() if c.media.kind == "custom" else self.apply_color(c)
        self.record(f"light-reset:{c.id}")

    def reset_adjust(self):
        c = self.selected_clip()
        if c and c.media.kind != "audio":
            for key, _ in ADJUSTMENTS:
                setattr(c, key, 0)
            c.adjustment_keyframes.clear()
            c.custom_color = "#ffffff"
            c.custom_color_strength = 0
            c.custom_color_keyframes.clear()
            c.light_curve = [list(point) for point in DEFAULT_LIGHT_CURVE]
            c.light_curve_keyframes.clear()
            self.mark_dirty()
            self.sync_color_widgets(c)
            self.timeline.update()
            self.sync() if c.media.kind == "custom" else self.apply_color(c)
            self.record()

    def set_quiet(self, w, val):
        w.blockSignals(True)
        if isinstance(w, QPlainTextEdit):
            w.setPlainText(val)
        else:
            w.setValue(val)
        w.blockSignals(False)

    def sync_transform_widgets(self, c):
        if c is None:
            return
        values = c.transform_at(max(0.0, self.t - c.start))
        scale = round(values["scale"] * 100)
        self.set_quiet(self.scale_sl, scale)
        self.set_quiet(self.scale_spin, scale)
        self.sync_pos_widgets(c, values)
        self.update_transform_keyframe_buttons(c)
        allowed = (c.media.kind not in ("audio", "filter", "effect", "transition")
                   and c.start <= self.t < c.end)
        for button in (self.scale_sl, self.scale_spin, self.x_sl, self.x_spin, self.y_sl, self.y_spin,
                       self.btn_center, self.btn_move, self.transform_keyframe_btn,
                       *self.keyframe_buttons.values()):
            button.setEnabled(allowed)
        for button in (self.btn_reset_transform, self.btn_reset_scale, self.btn_reset_x, self.btn_reset_y):
            button.setEnabled(c.media.kind not in ("audio", "filter", "effect", "transition"))
        self.sync_speed_widgets(c)

    def sync_speed_widgets(self, c):
        if c is None:
            return
        local_time = max(0.0, self.t - c.start)
        speed = speed_at_output_time(c, local_time)
        slider_value = round(200 * math.log(speed / 0.25) / math.log(16))
        self.set_quiet(self.speed_sl, slider_value)
        self.set_quiet(self.speed_spin, speed)
        allowed = (c.media.kind in ("video", "audio") and c.start <= self.t < c.end)
        for button in (self.speed_sl, self.speed_spin, self.speed_keyframe_btn, self.speed_reset_btn):
            button.setEnabled(allowed)
        self.update_speed_keyframe_button(c, local_time)

    def update_speed_keyframe_button(self, c, local_time=None):
        active = False
        if c is not None and c.start <= self.t < c.end:
            local_time = max(0.0, self.t - c.start) if local_time is None else local_time
            local_time = round(local_time * FPS) / FPS
            tolerance = 0.5 / FPS + 1e-8
            active = any(abs(point[0] - local_time) <= tolerance for point in c.speed_keyframes)
        self.speed_keyframe_btn.setIcon(self.keyframe_icons[active])
        self.speed_keyframe_btn.setToolTip(
            f"{'Remove' if active else 'Add'} speed keyframe at the playhead")

    def speed_at_playhead(self, c):
        return speed_at_output_time(c, max(0.0, self.t - c.start))

    def ripple_speed_duration(self, c, old_duration):
        delta = c.dur - old_duration
        if delta <= 1e-6:
            return
        old_end, new_end = c.start + old_duration, c.end
        later = [item for item in self.p.clips if item is not c and item.layer == c.layer
                 and item.start >= old_end - 1e-6]
        if any(item.start < new_end - 1e-6 and item.end > old_end + 1e-6 for item in later):
            for item in later:
                item.start += delta

    def set_keyframed_speed(self, c, speed, local_time=None):
        speed = min(4.0, max(0.25, round(float(speed), 3)))
        old_duration = c.dur
        source_duration = clip_source_duration(c)
        local_time = max(0.0, self.t - c.start) if local_time is None else local_time
        local_time = min(max(0.0, local_time), c.dur)
        if not c.speed_keyframes:
            c.speed_source_duration = source_duration
            if local_time > 0.5 / FPS:
                set_speed_keyframe(c, 0.0, c.speed)
        set_speed_keyframe(c, local_time, speed)
        c.speed_source_duration = source_duration
        c.dur = max(0.001, clip_output_duration(c, source_duration))
        self.ripple_speed_duration(c, old_duration)
        self.after_edit(select=c.id, key=f"speed-keyframe:{c.id}")
        self.schedule_fx(c.id)

    def toggle_speed_keyframe(self):
        c = self.selected_clip()
        if (c is None or c.media.kind not in ("video", "audio")
                or not c.start <= self.t < c.end):
            return
        old_duration = c.dur
        local_time = round(max(0.0, self.t - c.start) * FPS) / FPS
        current_speed = speed_at_output_time(c, self.t - c.start)
        source_duration = clip_source_duration(c)
        tolerance = 0.5 / FPS + 1e-8
        match = next((i for i, point in enumerate(c.speed_keyframes)
                      if abs(point[0] - local_time) <= tolerance), None)
        if match is not None:
            c.speed_keyframes.pop(match)
        else:
            if not c.speed_keyframes and local_time > 0.5 / FPS:
                set_speed_keyframe(c, 0.0, c.speed)
            set_speed_keyframe(c, local_time, current_speed)
        if c.speed_keyframes:
            c.speed_source_duration = source_duration
            c.dur = max(0.001, clip_output_duration(c, source_duration))
        else:
            c.speed = current_speed
            c.speed_source_duration = 0.0
            c.dur = max(0.001, source_duration / c.speed)
        self.ripple_speed_duration(c, old_duration)
        self.after_edit(select=c.id, key=f"speed-keyframe:{c.id}")
        self.schedule_fx(c.id)

    def reset_speed(self):
        c = self.selected_clip()
        if not c or c.media.kind not in ("video", "audio"):
            return
        old_duration = c.dur
        source_duration = clip_source_duration(c)
        c.speed_keyframes = []
        c.speed_source_duration = 0.0
        c.speed = 1.0
        c.dur = max(0.001, source_duration)
        self.ripple_speed_duration(c, old_duration)
        self.after_edit(select=c.id, key=f"speed-reset:{c.id}")
        self.schedule_fx(c.id)

    def audio_keyframe_at(self, c, prop, local_time):
        points = getattr(c, f"{prop}_keyframes")
        tolerance = 0.5 / FPS + 1e-8
        return any(abs(point[0] - local_time) <= tolerance for point in points)

    def update_audio_keyframe_buttons(self, c, local_time=None):
        active = c is not None and c.media.kind in ("video", "audio") and c.media.has_audio \
            and c.start <= self.t < c.end
        if active:
            local_time = max(0.0, self.t - c.start) if local_time is None else local_time
            local_time = round(local_time * FPS) / FPS
        for prop, button in (("volume", self.volume_keyframe_btn), ("pitch", self.pitch_keyframe_btn)):
            selected = bool(active and self.audio_keyframe_at(c, prop, local_time))
            button.setIcon(self.keyframe_icons[selected])
            button.setToolTip(f"{'Remove' if selected else 'Add'} {prop} keyframe at the playhead")
            button.setEnabled(bool(active))

    def sync_audio_widgets(self, c):
        if c is None:
            self.update_audio_keyframe_buttons(None)
            return
        local_time = max(0.0, self.t - c.start)
        volume = audio_value_at(c, "volume", local_time)
        pitch = audio_value_at(c, "pitch", local_time)
        self.set_quiet(self.vol_sl, round(volume * 100))
        self.set_quiet(self.pitch_sl, round(pitch))
        self.vol_lbl.setText(f"{round(volume * 100)}%")
        self.pitch_lbl.setText(f"{round(pitch):+d} st")
        audible = c.media.kind in ("video", "audio") and c.media.has_audio
        in_clip = c.start <= self.t < c.end
        self.vol_sl.setEnabled(audible and (not c.volume_keyframes or in_clip))
        self.pitch_sl.setEnabled(audible and (not c.pitch_keyframes or in_clip))
        self.btn_mute.setEnabled(audible)
        self.volume_reset_btn.setEnabled(audible)
        self.pitch_reset_btn.setEnabled(audible)
        self.update_audio_keyframe_buttons(c, local_time)

    def toggle_audio_keyframe(self, prop):
        c = self.selected_clip()
        if (prop not in ("volume", "pitch") or c is None
                or c.media.kind not in ("video", "audio") or not c.media.has_audio
                or not c.start <= self.t < c.end):
            return
        local_time = round(max(0.0, self.t - c.start) * FPS) / FPS
        current = audio_value_at(c, prop, local_time)
        points = getattr(c, f"{prop}_keyframes")
        tolerance = 0.5 / FPS + 1e-8
        match = next((i for i, point in enumerate(points)
                      if abs(point[0] - local_time) <= tolerance), None)
        if match is not None:
            points.pop(match)
            if not points:
                setattr(c, prop, current)
        else:
            if not points and local_time > 0.5 / FPS:
                set_audio_keyframe(c, prop, 0.0, getattr(c, prop))
            set_audio_keyframe(c, prop, local_time, current)
        self.mark_dirty()
        self.sync_audio_widgets(c)
        self.timeline.update()
        self.schedule_fx(c.id)
        self.sync()
        self.record(f"{prop}-keyframe:{c.id}")

    def reset_volume(self):
        c = self.selected_clip()
        if not c or c.media.kind not in ("video", "audio") or not c.media.has_audio:
            return
        c.volume = 1.0
        c.volume_keyframes.clear()
        self.mark_dirty()
        self.sync_audio_widgets(c)
        self.timeline.update()
        self.schedule_fx(c.id)
        self.sync()
        self.record(f"volume-reset:{c.id}")

    def reset_pitch(self):
        c = self.selected_clip()
        if not c or c.media.kind not in ("video", "audio") or not c.media.has_audio:
            return
        c.pitch = 0.0
        c.pitch_keyframes.clear()
        self.mark_dirty()
        self.sync_audio_widgets(c)
        self.timeline.update()
        self.schedule_fx(c.id)
        self.sync()
        self.record(f"pitch-reset:{c.id}")

    def sync_pos_widgets(self, c, values=None):
        values = values or c.transform_at(max(0.0, self.t - c.start))
        for w, val in ((self.x_sl, round(values["x"])), (self.x_spin, round(values["x"])),
                       (self.y_sl, round(values["y"])), (self.y_spin, round(values["y"]))):
            self.set_quiet(w, val)

    def has_keyframe_at(self, c, prop, local_time):
        tolerance = 0.5 / FPS + 1e-8
        return any(len(point) >= 2 and abs(float(point[0]) - local_time) <= tolerance
                   for point in c.transform_keyframes.get(prop, []))

    def update_transform_keyframe_buttons(self, c):
        if c is None or not c.start <= self.t < c.end:
            states = {prop: False for prop in TRANSFORM_PROPERTIES}
        else:
            local_time = round(max(0.0, self.t - c.start) * FPS) / FPS
            states = {prop: self.has_keyframe_at(c, prop, local_time) for prop in TRANSFORM_PROPERTIES}
        for prop, button in self.keyframe_buttons.items():
            active = states[prop]
            button.setIcon(self.keyframe_icons[active])
            label = {"scale": "Scale", "x": "Position X", "y": "Position Y"}[prop]
            button.setToolTip(f"{'Remove' if active else 'Add'} {label} keyframe at the playhead")
        active_all = bool(c) and all(states.values())
        self.transform_keyframe_btn.setIcon(self.keyframe_icons[active_all])
        self.transform_keyframe_btn.setToolTip(
            f"{'Remove' if active_all else 'Add'} Scale, X, and Y keyframes at the playhead")

    def toggle_transform_keyframe(self, prop=None):
        c = self.selected_clip()
        if (c is None or c.media.kind in ("audio", "filter", "effect", "transition")
                or not c.start <= self.t < c.end):
            return
        local_time = round(max(0.0, self.t - c.start) * FPS) / FPS
        props = [prop] if prop in TRANSFORM_PROPERTIES else list(TRANSFORM_PROPERTIES)
        remove = all(self.has_keyframe_at(c, key, local_time) for key in props)
        if remove:
            tolerance = 0.5 / FPS + 1e-8
            for key in props:
                remaining = [point for point in c.transform_keyframes.get(key, [])
                             if len(point) < 2 or abs(float(point[0]) - local_time) > tolerance]
                if remaining:
                    c.transform_keyframes[key] = remaining
                else:
                    c.transform_keyframes.pop(key, None)
        else:
            values = c.transform_at(local_time)
            for key in props:
                points = c.transform_keyframes.get(key, [])
                if not points and local_time > 0.5 / FPS:
                    set_clip_keyframe(c, key, 0.0, getattr(c, key))
                set_clip_keyframe(c, key, local_time, values[key])
        self.mark_dirty()
        self.layout_clip(c)
        self.sync_transform_widgets(c)
        self.timeline.update()
        self.sync()
        self.record(f"keyframe:{c.id}:{prop or 'transform'}")

    def set_transform_value(self, c, prop, value):
        if c is None or prop not in TRANSFORM_PROPERTIES:
            return
        value = float(value)
        if prop == "scale":
            value = min(4.0, max(0.1, value))
        setattr(c, prop, value)
        if c.transform_keyframes.get(prop):
            set_clip_keyframe(c, prop, max(0.0, self.t - c.start), value)

    def on_scale(self, v):
        c = self.selected_clip()
        if c:
            self.set_transform_value(c, "scale", v / 100)
            self.mark_dirty()
            self.set_quiet(self.scale_sl, v)
            self.set_quiet(self.scale_spin, v)
            self.layout_clip(c)
            self.update_transform_keyframe_buttons(c)
            self.view.viewport().update()
            self.record(f"scale:{c.id}")

    def on_x(self, v):
        self.set_pos(x=v)

    def on_y(self, v):
        self.set_pos(y=v)

    def set_pos(self, x=None, y=None):
        c = self.selected_clip()
        if c:
            if x is not None:
                self.set_transform_value(c, "x", x)
            if y is not None:
                self.set_transform_value(c, "y", y)
            self.mark_dirty()
            self.sync_pos_widgets(c)
            self.update_transform_keyframe_buttons(c)
            self.layout_clip(c)
            self.view.viewport().update()
            self.record(f"pos:{c.id}")

    def on_volume(self, v):
        c = self.selected_clip()
        if c:
            value = v / 100
            if c.volume_keyframes:
                set_audio_keyframe(c, "volume", max(0.0, self.t - c.start), value)
            else:
                c.volume = value
            self.mark_dirty()
            self.sync_audio_widgets(c)
            self.timeline.update()
            self.schedule_fx(c.id)
            self.sync()
            self.record(f"vol:{c.id}")

    def on_mute(self, on):
        c = self.selected_clip()
        if c:
            c.muted = on
            self.mark_dirty()
            self.refresh_mute_button(on)
            self.timeline.update()
            if not on:
                self.schedule_fx(c.id)
            self.sync()
            self.record()

    def on_pitch(self, v):
        c = self.selected_clip()
        if c:
            if c.pitch_keyframes:
                set_audio_keyframe(c, "pitch", max(0.0, self.t - c.start), float(v))
            else:
                c.pitch = float(v)
            self.mark_dirty()
            self.sync_audio_widgets(c)
            self.timeline.update()
            self.schedule_fx(c.id)
            self.sync()
            self.record(f"pitch:{c.id}")

    def on_noise_reduction(self, enabled):
        c = self.selected_clip()
        if not c or not c.media.has_audio or c.media.kind not in ("video", "audio"):
            return
        if not enabled:
            c.noise_reduction = False
            self.mark_dirty()
            self.schedule_fx(c.id)
            self.sync()
            self.record(f"noise-reduction:{c.id}")
            return
        media = c.media
        cached = media.noise_reduced_path
        cached_ready = media.noise_reduction_version >= 3 and valid_processed_audio(cached)
        if cached_ready:
            c.noise_reduction = True
            self.mark_dirty()
            self.schedule_fx(c.id)
            self.sync()
            self.record(f"noise-reduction:{c.id}")
            self.show_toast("Background noise cancellation applied successfully", True)
            return
        if not self.ffmpeg:
            self.noise_reduce_chk.blockSignals(True)
            self.noise_reduce_chk.setChecked(False)
            self.noise_reduce_chk.blockSignals(False)
            self.show_toast("Something went wrong when applying the background noise cancellation", False)
            return
        try:
            stat = os.stat(media.path)
            signature = f"denoise-v3|{os.path.abspath(media.path)}|{stat.st_size}|{stat.st_mtime_ns}"
            key = hashlib.sha256(signature.encode("utf-8", errors="ignore")).hexdigest()[:24]
            output = os.path.join(processed_audio_dir(), f"noise_{key}.wav")
            temporary = os.path.join(processed_audio_dir(), f"noise_{key}.working.wav")
        except OSError:
            self.noise_reduce_chk.blockSignals(True)
            self.noise_reduce_chk.setChecked(False)
            self.noise_reduce_chk.blockSignals(False)
            self.show_toast("Something went wrong when applying the background noise cancellation", False)
            return
        output_ready = valid_processed_audio(output)
        if output_ready:
            media.noise_reduced_path = output
            media.noise_reduction_version = 3
            c.noise_reduction = True
            self.mark_dirty()
            self.schedule_fx(c.id)
            self.sync()
            self.record(f"noise-reduction:{c.id}")
            self.show_toast("Background noise cancellation applied successfully", True)
            return
        job = QProcess(self)
        self.noise_jobs[media.id] = {"job": job, "clip_id": c.id, "source": media.path,
                                     "output": output, "temporary": temporary}
        job.finished.connect(lambda code, _status, mid=media.id, j=job:
                             self.noise_reduction_done(mid, code, j))
        job.errorOccurred.connect(lambda _error, mid=media.id, j=job:
                                  self.noise_reduction_failed_to_start(mid, j))
        self.jobs.add(job)
        self.noise_reduce_spinner.show()
        self.noise_reduce_chk.setEnabled(False)
        self.statusBar().showMessage("Removing background noise from the full clip…")
        self.start_noise_process(job, media.path, temporary, audio_noise_reduction_filter())

    def start_noise_process(self, job, source_path, output_path, filter_chain):
        job.start(self.ffmpeg, ["-y", "-hide_banner", "-v", "error", "-i", source_path,
                                "-map", "0:a:0", "-vn", "-af", filter_chain,
                                "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", output_path])

    def noise_reduction_failed_to_start(self, media_id, job):
        if media_id not in self.noise_jobs:
            return
        info = self.noise_jobs[media_id]
        if info["job"] is job and job.state() == QProcess.NotRunning:
            self.noise_reduction_done(media_id, -1, job)

    def noise_reduction_done(self, media_id, code, job):
        info = self.noise_jobs.get(media_id)
        if not info or info["job"] is not job:
            return
        temporary, output = info["temporary"], info["output"]
        if self.closing:
            self.noise_jobs.pop(media_id, None)
            self.jobs.discard(job)
            job.deleteLater()
            try:
                if os.path.exists(temporary):
                    os.remove(temporary)
            except OSError:
                pass
            return
        rendered = code == 0 and os.path.isfile(temporary) and os.path.getsize(temporary) > 44
        if not rendered and not info.get("fallback"):
            try:
                if os.path.exists(temporary):
                    os.remove(temporary)
            except OSError:
                pass
            self.jobs.discard(job)
            job.deleteLater()
            retry = QProcess(self)
            info["job"] = retry
            info["fallback"] = True
            retry.finished.connect(lambda retry_code, _status, mid=media_id, j=retry:
                                   self.noise_reduction_done(mid, retry_code, j))
            retry.errorOccurred.connect(lambda _error, mid=media_id, j=retry:
                                        self.noise_reduction_failed_to_start(mid, j))
            self.jobs.add(retry)
            self.statusBar().showMessage("Retrying with compatibility noise reduction…")
            self.start_noise_process(retry, info["source"],
                                     temporary, "afftdn=nr=12:nf=-50:tn=1:gs=5")
            return
        self.noise_jobs.pop(media_id, None)
        self.jobs.discard(job)
        job.deleteLater()
        media = self.p.media.get(media_id) or next(
            (clip.media for clip in self.p.clips if clip.media.id == media_id), None)
        target_clip = self.p.get(info["clip_id"])
        success = (rendered and media is not None and target_clip is not None
                   and target_clip.media.id == media_id)
        if success:
            try:
                os.replace(temporary, output)
                if media is not None:
                    media.noise_reduced_path = output
                    media.noise_reduction_version = 3
                    for clip in self.p.clips:
                        if clip.media.id == media_id and clip.id == info["clip_id"]:
                            clip.noise_reduction = True
                    self.mark_dirty()
                    self.schedule_fx(info["clip_id"])
                    self.sync()
                    self.record(f"noise-reduction:{info['clip_id']}")
            except OSError:
                success = False
        try:
            if os.path.exists(temporary):
                os.remove(temporary)
        except OSError:
            pass
        if not self.noise_jobs:
            self.noise_reduce_spinner.hide()
            self.statusBar().clearMessage()
        self.update_panel()
        self.show_toast("Background noise cancellation applied successfully" if success else
                        "Something went wrong when applying the background noise cancellation", success)

    def show_toast(self, text, success=True):
        play_notification_sound()
        if self.toast_label is None:
            self.toast_label = QLabel(self)
            self.toast_label.setAlignment(Qt.AlignCenter)
            self.toast_label.setMinimumWidth(310)
            self.toast_label.setMaximumWidth(520)
            self.toast_label.setWordWrap(True)
            self.toast_label.setStyleSheet(theme_css(
                "QLabel { background: #171123; color: #f4f6ff; border: 1px solid #e66b32;"
                " border-radius: 9px; padding: 11px 18px; font-weight: 600; }"))
        self.toast_label.setText(text)
        border = "#58b987" if success else "#e66b32"
        self.toast_label.setStyleSheet(theme_css(
            "QLabel { background: #171123; color: #f4f6ff; border: 1px solid " + border +
            "; border-radius: 9px; padding: 11px 18px; font-weight: 600; }"))
        self.toast_label.adjustSize()
        final_pos = QPoint((self.width() - self.toast_label.width()) // 2,
                           self.height() - self.toast_label.height() - 24)
        self.toast_label.move(final_pos.x(), self.height() + 4)
        self.toast_label.show()
        self.toast_label.raise_()
        if self.toast_animation:
            self.toast_animation.stop()
            self.toast_animation.deleteLater()
        self.toast_animation = QPropertyAnimation(self.toast_label, b"pos", self)
        self.toast_animation.setDuration(220)
        self.toast_animation.setStartValue(QPoint(final_pos.x(), self.height() + 4))
        self.toast_animation.setEndValue(final_pos)
        self.toast_animation.setEasingCurve(QEasingCurve.OutCubic)
        self.toast_animation.start()
        self.toast_timer.start(3200)

    def hide_toast(self):
        if not self.toast_label or not self.toast_label.isVisible():
            return
        if self.toast_animation:
            self.toast_animation.stop()
            self.toast_animation.deleteLater()
        self.toast_animation = QPropertyAnimation(self.toast_label, b"pos", self)
        self.toast_animation.setDuration(180)
        self.toast_animation.setStartValue(self.toast_label.pos())
        self.toast_animation.setEndValue(QPoint(self.toast_label.x(), self.height() + 4))
        self.toast_animation.finished.connect(self.toast_label.hide)
        self.toast_animation.start()

    def on_speed(self, v):
        c = self.selected_clip()
        if c:
            self.set_speed(c, 1.0 if abs(v - 100) <= 1 else 0.25 * 16 ** (v / 200))

    def on_speed_spin(self, value):
        c = self.selected_clip()
        if c:
            self.set_speed(c, value)

    def set_speed(self, c, speed):
        """Set static playback speed or a speed-curve point at the playhead."""
        speed = min(4.0, max(0.25, round(speed, 3)))
        if c.media.kind not in ("video", "audio"):
            return
        if c.speed_keyframes:
            if abs(speed - self.speed_at_playhead(c)) < 0.0005:
                return
            self.set_keyframed_speed(c, speed, max(0.0, self.t - c.start))
            return
        if abs(speed - c.speed) < 0.0005:
            return
        old_duration = c.dur
        source_duration = clip_source_duration(c)
        c.dur = max(0.001, source_duration / speed)
        c.speed = speed
        c.speed_source_duration = 0.0
        self.ripple_speed_duration(c, old_duration)
        self.after_edit(key=f"speed:{c.id}")
        self.schedule_fx(c.id)

    def center_clip(self):
        c = self.selected_clip()
        if c:
            self.set_transform_value(c, "x", 0.0)
            self.set_transform_value(c, "y", 0.0)
            self.mark_dirty()
            self.layout_clip(c)
            self.sync_pos_widgets(c)
            self.update_transform_keyframe_buttons(c)
            self.view.viewport().update()
            self.record()

    # ----- timeline view helpers
    def on_hscroll(self, v):
        self.timeline.scroll_x = v
        self.timeline.update()
        self.update_timeline_ruler()

    def eventFilter(self, watched, event):
        if (hasattr(self, "scroll") and watched is self.scroll.viewport()
                and event.type() == QEvent.Type.Resize):
            QTimer.singleShot(0, self.update_timeline_ruler)
        return super().eventFilter(watched, event)

    def update_timeline_ruler(self):
        if hasattr(self, "timeline_ruler"):
            self.timeline_ruler.update()

    def on_zoom(self, v):
        self.timeline.pps = 10.0 * 2000 ** (v / 100)    # 10 .. 20000 pixels per second
        self.timeline.refresh_size()
        self.update_timeline_ruler()

    def on_wheel_zoom(self, pps):
        self.zoom.blockSignals(True)
        self.zoom.setValue(round(100 * math.log(pps / 10) / math.log(2000)))
        self.zoom.blockSignals(False)
        self.update_timeline_ruler()

    def time_nd(self):
        return 6 if self.ph_unit < 0.001 - 1e-12 else 3      # microsecond unit shows 6 digits

    def refresh_ph_button(self):
        on = self.ph_snap_on
        self.btn_ph.setIcon(make_icon("playhead" if on else "playhead_off", self.icon_color))
        self.btn_ph.setToolTip("Playhead snapping is on - click to turn it off" if on
                               else "Playhead snapping is off - click to turn it on")

    def set_ph(self, on, unit, edges=None):
        """Apply the playhead snapping on/off state and unit everywhere."""
        acts = self.unit_group.actions()
        match = (next((a for a in acts if abs(a.data()[0] - unit) < 1e-9), None)
                 or next(a for a in acts if abs(a.data()[0] - 0.001) < 1e-9))
        match.setChecked(True)
        self.ph_unit = float(match.data()[0])
        self.unit_btn.setText(match.data()[1])
        self.ph_snap_on = bool(on)
        self.btn_ph.blockSignals(True)
        self.btn_ph.setChecked(self.ph_snap_on)
        self.btn_ph.blockSignals(False)
        self.refresh_ph_button()
        if edges is not None:
            self.edge_snap_on = bool(edges)
        self.btn_edge.blockSignals(True)
        self.btn_edge.setChecked(self.edge_snap_on)
        self.btn_edge.blockSignals(False)
        self.refresh_edge_button()
        self.timeline.edge_snap_on = self.edge_snap_on
        tl = self.timeline
        tl.ph_snap_on, tl.ph_unit, tl.time_nd = self.ph_snap_on, self.ph_unit, self.time_nd()
        tl.update()
        self.update_timeline_ruler()
        self.update_time()

    def refresh_edge_button(self):
        on = self.edge_snap_on
        self.btn_edge.setIcon(make_icon("edge" if on else "edge_off", self.icon_color))
        self.btn_edge.setToolTip("Playhead snaps to the start and end of clips - click to turn it off" if on
                                 else "Playhead edge snapping is off - click to turn it on")

    def on_edge_toggled(self, on):
        self.set_ph(self.ph_snap_on, self.ph_unit, on)
        self.mark_dirty()

    def on_ph_toggled(self, on):
        self.set_ph(on, self.ph_unit)
        self.mark_dirty()

    def on_unit_chosen(self, act):
        self.set_ph(self.ph_snap_on, act.data()[0])
        self.mark_dirty()

    def step_playhead(self, direction):
        """Ctrl+Left / Ctrl+Right: move the playhead exactly one snapping unit."""
        u = self.ph_unit
        self.seek(max(0.0, round((round(self.t / u) + direction) * u, 9)))

    def on_snap_toggled(self, on):
        self.snap_on = on
        self.timeline.snap_on = on
        self.btn_snap.setIcon(make_icon("magnet" if on else "magnet_off", self.icon_color))
        self.btn_snap.setToolTip("Clip snapping is on - click to turn it off" if on
                                 else "Clip snapping is off - click to turn it on")
        if not on and self.view.guides:
            self.view.guides = []
            self.view.viewport().update()

    # ----- playback engine
    def refresh_play_button(self):
        name = "Pause" if self.playing else "Play"
        self.btn_play.setIcon(make_icon(name.lower(), QColor(theme_color("#ffffff"))))
        self.btn_play.setAccessibleName(name)
        self.btn_play.setToolTip(name)

    def toggle_play(self):
        if self.playing:
            self.pause()
            return
        end = self.p.end()
        if end <= 0:
            return
        if self.t >= end - 0.02:
            self.t = 0.0
        self.playing = True
        self.t0, self.wall0 = self.t, time.monotonic()
        self.timer.start()
        self.refresh_play_button()

    def pause(self):
        self.playing = False
        self.timer.stop()
        self.refresh_play_button()
        self.sync()

    def seek(self, t):
        self.t = round(max(0.0, t), 6)
        if self.playing:
            self.t0, self.wall0 = self.t, time.monotonic()
        self.timeline.playhead = self.t
        self.timeline.update()
        self.update_timeline_ruler()
        self.update_time()
        self.sync()

    def tick(self):
        self.t = self.t0 + time.monotonic() - self.wall0
        end = self.p.end()
        if self.t >= end:
            self.t = end
            self.pause()
        self.timeline.playhead = self.t
        self.timeline.update()
        self.update_timeline_ruler()
        self.update_time()
        self.sync()
        # keep playhead visible
        x = self.timeline.tx(self.t)
        sb = self.scroll.horizontalScrollBar()
        if x > sb.value() + self.scroll.viewport().width() - 20:
            sb.setValue(int(x - LABEL_W - 40))

    def update_time(self):
        nd = self.time_nd()
        self.time_lbl.setText(f"{fmt_t(self.t, nd)} / {fmt_t(self.p.end(), nd)}")

    def drive(self, v, attr, player, active, target):
        """Keep one QMediaPlayer in step with the timeline clock."""
        now = time.monotonic()
        last = getattr(v, attr)
        running = player.playbackState() == QMediaPlayer.PlayingState
        if not active:
            if running:
                player.pause()
        elif self.playing:
            if not running and now - last > 0.4:
                player.setPosition(target)
                player.play()
                setattr(v, attr, now)
            elif running and abs(player.position() - target) > 400 and now - last > 0.4:
                player.setPosition(target)
                setattr(v, attr, now)
        else:
            if running:
                player.pause()
            if abs(player.position() - target) > 30:
                player.setPosition(target)

    def sync(self):
        if self.closing:
            return
        t = self.t
        for c in self.p.clips:
            v = self.view_for(c)
            active = c.start <= t < c.end
            v.container.setVisible(active and c.media.kind != "audio")
            key = self.fx_needed(c)
            fx_ready = bool(v.fx is not None and key and not c.muted and v.fx_key == key)
            local_time = min(c.dur, max(0.0, t - c.start))
            current_volume = audio_value_at(c, "volume", local_time)
            source_elapsed = clip_source_at_output(c, local_time)
            playback_speed = speed_at_output_time(c, local_time)
            src_ms = int((c.in_pt + source_elapsed) * 1000)  # position in the source file
            if v.player:
                if abs(v.player.playbackRate() - playback_speed) > 1e-3:
                    v.player.setPlaybackRate(playback_speed)
                v.audio.setVolume(0.0 if (c.muted or fx_ready) else min(current_volume, 1.0))
                self.drive(v, "kick", v.player, active, src_ms)
            if v.fx is not None:
                fx_ms = (int(local_time * 1000) if (c.speed_keyframes or c.pitch_keyframes) else
                         int((c.in_pt / c.speed + local_time) * 1000))
                volume_is_processed = bool(c.speed_keyframes or c.pitch_keyframes or clip_max_volume(c) > 1.0)
                v.fx_out.setVolume(1.0 if volume_is_processed else current_volume)
                self.drive(v, "fkick", v.fx, active and fx_ready, fx_ms)
            if c.media.kind not in ("audio", "filter", "effect", "custom", "transition"):
                self.update_transition_position(c, t)
            elif c.transform_keyframes and c.media.kind not in ("audio", "filter", "effect", "transition"):
                self.layout_clip(c)
        for c in self.p.clips:
            if c.media.kind not in ("audio", "filter", "effect", "transition"):
                self.apply_color(c)
        self.sync_transform_widgets(self.selected_clip())
        self.sync_audio_widgets(self.selected_clip())
        self.sync_color_widgets(self.selected_clip())
        self.sync_mask_widgets(self.selected_clip())
        self.view.viewport().update()

    def update_custom_previews(self, timestamp):
        # Custom edit layers are transparent; their settings are applied to lower clips by apply_color.
        return

    def update_transition_position(self, c, t):
        v = self.views.get(c.id)
        if v is None:
            return
        transform = c.transform_at(max(0.0, t - c.start))
        m, scale = c.media, self.p.fit(c, transform["scale"])
        dx, distance = 0.0, self.p.cw + scale * m.w
        if c.transition_next and c.transition_kind in ("slide_left", "slide_right"):
            duration = max(0.05, c.transition_dur)
            progress = min(1.0, max(0.0, (t - (c.end - duration)) / duration))
            dx = (-1 if c.transition_kind == "slide_left" else 1) * distance * progress
        elif c.transition_prev and c.transition_kind in ("slide_left", "slide_right"):
            duration = max(0.05, c.transition_dur)
            progress = min(1.0, max(0.0, (t - c.start) / duration))
            dx = (1 if c.transition_kind == "slide_left" else -1) * distance * (1 - progress)
        v.container.setScale(scale)
        v.container.setPos(self.p.cw / 2 + transform["x"] - scale * m.w / 2 + dx,
                           self.p.ch / 2 + transform["y"] - scale * m.h / 2)

    # ----- export
    def still_frame_args(self, timestamp, out):
        """Render the composite that is visible at one timeline time to a PNG."""
        cw, ch = self.p.cw // 2 * 2, self.p.ch // 2 * 2
        args = ["-y", "-v", "error", "-f", "lavfi", "-i",
                f"color=c=0x{self.p.canvas_color.lstrip('#')}:s={cw}x{ch}:r=1:d=1"]
        fc, last, index = ["[0:v]format=rgba[base]"], "base", 1
        active = sorted((c for c in self.p.clips
                         if c.media.kind not in ("audio", "transition") and c.start <= timestamp < c.end),
                        key=lambda c: (-c.layer, c.start))
        for n, c in enumerate(active):
            m = c.media
            if m.kind in ("filter", "effect", "custom"):
                original, source, filtered = f"orig{n}", f"fxsrc{n}", f"fx{n}"
                fc.append(f"[{last}]split={3 if m.kind == 'custom' else 2}[{original}][{source}]"
                          f"{'[ovbase' + str(n) + ']' if m.kind == 'custom' else ''}")
                filters = ",".join(layer_effect_filters(c, cw, ch))
                fc.append(f"[{source}]format=rgba,{filters},format=rgba[{filtered}]")
                mixed = f"mix{n}"
                if m.kind == "effect" and c.effect_key == "glow" and c.filt_amt > 0:
                    fc.append(f"[{original}][{filtered}]blend=all_mode=glow:all_opacity=0.65[{mixed}]")
                else:
                    fc.append(f"[{original}][{filtered}]blend=all_expr='A*0+B*1'[{mixed}]")
                composite = f"b{n}"
                if m.kind == "custom":
                    kx, ky, kw, kh = c.crop or (0, 0, m.w, m.h)
                    transform = c.transform_at(timestamp - c.start)
                    scale = self.p.fit(c, transform["scale"])
                    tw, th = max(2, round(kw * scale)), max(2, round(kh * scale))
                    x = max(0, round(cw / 2 + transform["x"] - scale * m.w / 2 + scale * kx))
                    y = max(0, round(ch / 2 + transform["y"] - scale * m.h / 2 + scale * ky))
                    tw, th = min(tw, cw - x), min(th, ch - y)
                    if tw <= 0 or th <= 0:
                        continue
                    fc.append(f"[{mixed}]crop={tw}:{th}:{x}:{y}[region{n}]")
                    fc.append(f"[ovbase{n}][region{n}]overlay=x={x}:y={y}[{composite}]")
                else:
                    last = mixed
                    continue
                last = composite
                continue
            path = m.path
            if m.kind == "text":
                path = os.path.join(self.tmp, f"still_text_{c.id}.png")
                if not render_text_image(c).save(path, "PNG"):
                    raise OSError(f"Could not render the text clip '{m.name}'.")
            elif m.kind == "brush":
                path = os.path.join(self.tmp, f"still_brush_{c.id}.png")
                if not render_brush_image(c.brush, m.w, m.h).save(path, "PNG"):
                    raise OSError("Could not render the brush overlay.")
            if not os.path.isfile(path):
                raise FileNotFoundError(f"Media file not found: {path}")
            if m.kind == "video":
                source_time = c.in_pt + clip_source_at_output(c, timestamp - c.start)
                args += ["-ss", f"{max(0.0, source_time):.6f}", "-i", path]
            else:
                args += ["-loop", "1", "-framerate", "1", "-t", "1", "-i", path]

            kx, ky, kw, kh = c.crop or (0, 0, m.w, m.h)
            transform = c.transform_at(timestamp - c.start)
            scale = self.p.fit(c, transform["scale"])
            tw, th = max(2, round(kw * scale)), max(2, round(kh * scale))
            x = round(cw / 2 + transform["x"] - scale * m.w / 2 + scale * kx)
            y = round(ch / 2 + transform["y"] - scale * m.h / 2 + scale * ky)
            if c.transition_next and c.transition_kind in ("slide_left", "slide_right"):
                d = max(0.05, c.transition_dur)
                progress = min(1.0, max(0.0, (timestamp - (c.end - d)) / d))
                x += (-1 if c.transition_kind == "slide_left" else 1) * round((cw + tw) * progress)
            elif c.transition_prev and c.transition_kind in ("slide_left", "slide_right"):
                d = max(0.05, c.transition_dur)
                progress = min(1.0, max(0.0, (timestamp - c.start) / d))
                x += (1 if c.transition_kind == "slide_left" else -1) * round((cw + tw) * (1 - progress))
            parts = ["setpts=PTS-STARTPTS", "trim=end_frame=1"]
            if c.crop:
                parts.append(f"crop={kw}:{kh}:{kx}:{ky}")
            parts.append(f"scale={tw}:{th}" + (":flags=neighbor" if m.kind == "text" and not c.aa else ""))
            local_time = max(0.0, timestamp - c.start)
            still_state = dataclasses.replace(
                c, **{key: round(clip_adjustment_at(c, key, local_time)) for key, _ in ADJUSTMENTS},
                **{f"mask_{prop}": mask_value_at(c, prop, local_time)
                   for prop in MASK_KEYFRAME_LIMITS},
                mask_keyframes={},
                custom_color=clip_color_at(c, local_time),
                custom_color_strength=round(clip_adjustment_at(
                    c, "custom_color_strength", local_time)),
                light_curve=clip_curve_at(c, local_time))
            parts.extend(color_filters(still_state))
            parts.append("format=rgba")
            mask_filter = _clip_mask_filter(still_state, tw, th)
            if mask_filter:
                parts.append(mask_filter)
            source = f"v{n}"
            fc.append(f"[{index}:v]" + ",".join(parts) + f"[{source}]")
            composite = f"b{n}"
            fc.append(f"[{last}][{source}]overlay=x={x}:y={y}:eof_action=pass:shortest=1[{composite}]")
            last, index = composite, index + 1
        fc.append(f"[{last}]format=rgb24[still]")
        return args + ["-filter_complex_threads", "1", "-filter_complex", ";".join(fc),
                       "-map", "[still]", "-frames:v", "1", out]

    def export_still_frame(self):
        if not self.p.clips:
            QMessageBox.information(self, "Export still frame", "Add a clip to the timeline first.")
            return
        if not self.ffmpeg:
            QMessageBox.critical(self, "ffmpeg not found",
                                 "Put ffmpeg.exe next to this program or install ffmpeg.")
            return
        if self.playing:
            self.pause()
        preview_path = os.path.join(self.tmp, "still_frame_preview.png")
        try:
            result = run_hidden([self.ffmpeg, *self.still_frame_args(self.t, preview_path)])
            if result.returncode != 0 or not os.path.isfile(preview_path):
                details = result.stderr.strip() or "FFmpeg could not render the current frame."
                QMessageBox.critical(self, "Still frame", details[-3000:])
                return
        except Exception as ex:
            QMessageBox.critical(self, "Still frame", str(ex))
            return

        pixmap = QPixmap(preview_path)
        if pixmap.isNull():
            QMessageBox.critical(self, "Still frame", "The rendered frame could not be previewed.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Preview still frame")
        apply_native_titlebar(dlg)
        layout = QVBoxLayout(dlg)
        info = QLabel(f"Playhead: {fmt_t(self.t)}    •    {self.p.cw} × {self.p.ch}")
        info.setProperty("muted", True)
        info.setAlignment(Qt.AlignCenter)
        preview = QLabel()
        preview.setAlignment(Qt.AlignCenter)
        preview.setPixmap(pixmap.scaled(900, 560, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        layout.addWidget(info)
        layout.addWidget(preview, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Close")
        save = QPushButton("Export still frame...")
        save.setObjectName("primaryAction")
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)
        dlg.resize(min(980, pixmap.width() + 60), min(680, pixmap.height() + 130))
        cancel.clicked.connect(dlg.reject)

        def save_frame():
            default_name = f"{self.project_name()}_frame_{int(self.t * 1000):07d}ms.png"
            out, _ = QFileDialog.getSaveFileName(
                dlg, "Export still frame", default_name, "PNG image (*.png)")
            if not out:
                return
            if not out.lower().endswith(".png"):
                out += ".png"
            if any(os.path.normcase(os.path.abspath(out)) == os.path.normcase(os.path.abspath(m.path))
                   for m in self.p.media.values() if m.path):
                QMessageBox.warning(dlg, "Still frame", "Choose a new file name so a media source is not replaced.")
                return
            if not QImage(preview_path).save(out, "PNG"):
                QMessageBox.critical(dlg, "Still frame", "The image could not be saved.")
                return
            try:
                self.nav_media.setChecked(True)
                self.show_media_kind(None)
                self.add_media(out)
            except Exception as ex:
                QMessageBox.warning(dlg, "Still frame saved", f"Image saved, but could not be imported:\n{ex}")
                dlg.accept()
                return
            dlg.accept()
            QMessageBox.information(self, "Still frame exported",
                                    f"Saved and added to the media library:\n{out}")

        save.clicked.connect(save_frame)
        dlg.exec()

    def export(self):
        if not self.p.clips:
            QMessageBox.information(self, "Export", "Add some clips to the timeline first.")
            return
        if not self.ffmpeg:
            QMessageBox.critical(self, "ffmpeg not found",
                                 "Put ffmpeg.exe next to this program or install ffmpeg.")
            return
        settings = ExportSettingsDialog(self.p.cw, self.p.ch, self)
        if settings.exec() != QDialog.Accepted:
            return
        export_w, export_h, export_fps, container = settings.settings(self.p.cw, self.p.ch)
        labels = {"mp4": "MP4 (*.mp4)", "mkv": "MKV (*.mkv)",
                  "mov": "MOV (*.mov)", "webm": "WebM (*.webm)"}
        extension = "." + container
        out, _ = QFileDialog.getSaveFileName(self, "Export", "edited" + extension, labels[container])
        if not out:
            return
        if os.path.splitext(out)[1].lower() != extension:
            out = os.path.splitext(out)[0] + extension
        if any(os.path.abspath(out) == os.path.abspath(c.media.path) for c in self.p.clips):
            QMessageBox.warning(self, "Export", "Choose a different file name than a source file.")
            return
        if self.playing:
            self.pause()
        for c in self.p.clips:
            if c.media.kind == "text":          # text is rendered to a transparent PNG for ffmpeg
                path = os.path.join(self.tmp, f"text_{c.id}.png")
                render_text_image(c).save(path, "PNG")
                c.media.path = path
            elif c.media.kind == "brush":       # strokes are rasterized at the project canvas size
                path = os.path.join(self.tmp, f"brush_{c.id}.png")
                if not render_brush_image(c.brush, self.p.cw, self.p.ch).save(path, "PNG"):
                    QMessageBox.critical(self, "Export", f"Could not render brush layer '{c.media.name}'.")
                    return
                c.media.path = path
        args, self.total = self.p.export_args(out, export_w, export_h, export_fps, container=container)
        self.out, self.log = out, ""
        self.progress.setValue(0)
        self.btn_export.setEnabled(False)
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyRead.connect(self.on_ffmpeg_output)
        self.proc.finished.connect(self.on_export_done)
        self.proc.start(self.ffmpeg, args)

    def on_ffmpeg_output(self):
        text = bytes(self.proc.readAll()).decode(errors="ignore")
        self.log = (self.log + text)[-3000:]
        m = re.findall(r"time=(\d+):(\d+):([\d.]+)", text)
        if m:
            h, mi, s = m[-1]
            done = int(h) * 3600 + int(mi) * 60 + float(s)
            self.progress.setValue(min(99, int(done / max(self.total, 0.1) * 100)))

    def on_export_done(self, code, _status):
        self.btn_export.setEnabled(True)
        if code == 0:
            self.progress.setValue(100)
            ans = QMessageBox.question(self, "Export finished",
                                       "Done! Open the folder with the new video?")
            if ans == QMessageBox.Yes:
                QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(self.out)))
        else:
            QMessageBox.critical(self, "Export failed", self.log[-1500:])

    def closeEvent(self, e):
        if self.proc is not None and self.proc.state() != QProcess.NotRunning:
            QMessageBox.information(self, "Export running", "Please wait for the export to finish.")
            e.ignore()
            return
        if self.compound_job is not None and self.compound_job.state() != QProcess.NotRunning:
            QMessageBox.information(self, "Compound clip rendering", "Please wait for the compound clip to finish.")
            e.ignore()
            return
        if self.noise_jobs:
            QMessageBox.information(self, "Noise reduction running",
                                    "Please wait for background noise cancellation to finish.")
            e.ignore()
            return
        if self.dirty:
            ans = QMessageBox.question(
                self, "Save project?", f'Save changes to "{self.project_name()}" before closing?',
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if ans == QMessageBox.Cancel or (ans == QMessageBox.Save and not self.save_project()):
                e.ignore()
                return
        self.closing = True
        self.timer.stop()
        self.fx_timer.stop()
        self.toast_timer.stop()
        for j in list(self.jobs):
            j.kill()
        for v in list(self.views.values()):
            if v.player:
                try:
                    v.player.mediaStatusChanged.disconnect()
                except (RuntimeError, TypeError):
                    pass
            v.stop_players()
        self.views.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)
        super().closeEvent(e)
        self.closed.emit()


# ----------------------------------------------------------------- project manager
class ProjectManager(QWidget):
    """First window: make a new project or open one from the Saved Projects folder."""

    def __init__(self, launcher):
        super().__init__()
        self.setStyleSheet(APP_STYLE)
        self.setWindowIcon(QIcon(asset_path(os.path.join("assets", "f_clipper.ico"))))
        apply_native_titlebar(self)
        self.launcher = launcher
        self.setWindowTitle(APP_NAME + " - Projects")
        self.resize(820, 520)
        title = QLabel(APP_NAME)
        title.setStyleSheet("font-size: 28px; font-weight: bold; color: #f4f1fb;")
        brand = QLabel()
        brand.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        brand.setPixmap(QPixmap(asset_path(os.path.join("assets", "f_clipper_logo.png")))
                        .scaled(180, 140, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        sub = QLabel("Start a new project or continue where you left off.")
        sub.setProperty("muted", True)
        sub.setWordWrap(True)
        b_new, b_open = QPushButton("New project..."), QPushButton("Open project...")
        for b in (b_new, b_open):
            b.setMinimumHeight(60)
            b.setStyleSheet("font-size: 16px;")
        self.folder_lbl = QLabel()
        self.folder_lbl.setProperty("muted", True)
        self.folder_lbl.setWordWrap(True)
        b_folder = QPushButton("Show the Saved Projects folder")
        left = QVBoxLayout()
        left.setContentsMargins(20, 20, 20, 20)
        left.setSpacing(12)
        left.addWidget(brand)
        left.addWidget(title)
        left.addWidget(sub)
        left.addSpacing(24)
        left.addWidget(b_new)
        left.addWidget(b_open)
        left.addStretch(1)
        left.addWidget(self.folder_lbl)
        left.addWidget(b_folder)
        left_w = QWidget()
        left_w.setObjectName("projectBrandPanel")
        left_w.setLayout(left)
        left_w.setFixedWidth(320)

        self.listw = QListWidget()
        self.listw.setStyleSheet("QListWidget::item { padding: 8px; }")
        b_sel, b_del = QPushButton("Open selected"), QPushButton("Delete project")
        row = QHBoxLayout()
        row.addWidget(b_sel)
        row.addWidget(b_del)
        right = QVBoxLayout()
        right.addWidget(QLabel("<b>Your projects</b>  (double-click to open)"))
        right.addWidget(self.listw, 1)
        right.addLayout(row)
        right_w = QWidget()
        right_w.setObjectName("projectListPanel")
        right.setContentsMargins(18, 18, 18, 18)
        right.setSpacing(12)
        right_w.setLayout(right)

        root = QHBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(24)
        root.addWidget(left_w)
        root.addWidget(right_w, 1)

        b_new.clicked.connect(launcher.new_project)
        b_open.clicked.connect(launcher.open_dialog)
        b_folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(saved_dir())))
        b_sel.clicked.connect(lambda: self.open_item(self.listw.currentItem()))
        b_del.clicked.connect(self.delete_selected)
        self.listw.itemDoubleClicked.connect(self.open_item)
        apply_theme_to_widget_styles(self)

    def refresh(self):
        self.folder_lbl.setText(f"Projects are always saved in:\n{saved_dir()}")
        self.listw.clear()
        paths = list_projects()
        for path in paths:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(path)))
            item = QListWidgetItem(f"{os.path.splitext(os.path.basename(path))[0]}\nLast saved: {when}")
            item.setData(Qt.UserRole, path)
            self.listw.addItem(item)
        if not paths:
            empty = QListWidgetItem("No projects yet.\nClick \"New project...\" to begin.")
            empty.setFlags(Qt.NoItemFlags)
            self.listw.addItem(empty)

    def open_item(self, item):
        path = item.data(Qt.UserRole) if item else None
        if path:
            self.launcher.start(path)

    def delete_selected(self):
        item = self.listw.currentItem()
        path = item.data(Qt.UserRole) if item else None
        if not path:
            return
        name = os.path.splitext(os.path.basename(path))[0]
        ans = QMessageBox.question(
            self, "Delete project",
            f'Delete the project "{name}"?\n\nThis only deletes the project file. Your imported '
            f"video, image and audio files are not touched.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ans == QMessageBox.Yes:
            try:
                os.remove(path)
            except OSError as ex:
                QMessageBox.critical(self, "Cannot delete", str(ex))
            self.refresh()


class Launcher:
    """Owns the project manager window and the editor window."""

    def __init__(self):
        self.manager = ProjectManager(self)
        self.editor = None
        self.restart_path = None

    def request_restart(self, project_path):
        self.restart_path = os.path.abspath(project_path)

    def cancel_restart(self):
        self.restart_path = None

    def show_manager(self):
        self.manager.refresh()
        self.manager.show()
        self.manager.raise_()
        self.manager.activateWindow()

    def new_project(self):
        text = "My project"
        while True:
            name, ok = QInputDialog.getText(self.manager, "New project", "Project name:", text=text)
            if not ok:
                return
            name = safe_name(name)
            if not name:
                QMessageBox.warning(self.manager, "New project", "Please type a project name.")
            elif name_taken(name):
                QMessageBox.warning(self.manager, "New project",
                                    f'A project named "{name}" already exists. Pick another name.')
                text = name
            else:
                break
        path = os.path.join(saved_dir(), name + NEW_EXT)
        try:
            write_new_project(path)
        except OSError as ex:
            QMessageBox.critical(self.manager, "Cannot create project", f"{path}\n\n{ex}")
            return
        self.start(path)

    def open_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self.manager, "Open project", saved_dir(), PROJECT_FILTER)
        if path:
            self.start(path)

    def start(self, path):
        try:
            data = read_project(path)
        except Exception as ex:
            QMessageBox.critical(self.manager, "Cannot open project", f"{path}\n\n{ex}")
            return
        in_saved = (os.path.normcase(os.path.dirname(os.path.abspath(path)))
                    == os.path.normcase(os.path.abspath(saved_dir())))
        if not in_saved:   # projects always live in the Saved Projects folder
            base = os.path.splitext(os.path.basename(path))[0]
            dest = os.path.join(saved_dir(), unique_name(base) + NEW_EXT)
            try:
                shutil.copy2(path, dest)
            except OSError as ex:
                QMessageBox.critical(self.manager, "Cannot open project", f"{path}\n\n{ex}")
                return
            QMessageBox.information(
                self.manager, "Project copied",
                f"Projects are always kept in the Saved Projects folder, so a copy of this "
                f"project was placed there:\n{dest}")
            path = dest
        try:
            ed = Editor(path, data)
            ed.launcher = self
        except Exception as ex:
            # Keep the project manager usable if editor initialization fails,
            # and surface enough detail to diagnose packaged-build issues.
            self.manager.show()
            self.manager.raise_()
            self.manager.activateWindow()
            message = QMessageBox(self.manager)
            message.setIcon(QMessageBox.Critical)
            message.setWindowTitle("Cannot open editor")
            message.setText(f"{path}\n\n{type(ex).__name__}: {ex}")
            message.setDetailedText(traceback.format_exc())
            message.exec()
            return
        ed.closed.connect(self.on_editor_closed)
        self.editor = ed
        self.manager.hide()
        ed.showMaximized()

    def on_editor_closed(self):
        self.editor = None
        if self.restart_path:
            project_path, self.restart_path = self.restart_path, None
            frozen = getattr(sys, "frozen", False)
            command = ([sys.executable, project_path] if frozen
                       else [sys.executable, os.path.abspath(__file__), project_path])
            environment = os.environ.copy()
            if frozen:
                # A restarted one-file build must unpack to its own temporary folder.
                # Otherwise the new process can inherit the old _MEI directory, which
                # PyInstaller removes when this process exits.
                environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
            try:
                subprocess.Popen(command, cwd=app_dir(), env=environment)
            except OSError as ex:
                self.show_manager()
                QMessageBox.critical(self.manager, "Could not restart F-Clipper", str(ex))
                return
            self.manager.hide()
            QApplication.quit()
            return
        self.show_manager()      # closing the editor always brings the project manager back


if __name__ == "__main__":
    app = QApplication(sys.argv)
    _refresh_cursor_override()
    NOTIFICATION_SOUND_CONTROLLER = NotificationSoundController(app)
    app.setStyleSheet(APP_STYLE)
    app.setWindowIcon(QIcon(asset_path(os.path.join("assets", "f_clipper.ico"))))
    launcher = Launcher()
    arg = next((a for a in sys.argv[1:] if a.lower().endswith(PROJECT_EXTS) and os.path.isfile(a)), None)
    if arg:
        launcher.start(os.path.abspath(arg))
    else:
        launcher.show_manager()
    sys.exit(app.exec())
