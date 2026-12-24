"""
themes.py — colour themes for NordEditor.

Palettes follow the well-known themes they are named after; a few colours in
the light variants are slightly darkened so text stays readable (contrast
ratio ≥ 4.5:1 for text, ≥ 3:1 for syntax colours).

Each theme fills the same set of colour *roles*, so the editor, the syntax
highlighter and the terminal never need to know which theme is active.
To add a theme, add a Theme(...) to THEMES; it shows up in View ▸ Theme.
"""

from dataclasses import dataclass
from typing import Optional, Tuple


@dataclass(frozen=True)
class Theme:
    name: str
    kind: str                 # "dark", "pale" or "light" (menu section)

    # ── interface ──
    bg: str                   # window background
    panel: str                # menu bar, toolbar, tab bar, status bar, gutter
    editor_bg: str            # text area (and terminal) background
    text: str                 # normal text
    muted: str                # line numbers, inactive tabs, labels
    current_line: str         # highlight of the line with the cursor
    selection: str            # selected text background
    border: str               # separators and outlines
    accent: str               # focus, selected tab, current line number

    # ── syntax ──
    keyword: str
    builtin: str
    string: str
    number: str
    comment: str
    function: str             # function names, bash variables
    type: str                 # class names, decorators, HTML attributes
    tag: str                  # HTML tags; also used for errors

    # ── terminal: 16 ANSI colours (black, red, green, yellow, blue,
    #    magenta, cyan, white, then the bright versions) ──
    ansi: Tuple[str, ...] = ()

    # Optional overrides for the find bar's status colours
    success: Optional[str] = None
    warning: Optional[str] = None

    @property
    def error(self):
        return self.tag

    @property
    def ok(self):
        return self.success or self.string

    @property
    def warn(self):
        return self.warning or self.number

    @property
    def is_dark(self):
        return self.kind == "dark"


THEMES = [
    # ─────────────────────────── dark ───────────────────────────
    Theme(
        "NordEditor Dark", "dark",
        bg="#1e1f2b", panel="#16171f", editor_bg="#1e1f2b", text="#cdd6f4",
        muted="#4a4f6a", current_line="#252638", selection="#3d59a1",
        border="#313244", accent="#89b4fa",
        keyword="#cba6f7", builtin="#89b4fa", string="#a6e3a1", number="#fab387",
        comment="#585b70", function="#94e2d5", type="#f9e2af", tag="#f38ba8",
        ansi=("#45475a", "#f38ba8", "#a6e3a1", "#f9e2af", "#89b4fa", "#f5c2e7",
              "#94e2d5", "#bac2de", "#585b70", "#f38ba8", "#a6e3a1", "#f9e2af",
              "#89b4fa", "#f5c2e7", "#94e2d5", "#a6adc8"),
        warning="#f9e2af",
    ),
    Theme(
        "Nord", "dark",
        bg="#2e3440", panel="#272c36", editor_bg="#2e3440", text="#d8dee9",
        muted="#4c566a", current_line="#3b4252", selection="#434c5e",
        border="#3b4252", accent="#88c0d0",
        keyword="#81a1c1", builtin="#88c0d0", string="#a3be8c", number="#b48ead",
        comment="#616e88", function="#8fbcbb", type="#ebcb8b", tag="#bf616a",
        ansi=("#3b4252", "#bf616a", "#a3be8c", "#ebcb8b", "#81a1c1", "#b48ead",
              "#88c0d0", "#e5e9f0", "#4c566a", "#bf616a", "#a3be8c", "#ebcb8b",
              "#81a1c1", "#b48ead", "#8fbcbb", "#eceff4"),
        warning="#ebcb8b",
    ),
    Theme(
        "Dracula", "dark",
        bg="#282a36", panel="#21222c", editor_bg="#282a36", text="#f8f8f2",
        muted="#6272a4", current_line="#313341", selection="#44475a",
        border="#44475a", accent="#bd93f9",
        keyword="#ff79c6", builtin="#8be9fd", string="#f1fa8c", number="#bd93f9",
        comment="#6272a4", function="#50fa7b", type="#8be9fd", tag="#ff5555",
        ansi=("#21222c", "#ff5555", "#50fa7b", "#f1fa8c", "#bd93f9", "#ff79c6",
              "#8be9fd", "#f8f8f2", "#6272a4", "#ff6e6e", "#69ff94", "#ffffa5",
              "#d6acff", "#ff92df", "#a4ffff", "#ffffff"),
        success="#50fa7b", warning="#ffb86c",
    ),
    Theme(
        "Gruvbox Dark", "dark",
        bg="#282828", panel="#1d2021", editor_bg="#282828", text="#ebdbb2",
        muted="#7c6f64", current_line="#32302f", selection="#504945",
        border="#3c3836", accent="#83a598",
        keyword="#fb4934", builtin="#fabd2f", string="#b8bb26", number="#d3869b",
        comment="#928374", function="#8ec07c", type="#fabd2f", tag="#fb4934",
        ansi=("#282828", "#cc241d", "#98971a", "#d79921", "#458588", "#b16286",
              "#689d6a", "#a89984", "#928374", "#fb4934", "#b8bb26", "#fabd2f",
              "#83a598", "#d3869b", "#8ec07c", "#ebdbb2"),
        warning="#fe8019",
    ),
    Theme(
        "Tokyo Night", "dark",
        bg="#1a1b26", panel="#16161e", editor_bg="#1a1b26", text="#c0caf5",
        muted="#3b4261", current_line="#1f2335", selection="#283457",
        border="#292e42", accent="#7aa2f7",
        keyword="#bb9af7", builtin="#7dcfff", string="#9ece6a", number="#ff9e64",
        comment="#565f89", function="#7aa2f7", type="#e0af68", tag="#f7768e",
        ansi=("#15161e", "#f7768e", "#9ece6a", "#e0af68", "#7aa2f7", "#bb9af7",
              "#7dcfff", "#a9b1d6", "#414868", "#f7768e", "#9ece6a", "#e0af68",
              "#7aa2f7", "#bb9af7", "#7dcfff", "#c0caf5"),
        warning="#e0af68",
    ),
    Theme(
        "Solarized Dark", "dark",
        bg="#002b36", panel="#00212b", editor_bg="#002b36", text="#93a1a1",
        muted="#586e75", current_line="#073642", selection="#073f4c",
        border="#073642", accent="#268bd2",
        keyword="#859900", builtin="#268bd2", string="#2aa198", number="#d33682",
        comment="#586e75", function="#6c71c4", type="#b58900", tag="#dc322f",
        ansi=("#073642", "#dc322f", "#859900", "#b58900", "#268bd2", "#d33682",
              "#2aa198", "#eee8d5", "#586e75", "#cb4b16", "#859900", "#b58900",
              "#268bd2", "#6c71c4", "#2aa198", "#fdf6e3"),
        success="#859900", warning="#b58900",
    ),

    # ─────────────────────────── pale ───────────────────────────
    Theme(
        "Paper", "pale",
        bg="#fbf8f1", panel="#f1ece1", editor_bg="#fbf8f1", text="#3b3a36",
        muted="#b0a48f", current_line="#f3eee3", selection="#e6dcc6",
        border="#e3dccd", accent="#2f6f9f",
        keyword="#8a3fa0", builtin="#2f6f9f", string="#4f7a28", number="#b5562b",
        comment="#9a907c", function="#2a7f7a", type="#9c6a00", tag="#b0413e",
        ansi=("#3b3a36", "#b0413e", "#4f7a28", "#9c6a00", "#2f6f9f", "#8a3fa0",
              "#2a7f7a", "#9a907c", "#6b6558", "#c4504c", "#5f8f33", "#b07b0a",
              "#3a82b8", "#9c52b3", "#33918b", "#b0a48f"),
    ),
    Theme(
        "Solarized Light", "pale",
        bg="#fdf6e3", panel="#eee8d5", editor_bg="#fdf6e3", text="#4a5f66",
        muted="#93a1a1", current_line="#f5efdc", selection="#e0d8c0",
        border="#e4ddc8", accent="#268bd2",
        keyword="#809300", builtin="#268bd2", string="#28988f", number="#d33682",
        comment="#93a1a1", function="#6c71c4", type="#ae8400", tag="#dc322f",
        ansi=("#073642", "#dc322f", "#859900", "#b58900", "#268bd2", "#d33682",
              "#2aa198", "#93a1a1", "#586e75", "#cb4b16", "#859900", "#b58900",
              "#268bd2", "#6c71c4", "#2aa198", "#657b83"),
        success="#859900", warning="#b58900",
    ),
    Theme(
        "Nord Snow", "pale",
        bg="#eceff4", panel="#e5e9f0", editor_bg="#eceff4", text="#2e3440",
        muted="#9aa3b5", current_line="#e5e9f0", selection="#d0d8e6",
        border="#d8dee9", accent="#5e81ac",
        keyword="#5e81ac", builtin="#3f7c99", string="#5f7f43", number="#9b6a93",
        comment="#8a94a8", function="#3f7f7d", type="#a0782a", tag="#bf616a",
        ansi=("#3b4252", "#bf616a", "#5f7f43", "#a0782a", "#5e81ac", "#9b6a93",
              "#3f7f7d", "#8a94a8", "#4c566a", "#bf616a", "#6f8f55", "#b08a3a",
              "#81a1c1", "#b48ead", "#4c8c8a", "#4c566a"),
    ),

    # ─────────────────────────── light ──────────────────────────
    Theme(
        "Daylight", "light",
        bg="#ffffff", panel="#f3f4f6", editor_bg="#ffffff", text="#24292f",
        muted="#a0a7b4", current_line="#f5f7fa", selection="#cfe3ff",
        border="#d8dee4", accent="#0969da",
        keyword="#8250df", builtin="#0969da", string="#1a7f37", number="#bc4c00",
        comment="#6e7781", function="#0a7b83", type="#9a6700", tag="#cf222e",
        ansi=("#24292f", "#cf222e", "#1a7f37", "#9a6700", "#0969da", "#8250df",
              "#0a7b83", "#6e7781", "#57606a", "#a40e26", "#116329", "#7d4e00",
              "#0550ae", "#6639ba", "#08636a", "#8c959f"),
    ),
    Theme(
        "Latte", "light",
        bg="#eff1f5", panel="#e6e9ef", editor_bg="#eff1f5", text="#4c4f69",
        muted="#9ca0b0", current_line="#e6e9ef", selection="#ccd0da",
        border="#ccd0da", accent="#1e66f5",
        keyword="#8839ef", builtin="#1e66f5", string="#3e9a29", number="#e65b0a",
        comment="#9ca0b0", function="#179299", type="#bb7718", tag="#d20f39",
        ansi=("#5c5f77", "#d20f39", "#40a02b", "#df8e1d", "#1e66f5", "#ea76cb",
              "#179299", "#acb0be", "#6c6f85", "#d20f39", "#40a02b", "#df8e1d",
              "#1e66f5", "#ea76cb", "#179299", "#bcc0cc"),
    ),
]

THEMES_BY_NAME = {t.name: t for t in THEMES}
DEFAULT_THEME = THEMES[0]

SECTIONS = [("dark", "Dark"), ("pale", "Pale"), ("light", "Light")]


def get_theme(name):
    """Return the theme called `name`, or the default theme."""
    return THEMES_BY_NAME.get(name, DEFAULT_THEME)
