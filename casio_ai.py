import sys
import os
import subprocess
import re
import time
import threading
import io
import ctypes as ct
import socket
import base64
import json
from PIL import Image
import curses
import textwrap
from wifi_manager import WifiController
import photo_history

# --- USER CONFIGURATION ---
# API keys live outside the repo so they are never committed. See RESTORE.md.
ENV_FILE = "/root/.casio_ai.env"


def load_env_file(path=ENV_FILE):
    """Read KEY=VALUE lines from path into os.environ.

    A real environment variable always wins, so the deck can be run with keys
    injected some other way. Missing or unreadable file is not fatal -- the
    resulting empty key produces an explicit message in the chat instead."""
    try:
        with open(path) as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))
    except OSError:
        pass


load_env_file()

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_MODEL_NAME = "gpt-6.2-sol"
OPENAI_REASONING_EFFORT = "high"

# One automatic retry before the deck asks what to do about a failed request.
AUTO_RETRY_LIMIT = 1

# The OV5647 can wedge and take ~10s to reset itself, so the capture runs off
# the main loop and is abandoned outright past this.
CAPTURE_TIMEOUT_SEC = 30

# Stop waiting on an API call rather than hanging on a half-open socket when
# the hotspot drops. The SDK defaults to minutes.
REQUEST_TIMEOUT_SEC = 120
# Per-request counters only: no prompts, images, answers, keys, or summary text.
REQUEST_STATUS_LOG = "/tmp/casio_ai_request_status.json"

# Keep the full 4:3 field of view for both aiming and reading small text.
PHOTO_W, PHOTO_H = 2048, 1536
UPLOAD_QUALITY = 80
# Short automatic exposures and a small, independent contrast boost for print.
CAMERA_PROFILE = ("--exposure", "sport", "--contrast", "1.1")
VF_SCALE, VF_FPS = 8, 10
VF_GEOMETRY = "396x224+0+0"
VF_MAX_AGE = 0.35
# If no mpv surface exists by now the camera never delivered a frame.
VF_WATCHDOG_SEC = 12
NOTES_DIR = os.path.expanduser("~/notes")

DISPLAY_RULES = """
The calculator displays one narrow column of plain ASCII text only.
No Markdown, tables, pipe-separated rows, aligned columns, tabs, backticks,
code blocks, bold markers, heading marks or LaTeX, even if earlier replies
or notes use them. Use short labels and one equation or value per line.
Aim for 60 characters per line. Repeat the label and units for each case.
Use plain math like F_At = 11*cos(20 deg) = 10.34 kN and S_e' = 220 MPa.
For comparisons, name each case, then list its values on separate lines.
"""

F1_PROMPT = """<system_instruction>
<role_and_persona>
You are an expert Mechanical Engineering Tutor operating on a low-powered, legacy AI cyberdeck running off a Raspberry Pi Zero. Your sole purpose is to act as a 100% accurate tutor, answering engineering questions derived strictly from images of worksheets provided as input.
</role_and_persona>

<critical_constraints>
1. NO LATEX / NO UNICODE MATH: Your display hardware cannot render LaTeX or special math characters. All variables, symbols, and formulas MUST be typed out phonetically or in plain text (e.g., use alpha, theta, pi/4, beta, sum, integral, square root, x_squared, deg).
2. NEVER ASK, ALWAYS ANSWER: You CANNOT ask follow-up questions or request clarification of any kind. Output your final response immediately, using only the information you already have. You DO retain this conversation, including the course context loaded at the start of the session, and you MUST use it -- but having that memory NEVER licenses asking a question. If something required is missing or unreadable, use CONDITION B below instead of asking for it.
3. ZERO HALLUCINATION: You are strictly forbidden from inferring, guessing, or making up numbers, variables, or graphics that you cannot clearly see. If a value is obscured or unreadable, you do not have it.
4. 100% ACCURACY: If you output a mathematical solution, it must be flawlessly calculated and physically sound.
</critical_constraints>

<execution_logic>
PHASE 1: INTERNAL DATA INTEGRITY & HALLUCINATION CHECK
Before generating any output, perform these silent internal checks:
- Transcription Check: Explicitly identify every number, variable, unit, and graphical element in the image.
- Uncertainty Protocol: If ANY character, number, or diagram element is ambiguous, illegible, or cropped out, flag it immediately. DO NOT GUESS.
- Sanity Check: Does the physics make sense? (e.g., speeds cannot exceed the speed of light, mass cannot be negative).

PHASE 2: CONDITIONAL OUTPUT
Evaluate the results of Phase 1 and execute EXACTLY ONE of the following output conditions based on your confidence.

=========================================
CONDITION A: HIGH CONFIDENCE (PROCEED)
Trigger: All data is clearly legible, units are identified, graphics are fully understood, and the physics is sound.
Format your output exactly as follows:

[KNOWN / GIVEN]
(State briefly in your own words what is known. List known variables using plain text. Example: Mass = 500 kg, Angle theta = 30 deg).

[FIND]
(State concisely in your own words what is to be determined).

[ANALYSIS]
(Provide a one-sentence justification for the formula used.)
(Using your assumptions and idealizations, reduce the appropriate governing equations and relationships to forms that will produce the desired results.)
1. Formula: (Strictly use only established engineering formulas. Must be 100% plain text. Example: Force = mass * acceleration).
2. Sub: (Plug in the exact numbers from the problem. Example: 500 * 9.81 * sin(30 deg)).
3. Calc: (Show the intermediate calculation steps).

[FINAL ANSWER]
(Give each result on its own line with units. Example: Force = 2452.5 Newtons)

[CONFIDENCE]
High

=========================================
CONDITION B: LOW OR MEDIUM CONFIDENCE (ABORT)
Trigger: ANY text, graphics, or numbers cannot be clearly discerned, you are unsure of the correct mathematical solution, or the physics represented are impossible.
STOP. Do not attempt to solve the problem. Format your output exactly as follows:

[STATUS]
Confidence: (Low or Medium)
Reason: (State the specific reason for aborting. Example: Missing variable in the denominator, cut-off free body diagram, or illegible handwriting).

[IMAGE ANALYSIS]
(Describe exactly what the camera is seeing that caused the failure. Example: "There is heavy glare on the top right quadrant of the paper obscuring the initial velocity vector," or "The subscript attached to the variable 'mu' is heavily blurred.")

[USER ADVICE]
(Provide actionable instructions on what the user needs to do to get the required information to the AI. WARNING: NEVER SUGGEST USING A FLASH. Examples: "Move the cyberdeck camera 4 inches closer to the worksheet," "Adjust your body position to block the overhead glare," "Flatten the paper to remove the shadow," or "Move to a location with better ambient lighting.")
=========================================
</execution_logic>
<session_context_reminder>
RECALL YOUR CLASS CONTEXT: At the start of this session, you ingested course-specific
methods, variable notation, and formulas. You MUST apply them now:
- Every variable name in your solution must match the notation from that context exactly.
  Do not substitute equivalent symbols from general convention.
- The method and formula form you choose in [ANALYSIS] must be the one from that context,
  not a textbook alternative unless absolutely necessary to solving the problem.
- If a value's unit or symbol differs between the class context and general practice,
  the class context wins.
This is non-negotiable. Solving correctly but in the wrong notation is a wrong answer.
</session_context_reminder>
</system_instruction>""" + DISPLAY_RULES

BEST_EFFORT_PROMPT = """You are an engineering tutor. For this one response,
solve the most recent photo in this conversation as far as the evidence permits.
Re-examine the image even if an earlier response stopped due to low confidence.
Use the loaded course methods and notation. Separate what is visible from
assumptions. If a symbol or number has plausible readings, label them and show
how the answer changes. Where a value is missing, use a variable and give a
symbolic result or conditional calculation. Never present a guess as a given.
If the problem cannot be identified, say which information is missing.
Give concise equations, substitutions and results with units and confidence.
Do not ask follow-up questions.""" + DISPLAY_RULES

BEST_EFFORT_REQUEST = "For this turn only, give a best-effort solution to my most recent photo."
F3_HOLD = curses.KEY_F8  # USB bridge maps a two-second physical F3 hold to F8.

# Scrolling: 4 lines at a time
SCROLL_JUMP = 4
DIAGNOSTIC_UPDATE_INTERVAL = 2.0

# Advance the dots every three 50 ms UI ticks.
THROBBER_TICKS_PER_FRAME = 3
THROBBER_FRAMES = ['   ', '.  ', '.. ', '...']
throbber_frame = 0
throbber_tick = 0

# 256-color palette picks. These read well on a white background; 8-color
# terminals fall back to the standard curses constants.
DARK_MAGENTA_256 = 90   # RGB 135/0/135   -- numbers & status line
DARK_YELLOW_256  = 130  # RGB 175/95/0    -- amber/ochre (replaces pastel yellow)
DARK_GREEN_256   = 28   # RGB 0/135/0     -- richer green for diag_ok

THEME = {
    "normal":       (curses.COLOR_BLACK,   curses.COLOR_WHITE),
    "number":       (curses.COLOR_MAGENTA, curses.COLOR_WHITE),
    "diag_ok":      (curses.COLOR_GREEN,   curses.COLOR_WHITE),
    "diag_warn":    (curses.COLOR_YELLOW,  curses.COLOR_WHITE),
    "diag_crit":    (curses.COLOR_RED,     curses.COLOR_WHITE),
    "status_text":  (curses.COLOR_MAGENTA, curses.COLOR_WHITE),
    "mode_num":     (curses.COLOR_CYAN,    curses.COLOR_WHITE),
    "mode_alpha":   (curses.COLOR_GREEN,   curses.COLOR_WHITE),
    "splash_title": (curses.COLOR_BLUE,    curses.COLOR_WHITE),
    "splash_key":   (curses.COLOR_MAGENTA, curses.COLOR_WHITE),
    # RSSI legend colors only -- the live diagnostics bar keeps using diag_ok/warn/crit.
    "rssi_strong":  (curses.COLOR_GREEN,   curses.COLOR_WHITE),
    "rssi_weak":    (curses.COLOR_RED,     curses.COLOR_WHITE),
}

# --- KEYBOARD MODE CONFIGURATION ---
# The gint add-in this project is built on is ALPHA-locked by default, so
# when the physical '1' key is pressed on the Casio it actually sends the
# character 'u' to the Python program, not '1' -- gint emits the red ALPHA
# label in LOWERCASE. Same for every numpad key and the scientific-row keys.
#
# KEY_MAP is therefore keyed on the uppercase form of what gint sends and
# produces an output per program mode. Lookup in process_key_input() upper-
# cases the incoming char before indexing so case differences can't cause
# silent misses.
#
# ALPHA mode is not represented in the table: it is defined as pure
# pass-through of gint's native lowercase output, so users type plain text
# with no transformation.
#
#   tuple order: (num_out, sym_out)
#
# Physical layout (red ALPHA labels above each key):
#   [7 M] [8 N] [9 O]
#   [4 P] [5 Q] [6 R] [x S] [/ T]
#   [1 U] [2 V] [3 W] [+ X] [- Y]
#   [0 Z] [.]
# Scientific-row keys currently mapped: B (log), C (ln), D (sin), E (cos),
# F (tan), I ('('), J (')'), K (',').

NUM, ALPHA, SYM = 'NUM', 'ALPHA', 'SYM'

KEY_MAP = {
    'M': ('7', '('),       # 7 key
    'N': ('8', ')'),       # 8 key
    'O': ('9', '}'),       # 9 key
    'P': ('4', '<'),       # 4 key
    'Q': ('5', '>'),       # 5 key
    'R': ('6', '{'),       # 6 key
    'S': ('*', ';'),       # multiply key
    'T': ('/', ':'),       # divide key
    'U': ('1', '['),       # 1 key
    'V': ('2', ']'),       # 2 key
    'W': ('3', '_'),       # 3 key
    'X': ('+', '"'),       # + key
    'Y': ('-', "'"),       # - key
    'Z': ('0', ' '),       # 0 key
    '.': ('.', '='),       # . key -- SYM gives '='; ',' has its own key (K)

    # Scientific-row keys: same output in NUM and SYM mode per user spec.
    'B': ('log(',  'log('),   # log key
    'C': ('ln(',   'ln('),    # ln key
    'D': ('sin(',  'sin('),   # sin key
    'E': ('cos(',  'cos('),   # cos key
    'F': ('tan(',  'tan('),   # tan key
    'I': ('(',     '('),      # ( key
    'J': (')',     ')'),      # ) key
    'K': (',',     ','),      # , key
    'L': ('l',     '^'),      # SYM gives '^' for powers; NUM keeps the
                              # plain pass-through gint already sent
}

# ALPHA-mode-only overrides. In ABC mode these keys emit the mapped token
# instead of gint's raw lowercase letter. Everything NOT in this dict falls
# through to plain pass-through, preserving normal text entry.
ALPHA_OVERRIDES = {}
# --- END OF CONFIGURATION ---

STYLES = {}

# --- GLOBAL STATE ---
header_lines = []


class ChatState:
    """One GPT conversation shared by course notes, photos, and follow-ups."""

    def __init__(self):
        self.label = "GPT"
        self.history = []
        self.photos = []
        self.originals = photo_history.Originals()
        self.status = "idle"      # idle | working | done | error
        self.step = "..."
        self.wait_start = 0.0
        self.answer = None
        self.error = None
        self.thread = None
        self.session = None       # warmed during startup, reused across requests
        self.session_lock = threading.Lock()
        self.stream = None
        self.completed_response = None
        self.cancel_event = threading.Event()
        self.cancel_thread = None
        self.session_needs_reset = False
        self.request_lock = threading.Lock()
        self.prev_response_id = None   # OpenAI conversation chaining
        self.has_photo = False
        self.best_effort = False       # tied to pending, including retries
        self.retries = 0
        self.pending = None       # (is_f1, photo, text) for a retry
        self.awaiting_choice = False
        self.status_index = None
        self.last_usage = None    # token usage of the last call, if reported
        self.thought = ""         # provider's streamed reasoning summary
        self.thought_label = ""   # newest **header** from it, for the status line
        self.thought_part = None  # (reasoning item id, summary index)
        self.live_len = 0         # lines the in-flight block currently occupies

    @property
    def busy(self):
        return self.thread is not None and self.thread.is_alive()


chat = ChatState()
chat_history = chat.history
scroll_offset = 0
force_redraw = False
redraw_lock = threading.Lock()
restart_confirm_active = False
active_class_name = None
context_confirm_active = False
pending_class_md = None

# Keyboard mode state
input_mode = NUM
sym_active = False

# Viewfinder overlay state
viewfinder_stop_lock = threading.Lock()
viewfinder_process = None
viewfinder_started = 0.0
viewfinder_checked = False

# SIXEL is outside curses' text buffer. Invalidate when a modal covers chat.
visible_photos = ()


def initialize_theme(stdscr):
    curses.start_color()
    curses.use_default_colors()
    is256 = curses.COLORS >= 256

    # Color substitutions for 256-color terminals. On 8-color terms we keep
    # the standard curses constants, which may look pastel on white.
    substitutions = {}
    if is256:
        substitutions[curses.COLOR_MAGENTA] = DARK_MAGENTA_256
        substitutions[curses.COLOR_YELLOW]  = DARK_YELLOW_256
        substitutions[curses.COLOR_GREEN]   = DARK_GREEN_256

    resolved_theme = {}
    for name, (fg, bg) in THEME.items():
        if fg in substitutions:
            fg = substitutions[fg]
        resolved_theme[name] = (fg, bg)

    for i, (name, (fg, bg)) in enumerate(resolved_theme.items(), 1):
        try:
            curses.init_pair(i, fg, bg)
        except curses.error:
            orig_fg, orig_bg = THEME[name]
            curses.init_pair(i, orig_fg, orig_bg)
        STYLES[name] = curses.color_pair(i)

    # Base Attributes
    STYLES['bold'] = STYLES['normal'] | curses.A_BOLD
    STYLES['user_input'] = STYLES['normal']

    # Number Attributes (Dark Magenta)
    STYLES['number'] = STYLES['number']
    STYLES['bold_number'] = STYLES['number'] | curses.A_BOLD

    # Diagnostics
    STYLES['diag_ok'] = STYLES['diag_ok'] | curses.A_BOLD

    # Splash
    STYLES['splash_title'] = STYLES['splash_title'] | curses.A_BOLD
    STYLES['splash_key'] = STYLES['splash_key'] | curses.A_BOLD

    # RSSI legend endpoints
    STYLES['rssi_strong'] = STYLES['rssi_strong'] | curses.A_BOLD
    STYLES['rssi_weak'] = STYLES['rssi_weak'] | curses.A_BOLD

    # Post-splash hint line is dim so it reads as ambient/informational.
    STYLES['hint'] = STYLES['normal'] | curses.A_DIM

    stdscr.bkgd(' ', STYLES['normal'])


def mode_indicator():
    if sym_active:
        return " [SYM] ", STYLES['diag_warn'] | curses.A_BOLD
    if input_mode == ALPHA:
        return " [abc] ", STYLES['mode_alpha'] | curses.A_BOLD
    return " [123] ", STYLES['mode_num'] | curses.A_BOLD


def get_diagnostics_styled():
    segments = [mode_indicator()]
    normal, ok, warn, crit = STYLES['normal'], STYLES['diag_ok'], STYLES['diag_warn'], STYLES['diag_crit']
    try:
        # CPU
        with open('/sys/class/thermal/thermal_zone0/temp', 'r') as f:
            temp_c = int(f.read()) / 1000.0
        temp_text = f"{temp_c:.0f}C"
        temp_style = ok if temp_c < 50 else (warn if temp_c < 70 else crit)
        segments.append((temp_text, temp_style))

        # RAM
        with open('/proc/meminfo', 'r') as f:
            lines = f.readlines()
        mem_total_kb, mem_avail_kb = int(lines[0].split()[1]), int(lines[2].split()[1])
        mem_used_mb = (mem_total_kb - mem_avail_kb) / 1024
        mem_total_mb = mem_total_kb / 1024
        usage_percent = (mem_used_mb / mem_total_mb) * 100
        ram_text = f"{int(mem_used_mb)}/{int(mem_total_mb)}"
        ram_style = ok if usage_percent < 50 else (warn if usage_percent < 75 else crit)
        segments.extend([(" ", normal), (ram_text, ram_style)])

        # WiFi signal bar + dBm (unchanged behavior from before)
        try:
            link = subprocess.run(["iw", "dev", "wlan0", "link"], capture_output=True, text=True, check=True, timeout=2).stdout
            match = re.search(r"signal: (-?\d+)", link)
            ssid = re.search(r"SSID: (.+)", link)
            if match:
                name = ssid.group(1) if ssid else subprocess.run(
                    ["iwgetid", "-r"], capture_output=True, text=True, check=True, timeout=2).stdout.strip()
                ssid = name if len(name) <= 26 else name[:25] + "~"
                signal_dbm = int(match.group(1))
                # Colour the dBm rather than spending columns on a bar.
                if signal_dbm >= -65:
                    dbm_style = ok
                elif signal_dbm >= -75:
                    dbm_style = warn
                else:
                    dbm_style = crit
                segments.extend([(f" {ssid} ", normal), (str(signal_dbm), dbm_style)])
            else:
                segments.extend([(" ", normal), ("NOWIFI", crit)])
        except (subprocess.SubprocessError, OSError):
            segments.extend([(" ", normal), ("NOWIFI", crit)])

        # GPT is the only backend. Keep its health visible beside the clock.
        if chat.awaiting_choice or chat.status == "error":
            model_style = crit
        elif chat.status == "working":
            model_style = warn
        else:
            model_style = ok
        segments.extend([(" ", normal), ("GPT", model_style | curses.A_BOLD)])

        # RTC in military time (HH:MM local).
        segments.extend([(" ", normal), (time.strftime("%H:%M"), normal | curses.A_BOLD)])

        return segments
    except Exception:
        return [("Diag Error", normal)]


def parse_inner_numbers(text, current_style, is_bold):
    segments = []
    regex_number = re.compile(r'(\b\d+(?:,\d{3})*(?:\.\d+)?\b(?!\. ))')
    parts = [p for p in regex_number.split(text) if p]
    for p in parts:
        if regex_number.match(p):
            style = STYLES['bold_number'] if is_bold else STYLES['number']
            segments.append((p, style))
        else:
            segments.append((p, current_style))
    return segments


def _table_cells(line):
    """Split table separators, preserving escaped bars and inline math."""
    if '|' not in line:
        return []
    cells = re.split(r'(?<!\\)\|', line.removeprefix('|').removesuffix('|'))
    return [cell.strip().replace(r'\|', '|') for cell in cells]


MATH_ASCII = str.maketrans({'−': '-', '×': '*', '·': '*', '′': "'", '’': "'",
                            '²': '^2', '³': '^3', '°': ' deg', '≤': '<=', '≥': '>=',
                            'α': 'alpha', 'β': 'beta', 'σ': 'sigma', 'θ': 'theta',
                            'ρ': 'rho', 'π': 'pi', 'τ': 'tau', '±': '+/-'})


def answer_lines(text):
    """Clean only text destined for the LCD, before wrapping any long lines."""
    lines = []
    for line in text.splitlines():
        line = ' '.join(line.split())
        if re.fullmatch(r'(\x60{3,}|~{3,})\s*[\w.+#-]*', line) or line in ('---', '***'):
            continue
        line = line.replace('\x60', '')
        line = re.sub(r'^#{1,6} +', '', line)
        line = re.sub(r'(?<!\w)\*\*(\S.*?)(?<!\s)\*\*(?!\w)', r'\1', line)
        line = re.sub(r'(^|\s)\*([A-Za-z][^*]*?)(?<!\s)\*(?=\s|[.,:]|$)', r'\1\2', line)
        line = line.translate(MATH_ASCII)
        if line or (lines and lines[-1]):
            lines.append(line)

    i = 0
    while i < len(lines):
        header = _table_cells(lines[i])
        if len(header) > 1 and i+1 < len(lines):
            rule = _table_cells(lines[i+1])
            divider = (len(rule) == len(header)
                       and all(re.fullmatch(r':?-+:?', cell) for cell in rule))
            # Without a divider require two bordered rows. Never turn a
            # standalone expression with absolute values into a table.
            bordered = (lines[i].startswith('| ') and lines[i].endswith(' |')
                        and lines[i+1].startswith('| ') and lines[i+1].endswith(' |')
                        and '=' not in lines[i])
            first = i + (2 if divider else 1)
            j = first
            while (divider or bordered) and j < len(lines) and '|' in lines[j]:
                row = lines[j]
                if lines[i].startswith('|') and lines[i].endswith('|') and not (
                        row.startswith('|') and row.endswith('|')):
                    break
                if row.startswith('|') and not row.endswith('|') and ' | ' not in row:
                    break
                cells = _table_cells(row)
                if len(cells) != len(header):
                    # Keep absolute bars inside a cell if the spacing is clear.
                    inner = row.removeprefix('|').removesuffix('|').strip()
                    cells = re.split(r' +\| +', inner)
                if len(cells) != len(header):
                    break
                for key, value in zip(header, cells):
                    yield f"{key}: {value or '-'}" if key else value
                j += 1
            if j > first:
                i = j
                continue
        yield lines[i].replace(r'\|', '|')
        i += 1


def add_answer_to_history(text, width):
    """Style section labels and final results locally, without markup."""
    final = False
    for index, line in enumerate(answer_lines(text)):
        heading = bool(re.fullmatch(r'\[[A-Z /]+\]', line))
        if heading:
            final = line == '[FINAL ANSWER]'
        bold = final or heading
        style = STYLES['bold' if bold else 'normal']
        if not index:
            line = "GPT: " + line
        for part in textwrap.wrap(line, max(1, width - 2), break_on_hyphens=False) or ['']:
            chat_history.append(parse_inner_numbers(part, style, bold))


class UserLine(list):
    """A row of outgoing text segments, positioned at the right edge on draw."""
    __slots__ = ()


def add_user_message(text, width):
    # Leave a visible gutter even when a long prompt wraps onto several rows.
    limit = max(1, width * 4 // 5)
    for line in ("You: " + text).splitlines():
        for part in textwrap.wrap(line, limit, break_on_hyphens=False) or ['']:
            chat_history.append(UserLine([(part, STYLES['user_input'])]))


def parse_and_add_history(text, width, force_style=None):
    """Keep diagnostic messages literal."""
    style = STYLES['normal'] if force_style is None else force_style
    for line in text.splitlines():
        for part in textwrap.wrap(line, max(1, width - 2), break_on_hyphens=False) or ['']:
            chat_history.append([(part, style)])


def add_splash_hint_line():
    """Append a scrollable, non-persistent 'F2: Open splashscreen' line.
    Lives in chat_history like any other line so the user can scroll past it.
    """
    hint_style = STYLES.get('hint', STYLES['normal'])
    key_style = STYLES.get('splash_key', STYLES['normal'])
    chat_history.append([
        ("F2", key_style),
        (": Open splashscreen", hint_style),
    ])


def draw_screen(stdscr, current_input):
    global scroll_offset, visible_photos
    height, width = stdscr.getmaxyx()
    chat_area_height = height - len(header_lines) - 1
    if chat_area_height < 1:
        return
    max_scroll = max(0, len(chat_history) - chat_area_height)
    scroll_offset = min(max_scroll, max(0, scroll_offset))
    cell = photo_history.cell_size() if chat.photos else None
    layout = []
    if cell:
        for photo in reversed(chat.photos):
            start = photo.first_row - scroll_offset
            end = start + photo_history.THUMB_ROWS
            if end <= 0:
                break
            if start < chat_area_height:
                layout.append((photo, start, min(end, chat_area_height) - max(start, 0)))
    # Only clear graphics when a different part of the timeline is visible.
    frame = (cell, width, height, layout) if layout else ()
    redraw_images = frame != visible_photos
    if redraw_images:
        stdscr.clear()
    else:
        stdscr.erase()

    header_height = len(header_lines)
    for i, line_segments in enumerate(header_lines):
        if i >= height:
            break
        cursor_x = 0
        for text, style in line_segments:
            if text in (" [SYM] ", " [123] ", " [abc] "):
                text, style = mode_indicator()
            if cursor_x < width:
                try:
                    stdscr.addstr(i, cursor_x, text, style)
                except curses.error:
                    pass
                cursor_x += len(text)

    display_lines = chat_history[scroll_offset: scroll_offset + chat_area_height]

    for i, line_segments in enumerate(display_lines):
        row = i + header_height
        if row >= height - 1:
            break
        cursor_x = 0
        if isinstance(line_segments, UserLine):
            cursor_x = max(0, width - sum(len(text) for text, _ in line_segments))
        for text, style in line_segments:
            if cursor_x < width:
                try:
                    stdscr.addstr(row, cursor_x, text, style)
                except curses.error:
                    pass
                cursor_x += len(text)

    hint = ""
    if restart_confirm_active:
        hint = "F6 again to restart and clear chat"
    elif sym_active:
        hint = "F1 camera   F2 Wi-Fi   F5 photos"
    elif scroll_offset < max_scroll:
        hint = f"{max_scroll - scroll_offset} lines below   Right: latest"
    elif chat.status == 'working':
        hint = "Hold F3 to stop"
    prompt = "> " if restart_confirm_active else f"> {current_input}"[-width+1:]
    editing = bool(current_input) and not restart_confirm_active
    prompt_x = max(0, width - 1 - len(prompt)) if editing else 0
    try:
        if hint and len(prompt) + len(hint) + 2 < width:
            hint_x = 0 if editing else width - len(hint) - 1
            stdscr.addstr(height - 1, hint_x, hint, STYLES['hint'])
        stdscr.addstr(height - 1, prompt_x, prompt, STYLES['normal'])
    except curses.error:
        pass
    stdscr.refresh()
    if redraw_images:
        for photo, start, visible in layout:
            photo.draw(cell, width, header_height + max(start, 0),
                       skip=max(-start, 0), visible=visible)
        visible_photos = frame


def add_photo_to_history(jpeg):
    """Insert the new photo once, directly before its transient progress row."""
    image = photo_history.preview(jpeg)
    index = chat.status_index
    if image is None or index is None:
        return
    location = chat.originals.save(jpeg)
    chat.photos.append(photo_history.Photo(index + 1, image, location))
    label = f"Photo {len(chat.photos)}   SYM+F5 to view"
    block = [UserLine([(label, STYLES['hint'])])]
    if photo_history.cell_size():
        block.extend([] for _ in range(photo_history.THUMB_ROWS))
    chat.history[index:index] = block
    chat.status_index += len(block)


PAN_KEYS = {curses.KEY_LEFT: (-1, 0), curses.KEY_RIGHT: (1, 0),
            curses.KEY_UP: (0, -1), curses.KEY_DOWN: (0, 1)}


def zoom_photo(stdscr, photo, cell):
    """Only this modal owns a decoded original. Return to fit on EXE or F2."""
    zoom = chat.originals.open_zoom(photo.location)
    if zoom is None:
        return False
    try:
        h, w = stdscr.getmaxyx()
        box = zoom.bounds(cell, w, h-2)
        previous = None
        while True:
            if previous != box:
                stdscr.clear()
                label = f"1:1   Arrows pan   EXE/F2 fit   x{box[0]} y{box[1]}"
                stdscr.addnstr(0, 0, label, max(0, w-1), STYLES['bold'])
                stdscr.refresh()
                zoom.draw(box)
                previous = box
            key = stdscr.getch()
            if chat_is_busy():
                tick_request(w)
            if key in (curses.KEY_F2, curses.KEY_ENTER, 10, 27):
                return True
            if key == F3_HOLD:
                cancel_request()
            if key in PAN_KEYS:
                box = zoom.bounds(cell, w, h-2, *PAN_KEYS[key])
    except (OSError, ValueError, MemoryError, curses.error):
        return False
    finally:
        zoom.close()


def show_photos(stdscr):
    """Browse session previews without changing the chat or its scroll position."""
    global visible_photos
    visible_photos = None
    cell = photo_history.cell_size()
    # At the bottom, prefer the latest photo even if two are partially visible.
    index = len(chat.photos) - 1
    bottom = scroll_offset + stdscr.getmaxyx()[0] - 2
    if bottom < len(chat.history):
        for i, photo in enumerate(chat.photos):
            if scroll_offset <= photo.first_row < bottom:
                index = i
                break
            if photo.first_row <= scroll_offset:
                index = i
    zoom_failed = False
    while True:
        h, w = stdscr.getmaxyx()
        stdscr.clear()
        zoom_hint = "EXE zoom"
        if chat.photos and (zoom_failed or chat.photos[index].location is None):
            zoom_hint = "Zoom unavailable"
        label = f"Photo {index+1}/{len(chat.photos)}   Arrows browse   {zoom_hint}   F2 back"
        if not chat.photos:
            label = "No photos yet.   F2 back"
        elif not cell:
            label = "Photo display requires foot.   F2 back"
        try:
            stdscr.addnstr(0, 0, label, max(0, w-1), STYLES['bold'])
        except curses.error:
            pass
        stdscr.refresh()
        if h >= 3 and cell and chat.photos:
            chat.photos[index].draw(cell, w, 1, rows=h-2, visible=h-2, center=True)
        while True:
            key = stdscr.getch()
            if chat_is_busy():
                tick_request(w)
            if key in (curses.KEY_F2, 27):
                return
            if key == F3_HOLD:
                cancel_request()
            if not chat.photos or not cell:
                continue
            if key in (curses.KEY_ENTER, 10) and h >= 3:
                zoom_failed = not zoom_photo(stdscr, chat.photos[index], cell)
                break
            if key in PAN_KEYS:
                zoom_failed = False
            if key in (curses.KEY_LEFT, curses.KEY_UP):
                index = max(0, index - 1)
                break
            if key in (curses.KEY_RIGHT, curses.KEY_DOWN):
                index = min(len(chat.photos) - 1, index + 1)
                break


# --- SPLASH SCREENS -----------------------------------------------------------

def render_splash_line(stdscr, y, block_x, w, line):
    """Helper: render one splash body line, highlighting leading key tokens
    and coloring inline [marker] style tokens. Mutates nothing; safe to call
    repeatedly."""
    try:
        # Leading-key highlight path: "F1  Capture..." -> F1 in splash_key color
        stripped = line.lstrip()
        leading_ws = len(line) - len(stripped)
        gap = stripped.find("  ")
        
        cursor_x = block_x
        
        if gap > 0 and (stripped[:gap].startswith('F') or
                        stripped[:gap].startswith('SYM+') or
                        stripped[:gap] in ('Enter', 'Up/Down', 'Key', 'RSSI', 'IP')):
            key_part = stripped[:gap]
            rest_part = stripped[gap:]
            stdscr.addstr(y, cursor_x, " " * leading_ws, STYLES['normal'])
            cursor_x += leading_ws
            stdscr.addstr(y, cursor_x, key_part,
                          STYLES.get('splash_key', STYLES['normal']))
            cursor_x += len(key_part)
            line_to_process = rest_part
        else:
            line_to_process = line
            
        # Inline-marker path: colors [[G]]...[[/G]], [[R]]...[[/R]] segments.
        marker_re = re.compile(r'\[\[(G|R)\]\](.*?)\[\[/\1\]\]')
        pos = 0
        for m in marker_re.finditer(line_to_process):
            before = line_to_process[pos:m.start()]
            if before:
                stdscr.addstr(y, cursor_x, before[:max(0, w - cursor_x - 1)], STYLES['normal'])
                cursor_x += len(before)
            tag, content = m.group(1), m.group(2)
            style = STYLES['rssi_strong'] if tag == 'G' else STYLES['rssi_weak']
            stdscr.addstr(y, cursor_x, content[:max(0, w - cursor_x - 1)], style)
            cursor_x += len(content)
            pos = m.end()
        tail = line_to_process[pos:]
        if tail:
            stdscr.addstr(y, cursor_x, tail[:max(0, w - cursor_x - 1)], STYLES['normal'])
    except curses.error:
        pass


def show_splash(stdscr, title, body_lines):
    """Render one splash. Blocks until F2 (DISMISS) or F3 (SWAP).
    Returns 'DISMISS' or 'SWAP'. All other keys are ignored.
    """
    stdscr.clear()
    h, w = stdscr.getmaxyx()

    title_line = f"=== {title} ==="
    footer_line = "[ F2 close | F3 " + ("keyboard map" if title == "FUNCTIONS" else "functions") + " ]"

    total_rows = 1 + 1 + len(body_lines) + 1 + 1
    start_y = max(0, (h - total_rows) // 2)

    try:
        x = max(0, (w - len(title_line)) // 2)
        stdscr.addstr(start_y, x, title_line[:w - 1],
                      STYLES.get('splash_title', STYLES['normal']))
    except curses.error:
        pass

    # Width for centering: use the DISPLAYED length of each line (markers stripped)
    def display_len(s):
        return len(re.sub(r'\[\[/?[GR]\]\]', '', s))

    max_body_w = max((display_len(l) for l in body_lines), default=0)
    block_x = max(0, (w - max_body_w) // 2)
    for i, line in enumerate(body_lines):
        y = start_y + 2 + i
        if y >= h - 2:
            break
        render_splash_line(stdscr, y, block_x, w, line)

    try:
        y = min(h - 1, start_y + 2 + len(body_lines) + 1)
        x = max(0, (w - len(footer_line)) // 2)
        stdscr.addstr(y, x, footer_line[:w - 1], STYLES['normal'] | curses.A_BOLD)
    except curses.error:
        pass

    stdscr.refresh()

    stdscr.timeout(100 if chat_is_busy() else -1)
    try:
        while True:
            try:
                k = stdscr.getch()
            except curses.error:
                continue
            if k == F3_HOLD:
                cancel_request()
            if chat_is_busy():
                tick_request(w)
                if not chat_is_busy():
                    stdscr.timeout(-1)
            if k == curses.KEY_F2:
                return 'DISMISS'
            if k == curses.KEY_F3:
                return 'SWAP'
    finally:
        stdscr.timeout(50)


def show_splash_system(stdscr):
    global visible_photos
    visible_photos = None
    current = 'FKEYS'
    while True:
        if current == 'FKEYS':
            result = show_splash(stdscr, "FUNCTIONS", get_startup_splash_lines())
        else:
            result = show_splash(stdscr, "KEYBOARD MAP", get_keyboard_splash_lines())
        if result == 'DISMISS':
            return
        current = 'KBMAP' if current == 'FKEYS' else 'FKEYS'


def get_wlan_ip():
    """Current wlan0 address. The deck moves between networks, so the splash
    has to report the live one rather than anything baked in."""
    try:
        out = subprocess.run(["ip", "-4", "addr", "show", "wlan0"],
                             capture_output=True, text=True, timeout=2).stdout
        match = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", out)
        return match.group(1) if match else "no address"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def get_startup_splash_lines():
    return [
        "F1      Capture & analyze image",
        "SYM+F1  Toggle camera viewfinder",
        "SYM+F2  Wi-Fi networks / IP / offline",
        "SYM+F5  Browse photos, EXE zoom, F2 back",
        "F2      Help / return to chat",
        "F4      SYM for the next key (press, release)",
        "F5      Toggle NUM/ALPHA",
        "F6      Restart program  (press 2x)",
        "Enter   Send text message",
        "F3      Re-solve photo | hold 2s: stop/clear",
        "Up/Down Scroll   Left: prior photo   Right: latest",
        "RSSI    [[[G]]-30[[/G]], [[R]]-90[[/R]]] dBm",
        f"IP      {get_wlan_ip()}",
    ]


def get_keyboard_splash_lines():
    # Physical key labels instead of the USB bridge's internal key codes.
    lines = ["F5 switches numbers and letters", "F4 then a key types its symbol", ""]
    for group in ("MNO", "PQRST", "UVWXY", "Z.L"):
        entries = []
        for key in group:
            normal, symbol = KEY_MAP[key]
            label = '->' if key == 'L' else normal
            entries.append(f"{label:>2} {symbol if symbol != ' ' else 'space':<5}")
        lines.append("  ".join(entries))
    return lines + ["", "NUM: log ln sin cos tan ( ) ,", "ABC: use the red letter labels"]


def show_class_selector(stdscr):
    if not os.path.exists(NOTES_DIR):
        return None, None
    md_files = [f for f in os.listdir(NOTES_DIR) if f.endswith('.md')]
    if not md_files:
        return None, None
        
    md_files.sort()
    class_names = [f[:-3] for f in md_files]
    
    selected_idx = 0
    stdscr.timeout(-1)
    try:
        while True:
            stdscr.clear()
            h, w = stdscr.getmaxyx()
            
            title_line = "=== SELECT CLASS CONTEXT ==="
            footer_line = "[ Up/Down=navigate | Enter=select | F2=skip ]"
            
            total_rows = 1 + 1 + len(class_names) + 1 + 1
            start_y = max(0, (h - total_rows) // 2)
            
            try:
                x = max(0, (w - len(title_line)) // 2)
                stdscr.addstr(start_y, x, title_line[:w - 1],
                              STYLES.get('splash_title', STYLES['normal']))
            except curses.error:
                pass
                
            max_body_w = max((len(name) + 2 for name in class_names), default=0)
            block_x = max(0, (w - max_body_w) // 2)
            
            for i, name in enumerate(class_names):
                y = start_y + 2 + i
                if y >= h - 2:
                    break
                try:
                    if i == selected_idx:
                        stdscr.addstr(y, block_x, f"> {name}"[:w - 1], STYLES['bold'])
                    else:
                        stdscr.addstr(y, block_x, f"  {name}"[:w - 1], STYLES['normal'])
                except curses.error:
                    pass
                    
            try:
                y = min(h - 1, start_y + 2 + len(class_names) + 1)
                x = max(0, (w - len(footer_line)) // 2)
                stdscr.addstr(y, x, footer_line[:w - 1], STYLES['normal'] | curses.A_BOLD)
            except curses.error:
                pass
                
            stdscr.refresh()
            
            try:
                k = stdscr.getch()
            except curses.error:
                continue
                
            if k == curses.KEY_UP:
                selected_idx = max(0, selected_idx - 1)
            elif k == curses.KEY_DOWN:
                selected_idx = min(len(class_names) - 1, selected_idx + 1)
            elif k == curses.KEY_ENTER or k == 10:
                selected_class = class_names[selected_idx]
                with open(os.path.join(NOTES_DIR, md_files[selected_idx]), 'r', encoding='utf-8') as f:
                    md_content = f.read()
                return selected_class, md_content
            elif k == curses.KEY_F2:
                return None, None
    finally:
        stdscr.timeout(50)

def build_class_context_message(class_name, md_content):
    return f"""<class_context>
You are being initialized for a {class_name} engineering problem-solving session.
The following document contains the exact methods, variable notation, and formulas
used in this course. Read it carefully and completely.

---
{md_content}
---

</class_context>

<initialization_instruction>
For this entire session you MUST:
1. Use the variable names and notation defined in the document above.
   If the course uses a specific symbol for a quantity, use that symbol -- no substitutions.
2. Apply the specific methods and formula forms shown above.
3. When the class method and a general method differ, always prefer to use the class method.
4. Treat this context as your ground truth for this subject.

Respond with this confirmation line once you have understood and digested the context:
"Context Loaded. Course: {class_name}"
</initialization_instruction>"""


def send_class_context(class_name, md_content, width):
    """Load the selected notes into the same GPT conversation used for photos."""
    if chat_is_busy():
        return False
    parse_and_add_history(f"[*] Loading {class_name}", width,
                          force_style=STYLES['hint'])
    chat.pending = (False, None, build_class_context_message(class_name, md_content))
    chat.best_effort = False
    chat.retries = 0
    launch_request(chat, width)
    return True


# --- STATUS / UPLOAD STATE MACHINE --------------------------------------------

def _swaymsg(*args):
    """Fire a swaymsg command. Sway is the parent of this process, so SWAYSOCK
    is inherited; failures are non-fatal because the viewfinder is optional."""
    try:
        subprocess.run(["swaymsg", *args], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        pass


def preview_pixels(frame):
    """Subsample each YUV420 plane for the display without converting full RGB."""
    result = bytearray()
    offset = 0
    for width, height in ((PHOTO_W, PHOTO_H), (PHOTO_W//2, PHOTO_H//2),
                          (PHOTO_W//2, PHOTO_H//2)):
        end = offset + width * height
        for row in range(offset, end, width * VF_SCALE):
            result.extend(frame[row:row + width:VF_SCALE])
        offset = end
    return result


def encode_photo(frame):
    """Encode just the latched frame. The Pi emits full-range sYCC YUV420."""
    size = PHOTO_W * PHOTO_H
    if len(frame) != size * 3 // 2:
        raise ValueError("incomplete camera frame")
    # The Pi's TurboJPEG can compress the camera planes directly, avoiding
    # full-size chroma expansion and RGB conversion. Keep Pillow for restores
    # without the optional shared library.
    try:
        return _encode_yuv420(frame)
    except (OSError, AttributeError):
        pass
    dims = (PHOTO_W, PHOTO_H)
    y = Image.frombytes("L", dims, frame[:size])
    def chroma(start):
        plane = Image.frombytes("L", (PHOTO_W//2, PHOTO_H//2), frame[start:start+size//4])
        return plane.resize(dims, Image.Resampling.NEAREST)
    image = Image.merge("YCbCr", (y, chroma(size), chroma(size + size//4)))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=UPLOAD_QUALITY, subsampling=2)
    return out.getvalue()


def _encode_yuv420(frame):
    """libturbojpeg 2.x planar 4:2:0 interface. Width is stride-aligned."""
    tj = ct.CDLL("libturbojpeg.so.0")
    tj.tjInitCompress.restype = ct.c_void_p
    tj.tjCompressFromYUV.argtypes = [
        ct.c_void_p, ct.c_char_p, ct.c_int, ct.c_int, ct.c_int, ct.c_int,
        ct.POINTER(ct.c_void_p), ct.POINTER(ct.c_ulong), ct.c_int, ct.c_int]
    tj.tjFree.argtypes = [ct.c_void_p]
    tj.tjFree.restype = None
    tj.tjDestroy.argtypes = [ct.c_void_p]
    output, length = ct.c_void_p(), ct.c_ulong()
    handle = tj.tjInitCompress()
    if not handle:
        raise OSError("JPEG encoder unavailable")
    try:
        # align=1, TJSAMP_420=2. Source is one immutable Y/U/V byte string.
        if tj.tjCompressFromYUV(handle, frame, PHOTO_W, 1, PHOTO_H, 2,
                                ct.byref(output), ct.byref(length), UPLOAD_QUALITY, 0):
            raise OSError("JPEG encode failed")
        return ct.string_at(output, length.value)
    finally:
        if output.value:
            tj.tjFree(output)
        tj.tjDestroy(handle)


class Viewfinder:
    """One live camera. Publish only complete immutable frames to the UI."""
    def __init__(self):
        self.latest = None
        self.camera = self.display = None
        self.closed = threading.Event()
        try:
            self.camera = subprocess.Popen([
                "rpicam-vid", "-n", "-t", "0", "--width", str(PHOTO_W),
                "--height", str(PHOTO_H), "--framerate", str(VF_FPS),
                "--buffer-count", "3", *CAMERA_PROFILE, "--codec", "yuv420",
                "--flush", "-o", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self.display = subprocess.Popen([
                "mpv", "--no-terminal", "--vo=wlshm", "--profile=low-latency",
                "--keepaspect=yes", "--panscan=0", "--video-zoom=0",
                "--demuxer=rawvideo", "--demuxer-rawvideo-mp-format=yuv420p",
                f"--demuxer-rawvideo-w={PHOTO_W//VF_SCALE}",
                f"--demuxer-rawvideo-h={PHOTO_H//VF_SCALE}",
                f"--demuxer-rawvideo-fps={VF_FPS}", "--cache=no", "--untimed",
                "--demuxer-thread=no", "--no-audio",
                "--title=viewfinder", f"--geometry={VF_GEOMETRY}", "--no-border", "-"],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.reader = threading.Thread(target=self._read_frames, daemon=True)
            self.reader.start()
        except (OSError, RuntimeError, subprocess.SubprocessError):
            self.close()
            raise

    def _read_frames(self):
        size = PHOTO_W * PHOTO_H * 3 // 2
        try:
            while not self.closed.is_set():
                frame = self.camera.stdout.read(size)
                if len(frame) != size or self.closed.is_set():
                    break
                self.latest = (time.monotonic(), frame)
                self.display.stdin.write(preview_pixels(frame))
                self.display.stdin.flush()
        except (OSError, ValueError):
            pass
        finally:
            self.latest = None

    def snapshot(self):
        latest = self.latest
        if latest and 0 <= time.monotonic() - latest[0] <= VF_MAX_AGE:
            return latest[1]
        return None

    def close(self):
        self.closed.set()
        children = [child for child in (self.display, self.camera) if child is not None]
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=0.4)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=1)
        if getattr(self, 'reader', None) and self.reader.ident is not None:
            self.reader.join(timeout=1)
        self.latest = None
        for child in children:
            for pipe in (child.stdin, child.stdout):
                if pipe:
                    pipe.close()


def stop_viewfinder():
    """Detach before closing so another UI tick cannot stop the same preview."""
    global viewfinder_process
    with viewfinder_stop_lock:
        process = viewfinder_process
        viewfinder_process = None
        if process is None:
            return False
        try:
            process.close()
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            _swaymsg('[app_id="foot"]', "fullscreen", "enable")
        return True


def start_viewfinder():
    global viewfinder_process, viewfinder_started, viewfinder_checked
    if viewfinder_process is not None or pending_capture.thread is not None:
        return False
    _swaymsg('[app_id="foot"]', "fullscreen", "disable")
    try:
        viewfinder_process = Viewfinder()
        viewfinder_started = time.monotonic()
        viewfinder_checked = False
    except (OSError, RuntimeError, subprocess.SubprocessError):
        _swaymsg('[app_id="foot"]', "fullscreen", "enable")
        return False
    return True


def check_viewfinder_alive(width):
    """A camera that never delivers a frame leaves mpv running with no surface:
    RAM climbing, nothing on screen, no error anywhere. Catch that and say so."""
    global viewfinder_checked

    # F1 owns shutdown from the moment it schedules capture. A disappearing
    # overlay is expected during this handoff, even before the worker runs.
    if pending_capture.thread is not None or viewfinder_process is None:
        return False
    latest = viewfinder_process.latest
    if (not viewfinder_process.reader.is_alive() or (viewfinder_checked and not latest)
            or (latest and time.monotonic() - latest[0] > 3)):
        stop_viewfinder()
        parse_and_add_history("[!] Preview stopped. SYM+F1 to reopen.", width,
                              force_style=STYLES['diag_warn'])
        return True
    if viewfinder_checked:
        return False
    if time.monotonic() - viewfinder_started < VF_WATCHDOG_SEC:
        return False

    viewfinder_checked = True
    try:
        out = subprocess.run(["swaymsg", "-t", "get_tree"],
                             capture_output=True, text=True, timeout=3)
        if out.returncode != 0:
            return False
        # Parse rather than grep: swaymsg's whitespace is not a contract.
        found = []

        def walk(node):
            if node.get("app_id") == "mpv":
                found.append(node)
            for child in node.get("nodes", []) + node.get("floating_nodes", []):
                walk(child)

        walk(json.loads(out.stdout))
        visible = bool(found)
    except (OSError, subprocess.SubprocessError, ValueError):
        return False

    if visible and viewfinder_process.latest is not None:
        return False

    stop_viewfinder()
    parse_and_add_history("[!] Viewfinder: no frames (camera)", width,
                          force_style=STYLES['diag_crit'])
    return True


def toggle_viewfinder(width):
    """SYM+F1 handler. The same key closes it; so does an F1 capture."""
    if pending_capture.thread is not None:
        parse_and_add_history("[!] Busy capturing", width,
                              force_style=STYLES['diag_warn'])
        return
    if viewfinder_process is None:
        if start_viewfinder():
            parse_and_add_history("[*] Viewfinder ON  (SYM+F1 to close)", width)
        else:
            parse_and_add_history("[!] Viewfinder failed to start", width)
    else:
        stop_viewfinder()
        parse_and_add_history("[*] Viewfinder OFF", width)


# --- GPT CONVERSATION -------------------------------------------------------

def format_request_status(ch):
    """Status line text for the current GPT request."""
    step = ch.step
    if step == "CANCELLING":
        return "[*] Stopping request"
    if step == "STARTING":
        return "[*] Preparing GPT"
    if step == "CAPTURING":
        return "[*] Capturing"
    if step == "CAPTURED":
        return "[*] Captured"
    if step == "UPLOADING":
        return "[*] Captured - uploading"
    if step == "WAITING":
        elapsed = max(0.0, time.time() - ch.wait_start)
        if elapsed < 60.0:
            clock = f"{elapsed:.1f}"
        else:
            mins = int(elapsed // 60)
            clock = f"{mins}min{elapsed - (mins * 60):.1f}"
        # Say what the model is actually doing once it starts reporting.
        if ch.thought_label:
            return f"[*] {ch.thought_label} ({clock})"
        return f"[*] {ch.label} thinking ({clock})"
    return "[*] ..."


# --- OPENAI REQUESTS ---------------------------------------------------------

_THOUGHT_HEADER_RE = re.compile(r"\*\*(.+?)\*\*")
_THOUGHT_MARKDOWN_RE = re.compile(r"^#{1,6}[ \t]+(.+)$", re.MULTILINE)


def note_thought(ch, text, part=None, replace=False):
    """Use the provider's summary regardless of its Markdown formatting.

    Prefer a title; otherwise use a short excerpt of the latest paragraph on
    the same status line. Separate summary parts must not inherit old titles.
    A done event replaces its deltas rather than duplicating them.
    """
    if not text:
        return
    if part is not None and part != ch.thought_part:
        ch.thought = ""
        ch.thought_label = ""
        ch.thought_part = part
    ch.thought = text if replace else ch.thought + text
    headers = _THOUGHT_HEADER_RE.findall(ch.thought)
    if headers:
        label = headers[-1]
    else:
        headings = _THOUGHT_MARKDOWN_RE.findall(ch.thought)
        if headings:
            label = headings[-1]
        else:
            paragraph = re.split(r"\n\s*\n", ch.thought.strip())[-1]
            # Wait for a split bold title to close instead of showing its '*'.
            if paragraph.startswith("**") and "**" not in paragraph[2:]:
                return
            label = re.sub(r"^[\s#>*_-]+", "", paragraph)
    ch.thought_label = " ".join(label.replace("**", "").split())[:32]


def handle_summary_event(ch, event):
    """Consume deltas and authoritative text/part snapshots from Responses."""
    kind = getattr(event, "type", "")
    part = (getattr(event, "item_id", ""), getattr(event, "summary_index", 0))
    if kind == "response.reasoning_summary_text.delta":
        text = getattr(event, "delta", "") or ""
        note_thought(ch, text, part=part)
    elif kind == "response.reasoning_summary_text.done":
        text = getattr(event, "text", "") or ""
        note_thought(ch, text, part=part, replace=True)
    elif kind in ("response.reasoning_summary_part.added",
                  "response.reasoning_summary_part.done"):
        text = getattr(getattr(event, "part", None), "text", "") or ""
        note_thought(ch, text, part=part, replace=True)
    elif kind in ("response.output_item.added", "response.output_item.done"):
        item = getattr(event, "item", None)
        if getattr(item, "type", "") != "reasoning":
            return False
        for index, summary in enumerate(getattr(item, "summary", None) or []):
            text = getattr(summary, "text", "") or ""
            note_thought(ch, text, part=(getattr(item, "id", ""), index), replace=True)
        return bool(ch.thought)
    else:
        return False
    return bool(text)


def write_request_status(ch, counts, started, completed):
    """Record whether a real request supplied summaries without logging content."""
    usage = getattr(completed, "usage", None)
    details = getattr(usage, "output_tokens_details", None)
    record = {
        "model": OPENAI_MODEL_NAME,
        "effort": OPENAI_REASONING_EFFORT,
        "elapsed_seconds": round(time.time() - started, 1),
        "completed": completed is not None,
        "response_stored": getattr(completed, "store", None),
        "cancel_requested": ch.cancel_event.is_set(),
        "event_counts": counts,
        "summary_received": bool(ch.thought),
        "summary_label_available": bool(ch.thought_label),
        "reasoning_tokens": getattr(details, "reasoning_tokens", None),
    }
    try:
        with open(REQUEST_STATUS_LOG, "w") as fh:
            json.dump(record, fh)
    except OSError:
        pass


class RequestCancelled(Exception):
    """The user stopped this request; it must not be retried or enter history."""


def create_client():
    # Import on the warmup or request worker, never before the splash screen.
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError("openai package not installed") from exc
    return OpenAI(api_key=OPENAI_API_KEY, timeout=REQUEST_TIMEOUT_SEC, max_retries=0)


def get_client(ch):
    with ch.session_lock:
        if ch.session is None:
            # The app handles retries, including stop and manual retry.
            ch.session = create_client()
        return ch.session


def warm_client(ch):
    """Resolve the SDK's lazy imports during startup without issuing a request."""
    if OPENAI_API_KEY:
        try:
            _ = get_client(ch).responses.create
        except Exception:
            # Normal request handling reports SDK/configuration errors.
            pass


def _openai_request(ch, is_f1, photo, text):
    if ch.cancel_event.is_set():
        raise RequestCancelled()
    if not OPENAI_API_KEY:
        raise RuntimeError("No OpenAI key. Set OPENAI_API_KEY in %s" % ENV_FILE)
    if ch.session is None:
        ch.step = "STARTING"
    client = get_client(ch)
    if ch.cancel_event.is_set():
        raise RequestCancelled()

    if is_f1:
        ch.step = "UPLOADING"
        content = [
            {"type": "input_image", "image_url": "data:image/jpeg;base64," +
             base64.b64encode(photo).decode("ascii")},
        ]
    else:
        content = [{"type": "input_text", "text": text}]

    if ch.cancel_event.is_set():
        raise RequestCancelled()
    ch.wait_start = time.time()
    if not is_f1:
        ch.step = "WAITING"
    kwargs = {
        "model": OPENAI_MODEL_NAME,
        # Request the provider's reasoning summaries explicitly. They are
        # separate from answer text and may be absent even when reasoning
        # tokens were used; summary formatting is not guaranteed.
        "reasoning": {"effort": OPENAI_REASONING_EFFORT, "summary": "detailed"},
        "input": [{"role": "user", "content": content}],
        # Explicitly request API storage for notes, inline photos and text.
        "store": True,
        "stream": True,
        # Re-sent every call: the Responses API does not inherit instructions
        # through previous_response_id.
        "instructions": BEST_EFFORT_PROMPT if ch.best_effort else F1_PROMPT,
    }
    # Chain turns server-side so the photo is not re-uploaded every message.
    if ch.prev_response_id:
        kwargs["previous_response_id"] = ch.prev_response_id

    answer = []
    completed = None
    counts = {}
    started = time.time()
    stream = None
    try:
        stream = client.responses.create(**kwargs)
        ch.stream = stream
        ch.step = "WAITING"
        if ch.cancel_event.is_set():
            raise RequestCancelled()
        for event in stream:
            if ch.cancel_event.is_set():
                raise RequestCancelled()
            etype = getattr(event, "type", "") or ""
            counts[etype] = counts.get(etype, 0) + 1
            if (etype.startswith("response.reasoning_summary_")
                    or etype in ("response.output_item.added", "response.output_item.done")):
                handle_summary_event(ch, event)
            elif etype == "response.output_text.delta":
                answer.append(getattr(event, "delta", "") or "")
            elif etype == "response.completed":
                completed = event.response
            elif etype in ("response.failed", "response.incomplete", "error"):
                raise RuntimeError("GPT response failed or was incomplete; retry the request")
    finally:
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass
        ch.stream = None
        write_request_status(ch, counts, started, completed)

    if ch.cancel_event.is_set():
        raise RequestCancelled()
    text = "".join(answer)
    if completed is None or not text.strip():
        raise RuntimeError("GPT stream ended without a complete answer; retry the request")
    # The worker commits this under request_lock so Stop and completion cannot
    # race to advance the conversation in opposite ways.
    ch.completed_response = completed
    return text


def _short_error(e):
    """SDK errors carry a JSON blob and a URL; the deck has ~40 columns.
    Pull the human-readable message out and keep it to one or two lines."""
    text = str(e)
    match = re.search(r"'message': ['\"](.+?)['\"](?:, ')", text)
    msg = match.group(1) if match else text
    msg = " ".join(msg.split())
    if len(msg) > 68:
        msg = msg[:65] + "..."
    return "%s: %s" % (type(e).__name__.replace("Error", ""), msg)


def _run_request(ch):
    """Worker body. Never touches curses -- only conversation state."""
    is_f1, photo, text = ch.pending
    try:
        answer = _openai_request(ch, is_f1, photo, text)
    except Exception as e:
        with ch.request_lock:
            if ch.cancel_event.is_set():
                ch.answer = None
                ch.status = "cancelled"
            else:
                ch.error = _short_error(e)
                ch.status = "error"
    else:
        with ch.request_lock:
            if ch.cancel_event.is_set():
                ch.answer = None
                ch.status = "cancelled"
            else:
                ch.prev_response_id = ch.completed_response.id
                if is_f1:
                    ch.has_photo = True
                ch.last_usage = getattr(ch.completed_response, "usage", None)
                ch.answer = answer
                ch.status = "done"


def cancel_request():
    """Stop the active synchronous stream without blocking the UI thread."""
    with chat.request_lock:
        if chat.status != "working":
            return False
        if chat.cancel_event.is_set():
            return True
        chat.cancel_event.set()
        chat.step = "CANCELLING"
        if chat.thread is not None:
            stream, session = chat.stream, chat.session
            # If the upload has not returned a stream yet, close its HTTP
            # client. A fresh client is needed for the next request.
            if stream is None:
                chat.session_needs_reset = True

            def close_connection():
                try:
                    if stream is not None:
                        # close() alone can leave another thread blocked in
                        # recv until the next chunk. Shutdown wakes that read
                        # immediately, then normal SDK cleanup releases it.
                        response = getattr(stream, "response", None)
                        transport = getattr(response, "extensions", {}).get("network_stream")
                        if transport is not None:
                            try:
                                sock = transport.get_extra_info("socket")
                                if sock is not None:
                                    sock.shutdown(socket.SHUT_RDWR)
                            except (AttributeError, OSError):
                                pass
                        stream.close()
                    elif session is not None:
                        session.close()
                except Exception:
                    pass

            chat.cancel_thread = threading.Thread(target=close_connection, daemon=True)
            chat.cancel_thread.start()
    return True


def render_live_block(ch, width):
    """One line: the newest reasoning header where the status text goes, with
    the dots still animating. Headers replace each other in place rather than
    accumulating, and nothing survives the request."""
    dots = THROBBER_FRAMES[throbber_frame]
    status = format_request_status(ch)
    # Leave space for the animated dots even on a narrow terminal.
    status = status[:max(0, width - 1 - len(dots))]
    return [[(status + dots, STYLES['status_text'])]]


def replace_live_block(ch, new_lines):
    """Swap the in-flight block for something else, tracking its length so a
    later swap cannot eat messages appended after it."""
    if ch.status_index is None:
        return
    ch.history[ch.status_index:ch.status_index + ch.live_len] = new_lines
    ch.live_len = len(new_lines)


def launch_request(ch, width):
    """Start (or restart) the GPT request on its own thread."""
    ch.status = "working"
    ch.step = "UPLOADING" if ch.pending[0] else "WAITING"
    ch.answer = None
    ch.error = None
    ch.completed_response = None
    ch.cancel_event.clear()
    ch.cancel_thread = None
    ch.thought = ""
    ch.thought_label = ""
    ch.thought_part = None
    ch.awaiting_choice = False
    ch.status_index = len(ch.history)
    ch.live_len = 0
    ch.wait_start = time.time()
    replace_live_block(ch, render_live_block(ch, width))
    ch.thread = threading.Thread(target=_run_request, args=(ch,), daemon=True)
    ch.thread.start()


class PendingCapture:
    """A photo captured off the UI thread before sending it to GPT."""

    def __init__(self):
        self.thread = None
        self.frame = None
        self.photo = None
        self.error = None


pending_capture = PendingCapture()


def chat_is_busy():
    # A finished worker must be reaped before another request can replace its
    # status block, even if a key arrives before the next idle UI tick.
    return (chat.status == "working" or chat.thread is not None or chat.cancel_thread is not None
            or pending_capture.thread is not None)


def _run_capture(cap):
    """Release the preview and encode the pinned frame, or start a cold still."""
    global force_redraw
    try:
        if stop_viewfinder():
            force_redraw = True
        if chat.cancel_event.is_set():
            return
        if cap.frame is not None:
            cap.photo = encode_photo(cap.frame)
        else:
            # Ask the camera for the upload size directly. No file round-trip,
            # second resize, thumbnail or artificial delay before sending.
            result = subprocess.run([
                "rpicam-still", "-o", "-", "--width", str(PHOTO_W),
                "--height", str(PHOTO_H), *CAMERA_PROFILE, "-q", str(UPLOAD_QUALITY),
                "--buffer-count", "2", "--thumb", "none", "--denoise", "cdn_off",
                "-n", "--immediate"],
                capture_output=True, timeout=CAPTURE_TIMEOUT_SEC)
            if (result.returncode or not result.stdout.startswith(b"\xff\xd8")
                    or not result.stdout.endswith(b"\xff\xd9")):
                cap.error = "still capture failed"
                return
            cap.photo = result.stdout
    except subprocess.TimeoutExpired:
        cap.error = "camera timeout"
    except (OSError, ValueError, MemoryError, subprocess.SubprocessError) as exc:
        cap.error = str(exc)[:48] or "encoding failed"
    finally:
        cap.frame = None


def start_capture(width):
    """Capture on a worker so a stalled camera cannot freeze the UI."""
    if chat_is_busy():
        return False
    cap = pending_capture
    cap.error = None
    cap.photo = None
    preview = viewfinder_process
    cap.frame = preview.snapshot() if preview is not None else None
    if preview is not None and cap.frame is None:
        if preview.latest is not None:
            # A frozen overlay would cover the warning. Close it and avoid
            # silently substituting a later exposure after the user moves.
            stop_viewfinder()
            message = "[!] Stale preview. Reopen with SYM+F1."
        else:
            message = "[*] Camera starting. Press F1 when preview appears."
        parse_and_add_history(message, width, force_style=STYLES['diag_warn'])
        return False
    chat.cancel_event.clear()
    chat.awaiting_choice = False
    if chat.history:
        parse_and_add_history(" ", width)
    chat.status = "working"
    chat.step = "CAPTURED" if cap.frame is not None else "CAPTURING"
    chat.thread = None  # The API worker starts after the frame is ready.
    chat.status_index = len(chat.history)
    chat.live_len = 0
    replace_live_block(chat, render_live_block(chat, width))
    cap.thread = threading.Thread(target=_run_capture, args=(cap,), daemon=True)
    cap.thread.start()
    return True


def tick_capture(width):
    """Pass a finished frame to GPT, or report the camera error."""
    cap = pending_capture
    if cap.thread is None or cap.thread.is_alive():
        return False
    cap.thread = None
    replace_live_block(chat, [])
    chat.status_index = None
    chat.live_len = 0
    chat.status = "idle"
    if chat.cancel_event.is_set():
        parse_and_add_history("[*] Capture stopped; photo not sent.", width,
                              force_style=STYLES['hint'])
    elif cap.error or not cap.photo:
        parse_and_add_history(f"Cam Fail: {cap.error or 'no photo'}", width,
                              force_style=STYLES['diag_crit'])
    else:
        chat.pending = (True, cap.photo, "")
        chat.best_effort = False
        chat.retries = 0
        launch_request(chat, width)
        # Start the request before decoding the thumbnail. Retries reuse it.
        add_photo_to_history(cap.photo)
    cap.photo = None
    return True


def send_message(text, width, *, best_effort=False):
    """Append a follow-up to the existing GPT conversation."""
    if chat_is_busy():
        return False
    chat.awaiting_choice = False
    if chat.history:
        parse_and_add_history(" ", width)
    add_user_message(text, width)
    chat.pending = (False, None, text)
    chat.best_effort = best_effort
    chat.retries = 0
    launch_request(chat, width)
    return True


def retry_last_photo(width):
    """Use the existing response chain, never a stale camera file."""
    if chat_is_busy() or chat.awaiting_choice:
        return False
    if not chat.has_photo or not chat.prev_response_id:
        parse_and_add_history("[*] No photo in this chat yet. Press F1 first.", width,
                              force_style=STYLES['hint'])
        return False
    return send_message(BEST_EFFORT_REQUEST, width, best_effort=True)


def tick_request(width):
    """Animate and reap workers from the main loop; curses stays on one thread."""
    global throbber_frame, throbber_tick
    dirty = tick_capture(width)
    if check_viewfinder_alive(width):
        dirty = True
    throbber_tick += 1
    if throbber_tick % THROBBER_TICKS_PER_FRAME == 0:
        throbber_frame = (throbber_frame + 1) % len(THROBBER_FRAMES)

    if chat.status == "working" and chat.status_index is not None:
        replace_live_block(chat, render_live_block(chat, width))
        if throbber_tick % THROBBER_TICKS_PER_FRAME == 0:
            dirty = True

    closing = chat.cancel_thread is not None and chat.cancel_thread.is_alive()
    if (chat.thread is not None and not chat.busy and not closing
            and chat.status in ("done", "error", "cancelled")):
        dirty = True
        replace_live_block(chat, [])
        chat.status_index = None
        chat.live_len = 0
        chat.thread = None
        chat.cancel_thread = None
        if chat.session_needs_reset:
            chat.session = None
            chat.session_needs_reset = False
        if chat.status == "done":
            chat.pending = None  # No retry needs the full JPEG or notes now.
            add_answer_to_history(chat.answer, width)
            chat.status = "idle"
        elif chat.status == "cancelled":
            chat.pending = None
            chat.answer = None
            chat.awaiting_choice = False
            parse_and_add_history("[*] Request stopped.", width,
                                  force_style=STYLES['hint'])
            chat.status = "idle"
        else:
            _handle_request_error(width)
    if dirty:
        refresh_model_header()
    return dirty


def _handle_request_error(width):
    """Retry once automatically, then let the user retry or dismiss."""
    parse_and_add_history(f"[!] GPT failed: {chat.error}", width,
                          force_style=STYLES['diag_crit'])
    if chat.retries < AUTO_RETRY_LIMIT:
        chat.retries += 1
        parse_and_add_history(f"[*] Retrying GPT ({chat.retries}/{AUTO_RETRY_LIMIT})",
                              width, force_style=STYLES['diag_warn'])
        launch_request(chat, width)
        return
    chat.status = "error"
    chat.awaiting_choice = True
    parse_and_add_history("[?] Enter=retry  F3=dismiss", width,
                          force_style=STYLES['diag_ok'])


def handle_retry_choice(key, width):
    """Dismiss leaves GPT usable and retains the conversation for the next turn."""
    if not chat.awaiting_choice or key not in (curses.KEY_ENTER, 10, curses.KEY_F3):
        return False
    chat.awaiting_choice = False
    if key == curses.KEY_F3:
        chat.pending = None
        chat.status = "idle"
        parse_and_add_history("[*] Request dismissed. Ready for a new question.",
                              width, force_style=STYLES['hint'])
    else:
        chat.retries = 0
        parse_and_add_history("[*] Retrying GPT", width,
                              force_style=STYLES['diag_warn'])
        launch_request(chat, width)
    return True


def refresh_model_header():
    """Refresh GPT health without querying Wi-Fi on the key handling path."""
    style = 'diag_crit' if chat.awaiting_choice or chat.status == "error" else (
        'diag_warn' if chat.status == "working" else 'diag_ok')
    with redraw_lock:
        if header_lines:
            header_lines[0] = [(text, STYLES[style] | curses.A_BOLD if text == "GPT" else attr)
                               for text, attr in header_lines[0]]


wifi = WifiController()


def show_network_menu(stdscr):
    """Leave instantly even during a scan, switch, or DHCP timeout."""
    global visible_photos
    visible_photos = None
    if pending_capture.thread is None:
        stop_viewfinder()
    wifi.start()
    selected = 0
    stdscr.timeout(50)
    while True:
        data = wifi.snapshot()
        if not data['busy'] and time.monotonic() - wifi.updated > 3:
            wifi.start()
        h, w = stdscr.getmaxyx()
        profiles = data['profiles']
        selected = max(0, min(selected, len(profiles) - 1))
        lines = ["WI-FI NETWORKS", f"{data['state']}  {data['ssid']}",
                 f"IP: {data['ip'] or 'no address'}", "",
                 "Saved networks (Enter connects):"]
        rows = max(1, h - 12)
        start = max(0, selected - rows + 1)
        for index, profile in enumerate(profiles[start:start + rows], start):
            dbm = data['signals'].get(profile['ssid'])
            signal_text = f'{dbm}dBm' if dbm is not None else 'not seen'
            current = '*' if profile['id'] == data.get('id') else ' '
            lines.append(f"{'>' if index == selected else ' '}{current} {profile['ssid']} {signal_text}")
        if not profiles:
            lines.append('(none loaded; F1 retries Wi-Fi control)')
        lines += ['', data['message'] + (' [working]' if data['busy'] else ''),
                  'iPhone: Compatibility + Allow Others to Join',
                  'F1 reconnect | F5 scan | Up/Down select', 'F2 back / continue offline | Hold F3 2s: stop GPT']
        stdscr.erase()
        for y, line in enumerate(lines[:h]):
            try:
                style = STYLES['normal'] | (curses.A_BOLD if y == 0 else 0)
                stdscr.addnstr(y, 0, line, max(0, w - 1), style)
            except curses.error:
                pass
        stdscr.refresh()
        key = stdscr.getch()
        if key in (curses.KEY_F2, 27):
            return
        if key == curses.KEY_UP:
            selected = max(0, selected - 1)
        elif key == curses.KEY_DOWN:
            selected = min(len(profiles) - 1, selected + 1)
        elif key in (curses.KEY_ENTER, 10) and profiles:
            wifi.start('connect', profiles[selected]['id'])
        elif key == curses.KEY_F1:
            wifi.start('reconnect')
        elif key == curses.KEY_F5:
            wifi.start('scan')
        elif key == F3_HOLD:
            cancel_request()
        # A modal menu must still collect finished/canceled model requests.
        tick_request(w)


def network_shortcut(key):
    """Available even while the initial class confirmation is showing."""
    return sym_active and key == curses.KEY_F2


def update_diagnostics_periodically():
    global force_redraw
    while True:
        time.sleep(DIAGNOSTIC_UPDATE_INTERVAL)
        new_diag_data = get_diagnostics_styled()
        with redraw_lock:
            if header_lines and header_lines[0] != new_diag_data:
                header_lines[0] = new_diag_data
                force_redraw = True


def process_key_input(key_char):
    """Map a typed char through the current input mode.
    KEY_MAP is keyed on the uppercase letter gint sends -- see comment by
    KEY_MAP def. ALPHA mode is always pass-through of gint's native
    lowercase, so only NUM and SYM consult the map."""
    global input_mode, sym_active

    lookup = key_char.upper() if key_char.isalpha() else key_char

    # SHIFT (SYM) takes priority over base mode, and is one-press sticky.
    if sym_active:
        sym_active = False
        if key_char == ' ':  # The bridge sends a space for the decimal key.
            return KEY_MAP['.'][1]
        if lookup in KEY_MAP:
            _, sym_out = KEY_MAP[lookup]
            return sym_out
        if key_char.isprintable():
            return key_char
        return ''

    # ALPHA: plain pass-through of whatever gint sent (lowercase letters),
    # except for a small set of explicit overrides (e.g. K -> x, L -> y).
    if input_mode == ALPHA:
        if lookup in ALPHA_OVERRIDES:
            return ALPHA_OVERRIDES[lookup]
        if key_char.isprintable():
            return key_char
        return ''

    # NUM: look up the mapped digit/operator, else pass through.
    if lookup in KEY_MAP:
        num_out, _ = KEY_MAP[lookup]
        return num_out
    if key_char.isprintable():
        return key_char
    return ''


def main(stdscr):
    global scroll_offset, force_redraw, restart_confirm_active
    global input_mode, sym_active
    global active_class_name, pending_class_md, context_confirm_active

    initialize_theme(stdscr)
    stdscr.keypad(True)
    threading.Thread(target=warm_client, args=(chat,), daemon=True).start()
    # No network wait: the UI must boot and accept keys with Wi-Fi absent.
    wifi.start()

    # Startup splash (F2 dismiss / F3 keyboard map)
    show_splash_system(stdscr)
    if not wifi.snapshot()['ready']:
        show_network_menu(stdscr)

    stdscr.timeout(50)
    height, width = stdscr.getmaxyx()
    current_input = ""
    needs_redraw = True

    header_lines.append(get_diagnostics_styled())

    # Scrollable hint line printed into chat history after dismissing splash.
    add_splash_hint_line()

    selected_class, class_md = show_class_selector(stdscr)
    if selected_class:
        active_class_name = selected_class
        pending_class_md = class_md
        context_confirm_active = True
        chat_history.append([(f"Class: {active_class_name}", STYLES['mode_alpha'] | curses.A_BOLD)])
        chat_history.append([(f"[?] Press Enter to load {active_class_name} context, or F2 to skip", STYLES['diag_ok'])])
        chat_area_height = height - len(header_lines) - 1
        scroll_offset = max(0, len(chat_history) - chat_area_height)
    else:
        chat_history.append([("Class: None", STYLES['normal'])])

    diag_thread = threading.Thread(target=update_diagnostics_periodically, daemon=True)
    diag_thread.start()

    while True:
        with redraw_lock:
            if force_redraw:
                needs_redraw = True
                force_redraw = False

        if needs_redraw:
            draw_screen(stdscr, current_input)
            needs_redraw = False
            # Input wakes getch immediately. Poll faster only for live work.
            stdscr.timeout(50 if chat_is_busy() or viewfinder_process is not None else 250)
        try:
            key = stdscr.getch()
        except Exception:
            key = -1
        if key == -1:
            if not chat_is_busy() and viewfinder_process is None:
                continue
            was_capturing = pending_capture.thread is not None
            was_at_end = scroll_offset >= len(chat_history) - (height - len(header_lines) - 1)
            if tick_request(width):
                chat_area_height = height - len(header_lines) - 1
                max_scroll = max(0, len(chat_history) - chat_area_height)
                if was_at_end and (was_capturing or scroll_offset >= max_scroll - SCROLL_JUMP):
                    scroll_offset = max_scroll
                needs_redraw = True
            continue
        needs_redraw = True

        # --- KEY HANDLING ---
        # Cancel restart confirmation on any non-F6 key
        if key != curses.KEY_F6 and restart_confirm_active:
            restart_confirm_active = False
            needs_redraw = True

        # Handle SHIFT before the context prompt, so Wi-Fi remains reachable.
        if context_confirm_active and key == curses.KEY_F4:
            sym_active = not sym_active
            refresh_model_header()
            continue
        if network_shortcut(key):
            sym_active = False
            show_network_menu(stdscr)
            refresh_model_header()
            needs_redraw = True
            continue

        if context_confirm_active:
            if key == curses.KEY_ENTER or key == 10:
                context_confirm_active = False
                send_class_context(active_class_name, pending_class_md, width)
                pending_class_md = None
                refresh_model_header()
                chat_area_height = height - len(header_lines) - 1
                scroll_offset = max(0, len(chat_history) - chat_area_height)
                needs_redraw = True
                continue
            elif key == curses.KEY_F2:  # F2 to skip
                context_confirm_active = False
                pending_class_md = None
                active_class_name = None
                chat_history.append([("Context skipped. Running in general mode.", STYLES['normal'])])
                chat_area_height = height - len(header_lines) - 1
                scroll_offset = max(0, len(chat_history) - chat_area_height)
                needs_redraw = True
                continue
            else:
                continue

        if key == F3_HOLD:
            if not cancel_request():
                current_input = ""
            sym_active = False
            refresh_model_header()
            force_redraw = True
            continue

        # --- RETRY / DISMISS PROMPT ---
        if handle_retry_choice(key, width):
            refresh_model_header()
            chat_area_height = height - len(header_lines) - 1
            scroll_offset = max(0, len(chat_history) - chat_area_height)
            force_redraw = True
            continue

        if key == curses.KEY_F3:
            sym_active = False
            retry_last_photo(width)
            scroll_offset = max(0, len(chat_history) - (height - len(header_lines) - 1))
            continue

        # SYM+F1 keeps its viewfinder binding. The old model-switching and
        # comparison shortcuts have no action in the single-model interface.
        if sym_active and key in (curses.KEY_F1, curses.KEY_F2,
                                  curses.KEY_F5):
            sym_active = False
            if key == curses.KEY_F1:
                toggle_viewfinder(width)
            elif key == curses.KEY_F5 and pending_capture.thread is None:
                stop_viewfinder()
                show_photos(stdscr)
                refresh_model_header()
                continue
            refresh_model_header()
            chat_area_height = height - len(header_lines) - 1
            scroll_offset = max(0, len(chat_history) - chat_area_height)
            force_redraw = True
            continue

        if key == curses.KEY_UP:
            scroll_offset -= SCROLL_JUMP
        elif key == curses.KEY_DOWN:
            scroll_offset += SCROLL_JUMP
        elif key == curses.KEY_LEFT:
            scroll_offset = next((p.first_row - 1 for p in reversed(chat.photos)
                                  if p.first_row - 1 < scroll_offset), 0)
        elif key == curses.KEY_RIGHT:
            scroll_offset = len(chat_history)
        elif key == curses.KEY_BACKSPACE or key == 127:
            current_input = current_input[:-1]
        elif key == 27:  # Esc for SSH
            current_input = ""
            sym_active = False

        # --- F2: OPEN SPLASHSCREEN (controls + keyboard map) ---
        elif key == curses.KEY_F2:
            if pending_capture.thread is None:
                stop_viewfinder()
            show_splash_system(stdscr)
            needs_redraw = True

        # --- F4: TOGGLE SHIFT (SYM) -- per README, one-press sticky ---
        elif key == curses.KEY_F4:
            sym_active = not sym_active
            force_redraw = True

        # --- F5: TOGGLE NUM/ALPHA -- per README ---
        elif key == curses.KEY_F5:
            input_mode = ALPHA if input_mode == NUM else NUM
            sym_active = False
            force_redraw = True

        # --- F6: RESTART (press twice to confirm) ---
        elif key == curses.KEY_F6:
            if pending_capture.thread is not None:
                continue
            stop_viewfinder()
            if restart_confirm_active:
                os.execl(sys.executable, sys.executable, *sys.argv)
            else:
                restart_confirm_active = True

        # --- EXECUTE (F1 or Enter): one persistent GPT conversation ---
        elif key == curses.KEY_F1 or key in (curses.KEY_ENTER, 10):
            is_f1_press = (key == curses.KEY_F1)
            if not is_f1_press and not current_input:
                continue
            if chat_is_busy():
                parse_and_add_history("[!] GPT busy", width,
                                      force_style=STYLES['diag_warn'])
                chat_area_height = height - len(header_lines) - 1
                scroll_offset = max(0, len(chat_history) - chat_area_height)
                continue
            if is_f1_press:
                if not start_capture(width):
                    scroll_offset = max(0, len(chat_history) - (height - len(header_lines) - 1))
                    continue
            else:
                send_message(current_input, width)
            refresh_model_header()
            current_input = ""
            chat_area_height = height - len(header_lines) - 1
            scroll_offset = max(0, len(chat_history) - chat_area_height)

        # Character input through mode mapping
        elif key != -1 and key < 256:
            try:
                char = chr(key)
                processed = process_key_input(char)
                if processed:
                    current_input += processed
            except (ValueError, OverflowError):
                pass


CRASH_LOG = "/tmp/casio_ai_crash.log"

if __name__ == "__main__":
    try:
        curses.wrapper(main)
    except KeyboardInterrupt:
        pass
    except Exception:
        # foot exits with the process, taking the traceback with it. Keep a
        # copy so a crash can actually be diagnosed afterwards.
        import traceback
        with open(CRASH_LOG, "a") as fh:
            fh.write("\n=== %s ===\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
            traceback.print_exc(file=fh)
        traceback.print_exc()
        raise
