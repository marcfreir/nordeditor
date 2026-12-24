"""
terminal.py — an embedded terminal for NordEditor.

The shell (zsh, bash, fish …) runs on a real pseudo-terminal, so prompts,
colours, tab completion, history and full-screen programs such as vim,
less and htop work. The pyte library turns the shell's output into a grid
of characters, which TerminalWidget paints with Qt.

Requires pyte:  sudo apt install python3-pyte   (or: pip install pyte)
"""

import os
import pwd
import copy
import shutil
import errno
import fcntl
import signal
import struct
import termios
import time
import warnings
from collections import deque, defaultdict

from PyQt5.QtWidgets import QWidget, QApplication, QMenu
from PyQt5.QtGui import QPainter, QColor, QFont, QFontMetrics, QKeySequence, QClipboard
from PyQt5.QtCore import Qt, QSocketNotifier, QTimer, QRect, QEvent, pyqtSignal

try:
    import pyte
    from pyte import graphics as _graphics
    from pyte.screens import StaticDefaultDict
except ImportError:          # the editor still works; the panel explains
    pyte = None

AVAILABLE = pyte is not None

HISTORY_LINES = 10000
PAD = 6                                   # inner padding in pixels

# Private terminal modes, as pyte stores them (shifted left by 5).
_APP_CURSOR = 1 << 5                      # DECCKM: application cursor keys
_BRACKETED_PASTE = 2004 << 5
_ALT_SCREENS = {47 << 5, 1047 << 5, 1049 << 5}

_ANSI_NAMES = {"black": 0, "red": 1, "green": 2, "brown": 3, "yellow": 3,
               "blue": 4, "magenta": 5, "cyan": 6, "white": 7}


# ─────────────────────────────────────────────
#  SHELLS
# ─────────────────────────────────────────────
def login_shell():
    """The user's login shell (what a normal terminal would start)."""
    try:
        shell = pwd.getpwuid(os.getuid()).pw_shell
    except KeyError:
        shell = ""
    shell = shell or os.environ.get("SHELL", "")
    if shell and os.access(shell, os.X_OK):
        return shell
    for fallback in ("/bin/bash", "/bin/sh"):
        if os.access(fallback, os.X_OK):
            return fallback
    return "/bin/sh"


def available_shells():
    """Installed interactive shells from /etc/shells, without duplicates."""
    skip = {"rbash", "nologin", "false", "tmux", "screen", "git-shell"}
    found, seen = [], set()
    candidates = [login_shell()]
    try:
        with open("/etc/shells") as f:
            candidates += [l.strip() for l in f if l.strip().startswith("/")]
    except OSError:
        pass
    # shells installed but not registered in /etc/shells
    candidates += [p for p in (shutil.which(n) for n in ("zsh", "bash", "fish")) if p]
    for path in candidates:
        name = os.path.basename(path)
        if name in skip or not os.access(path, os.X_OK):
            continue
        real = os.path.realpath(path)
        if real in seen or name in {os.path.basename(p) for p in found}:
            continue
        seen.add(real)
        found.append(path)
    return found


# ─────────────────────────────────────────────
#  SCREEN MODEL (pyte + scrollback + alternate screen)
# ─────────────────────────────────────────────
if AVAILABLE:
    class _Screen(pyte.Screen):
        """pyte.Screen plus the features pyte 0.8 lacks.

        * scrollback history of lines that scroll off the top
        * the alternate screen used by full-screen programs (vim, less …),
          so leaving them restores what was there before
        * replies to terminal queries go back to the shell
        """

        def __init__(self, columns, lines):
            self.history = deque(maxlen=HISTORY_LINES)
            self._saved_main = None
            self.responder = None
            super().__init__(columns, lines)

        @property
        def in_alt_screen(self):
            return self._saved_main is not None

        def _blank_buffer(self):
            return defaultdict(lambda: StaticDefaultDict(self.default_char))

        def index(self):
            top, bottom = self.margins or (0, self.lines - 1)
            if self.cursor.y == bottom and top == 0 and not self.in_alt_screen:
                self.history.append(self.buffer[0])
            super().index()

        def erase_in_display(self, how=0, *args, **kwargs):
            if how == 3:                          # "clear" also wipes scrollback
                self.history.clear()
                how = 2
            super().erase_in_display(how, *args, **kwargs)

        def set_mode(self, *modes, **kwargs):
            if kwargs.get("private") and not self.in_alt_screen:
                if {m << 5 for m in modes} & _ALT_SCREENS:
                    self._saved_main = (self.buffer, copy.copy(self.cursor))
                    self.buffer = self._blank_buffer()
                    self.dirty.update(range(self.lines))
            super().set_mode(*modes, **kwargs)

        def reset_mode(self, *modes, **kwargs):
            if kwargs.get("private") and self.in_alt_screen:
                if {m << 5 for m in modes} & _ALT_SCREENS:
                    self.buffer, cursor = self._saved_main
                    self._saved_main = None
                    for y in [y for y in self.buffer if y >= self.lines]:
                        self.buffer.pop(y)
                    cursor.x = min(cursor.x, self.columns - 1)
                    cursor.y = min(cursor.y, self.lines - 1)
                    self.cursor = cursor
                    self.dirty.update(range(self.lines))
            super().reset_mode(*modes, **kwargs)

        def reset(self):
            super().reset()
            self._saved_main = None

        def resize(self, lines=None, columns=None):
            lines = lines or self.lines
            if lines < self.lines:
                # Keep the cursor's line visible: scroll only as much as
                # needed, and keep what scrolls off in the history.
                excess = max(0, self.cursor.y + 1 - lines)
                if excess:
                    if not self.in_alt_screen:
                        for y in range(excess):
                            self.history.append(self.buffer[y])
                    for y in range(self.lines - excess):
                        self.buffer[y] = self.buffer[y + excess]
                    self.cursor.y -= excess
                for y in [y for y in self.buffer if y >= lines]:
                    self.buffer.pop(y)
                self.lines = lines
                self.dirty.update(range(lines))
            super().resize(lines, columns)
            self.set_margins()

        def write_process_input(self, data):
            if self.responder:
                self.responder(data)


# ─────────────────────────────────────────────
#  KEYBOARD
# ─────────────────────────────────────────────
_SPECIAL_KEYS = {
    Qt.Key_Return: b"\r", Qt.Key_Enter: b"\r", Qt.Key_Tab: b"\t",
    Qt.Key_Backtab: b"\x1b[Z", Qt.Key_Escape: b"\x1b", Qt.Key_Backspace: b"\x7f",
    Qt.Key_Insert: b"\x1b[2~", Qt.Key_Delete: b"\x1b[3~",
    Qt.Key_PageUp: b"\x1b[5~", Qt.Key_PageDown: b"\x1b[6~",
    Qt.Key_F1: b"\x1bOP", Qt.Key_F2: b"\x1bOQ", Qt.Key_F3: b"\x1bOR",
    Qt.Key_F4: b"\x1bOS", Qt.Key_F5: b"\x1b[15~", Qt.Key_F6: b"\x1b[17~",
    Qt.Key_F7: b"\x1b[18~", Qt.Key_F8: b"\x1b[19~", Qt.Key_F9: b"\x1b[20~",
    Qt.Key_F10: b"\x1b[21~", Qt.Key_F11: b"\x1b[23~", Qt.Key_F12: b"\x1b[24~",
}
_CURSOR_KEYS = {Qt.Key_Up: "A", Qt.Key_Down: "B", Qt.Key_Right: "C",
                Qt.Key_Left: "D", Qt.Key_Home: "H", Qt.Key_End: "F"}
_CTRL_SYMBOLS = {Qt.Key_BracketLeft: b"\x1b", Qt.Key_Backslash: b"\x1c",
                 Qt.Key_BracketRight: b"\x1d", Qt.Key_Space: b"\x00",
                 Qt.Key_At: b"\x00", Qt.Key_Slash: b"\x1f", Qt.Key_Minus: b"\x1f"}


def key_to_bytes(key, modifiers, text, app_cursor=False):
    """Translate a Qt key press into what a terminal sends to the shell."""
    ctrl = bool(modifiers & Qt.ControlModifier)
    alt = bool(modifiers & Qt.AltModifier)
    shift = bool(modifiers & Qt.ShiftModifier)

    if key in _CURSOR_KEYS:
        letter = _CURSOR_KEYS[key]
        mod = 1 + shift + 2 * alt + 4 * ctrl
        if mod > 1:
            return f"\x1b[1;{mod}{letter}".encode()
        return (f"\x1bO{letter}" if app_cursor else f"\x1b[{letter}").encode()
    if key == Qt.Key_Backspace:
        data = b"\x08" if ctrl else b"\x7f"
        return b"\x1b" + data if alt else data
    if key in _SPECIAL_KEYS:
        data = _SPECIAL_KEYS[key]
        return b"\x1b" + data if alt and key != Qt.Key_Escape else data
    if ctrl:
        if Qt.Key_A <= key <= Qt.Key_Z:
            data = bytes([key - Qt.Key_A + 1])
            return b"\x1b" + data if alt else data
        if key in _CTRL_SYMBOLS:
            return _CTRL_SYMBOLS[key]
    if text:
        data = text.encode("utf-8")
        return b"\x1b" + data if alt and not ctrl else data
    return b""


# ─────────────────────────────────────────────
#  TERMINAL WIDGET
# ─────────────────────────────────────────────
class TerminalWidget(QWidget):
    """A terminal running one shell process."""

    title_changed = pyqtSignal(str)
    started = pyqtSignal(str)          # shell path
    finished = pyqtSignal(int)         # exit code

    def __init__(self, parent=None):
        super().__init__(parent)
        if not AVAILABLE:
            raise RuntimeError("pyte is not installed")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WA_InputMethodEnabled)   # dead keys, accents
        self.setCursor(Qt.IBeamCursor)
        self.setMinimumHeight(60)

        self.pid = None
        self.fd = None
        self.shell = None
        self.cwd = None
        self._read_notifier = None
        self._write_notifier = None
        self._out = bytearray()
        self._title = ""

        # window shortcuts that must keep working while the terminal has focus
        self.passthrough = []

        self.scroll_offset = 0        # how many lines we are scrolled back
        self._sel_start = None        # (absolute line, column)
        self._sel_end = None
        self._selecting = False

        self._repaint = QTimer(self)
        self._repaint.setSingleShot(True)
        self._repaint.setInterval(8)
        self._repaint.timeout.connect(self.update)

        self.screen = _Screen(80, 24)
        self.screen.responder = self._send
        self.stream = pyte.ByteStream(self.screen)

        self._colors = {}
        self.set_colors("#1e1f2b", "#cdd6f4", "#89b4fa", "#3d59a1",
                        ["#45475a", "#f38ba8", "#a6e3a1", "#f9e2af", "#89b4fa",
                         "#f5c2e7", "#94e2d5", "#bac2de"] * 2)
        font = QFont("Monospace", 11)
        font.setStyleHint(QFont.Monospace)
        self.set_font(font)

    # ── appearance ──
    def set_font(self, font):
        self._font = QFont(font)
        self._bold_font = QFont(font)
        self._bold_font.setBold(True)
        self._italic_font = QFont(font)
        self._italic_font.setItalic(True)
        fm = QFontMetrics(self._font)
        self._cw = max(1, fm.horizontalAdvance("M"))
        self._ch = max(1, fm.height())
        self._ascent = fm.ascent()
        self._fit_to_size()
        self.update()

    def set_colors(self, background, foreground, cursor, selection, ansi):
        """Set colours; `ansi` is the 16-colour palette (black … bright white)."""
        self._bg = QColor(background)
        self._fg = QColor(foreground)
        self._cursor_color = QColor(cursor)
        self._sel_color = QColor(selection)
        self._ansi = [QColor(c) for c in ansi]
        # 256-colour codes 0-15 should follow the theme too
        self._hex16 = {_graphics.FG_BG_256[i]: i for i in range(16)}
        self._colors.clear()
        self.update()

    def _color(self, name, foreground, bold):
        if name == "default":
            return self._fg if foreground else None
        index = _ANSI_NAMES.get(name)
        if index is not None:
            if bold and foreground:
                index += 8
            return self._ansi[index]
        index = self._hex16.get(name)
        if index is not None:
            return self._ansi[index]
        color = self._colors.get(name)
        if color is None:
            color = self._colors[name] = QColor("#" + name)
        return color

    # ── process ──
    @property
    def running(self):
        return self.pid is not None

    def start(self, shell=None, cwd=None):
        """Start `shell` (default: the login shell) in folder `cwd`."""
        self.stop()
        self.shell = shell or self.shell or login_shell()
        self.cwd = cwd if cwd and os.path.isdir(cwd) else (self.cwd or os.path.expanduser("~"))

        env = dict(os.environ)
        env.update(TERM="xterm-256color", COLORTERM="truecolor",
                   TERM_PROGRAM="NordEditor")
        for var in ("COLUMNS", "LINES"):
            env.pop(var, None)

        with warnings.catch_warnings():       # fork is safe here: we exec at once
            warnings.simplefilter("ignore", DeprecationWarning)
            pid, fd = os.forkpty()
        if pid == 0:                          # ── child ──
            try:
                for sig in (signal.SIGPIPE, signal.SIGXFSZ, signal.SIGINT,
                            signal.SIGQUIT, signal.SIGTSTP, signal.SIGCHLD):
                    signal.signal(sig, signal.SIG_DFL)
                signal.pthread_sigmask(signal.SIG_SETMASK, [])
                os.chdir(self.cwd)
                os.execvpe(self.shell, [self.shell], env)
            finally:
                os._exit(127)

        self.pid, self.fd = pid, fd
        os.set_blocking(fd, False)
        self.screen.reset()
        self.screen.history.clear()
        self.stream = pyte.ByteStream(self.screen)
        self.scroll_offset = 0
        self._clear_selection()
        self._out.clear()
        self._fit_to_size(force=True)

        self._read_notifier = QSocketNotifier(fd, QSocketNotifier.Read, self)
        self._read_notifier.activated.connect(self._on_readable)
        self._write_notifier = QSocketNotifier(fd, QSocketNotifier.Write, self)
        self._write_notifier.setEnabled(False)
        self._write_notifier.activated.connect(self._flush)
        self.started.emit(self.shell)
        self.update()

    def stop(self):
        """End the shell (it receives SIGHUP, like closing a terminal window)."""
        pid, fd = self.pid, self.fd
        self._close_fd()
        if pid:
            try:
                os.kill(pid, signal.SIGHUP)
            except ProcessLookupError:
                pass
            _reap_later(pid)
        self.pid = None
        return fd is not None

    def _close_fd(self):
        for notifier in (self._read_notifier, self._write_notifier):
            if notifier is not None:
                notifier.setEnabled(False)
                notifier.deleteLater()
        self._read_notifier = self._write_notifier = None
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None

    def _on_readable(self):
        try:
            data = os.read(self.fd, 65536)
        except BlockingIOError:
            return
        except OSError:                       # EIO: the shell has exited
            data = b""
        if not data:
            self._on_exit()
            return
        self.stream.feed(data)
        if self.screen.title != self._title:
            self._title = self.screen.title
            self.title_changed.emit(self._title)
        self._repaint.start()

    def _on_exit(self):
        pid = self.pid
        self._close_fd()
        self.pid = None
        code = _reap(pid) if pid else 0
        self.stream.feed(
            f"\r\n\x1b[2m[process exited with code {code} — press Enter to "
            f"restart]\x1b[0m".encode()
        )
        self.finished.emit(code)
        self.update()

    def _send(self, data):
        """Queue bytes for the shell (writes never block the editor)."""
        if self.fd is None:
            return
        if isinstance(data, str):
            data = data.encode("utf-8")
        self._out += data
        self._flush()

    def _flush(self):
        if self.fd is None:
            self._out.clear()
            return
        while self._out:
            try:
                n = os.write(self.fd, self._out)
            except BlockingIOError:
                break
            except OSError:
                self._out.clear()
                break
            del self._out[:n]
        if self._write_notifier is not None:
            self._write_notifier.setEnabled(bool(self._out))

    def _fit_to_size(self, force=False):
        cols = max(2, (self.width() - 2 * PAD) // self._cw)
        rows = max(1, (self.height() - 2 * PAD) // self._ch)
        if force or (cols, rows) != (self.screen.columns, self.screen.lines):
            self.screen.resize(rows, cols)
            if self.fd is not None:
                try:
                    fcntl.ioctl(self.fd, termios.TIOCSWINSZ,
                                struct.pack("HHHH", rows, cols, 0, 0))
                except OSError:
                    pass
            self.scroll_offset = min(self.scroll_offset, len(self.screen.history))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_to_size()

    # ── text access ──
    def _line(self, absolute):
        """Row at an absolute line number (history first, then screen)."""
        history = self.screen.history
        if absolute < len(history):
            return history[absolute]
        return self.screen.buffer[absolute - len(history)]

    def _top_line(self):
        return len(self.screen.history) - self.scroll_offset

    def line_text(self, absolute, start=0, end=None):
        row = self._line(absolute)
        end = self.screen.columns if end is None else end
        return "".join(row[x].data for x in range(start, end))

    def screen_text(self):
        """Visible screen as plain text (used by tests and 'Copy All')."""
        top = self._top_line()
        return "\n".join(self.line_text(top + y).rstrip()
                         for y in range(self.screen.lines))

    # ── painting ──
    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), self._bg)
        cw, ch = self._cw, self._ch
        top = self._top_line()
        sel = self._selection_range()
        first = max(0, (event.rect().top() - PAD) // ch)
        last = min(self.screen.lines, (event.rect().bottom() - PAD) // ch + 1)
        for y in range(first, last):
            self._paint_row(p, y, top + y, sel)

        # cursor
        cur = self.screen.cursor
        if self.scroll_offset == 0 and not cur.hidden and self.running:
            rect = QRect(PAD + cur.x * cw, PAD + cur.y * ch, cw, ch)
            if self.hasFocus():
                p.fillRect(rect, self._cursor_color)
                char = self.screen.buffer[cur.y][cur.x].data
                if char.strip():
                    p.setPen(self._bg)
                    p.setFont(self._font)
                    p.drawText(rect.x(), rect.y() + self._ascent, char)
            else:
                p.setPen(self._cursor_color)
                p.drawRect(rect.adjusted(0, 0, -1, -1))
        p.end()

    def _paint_row(self, p, y, absolute, sel):
        row = self._line(absolute)
        cw, ch = self._cw, self._ch
        py = PAD + y * ch
        baseline = py + self._ascent
        columns = self.screen.columns
        sel_from = sel_to = -1
        if sel:
            (l0, c0), (l1, c1) = sel
            if l0 <= absolute <= l1:
                sel_from = c0 if absolute == l0 else 0
                sel_to = c1 if absolute == l1 else columns

        x = 0
        while x < columns:
            char = row[x]
            selected = sel_from <= x < sel_to
            fg = self._color(char.fg, True, char.bold)
            bg = self._color(char.bg, False, False)
            if char.reverse:
                fg, bg = (bg or self._bg), fg
            if selected:
                bg = self._sel_color
            # gather a run of cells with the same look (ASCII only, so every
            # character is exactly one cell wide)
            run = [char.data]
            x0 = x
            x += 1
            if char.data.isascii():
                while x < columns:
                    nxt = row[x]
                    if (not nxt.data.isascii() or nxt.fg != char.fg or nxt.bg != char.bg
                            or nxt.bold != char.bold or nxt.italics != char.italics
                            or nxt.underscore != char.underscore
                            or nxt.strikethrough != char.strikethrough
                            or nxt.reverse != char.reverse
                            or (sel_from <= x < sel_to) != selected):
                        break
                    run.append(nxt.data)
                    x += 1
            px = PAD + x0 * cw
            width = (x - x0) * cw
            if bg is not None:
                p.fillRect(px, py, width, ch, bg)
            text = "".join(run)
            if not text.strip():
                continue
            if char.bold:
                p.setFont(self._bold_font)
            elif char.italics:
                p.setFont(self._italic_font)
            else:
                p.setFont(self._font)
            p.setPen(fg)
            p.drawText(px, baseline, text)
            if char.underscore:
                p.drawLine(px, baseline + 2, px + width - 1, baseline + 2)
            if char.strikethrough:
                mid = py + ch // 2
                p.drawLine(px, mid, px + width - 1, mid)

    # ── selection & clipboard ──
    def _cell_at(self, pos):
        col = min(self.screen.columns, max(0, (pos.x() - PAD + self._cw // 2) // self._cw))
        row = min(self.screen.lines - 1, max(0, (pos.y() - PAD) // self._ch))
        return self._top_line() + row, col

    def _selection_range(self):
        if self._sel_start is None or self._sel_end is None or self._sel_start == self._sel_end:
            return None
        return tuple(sorted((self._sel_start, self._sel_end)))

    def _clear_selection(self):
        self._sel_start = self._sel_end = None

    def selected_text(self):
        sel = self._selection_range()
        if not sel:
            return ""
        (l0, c0), (l1, c1) = sel
        lines = []
        for line in range(l0, l1 + 1):
            start = c0 if line == l0 else 0
            end = c1 if line == l1 else self.screen.columns
            lines.append(self.line_text(line, start, end).rstrip())
        return "\n".join(lines)

    def copy(self):
        text = self.selected_text()
        if text:
            QApplication.clipboard().setText(text)

    def paste(self, mode=QClipboard.Clipboard):
        text = QApplication.clipboard().text(mode)
        if not text or not self.running:
            return
        text = text.replace("\r\n", "\r").replace("\n", "\r")
        if _BRACKETED_PASTE in self.screen.mode:
            text = "\x1b[200~" + text.replace("\x1b", "") + "\x1b[201~"
        self._send(text)
        self._after_input()

    def clear(self):
        """Clear the screen and scrollback (like `clear` in the shell)."""
        self.screen.history.clear()
        self._clear_selection()
        self.scroll_offset = 0
        if self.running:
            self._send(b"\x0c")               # Ctrl+L: shell redraws its prompt
        self.update()

    def mousePressEvent(self, event):
        self.setFocus()
        if event.button() == Qt.LeftButton:
            self._sel_start = self._sel_end = self._cell_at(event.pos())
            self._selecting = True
            self.update()
        elif event.button() == Qt.MiddleButton:
            self.paste(QClipboard.Selection)

    def mouseMoveEvent(self, event):
        if self._selecting:
            self._sel_end = self._cell_at(event.pos())
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._selecting:
            self._selecting = False
            text = self.selected_text()
            if text:                              # Linux "select to copy"
                QApplication.clipboard().setText(text, QClipboard.Selection)

    def mouseDoubleClickEvent(self, event):
        line, col = self._cell_at(event.pos())
        text = self.line_text(line)
        col = min(col, len(text) - 1)
        if col < 0 or not text[col].strip():
            return
        word = lambda c: c.isalnum() or c in "_-./~:@%+"
        start = end = col
        while start > 0 and word(text[start - 1]):
            start -= 1
        while end < len(text) and word(text[end]):
            end += 1
        self._sel_start, self._sel_end = (line, start), (line, end)
        QApplication.clipboard().setText(self.selected_text(), QClipboard.Selection)
        self.update()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        copy_action = menu.addAction("Copy\tCtrl+Shift+C", self.copy)
        copy_action.setEnabled(bool(self.selected_text()))
        menu.addAction("Paste\tCtrl+Shift+V", lambda: self.paste()).setEnabled(self.running)
        menu.addSeparator()
        menu.addAction("Clear", self.clear)
        menu.addAction("Restart", lambda: self.start(self.shell, self.cwd))
        menu.exec_(event.globalPos())

    # ── scrolling ──
    def scroll_lines(self, delta):
        """Scroll back (positive) or forward (negative) through history."""
        new = max(0, min(len(self.screen.history), self.scroll_offset + delta))
        if new != self.scroll_offset:
            self.scroll_offset = new
            self.update()

    def wheelEvent(self, event):
        steps = event.angleDelta().y() // 40 or (1 if event.angleDelta().y() > 0 else -1)
        if self.screen.in_alt_screen and self.running:
            # full-screen programs (less, man, vim) scroll with arrow keys
            key = b"\x1bOA" if steps > 0 else b"\x1bOB"
            self._send(key * abs(steps))
        else:
            self.scroll_lines(steps)

    # ── keyboard ──
    def _is_passthrough(self, event):
        combo = int(event.modifiers() & ~Qt.KeypadModifier) | event.key()
        seq = QKeySequence(combo)
        return any(s.matches(seq) == QKeySequence.ExactMatch for s in self.passthrough)

    def event(self, event):
        if event.type() == QEvent.ShortcutOverride:
            # Ctrl+C, Ctrl+W, Ctrl+S … belong to the shell while the terminal
            # has focus, except the few shortcuts listed in `passthrough`.
            if not self._is_passthrough(event):
                event.accept()
                return True
        elif event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Tab, Qt.Key_Backtab):
            self.keyPressEvent(event)             # don't move focus on Tab
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        key, mods = event.key(), event.modifiers()
        ctrl = mods & Qt.ControlModifier
        shift = mods & Qt.ShiftModifier

        if ctrl and shift and key == Qt.Key_C:
            self.copy()
            return
        if (ctrl and shift and key == Qt.Key_V) or (shift and key == Qt.Key_Insert):
            self.paste()
            return
        if shift and key == Qt.Key_PageUp:
            self.scroll_lines(self.screen.lines - 1)
            return
        if shift and key == Qt.Key_PageDown:
            self.scroll_lines(-(self.screen.lines - 1))
            return
        if not self.running:
            if key in (Qt.Key_Return, Qt.Key_Enter):
                self.start(self.shell, self.cwd)
            return

        data = key_to_bytes(key, mods, event.text(),
                            app_cursor=_APP_CURSOR in self.screen.mode)
        if data:
            self._send(data)
            self._after_input()

    def _after_input(self):
        if self.scroll_offset or self._sel_start is not None:
            self.scroll_offset = 0
            self._clear_selection()
            self.update()

    def inputMethodEvent(self, event):
        text = event.commitString()
        if text and self.running:
            self._send(text)
            self._after_input()
        event.accept()

    def inputMethodQuery(self, query):
        if query == Qt.ImCursorRectangle:
            cur = self.screen.cursor
            return QRect(PAD + cur.x * self._cw, PAD + cur.y * self._ch, self._cw, self._ch)
        return super().inputMethodQuery(query)

    def focusNextPrevChild(self, next_):
        return False

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.update()


# ─────────────────────────────────────────────
#  CHILD PROCESS CLEAN-UP
# ─────────────────────────────────────────────
def _reap(pid):
    """Collect an exited child; returns its exit code (or -1 if unknown)."""
    for _ in range(40):                       # it is exiting: wait ≤ 0.2 s
        try:
            done, status = os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            return -1
        if done:
            break
        time.sleep(0.005)
    else:
        _reap_later(pid)
        return -1
    if os.WIFEXITED(status):
        return os.WEXITSTATUS(status)
    if os.WIFSIGNALED(status):
        return 128 + os.WTERMSIG(status)
    return -1


def _reap_later(pid, tries=20):
    """Avoid zombie processes: wait for `pid` in the background, then kill."""
    def attempt(left=tries):
        try:
            done, _ = os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            return
        if done:
            return
        if left <= 0:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                return
            QTimer.singleShot(200, lambda: attempt(0) if _alive(pid) else None)
            return
        QTimer.singleShot(250, lambda: attempt(left - 1))
    QTimer.singleShot(50, attempt)


def _alive(pid):
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
        return not done
    except ChildProcessError:
        return False
