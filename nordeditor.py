#!/usr/bin/env python3
"""
NordEditor — A clean PyQt5 text editor
Features: Multiple tabs, syntax highlighting, line numbers,
          find & replace, word count, colour themes, a built-in terminal
          and proper UTF-8 clipboard handling.

Files: nordeditor.py (this), themes.py (colour themes), terminal.py
       (the terminal panel).

Requirements:
    pip install PyQt5 pyte
    # or on Ubuntu/Debian:
    # sudo apt install python3-pyqt5 python3-pyte
"""

__version__ = "0.2.0"

import sys
import os
import re
import stat
import codecs
import tempfile
import traceback
from collections import namedtuple

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QTabWidget, QWidget, QVBoxLayout,
    QHBoxLayout, QPlainTextEdit, QTextEdit, QAction, QFileDialog, QMessageBox,
    QToolBar, QLabel, QLineEdit, QPushButton, QDialog, QCheckBox,
    QStatusBar, QFrame, QComboBox, QSplitter, QActionGroup, QToolButton
)
from PyQt5.QtGui import (
    QFont, QColor, QPainter, QTextFormat, QSyntaxHighlighter,
    QTextCharFormat, QFontMetrics, QPalette, QKeySequence, QIcon,
    QTextCursor, QClipboard, QTextDocument
)
from PyQt5.QtCore import (
    Qt, QRect, QSize, QTimer, pyqtSignal, QMimeData, QSettings
)

from assets import themes
from assets import terminal


# Files bigger than this open without syntax highlighting (it can still be
# switched on from the language box in the toolbar).
LARGE_FILE_BYTES = 5 * 1024 * 1024

# The process umask, read once, so new files get normal permissions.
_UMASK = os.umask(0)
os.umask(_UMASK)


# ─────────────────────────────────────────────
#  RESOURCE PATH HELPER
#  Works both during development and when
#  frozen by PyInstaller (--onefile / --onedir)
# ─────────────────────────────────────────────
def _resource_path(relative: str) -> str:
    """Return absolute path to a bundled resource.

    During normal execution ``__file__`` is used as the base.
    When frozen by PyInstaller the temporary extraction folder
    ``sys._MEIPASS`` is used instead.
    """
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)


# ─────────────────────────────────────────────
#  THEME
#  The active colour theme. MainWindow.set_theme() replaces it and asks
#  every widget to repaint; widgets read colours from T when they draw.
#  Themes are defined in themes.py.
# ─────────────────────────────────────────────
T = themes.DEFAULT_THEME


def _mono_font(size=11):
    """The editor's monospace font, with fallbacks."""
    for family in ("JetBrains Mono", "Fira Code", "Ubuntu Mono", "DejaVu Sans Mono"):
        font = QFont(family, size)
        if font.exactMatch():
            break
    else:
        font = QFont("Monospace", size)
    font.setStyleHint(QFont.Monospace)
    return font


# ─────────────────────────────────────────────
#  SYNTAX HIGHLIGHTER
# ─────────────────────────────────────────────
def _rx(pattern):
    """Compile a highlighter pattern (cached, so switching language is cheap)."""
    rx = _RX_CACHE.get(pattern)
    if rx is None:
        rx = _RX_CACHE[pattern] = re.compile(pattern)
    return rx


_RX_CACHE = {}


def _words(words):
    """One alternation pattern for a whole word list (one scan instead of N)."""
    return r"\b(?:" + "|".join(re.escape(w) for w in words) + r")\b"


_ASTRAL = re.compile("[\U00010000-\U0010FFFF]")


def _utf16_offsets(text):
    """Map Python string indices to Qt (UTF-16) positions.

    Returns None when they are the same, which is every line without emoji
    or other characters outside the Basic Multilingual Plane.
    """
    if text.isascii() or not _ASTRAL.search(text):
        return None
    offsets, pos = [], 0
    for ch in text:
        offsets.append(pos)
        pos += 2 if ord(ch) > 0xFFFF else 1
    offsets.append(pos)
    return offsets


# A "span" is a string or comment. Spans are found left to right, so a "#"
# inside a string is not a comment and a quote inside a comment is not a
# string.
#   kind  "line"   : from start to the end of the line (line comments)
#         "single" : the start pattern matches the whole span
#         "multi"  : runs until the `end` pattern, possibly over many lines;
#                    `state` is the block state used while inside it (> 0)
Span = namedtuple("Span", "kind start fmt end state")
Span.__new__.__defaults__ = (None, 0)

PY_KEYWORDS = [
    "False", "None", "True", "and", "as", "assert", "async", "await",
    "break", "class", "continue", "def", "del", "elif", "else", "except",
    "finally", "for", "from", "global", "if", "import", "in", "is",
    "lambda", "nonlocal", "not", "or", "pass", "raise", "return",
    "try", "while", "with", "yield", "match", "case",
]
PY_BUILTINS = [
    "abs", "all", "any", "bin", "bool", "bytes", "callable", "chr",
    "dict", "dir", "divmod", "enumerate", "eval", "exec", "filter",
    "float", "format", "frozenset", "getattr", "globals", "hasattr",
    "hash", "help", "hex", "id", "input", "int", "isinstance",
    "issubclass", "iter", "len", "list", "locals", "map", "max",
    "min", "next", "object", "oct", "open", "ord", "pow", "print",
    "property", "range", "repr", "reversed", "round", "set", "setattr",
    "slice", "sorted", "staticmethod", "classmethod", "str", "sum",
    "super", "tuple", "type", "vars", "zip", "self", "cls",
]
JS_KEYWORDS = [
    "break", "case", "catch", "class", "const", "continue", "debugger",
    "default", "delete", "do", "else", "export", "extends", "finally",
    "for", "function", "if", "import", "in", "instanceof", "let", "new",
    "return", "static", "super", "switch", "this", "throw", "try",
    "typeof", "var", "void", "while", "with", "yield", "async", "await",
    "of", "from", "null", "undefined", "true", "false",
    # TypeScript
    "interface", "type", "enum", "implements", "private", "public",
    "protected", "readonly", "as",
]
BASH_KEYWORDS = [
    "if", "then", "else", "elif", "fi", "for", "while", "do", "done",
    "case", "esac", "function", "return", "exit", "in", "select", "until",
    "echo", "export", "local", "source", "alias", "unset", "set",
    "readonly", "declare", "shift", "trap", "cd", "test",
]

NUMBER = (r"\b(?:0[xX][0-9a-fA-F_]+|0[oO][0-7_]+|0[bB][01_]+"
          r"|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?[jJlL]?)\b")


class SyntaxHighlighter(QSyntaxHighlighter):
    """Multi-language syntax highlighter (Python, JS, HTML, CSS, JSON, Bash).

    Per line it runs a handful of combined patterns instead of one pattern
    per keyword, then scans strings and comments left to right.
    """

    LANGUAGES = ["plain", "python", "javascript", "html", "css", "json", "bash"]

    RULES_BY_EXT = {
        "py": "python",     "pyw": "python",
        "js": "javascript", "ts": "javascript",
        "jsx": "javascript", "tsx": "javascript",
        "mjs": "javascript", "cjs": "javascript",
        "html": "html",     "htm": "html",     "xml": "html",  "svg": "html",
        "css": "css",       "scss": "css",     "sass": "css",
        "json": "json",     "jsonc": "json",
        "sh": "bash",       "bash": "bash",    "zsh": "bash",
        # plain text variants — no highlighting
        "txt": "plain",     "md": "plain",     "rst": "plain",
        "toml": "plain",    "yaml": "plain",   "yml": "plain",
        "ini": "plain",     "log": "plain",    "csv": "plain",
    }

    def __init__(self, document, language="plain"):
        # Start detached: a "plain" document gets no per-line Python calls.
        super().__init__(None)
        self._doc = document
        self.language = None
        self._tokens = []          # (regex, format, capture group)
        self._spans = []           # Span tuples, in priority order
        self._post = []            # token rules applied after spans
        self._multi = {}           # block state -> Span
        self._off = None
        self.set_language(language)

    # ── rule construction ──
    @staticmethod
    def _fmt(color, bold=False, italic=False):
        f = QTextCharFormat()
        f.setForeground(QColor(color))
        if bold:
            f.setFontWeight(QFont.Bold)
        if italic:
            f.setFontItalic(True)
        return f

    def set_language(self, language):
        if language not in self.LANGUAGES:
            language = "plain"
        if language == self.language:
            return
        self.language = language
        self._build_rules()
        if language == "plain":
            self.setDocument(None)        # also clears the old colours
        elif self.document() is self._doc:
            self.rehighlight()
        else:
            self.setDocument(self._doc)   # Qt highlights the whole document

    def apply_theme(self):
        """Rebuild the colour formats from the current theme."""
        self._build_rules()
        if self.document() is not None:
            self.rehighlight()

    def _build_rules(self):
        F = self._fmt
        kw        = F(T.keyword, bold=True)
        builtin   = F(T.builtin)
        string    = F(T.string)
        comment   = F(T.comment, italic=True)
        number    = F(T.number)
        decorator = F(T.type)
        func      = F(T.function, bold=True)
        klass     = F(T.type, bold=True)

        tokens, spans, post = [], [], []
        lang = self.language

        if lang == "python":
            p = r"(?:\b[rRbBuUfF]{1,2})?"          # string prefixes: f"", rb"" …
            tokens = [
                (_rx(_words(PY_KEYWORDS)), kw, 0),
                (_rx(_words(PY_BUILTINS)), builtin, 0),
                (_rx(NUMBER), number, 0),
                (_rx(r"^\s*@[\w.]+"), decorator, 0),
                (_rx(r"\bdef\s+(\w+)"), func, 1),
                (_rx(r"\bclass\s+(\w+)"), klass, 1),
            ]
            spans = [
                Span("multi", _rx(p + '"""'), string, _rx('"""'), 1),
                Span("multi", _rx(p + "'''"), string, _rx("'''"), 2),
                Span("single", _rx(p + r'"(?:[^"\\]|\\.)*"?'), string),
                Span("single", _rx(p + r"'(?:[^'\\]|\\.)*'?"), string),
                Span("line", _rx("#"), comment),
            ]

        elif lang == "javascript":
            tokens = [
                (_rx(_words(JS_KEYWORDS)), kw, 0),
                (_rx(NUMBER), number, 0),
                (_rx(r"\bfunction\s*\*?\s*(\w+)"), func, 1),
                (_rx(r"\b(\w+)\s*(?==\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>)"), func, 1),
                (_rx(r"\bclass\s+(\w+)"), klass, 1),
            ]
            spans = [
                Span("multi", _rx(r"/\*"), comment, _rx(r"\*/"), 1),
                Span("multi", _rx("`"), string, _rx(r"(?<!\\)`"), 2),
                Span("single", _rx(r'"(?:[^"\\]|\\.)*"?'), string),
                Span("single", _rx(r"'(?:[^'\\]|\\.)*'?"), string),
                Span("line", _rx("//"), comment),
            ]

        elif lang == "html":
            tag = F(T.tag)
            tokens = [
                (_rx(r"</?[A-Za-z][\w:.-]*"), tag, 0),
                (_rx(r"<![A-Za-z]+"), tag, 0),
                (_rx(r"/?>"), tag, 0),
                (_rx(r"\b[\w:-]+(?=\s*=)"), F(T.type), 0),
                (_rx(r"&#?\w+;"), number, 0),
            ]
            spans = [
                Span("multi", _rx("<!--"), comment, _rx("-->"), 1),
                # only quoted attribute values, not quotes in page text
                Span("single", _rx(r'(?<==)\s*"[^"]*"?'), string),
                Span("single", _rx(r"(?<==)\s*'[^']*'?"), string),
            ]

        elif lang == "css":
            tokens = [
                (_rx(r"[\w-]+(?=\s*:)"), builtin, 0),                  # property
                (_rx(r"(?<=:)\s*[^;{}]+(?=;|\s*$|\})"), string, 0),    # value
                (_rx(r"[.#]?[A-Za-z_*][\w-]*(?=[^{};]*\{)"), klass, 0),
                (_rx(r"@[\w-]+|!important"), kw, 0),
            ]
            spans = [
                Span("multi", _rx(r"/\*"), comment, _rx(r"\*/"), 1),
                Span("single", _rx(r'"(?:[^"\\]|\\.)*"?'), string),
                Span("single", _rx(r"'(?:[^'\\]|\\.)*'?"), string),
            ]

        elif lang == "json":
            tokens = [
                (_rx(r"-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b"), number, 0),
                (_rx(r"\b(?:true|false|null)\b"), kw, 0),
            ]
            spans = [
                Span("single", _rx(r'"(?:[^"\\]|\\.)*"?'), string),
                Span("multi", _rx(r"/\*"), comment, _rx(r"\*/"), 1),   # jsonc
                Span("line", _rx("//"), comment),                      # jsonc
            ]
            post = [(_rx(r'"(?:[^"\\]|\\.)*"(?=\s*:)'), builtin, 0)]  # keys

        elif lang == "bash":
            var = F(T.function)
            tokens = [
                (_rx(_words(BASH_KEYWORDS)), kw, 0),
                (_rx(r"\b\d+\b"), number, 0),
                (_rx(r"\$\{[^}]*\}|\$\w+|\$[@#?$!*-]"), var, 0),
                (_rx(r"^\s*(?:function\s+)?([\w-]+)\s*\(\)"), func, 1),
            ]
            spans = [
                Span("single", _rx(r'"(?:[^"\\]|\\.)*"?'), string),
                Span("single", _rx(r"'[^']*'?"), string),
                # "#" starts a comment only at line start or after whitespace
                Span("line", _rx(r"(?<![^\s])#"), comment),
            ]

        self._tokens, self._spans, self._post = tokens, spans, post
        self._multi = {s.state: s for s in spans if s.kind == "multi"}

    # ── highlighting ──
    # Patterns run on the Python string (Python's `re` is fast and needs no
    # Qt objects per match); positions are mapped to Qt's UTF-16 positions
    # only on the rare lines that need it.
    def _set(self, start, end, fmt):
        off = self._off
        if off is not None:
            start, end = off[start], off[end]
        if end > start:
            self.setFormat(start, end - start, fmt)

    def _apply_tokens(self, rules, text):
        for rx, fmt, group in rules:
            for m in rx.finditer(text):
                self._set(m.start(group), m.end(group), fmt)

    def highlightBlock(self, text):
        self._off = _utf16_offsets(text)
        self._apply_tokens(self._tokens, text)
        self._apply_spans(text)
        if self._post:
            self._apply_tokens(self._post, text)

    def _apply_spans(self, text):
        self.setCurrentBlockState(0)
        n = len(text)
        pos = 0

        # Continue a string / comment that began on an earlier line.
        prev = self.previousBlockState()
        if prev in self._multi:
            span = self._multi[prev]
            m = span.end.search(text)
            if m is None:
                self._set(0, n, span.fmt)
                self.setCurrentBlockState(prev)
                return
            pos = m.end()
            self._set(0, pos, span.fmt)

        spans = self._spans
        nxt = [None] * len(spans)     # cached next match per span (False = none)
        while pos < n:
            best = best_m = None
            best_start = n
            for i, span in enumerate(spans):
                m = nxt[i]
                if m is False:
                    continue
                if m is None or m.start() < pos:
                    m = span.start.search(text, pos)
                    if m is None:
                        nxt[i] = False
                        continue
                    nxt[i] = m
                if m.start() < best_start:              # earlier rule wins ties
                    best, best_m, best_start = span, m, m.start()
            if best is None:
                break

            if best.kind == "line":
                self._set(best_start, n, best.fmt)
                return
            if best.kind == "single":
                end = best_m.end()
            else:
                m2 = best.end.search(text, best_m.end())
                if m2 is None:
                    self._set(best_start, n, best.fmt)
                    self.setCurrentBlockState(best.state)
                    return
                end = m2.end()
            self._set(best_start, end, best.fmt)
            pos = max(end, pos + 1)


# ─────────────────────────────────────────────
#  LINE NUMBER AREA
# ─────────────────────────────────────────────
class LineNumberArea(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.line_number_area_width(), 0)

    def paintEvent(self, event):
        self.editor.line_number_area_paint_event(event)


# ─────────────────────────────────────────────
#  FILE HELPERS
# ─────────────────────────────────────────────
def _decode(data):
    """Decode file bytes without losing anything.

    Returns (text, encoding, newline). Text that is not valid UTF-8 is read
    as Latin-1, which maps every byte to a character, so saving it again
    writes back exactly the same bytes.
    """
    if data.startswith(codecs.BOM_UTF8):
        encoding = "utf-8-sig"
    else:
        encoding = "utf-8"
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError:
        encoding = "latin-1"
        text = data.decode(encoding)

    crlf = text.count("\r\n")
    newline = "\r\n" if crlf and crlf * 2 >= text.count("\n") else "\n"
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text, encoding, newline


def _atomic_write(path, data):
    """Write bytes so that a crash or a full disk never leaves a half file.

    The data goes to a temporary file in the same folder, which then replaces
    the original in one step. Symlinks are followed and permissions kept.
    """
    real = os.path.realpath(path)
    folder = os.path.dirname(real) or "."
    try:
        fd, tmp = tempfile.mkstemp(
            prefix="." + os.path.basename(real) + ".", suffix=".tmp", dir=folder
        )
    except OSError:
        # Folder not writable (but maybe the file is): write in place.
        with open(real, "wb") as f:
            f.write(data)
        return

    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            mode = stat.S_IMODE(os.stat(real).st_mode)
        except FileNotFoundError:
            mode = 0o666 & ~_UMASK
        os.chmod(tmp, mode)
        os.replace(tmp, real)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


ENCODING_LABELS = {"utf-8": "UTF-8", "utf-8-sig": "UTF-8 BOM", "latin-1": "Latin-1"}


# ─────────────────────────────────────────────
#  CODE EDITOR (single pane)
# ─────────────────────────────────────────────
class CodeEditor(QPlainTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._filepath = None
        self._gutter_width = -1
        self.encoding = "utf-8"
        self.newline = "\n"
        self.large_file = False

        self._setup_appearance()

        self.line_number_area = LineNumberArea(self)
        self.blockCountChanged.connect(self._update_line_number_width)
        self.updateRequest.connect(self._update_line_number_area)
        self.cursorPositionChanged.connect(self._highlight_current_line)
        self._update_line_number_width(0)
        self._highlight_current_line()

        self.highlighter = SyntaxHighlighter(self.document(), "plain")

    @property
    def language(self):
        return self.highlighter.language

    def set_language(self, language):
        self.highlighter.set_language(language)

    def _setup_appearance(self):
        font = _mono_font()
        self.setFont(font)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setTabStopDistance(QFontMetrics(font).horizontalAdvance(' ') * 4)
        self.apply_theme()

    def apply_theme(self):
        """Recolour the editor from the current theme."""
        palette = self.palette()
        palette.setColor(QPalette.Base, QColor(T.editor_bg))
        palette.setColor(QPalette.Text, QColor(T.text))
        palette.setColor(QPalette.Highlight, QColor(T.selection))
        palette.setColor(QPalette.HighlightedText, QColor(T.text))
        self.setPalette(palette)

        self.setStyleSheet(f"""
            QPlainTextEdit {{
                background-color: {T.editor_bg};
                color: {T.text};
                border: none;
                selection-background-color: {T.selection};
                selection-color: {T.text};
            }}
        """)
        if hasattr(self, "highlighter"):
            self.highlighter.apply_theme()
            self._highlight_current_line()
            self.line_number_area.update()

    # ── clipboard: always use UTF-8 plain text ──
    def insertFromMimeData(self, source):
        """Override to ensure pasted text is always clean UTF-8 plain text."""
        if source.hasText():
            text = source.text()
            cursor = self.textCursor()
            cursor.insertText(text)
        else:
            super().insertFromMimeData(source)

    def copy(self):
        """Override copy to put ONLY clean UTF-8 plain text on clipboard — no HTML."""
        cursor = self.textCursor()
        if cursor.hasSelection():
            text = cursor.selectedText().replace('\u2029', '\n')
            mime = QMimeData()
            mime.setText(text)
            clipboard = QApplication.clipboard()
            clipboard.setMimeData(mime, QClipboard.Clipboard)
            mime2 = QMimeData()
            mime2.setText(text)
            clipboard.setMimeData(mime2, QClipboard.Selection)

    def cut(self):
        self.copy()
        self.textCursor().removeSelectedText()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Tab:
            cursor = self.textCursor()
            cursor.insertText("    ")
            return
        super().keyPressEvent(event)

    # ── line numbers ──
    def line_number_area_width(self):
        digits = len(str(max(1, self.blockCount())))
        space = 16 + self.fontMetrics().horizontalAdvance('9') * digits
        return space

    def _update_line_number_width(self, _=0):
        width = self.line_number_area_width()
        if width != self._gutter_width:        # avoid a relayout per line
            self._gutter_width = width
            self.setViewportMargins(width, 0, 0, 0)

    def _update_line_number_area(self, rect, dy):
        if dy:
            self.line_number_area.scroll(0, dy)
        else:
            self.line_number_area.update(
                0, rect.y(), self.line_number_area.width(), rect.height()
            )
        if rect.contains(self.viewport().rect()):
            self._update_line_number_width(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cr = self.contentsRect()
        self.line_number_area.setGeometry(
            QRect(cr.left(), cr.top(), self.line_number_area_width(), cr.height())
        )

    def line_number_area_paint_event(self, event):
        painter = QPainter(self.line_number_area)
        painter.fillRect(event.rect(), QColor(T.panel))

        block       = self.firstVisibleBlock()
        block_num   = block.blockNumber()
        top         = int(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom      = top + int(self.blockBoundingRect(block).height())
        current_line = self.textCursor().blockNumber()

        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                painter.setPen(QColor(T.accent if block_num == current_line else T.muted))
                painter.drawText(
                    0, top,
                    self.line_number_area.width() - 6,
                    self.fontMetrics().height(),
                    Qt.AlignRight, str(block_num + 1),
                )
            block     = block.next()
            top       = bottom
            bottom    = top + int(self.blockBoundingRect(block).height())
            block_num += 1

    def _highlight_current_line(self):
        selections = []
        if not self.isReadOnly():
            sel = QTextEdit.ExtraSelection()
            sel.format.setBackground(QColor(T.current_line))
            sel.format.setProperty(QTextFormat.FullWidthSelection, True)
            sel.cursor = self.textCursor()
            sel.cursor.clearSelection()
            selections.append(sel)
        self.setExtraSelections(selections)

    # ── file helpers ──
    @property
    def filepath(self):
        return self._filepath

    @filepath.setter
    def filepath(self, path):
        self._filepath = path
        ext  = os.path.splitext(path)[1].lstrip('.').lower() if path else ""
        lang = SyntaxHighlighter.RULES_BY_EXT.get(ext, "plain")
        if self.large_file:
            lang = "plain"
        self.set_language(lang)

    @property
    def encoding_label(self):
        eol = "CRLF" if self.newline == "\r\n" else "LF"
        return f"{ENCODING_LABELS.get(self.encoding, self.encoding)} · {eol}"

    def load_file(self, path):
        """Load a file. Raises OSError if it cannot be read."""
        with open(path, "rb") as f:
            data = f.read()
        text, self.encoding, self.newline = _decode(data)
        self.large_file = len(data) > LARGE_FILE_BYTES
        # Text goes in while the highlighter is detached, then the language
        # is set, so the document is highlighted once, not twice.
        self.setPlainText(text)
        self.filepath = path
        self.document().setModified(False)

    def save_file(self, path=None):
        """Save to `path` (or the current file).

        Raises OSError if writing fails and UnicodeEncodeError if the text
        does not fit the file's encoding. On failure nothing is changed.
        """
        target = path or self._filepath
        if not target:
            return False
        text = self.toPlainText()
        if self.newline != "\n":
            text = text.replace("\n", self.newline)
        data = text.encode(self.encoding)
        _atomic_write(target, data)
        if target != self._filepath:
            self.filepath = target
        self.document().setModified(False)
        return True


# ─────────────────────────────────────────────
#  FIND & REPLACE BAR
# ─────────────────────────────────────────────
class FindBar(QFrame):
    closed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("findBar")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(6)

        self.find_input    = QLineEdit()
        self.find_input.setPlaceholderText("Find…")
        self.find_input.setMinimumWidth(180)

        self.replace_input = QLineEdit()
        self.replace_input.setPlaceholderText("Replace…")
        self.replace_input.setMinimumWidth(180)

        self.case_cb       = QCheckBox("Aa")
        self.case_cb.setToolTip("Case sensitive")

        self.prev_btn      = QPushButton("▲")
        self.next_btn      = QPushButton("▼")
        self.replace_btn   = QPushButton("Replace")
        self.replace_all_btn = QPushButton("All")
        close_btn          = QPushButton("✕")
        close_btn.setObjectName("findClose")

        self.match_label = QLabel("")

        for w in [
            QLabel("Find:"), self.find_input, self.prev_btn, self.next_btn,
            self.case_cb, QLabel("Replace:"), self.replace_input,
            self.replace_btn, self.replace_all_btn, self.match_label,
        ]:
            layout.addWidget(w)
        layout.addStretch()
        layout.addWidget(close_btn)

        self.prev_btn.clicked.connect(lambda: self._search(forward=False))
        self.next_btn.clicked.connect(lambda: self._search(forward=True))
        self.replace_btn.clicked.connect(self._replace_one)
        self.replace_all_btn.clicked.connect(self._replace_all)
        close_btn.clicked.connect(self._close)
        self.find_input.textChanged.connect(lambda: self._search(forward=True, from_top=True))
        self.find_input.returnPressed.connect(lambda: self._search(forward=True))

        self._editor = None
        self._label_role = "ok"
        self.apply_theme()

    def apply_theme(self):
        self.setStyleSheet(f"""
            #findBar {{
                background: {T.current_line};
                border-top: 1px solid {T.border};
            }}
            QLineEdit {{
                background: {T.editor_bg};
                color: {T.text};
                border: 1px solid {T.border};
                border-radius: 4px;
                padding: 3px 8px;
                font-family: 'JetBrains Mono', 'Fira Code', monospace;
                selection-background-color: {T.selection};
                selection-color: {T.text};
            }}
            QLineEdit:focus {{ border-color: {T.accent}; }}
            QPushButton {{
                background: {T.panel};
                color: {T.text};
                border: 1px solid {T.border};
                border-radius: 4px;
                padding: 3px 10px;
                min-width: 28px;
            }}
            QPushButton:hover {{ background: {T.border}; color: {T.accent}; }}
            QPushButton#findClose {{ color: {T.error}; border: none; background: transparent; }}
            QPushButton#findClose:hover {{ color: {T.text}; }}
            QCheckBox {{ color: {T.muted}; }}
            QLabel {{ color: {T.muted}; font-size: 12px; }}
        """)
        self._set_label_role(self._label_role)

    def _set_label_role(self, role):
        self._label_role = role
        color = {"ok": T.ok, "error": T.error, "warn": T.warn}[role]
        self.match_label.setStyleSheet(f"color: {color};")

    def set_editor(self, editor):
        self._editor = editor

    def _flags(self):
        flags = QTextDocument.FindFlags()
        if self.case_cb.isChecked():
            flags |= QTextDocument.FindCaseSensitively
        return flags

    def _search(self, forward=True, from_top=False):
        if not self._editor:
            return
        needle = self.find_input.text()
        if not needle:
            self.match_label.setText("")
            return
        flags = self._flags()
        if not forward:
            flags |= QTextDocument.FindBackward
        cursor = self._editor.textCursor()
        if from_top:
            cursor.movePosition(QTextCursor.Start)
            self._editor.setTextCursor(cursor)
        found = self._editor.find(needle, flags)
        if not found:
            cursor = self._editor.textCursor()
            if forward:
                cursor.movePosition(QTextCursor.Start)
            else:
                cursor.movePosition(QTextCursor.End)
            self._editor.setTextCursor(cursor)
            self._editor.find(needle, flags)
        # count matches
        doc   = self._editor.document()
        tmp   = doc.find(needle, 0, self._flags())
        count = 0
        while not tmp.isNull():
            count += 1
            tmp = doc.find(needle, tmp, self._flags())
        self.match_label.setText(
            f"{count} match{'es' if count != 1 else ''}" if count else "No matches"
        )
        self._set_label_role("ok" if count else "error")

    def _replace_one(self):
        if not self._editor:
            return
        cursor = self._editor.textCursor()
        if cursor.hasSelection():
            cursor.insertText(self.replace_input.text())
        self._search(forward=True)

    def _replace_all(self):
        """Replace every match as one undoable step (Ctrl+Z restores it all).

        Replacement text is inserted literally, so backslashes and other
        special characters are safe.
        """
        if not self._editor:
            return
        needle      = self.find_input.text()
        replacement = self.replace_input.text()
        if not needle:
            return
        doc   = self._editor.document()
        flags = self._flags()
        group = QTextCursor(doc)
        group.beginEditBlock()
        count = 0
        found = doc.find(needle, 0, flags)
        while not found.isNull():
            found.insertText(replacement)   # cursor ends after the new text
            count += 1
            found = doc.find(needle, found, flags)
        group.endEditBlock()
        self.match_label.setText(f"Replaced {count}")
        self._set_label_role("warn")

    def _close(self):
        self.hide()
        self.closed.emit()
        if self._editor:
            self._editor.setFocus()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self._close()
        super().keyPressEvent(event)


# ─────────────────────────────────────────────
#  TAB WIDGET WRAPPER
# ─────────────────────────────────────────────
class EditorTab(QWidget):
    def __init__(self, display_name, parent=None):
        super().__init__(parent)
        self.display_name = display_name
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.editor   = CodeEditor()
        self.find_bar = FindBar()
        self.find_bar.hide()
        self.find_bar.set_editor(self.editor)

        layout.addWidget(self.editor)
        layout.addWidget(self.find_bar)

    def is_modified(self):
        return self.editor.document().isModified()

    def apply_theme(self):
        self.editor.apply_theme()
        self.find_bar.apply_theme()

    def show_find(self):
        self.find_bar.show()
        self.find_bar.find_input.setFocus()
        self.find_bar.find_input.selectAll()


def count_words(text):
    """Words are runs of non-whitespace (the same rule `wc -w` uses)."""
    return len(text.split())


# ─────────────────────────────────────────────
#  TERMINAL PANEL
# ─────────────────────────────────────────────
class TerminalPanel(QWidget):
    """The bottom panel: a small header bar above the terminal itself."""

    hide_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QFrame()
        header.setObjectName("termHeader")
        header.setFixedHeight(28)
        row = QHBoxLayout(header)
        row.setContentsMargins(10, 2, 4, 2)
        row.setSpacing(2)
        title = QLabel("TERMINAL")
        title.setObjectName("termTitle")
        self.shell_label = QLabel("")
        self.shell_label.setObjectName("termShell")
        row.addWidget(title)
        row.addSpacing(8)
        row.addWidget(self.shell_label)
        row.addStretch()

        self.term = terminal.TerminalWidget()
        self.term.set_font(_mono_font())

        for text, tip, slot in [
            ("⟲", "Restart the shell", lambda: self.term.start()),
            ("⌫", "Clear the terminal", self.term.clear),
            ("✕", "Hide the terminal (Ctrl+` or Ctrl+J)", self.hide_requested.emit),
        ]:
            btn = QToolButton()
            btn.setText(text)
            btn.setToolTip(tip)
            btn.setAutoRaise(True)
            btn.clicked.connect(slot)
            row.addWidget(btn)

        layout.addWidget(header)
        layout.addWidget(self.term, 1)

        self.term.started.connect(self._update_label)
        self.term.title_changed.connect(self._update_label)
        self.term.finished.connect(self._update_label)
        self.apply_theme()

    def _update_label(self, *_):
        name = os.path.basename(self.term.shell or "")
        title = self.term.screen.title if self.term.running else "exited"
        self.shell_label.setText(f"{name} — {title}" if title else name)

    def apply_theme(self):
        self.setStyleSheet(f"""
            #termHeader {{
                background: {T.panel};
                border-top: 1px solid {T.border};
            }}
            #termHeader QLabel, #termHeader QToolButton {{ background: transparent; }}
            #termTitle {{ color: {T.text}; font-size: 11px; font-weight: bold; }}
            #termShell {{ color: {T.muted}; font-size: 11px; }}
            QToolButton {{ color: {T.muted}; border: none; padding: 2px 6px; }}
            QToolButton:hover {{ color: {T.accent}; background: {T.border}; border-radius: 3px; }}
        """)
        ansi = T.ansi or ([T.border, T.tag, T.string, T.type, T.builtin,
                           T.keyword, T.function, T.text] * 2)
        self.term.set_colors(T.editor_bg, T.text, T.accent, T.selection, ansi)


# ─────────────────────────────────────────────
#  MAIN WINDOW
# ─────────────────────────────────────────────
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("NordEditor")
        self.resize(1100, 720)
        self._unsaved_count = 0

        # Saved preferences (~/.config/NordEditor/NordEditor.conf)
        global T
        self.settings = QSettings("NordEditor", "NordEditor")
        T = themes.get_theme(self.settings.value("theme", themes.DEFAULT_THEME.name))
        self.term_panel = None          # created the first time it is shown
        shells = terminal.available_shells()
        saved_shell = self.settings.value("terminal/shell", "")
        self._shell = saved_shell if saved_shell in shells else terminal.login_shell()

        # ── App icon (works in dev and when frozen by PyInstaller) ──
        icon_path = _resource_path(os.path.join("assets", "icon.png"))
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        # Word count is recalculated shortly after typing pauses.
        self._count_timer = QTimer(self)
        self._count_timer.setSingleShot(True)
        self._count_timer.timeout.connect(self._update_counts)

        self._setup_ui()
        self._setup_menu()
        self._setup_toolbar()
        self._setup_statusbar()
        self._apply_theme()
        self.new_tab()

    def _setup_ui(self):
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self._close_tab)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        # Editor tabs on top, terminal panel below (hidden until needed)
        self.splitter = QSplitter(Qt.Vertical)
        self.splitter.addWidget(self.tabs)
        self.splitter.setCollapsible(0, False)
        self.splitter.setHandleWidth(3)
        self.setCentralWidget(self.splitter)

    def _setup_menu(self):
        mb = self.menuBar()

        file_menu = mb.addMenu("&File")
        self._add_action(file_menu, "New",            lambda: self.new_tab(),  "Ctrl+N")
        self._add_action(file_menu, "Open…",          self.open_file,          "Ctrl+O")
        file_menu.addSeparator()
        self._add_action(file_menu, "Save",           self.save_file,          "Ctrl+S")
        self._add_action(file_menu, "Save As…",       self.save_file_as,       "Ctrl+Shift+S")
        file_menu.addSeparator()
        self._add_action(file_menu, "Close Tab",      self._close_current_tab, "Ctrl+W")
        self._add_action(file_menu, "Quit",           self.close,              "Ctrl+Q")

        edit_menu = mb.addMenu("&Edit")
        self._add_action(edit_menu, "Undo",           lambda: self._cur_editor().undo(),      "Ctrl+Z")
        self._add_action(edit_menu, "Redo",           lambda: self._cur_editor().redo(),      "Ctrl+Y")
        edit_menu.addSeparator()
        self._add_action(edit_menu, "Cut",            lambda: self._cur_editor().cut(),       "Ctrl+X")
        self._add_action(edit_menu, "Copy",           lambda: self._cur_editor().copy(),      "Ctrl+C")
        self._add_action(edit_menu, "Paste",          lambda: self._cur_editor().paste(),     "Ctrl+V")
        edit_menu.addSeparator()
        self._add_action(edit_menu, "Select All",     lambda: self._cur_editor().selectAll(), "Ctrl+A")
        edit_menu.addSeparator()
        self._add_action(edit_menu, "Find & Replace", self.show_find,          "Ctrl+H")
        self._add_action(edit_menu, "Find",           self.show_find,          "Ctrl+F")

        view_menu = mb.addMenu("&View")
        self._add_action(view_menu, "Increase Font",  self._font_bigger,       "Ctrl+=")
        self._add_action(view_menu, "Decrease Font",  self._font_smaller,      "Ctrl+-")
        view_menu.addSeparator()
        theme_menu = view_menu.addMenu("Theme")
        group = QActionGroup(self)
        group.setExclusive(True)
        self._theme_actions = {}
        for kind, section in themes.SECTIONS:
            theme_menu.addSection(section)
            for theme in themes.THEMES:
                if theme.kind != kind:
                    continue
                action = QAction(theme.name, self, checkable=True)
                action.setChecked(theme is T)
                action.triggered.connect(lambda _c=False, name=theme.name: self.set_theme(name))
                group.addAction(action)
                theme_menu.addAction(action)
                self._theme_actions[theme.name] = action

        term_menu = mb.addMenu("&Terminal")
        self._toggle_term_action = QAction("Show / Hide Terminal", self)
        # Ctrl+J too: on many keyboards (e.g. Brazilian ABNT2) ` is a dead key
        self._toggle_term_action.setShortcuts([QKeySequence("Ctrl+`"), QKeySequence("Ctrl+J")])
        self._toggle_term_action.triggered.connect(self.toggle_terminal)
        term_menu.addAction(self._toggle_term_action)
        self._add_action(term_menu, "Restart Terminal", self.restart_terminal)
        self._add_action(term_menu, "Clear Terminal", self.clear_terminal)
        term_menu.addSeparator()
        shell_menu = term_menu.addMenu("Shell")
        shell_group = QActionGroup(self)
        shell_group.setExclusive(True)
        for path in terminal.available_shells():
            action = QAction(f"{os.path.basename(path)}   {path}", self, checkable=True)
            action.setChecked(path == self._shell)
            action.triggered.connect(lambda _c=False, p=path: self.set_shell(p))
            shell_group.addAction(action)
            shell_menu.addAction(action)

        help_menu = mb.addMenu("&Help")
        self._add_action(help_menu, "About NordEditor", self._show_about)

    def _add_action(self, menu, label, slot, shortcut=None):
        a = QAction(label, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.triggered.connect(slot)
        menu.addAction(a)
        return a

    def _setup_toolbar(self):
        tb = QToolBar("Main")
        tb.setMovable(False)
        tb.setIconSize(QSize(16, 16))
        self.addToolBar(tb)

        for label, slot, tip in [
            ("New",  lambda: self.new_tab(), "New file (Ctrl+N)"),
            ("Open", self.open_file,         "Open file (Ctrl+O)"),
            ("Save", self.save_file,         "Save (Ctrl+S)"),
            ("Find", self.show_find,         "Find & Replace (Ctrl+F)"),
        ]:
            btn = QPushButton(label)
            btn.setToolTip(tip)
            btn.clicked.connect(slot)
            tb.addWidget(btn)

        tb.addSeparator()

        self._lang_label = QLabel("  plain  ")
        tb.addWidget(self._lang_label)

        self._lang_combo = QComboBox()
        self._lang_combo.addItems(SyntaxHighlighter.LANGUAGES)
        self._lang_combo.setToolTip("Syntax highlighting language")
        self._lang_combo.currentTextChanged.connect(self._change_language)
        tb.addWidget(self._lang_combo)

    def _setup_statusbar(self):
        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self._count_label = QLabel("0 words · 0 chars")
        self._count_label.setToolTip("Word and character count (of the selection, if any)")
        self._pos_label = QLabel("Ln 1, Col 1")
        self._enc_label = QLabel("UTF-8 · LF")
        self.status.addPermanentWidget(self._count_label)
        self.status.addPermanentWidget(self._enc_label)
        self.status.addPermanentWidget(self._pos_label)

    def _apply_theme(self):
        """Style the whole window from the current theme."""
        app = QApplication.instance()
        palette = QPalette()
        for role, color in [
            (QPalette.Window, T.bg), (QPalette.WindowText, T.text),
            (QPalette.Base, T.editor_bg), (QPalette.AlternateBase, T.current_line),
            (QPalette.Text, T.text), (QPalette.Button, T.panel),
            (QPalette.ButtonText, T.text), (QPalette.Highlight, T.selection),
            (QPalette.HighlightedText, T.text), (QPalette.ToolTipBase, T.panel),
            (QPalette.ToolTipText, T.text), (QPalette.PlaceholderText, T.muted),
            (QPalette.Link, T.accent),
        ]:
            palette.setColor(role, QColor(color))
        app.setPalette(palette)

        self.setStyleSheet(f"""
            QMainWindow, QWidget {{ background: {T.bg}; color: {T.text}; }}
            QMenuBar {{
                background: {T.panel};
                color: {T.text};
                border-bottom: 1px solid {T.border};
            }}
            QMenuBar::item:selected {{ background: {T.border}; }}
            QMenu {{
                background: {T.panel};
                color: {T.text};
                border: 1px solid {T.border};
            }}
            QMenu::item {{ padding: 4px 24px 4px 24px; }}
            QMenu::item:selected {{ background: {T.accent}; color: {T.editor_bg}; }}
            QMenu::item:disabled {{ color: {T.muted}; }}
            QMenu::separator {{ height: 1px; background: {T.border}; margin: 4px 8px; }}
            QToolBar {{
                background: {T.panel};
                border-bottom: 1px solid {T.border};
                spacing: 4px;
                padding: 2px 6px;
            }}
            QPushButton {{
                background: {T.panel};
                color: {T.text};
                border: 1px solid {T.border};
                border-radius: 4px;
                padding: 3px 12px;
            }}
            QPushButton:hover {{ background: {T.border}; color: {T.accent}; }}
            QComboBox {{
                background: {T.panel};
                color: {T.text};
                border: 1px solid {T.border};
                border-radius: 4px;
                padding: 2px 8px;
            }}
            QComboBox::drop-down {{ border: none; }}
            QComboBox QAbstractItemView {{
                background: {T.panel};
                color: {T.text};
                selection-background-color: {T.accent};
                selection-color: {T.editor_bg};
            }}
            QTabWidget::pane {{ border: none; background: {T.bg}; }}
            QTabBar::tab {{
                background: {T.panel};
                color: {T.muted};
                border: none;
                border-right: 1px solid {T.border};
                padding: 5px 16px;
                min-width: 100px;
            }}
            QTabBar::tab:selected {{
                background: {T.editor_bg};
                color: {T.text};
                border-bottom: 2px solid {T.accent};
            }}
            QTabBar::tab:hover {{ color: {T.text}; }}
            QSplitter::handle {{ background: {T.border}; }}
            QScrollBar:vertical {{ background: {T.editor_bg}; width: 12px; margin: 0; }}
            QScrollBar:horizontal {{ background: {T.editor_bg}; height: 12px; margin: 0; }}
            QScrollBar::handle {{ background: {T.border}; border-radius: 4px; margin: 2px; }}
            QScrollBar::handle:vertical {{ min-height: 24px; }}
            QScrollBar::handle:horizontal {{ min-width: 24px; }}
            QScrollBar::handle:hover {{ background: {T.muted}; }}
            QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
            QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
            QStatusBar {{
                background: {T.panel};
                color: {T.muted};
                border-top: 1px solid {T.border};
                font-size: 11px;
            }}
            QStatusBar QLabel {{ padding: 0 8px; }}
            QLabel {{ color: {T.muted}; }}
            QToolTip {{ background: {T.panel}; color: {T.text}; border: 1px solid {T.border}; }}
        """)

    def set_theme(self, name):
        """Switch every part of the window to the theme called `name`."""
        global T
        T = themes.get_theme(name)
        self.settings.setValue("theme", T.name)
        self._apply_theme()
        for i in range(self.tabs.count()):
            self.tabs.widget(i).apply_theme()
        if self.term_panel is not None:
            self.term_panel.apply_theme()
        action = self._theme_actions.get(T.name)
        if action is not None:
            action.setChecked(True)
        self.status.showMessage(f"Theme: {T.name}", 2000)

    # ── terminal ──
    def _current_folder(self):
        editor = self._cur_editor()
        if editor and editor.filepath:
            return os.path.dirname(os.path.abspath(editor.filepath))
        return os.path.expanduser("~")

    def _ensure_terminal(self):
        if self.term_panel is None:
            self.term_panel = TerminalPanel()
            self.term_panel.hide_requested.connect(self.hide_terminal)
            # these shortcuts keep working while the terminal has focus
            self.term_panel.term.passthrough = list(self._toggle_term_action.shortcuts())
            self.splitter.addWidget(self.term_panel)
            self.splitter.setCollapsible(1, False)
            total = max(self.splitter.height(), 400)
            self.splitter.setSizes([int(total * 0.65), int(total * 0.35)])
        return self.term_panel

    def _terminal_missing(self):
        QMessageBox.information(
            self, "Terminal",
            "The terminal needs the pyte library.\n\n"
            "Install it with:\n    sudo apt install python3-pyte\n"
            "or:\n    pip install pyte\n\nthen restart NordEditor.",
        )

    def show_terminal(self):
        if not terminal.AVAILABLE:
            self._terminal_missing()
            return None
        panel = self._ensure_terminal()
        panel.show()
        if not panel.term.running:
            panel.term.start(self._shell, self._current_folder())
        panel.term.setFocus()
        # again after pending events, which may move focus (e.g. a new tab)
        QTimer.singleShot(0, panel.term.setFocus)
        return panel

    def hide_terminal(self):
        if self.term_panel is not None:
            self.term_panel.hide()
        editor = self._cur_editor()
        if editor:
            editor.setFocus()

    def toggle_terminal(self):
        """Show the terminal; if it is showing, focus it; if focused, hide it."""
        panel = self.term_panel
        if panel is None or not panel.isVisible():
            self.show_terminal()
        elif panel.term.hasFocus():
            self.hide_terminal()
        else:
            panel.term.setFocus()

    def restart_terminal(self):
        panel = self.show_terminal()
        if panel is not None:
            panel.term.start(self._shell, self._current_folder())

    def clear_terminal(self):
        if self.term_panel is not None:
            self.term_panel.term.clear()

    def set_shell(self, path):
        self._shell = path
        self.settings.setValue("terminal/shell", path)
        if self.term_panel is not None and self.term_panel.term.running:
            self.term_panel.term.start(path, self._current_folder())
        self.status.showMessage(f"Terminal shell: {path}", 3000)

    # ── tab helpers ──
    def _find_tab(self, path):
        """Return the tab that already has `path` open, if any."""
        real = os.path.realpath(path)
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            fp = tab.editor.filepath
            if fp and os.path.realpath(fp) == real:
                return tab
        return None

    def new_tab(self, filepath=None):
        if filepath:
            existing = self._find_tab(filepath)
            if existing:                       # never edit one file in two tabs
                self.tabs.setCurrentWidget(existing)
                return existing
            tab = EditorTab(os.path.basename(filepath))
            try:
                tab.editor.load_file(filepath)
            except OSError as e:
                tab.deleteLater()
                QMessageBox.critical(
                    self, "Open Failed",
                    f"Could not open {filepath}:\n{e.strerror or e}",
                )
                return None
        else:
            self._unsaved_count += 1
            tab = EditorTab(f"untitled-{self._unsaved_count}")

        ed = tab.editor
        ed.cursorPositionChanged.connect(self._update_pos)
        ed.textChanged.connect(self._schedule_counts)
        ed.selectionChanged.connect(self._schedule_counts)
        ed.document().modificationChanged.connect(
            lambda _mod, t=tab: self._refresh_tab_title(t)
        )
        self.tabs.addTab(tab, tab.display_name)
        self._refresh_tab_title(tab)
        self.tabs.setCurrentWidget(tab)
        if ed.large_file:
            self.status.showMessage(
                "Large file: syntax highlighting is off "
                "(turn it on from the language box)", 8000
            )
        # Defer setFocus so Wayland doesn't emit requestActivate warnings
        QTimer.singleShot(0, ed.setFocus)
        return tab

    def _cur_tab(self):
        return self.tabs.currentWidget()

    def _cur_editor(self):
        tab = self._cur_tab()
        return tab.editor if tab else None

    def _refresh_tab_title(self, tab):
        idx = self.tabs.indexOf(tab)
        if idx < 0:
            return
        title = tab.display_name + (" ●" if tab.is_modified() else "")
        self.tabs.setTabText(idx, title)
        self.tabs.setTabToolTip(idx, tab.editor.filepath or tab.display_name)

    def _on_tab_changed(self, _):
        self._update_pos()
        self._update_file_labels()
        self._update_counts()

    def _update_file_labels(self):
        editor = self._cur_editor()
        if editor:
            lang = editor.language
            self._lang_label.setText(f"  {lang}  ")
            self._lang_combo.blockSignals(True)
            self._lang_combo.setCurrentText(lang)
            self._lang_combo.blockSignals(False)
            self._enc_label.setText(editor.encoding_label)

    def _update_pos(self):
        editor = self._cur_editor()
        if editor:
            cur = editor.textCursor()
            self._pos_label.setText(
                f"Ln {cur.blockNumber()+1}, Col {cur.columnNumber()+1}"
            )

    def _schedule_counts(self):
        editor = self._cur_editor()
        if not editor:
            return
        # Longer pause for big documents so typing never stutters.
        chars = editor.document().characterCount()
        self._count_timer.start(1000 if chars > 2_000_000 else 250)

    def _update_counts(self):
        editor = self._cur_editor()
        if not editor:
            return
        cursor = editor.textCursor()
        if cursor.hasSelection():
            text = cursor.selectedText()       # line breaks come back as U+2029
            self._count_label.setText(
                f"{count_words(text):,} words · {len(text):,} chars selected"
            )
        else:
            text = editor.toPlainText()
            self._count_label.setText(
                f"{count_words(text):,} words · {len(text):,} chars"
            )

    def _change_language(self, lang):
        editor = self._cur_editor()
        if editor:
            editor.set_language(lang)
            self._lang_label.setText(f"  {lang}  ")

    # ── file operations ──
    def open_file(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Open File", "",
            "All Files (*);;Python (*.py *.pyw);;JavaScript (*.js *.ts *.jsx *.tsx);;"
            "HTML (*.html *.htm);;CSS (*.css *.scss *.sass);;JSON (*.json *.jsonc);;"
            "Bash (*.sh *.bash);;Text (*.txt *.md *.rst *.csv *.log *.ini *.toml *.yaml *.yml)",
        )
        for path in paths:
            self.new_tab(path)

    def save_file(self):
        tab = self._cur_tab()
        return self.save_tab(tab) if tab else False

    def save_file_as(self):
        tab = self._cur_tab()
        return self.save_tab_as(tab) if tab else False

    def save_tab(self, tab):
        """Save one tab. Returns True only if the file is really on disk."""
        if not tab.editor.filepath:
            return self.save_tab_as(tab)
        return self._write_tab(tab, tab.editor.filepath)

    def save_tab_as(self, tab):
        """Ask for a file name and save. Returns False if cancelled or failed."""
        self.tabs.setCurrentWidget(tab)      # show which file is being saved
        start = tab.editor.filepath or tab.display_name
        path, _ = QFileDialog.getSaveFileName(
            self, f"Save “{tab.display_name}” As", start, "All Files (*)"
        )
        if not path:
            return False
        other = self._find_tab(path)
        if other is not None and other is not tab:
            QMessageBox.warning(
                self, "File Already Open",
                f"{os.path.basename(path)} is open in another tab.\n"
                "Close that tab first, or choose a different name.",
            )
            return False
        return self._write_tab(tab, path)

    def _write_tab(self, tab, path):
        editor = tab.editor
        try:
            editor.save_file(path)
        except UnicodeEncodeError:
            reply = QMessageBox.question(
                self, "Encoding",
                f"This text contains characters that {editor.encoding} "
                f"cannot store.\n\nSave {os.path.basename(path)} as UTF-8 instead?",
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Yes,
            )
            if reply != QMessageBox.Yes:
                return False
            editor.encoding = "utf-8"
            return self._write_tab(tab, path)
        except OSError as e:
            QMessageBox.critical(
                self, "Save Failed",
                f"Could not save {path}:\n{e.strerror or e}\n\n"
                "Your text is still here. Try Save As… with another location.",
            )
            return False

        tab.display_name = os.path.basename(path)
        self._refresh_tab_title(tab)
        if tab is self._cur_tab():
            self._update_file_labels()
        self.status.showMessage(f"Saved {path}", 3000)
        return True

    def _confirm_close(self, tab):
        """Ask about unsaved changes. True means the tab may be closed."""
        if not tab.is_modified():
            return True
        self.tabs.setCurrentWidget(tab)
        reply = QMessageBox.question(
            self, "Unsaved Changes",
            f"Save changes to “{tab.display_name}” before closing?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        if reply == QMessageBox.Save:
            return self.save_tab(tab)         # cancelled / failed → keep tab
        return reply == QMessageBox.Discard

    def _close_tab(self, index):
        tab = self.tabs.widget(index)
        if tab is None or not self._confirm_close(tab):
            return
        self.tabs.removeTab(self.tabs.indexOf(tab))
        tab.deleteLater()                     # free the document's memory
        if self.tabs.count() == 0:
            self.new_tab()

    def _close_current_tab(self):
        self._close_tab(self.tabs.currentIndex())

    def show_find(self):
        tab = self._cur_tab()
        if tab:
            tab.show_find()

    def _font_bigger(self):
        e = self._cur_editor()
        if e:
            f = e.font()
            f.setPointSize(f.pointSize() + 1)
            e.setFont(f)

    def _font_smaller(self):
        e = self._cur_editor()
        if e:
            f = e.font()
            f.setPointSize(max(6, f.pointSize() - 1))
            e.setFont(f)

    def _show_about(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("About NordEditor")
        dlg.setFixedSize(420, 320)
        dlg.setStyleSheet(f"""
            QDialog {{
                background: {T.bg};
                color: {T.text};
            }}
            QLabel {{
                color: {T.text};
            }}
            QLabel#title {{
                color: {T.accent};
                font-size: 20px;
                font-weight: bold;
            }}
            QLabel#subtitle {{
                color: {T.keyword};
                font-size: 11px;
            }}
            QLabel#meta {{
                color: {T.muted};
                font-size: 11px;
            }}
            QPushButton {{
                background: {T.panel};
                color: {T.text};
                border: 1px solid {T.border};
                border-radius: 4px;
                padding: 4px 20px;
            }}
            QPushButton:hover {{
                background: {T.border};
                color: {T.accent};
            }}
            QFrame#divider {{
                color: {T.border};
            }}
        """)

        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(32, 28, 32, 20)
        layout.setSpacing(8)

        # Icon (if available)
        icon_path = _resource_path(os.path.join("assets", "icon.png"))
        if os.path.exists(icon_path):
            icon_label = QLabel()
            pixmap = QIcon(icon_path).pixmap(QSize(56, 56))
            icon_label.setPixmap(pixmap)
            icon_label.setAlignment(Qt.AlignCenter)
            layout.addWidget(icon_label)

        # App name
        title = QLabel("NordEditor")
        title.setObjectName("title")
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)

        # Tagline
        subtitle = QLabel("A clean, dark-themed code editor built with PyQt5")
        subtitle.setObjectName("subtitle")
        subtitle.setAlignment(Qt.AlignCenter)
        layout.addWidget(subtitle)

        # Divider
        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFrameShape(QFrame.HLine)
        divider.setFrameShadow(QFrame.Sunken)
        layout.addWidget(divider)
        layout.addSpacing(4)

        # Info rows
        info = [
            ("Version",   __version__),
            ("Released",  "2026"),
            ("Developer", "Marc Freir"),
            ("Email",     "marcfreir@outlook.com"),
            ("License",   "GNU Affero General Public License v3.0"),
            ("Built with", "Python, PyQt5 & pyte"),
        ]
        for label, value in info:
            row = QHBoxLayout()
            key_lbl = QLabel(f"{label}:")
            key_lbl.setObjectName("meta")
            key_lbl.setFixedWidth(90)
            val_lbl = QLabel(value)
            row.addWidget(key_lbl)
            row.addWidget(val_lbl)
            layout.addLayout(row)

        layout.addSpacing(8)

        # Close button
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        close_btn.setDefault(True)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        dlg.exec_()

    def closeEvent(self, event):
        modified = [
            self.tabs.widget(i) for i in range(self.tabs.count())
            if self.tabs.widget(i).is_modified()
        ]
        if modified:
            names = "\n".join(f"  • {t.display_name}" for t in modified[:12])
            if len(modified) > 12:
                names += f"\n  … and {len(modified) - 12} more"
            plural = "s have" if len(modified) > 1 else " has"
            reply = QMessageBox.question(
                self, "Unsaved Changes",
                f"{len(modified)} file{plural} unsaved changes:\n\n{names}",
                QMessageBox.SaveAll | QMessageBox.Discard | QMessageBox.Cancel,
                QMessageBox.SaveAll,
            )
            if reply == QMessageBox.SaveAll:
                for tab in modified:
                    if not self.save_tab(tab):   # cancelled or failed: stay open
                        event.ignore()
                        return
            elif reply != QMessageBox.Discard:
                event.ignore()
                return
        if self.term_panel is not None:
            self.term_panel.term.stop()
        event.accept()


# ─────────────────────────────────────────────
#  CRASH SAFETY
# ─────────────────────────────────────────────
def _install_excepthook():
    """Show unexpected errors instead of letting PyQt abort the app.

    Without a custom hook, PyQt5 kills the process on any unhandled
    exception in a slot, and every unsaved tab is lost with it.
    """
    showing = []

    def hook(etype, value, tb):
        details = "".join(traceback.format_exception(etype, value, tb))
        sys.stderr.write(details)
        if showing or QApplication.instance() is None:
            return
        showing.append(True)
        try:
            box = QMessageBox(QMessageBox.Critical, "NordEditor — Unexpected Error",
                              "Something went wrong, but your open files are safe.\n"
                              "Save your work, then please report this error.\n\n"
                              f"{etype.__name__}: {value}")
            box.setDetailedText(details)
            box.exec_()
        finally:
            showing.clear()

    sys.excepthook = hook


# ─────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────
def main():
    _install_excepthook()

    app = QApplication(sys.argv)
    app.setStyle("Fusion")          # follows the theme's colours everywhere
    app.setApplicationName("NordEditor")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("NordEditor")
    # Lets Wayland docks match the window to nordeditor.desktop (and its icon)
    app.setDesktopFileName("nordeditor")

    # Set app-level icon (taskbar, dock, Alt+Tab switcher)
    icon_path = _resource_path(os.path.join("assets", "icon.png"))
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    win = MainWindow()

    # Open files passed as CLI arguments
    for arg in sys.argv[1:]:
        if os.path.isfile(arg):
            win.new_tab(arg)

    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
