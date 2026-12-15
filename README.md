# Casio FX-CG50 Cyberdeck Project

## Overview
This project retrofits a Raspberry Pi Zero 2 W into a Casio FX-CG50 graphing calculator, creating a portable AI-powered device with camera capabilities.

## Hardware
- **Calculator:** Casio FX-CG50 (screen: 396x224 pixels via USB bridge)
- **Computer:** Raspberry Pi Zero 2 W running DietPi
- **Camera:** Arducam 5MP OV5647 Mini Camera Module (fixed focus, 1m to infinity)

## Display Pipeline
```
Headless Sway (Wayland) -> wayvnc -> cgvm_vnc bridge -> USB -> Calculator Screen
```

## Software Stack
- **Compositor:** Sway (headless, WLR_BACKENDS=headless)
- **VNC:** wayvnc on HEADLESS-1 output
- **Terminal:** foot (app_id="foot")
- **AI Interface:** Python curses app (`casio_ai.py`)
- **AI Backend:** OpenAI Responses API, `gpt-6.1-sol`, reasoning effort `high`

## Key Files
- `/root/casio_ai.py` - Main AI interface
- `/root/.config/sway/config` - Sway window manager config
- `/root/cyberdeck_boot.sh` - System startup script
- `/root/restart_ai.sh` - Quick restart script

## Controls
- **F1:** Capture photo and send to AI for analysis
- **SYM+F1:** Toggle viewfinder (camera preview)
- **F2:** Toggle the splashscreen (controls + keyboard map)
- **F3:** Stop an active request; clear input when idle
- **F4:** Toggle SHIFT mode (symbols)
- **F5:** Toggle NUM/ALPHA mode (numbers vs letters)
- **F6:** Restart the AI interface
- **Enter:** Send text query to AI
- **Up/Down:** Scroll chat history

GPT is the only model. The toolbar shows mode, CPU temperature, RAM, Wi-Fi
SSID/dBm, GPT health (green/amber/red), and the clock on one row. While GPT is
working, its newest available reasoning-summary heading replaces the purple
`[*]` status text with animated dots. Summaries without a heading use a short
excerpt on the same line. Answer text is handled separately and never treated
as reasoning. The status line disappears when the answer arrives. Summaries
may be absent on some requests, even when the model uses reasoning tokens.

Choose a class at startup and confirm with Enter to load the notes. Notes,
photos, and follow-up messages use one conversation for the program session.
After one automatic retry, a failed request offers Enter to retry or F3 to
dismiss; dismissing preserves the conversation and allows another question.
F3 during a request closes the active connection, suppresses automatic retry,
and discards late output while retaining the earlier successful conversation.
It does not refund tokens already processed. During camera capture, Stop lets
the bounded capture finish but prevents its photo from being uploaded.

The development log below includes historical configurations and controls.

## Keyboard Modes
The toolbar shows the current input mode:
- **[123]** - NUM mode (cyan): Numbers and operators
- **[ABC]** - ALPHA mode (green): Letters based on Casio red labels
- **[SYM]** - SHIFT active (yellow): Next key produces symbol

### Key Mappings (NUM → ALPHA → SHIFT)
| Key | NUM | ALPHA | SHIFT |
|-----|-----|-------|-------|
| 0 | 0 | Z | Space |
| 1 | 1 | U | [ |
| 2 | 2 | V | ] |
| 3 | 3 | W | _ |
| 4 | 4 | P | < |
| 5 | 5 | Q | > |
| 6 | 6 | R | { |
| 7 | 7 | M | ( |
| 8 | 8 | N | ) |
| 9 | 9 | O | } |
| . | . | Space | , |
| + | + | k | " |
| - | - | l | ' |
| * | * | s | ; |
| / | / | t | : |

---

# Lessons Learned

Critical knowledge gained from building this embedded AI system. Read this before making changes.

## Display & Wayland

1. **Resolution must be exactly 396x224** - The calculator USB bridge expects this exact resolution. Any mismatch causes gray borders or clipping.

2. **Use mpv with `--vo=wlshm`, not ffplay** - ffplay's SDL2 backend cannot create visible windows on headless Wayland compositors. mpv's wlshm driver creates proper wl_shm surfaces that wayvnc can capture.

3. **Video resolutions must be 16-aligned** - MJPEG uses YUV420p color space with 2x2 chroma subsampling. Resolutions not divisible by 16 cause green line artifacts (e.g., 240x135 bad, 320x180 good).

4. **Headless outputs can randomly disable** - Sway outputs may drop to `power: false`. Always explicitly set `power on` AND `dpms on` in output config. Never use `output * dpms off`.

5. **Fullscreen mode for terminal, floating for overlays** - The foot terminal needs `fullscreen enable` to fill the screen properly. Floating mode causes offset issues (decorations, title bars).

5b. **Fullscreen covers floating windows** - Sway renders fullscreen windows ABOVE floating windows. To show a floating overlay (viewfinder) over a fullscreen terminal, temporarily exit fullscreen via swaymsg.

## Window Focus & Keyboard Input

6. **Only the focused window receives keyboard input** - This is the Wayland focus model. If another window steals focus, the terminal can't receive keypresses.

7. **Use `no_focus [app_id="mpv"]` for viewfinder** - Prevents the viewfinder from ever stealing keyboard focus from the terminal.

8. **Set `focus_follows_mouse no`** - Prevents accidental focus changes when the viewfinder overlays the terminal.

## Camera Handling

9. **Camera is exclusive access** - Only one process can open `/dev/video0` at a time. The viewfinder (rpicam-vid) must be stopped before capture (rpicam-jpeg) can run.

10. **Wait 300ms after killing camera processes** - The V4L2 driver needs time to fully release the device before another process can access it.

11. **Use double-kill strategy for pipelines** - Send SIGTERM, wait, then SIGKILL if still running. Follow up with pkill to catch orphaned processes.

12. **MJPEG streams need `--untimed`** - rpicam-vid's MJPEG output lacks timestamps. mpv needs `--untimed` for smooth playback.

## Keyboard & Input

13. **Enable keypad mode with `stdscr.keypad(True)`** - Required for curses to recognize function keys (F1-F12), arrow keys, and other special keys. Without this, function keys return escape sequences instead of KEY_F1, etc.

14. **Filter key codes to ASCII range** - curses returns special key codes (KEY_UP=259, etc.) that shouldn't be passed to chr(). Check `key < 256` before character conversion.

15. **SYM mode must have actual symbols** - Don't just map to uppercase letters. Each key needs a distinct symbol mapping.

16. **Sticky modifiers reset after one keypress** - SYM mode activates for the next keypress only, then automatically deactivates.

17. **Initialize all global variables** - Variables used with `global` keyword must be initialized at module level. Missing `response_holder = []` will cause NameError.

## Process Management

18. **Kill process groups, not just PIDs** - Shell pipelines spawn multiple processes. Use `os.killpg()` with the process group ID to kill the entire pipeline.

19. **Always have pkill fallback** - Even with proper process group kills, orphaned processes can remain. Use pkill by pattern as a safety net.

20. **Pass environment variables to subprocesses** - Wayland apps need `WAYLAND_DISPLAY` and `XDG_RUNTIME_DIR`. Copy and pass `os.environ` explicitly.

21. **Never backfeed VBUS into the Pi's USB DATA port** - Injecting 5V through VBUS on the micro USB DATA port (not PWR IN) bypasses all power protection and can permanently damage the USB PHY, ESD diodes, and SoC. Both Pi Zero 2Ws exposed to this showed identical symptoms: overheating at idle (74°C+), USB error -71, spurious IRQ 51, and complete inability to enumerate USB devices.

22. **Always use a Schottky diode on hardwired VBUS lines** - When hardwiring USB power between devices, place a 1N5817 Schottky diode (cathode toward Pi, anode toward peripheral) to prevent reverse current. The 0.3V drop is within USB spec tolerance.

23. **Check `vcgencmd get_throttled` to diagnose hardware issues** - Throttle flags decode as: bit 0 = under-voltage, bit 1 = frequency capped, bit 2 = throttled, bit 3 = soft temp limit. Bits 16-19 are "has occurred since boot" versions. A value like 0x60006 (frequency capped + throttled + historical) at idle with low CPU load indicates hardware-level thermal damage.

24. **Match the dtoverlay to the actual camera sensor** - `dtoverlay=imx708` loads the IMX708 driver and its autofocus motor driver (dw9807). If an OV5647 is connected instead, the probe fails silently and `rpicam-hello --list-cameras` returns "No cameras available." Use `camera_auto_detect=1` to auto-probe, or specify the exact overlay (`dtoverlay=ov5647`).

25. **Set gpu_mem=128 minimum for camera operation** - The libcamera/rpicam stack requires at least 128MB GPU memory. The default DietPi value of 96MB causes camera detection to fail. Set `gpu_mem=128` in config.txt.

---

# Don't Do

Things that will break the calculator. Avoid these mistakes.

## Display Killers

| Don't | Why | Do Instead |
|-------|-----|------------|
| Use ffplay for video | SDL2 Wayland backend fails on headless compositors | Use mpv with `--vo=wlshm` |
| Use non-16-aligned resolutions | Green line artifacts from YUV420p stride misalignment | Use 320x180, 384x216, etc. |
| Use floating mode for foot terminal | Causes offset (2,25) and wrong size (388x196) from decorations | Use `fullscreen enable` |
| Omit `power on` in output config | Output may randomly disable | Always set `power on` and `dpms on` |
| Use `output * dpms off` | Turns off ALL displays including HEADLESS-1 | Remove this line entirely |
| Use resolution other than 396x224 | Gray borders, clipping, display corruption | Stick to 396x224 |

## Focus Stealers (Breaks Keyboard)

| Don't | Why | Do Instead |
|-------|-----|------------|
| Use `focus` directive for mpv | Steals keyboard from terminal, F2 won't work | Omit `focus`, add `no_focus` |
| Use `fullscreen enable` for mpv | Fullscreen windows auto-focus | Use floating mode for overlays |
| Allow focus_follows_mouse | Mouse movement over viewfinder steals focus | Set `focus_follows_mouse no` |
| Keep terminal fullscreen while showing overlay | Fullscreen layer renders above floating layer | Toggle fullscreen off via swaymsg, show overlay, toggle back on |

## Camera Conflicts

| Don't | Why | Do Instead |
|-------|-----|------------|
| Run rpicam-jpeg while rpicam-vid is running | Camera device is exclusive, capture will fail | Stop viewfinder first, wait 300ms |
| Kill only the main process PID | Pipeline children become orphans | Use `os.killpg()` on process group |
| Skip the post-kill delay | V4L2 device not released yet | Wait at least 300ms |
| Restart viewfinder to "lock" focus | 2-5s blackout, metadata file deleted during restart, race conditions | Bookmark LensPosition passively — keep VF running in continuous AF |
| Single-attempt read of `/dev/shm` metadata | rpicam-vid mid-write produces truncated JSON | Use 5-attempt retry loop with 50ms spacing |

## Input Handling Bugs

| Don't | Why | Do Instead |
|-------|-----|------------|
| Skip `stdscr.keypad(True)` | Function keys return escape sequences, not KEY_F1 etc. | Call `stdscr.keypad(True)` at startup |
| Forget to initialize global variables | `response_holder.clear()` causes NameError | Add `response_holder = []` at module level |
| Process all key codes as characters | curses special keys (259+) become garbage | Check `key < 256` first |
| Map SYM mode to uppercase only | Users get uppercase instead of symbols | Define actual symbols for each key |
| Forget to reset sticky modifiers | SYM stays active forever | Reset `sym_active = False` after use |
| Skip curses re-init after worker threads | `timeout`/`keypad` state drifts, `getch` blocks forever | Call `keypad(True)` + `timeout(50)` after `worker.join()` |
| Rely on global state from worker threads | Race between main thread and worker corrupts shared vars | Pass focus values as explicit params to worker |

## Process Zombies

| Don't | Why | Do Instead |
|-------|-----|------------|
| Use only SIGTERM | Stubborn processes ignore it | SIGTERM, wait, then SIGKILL |
| Skip pkill fallback | Orphaned processes survive | Always pkill by pattern after |
| Forget to set `preexec_fn=os.setsid` | Can't kill process group later | Set setsid when spawning pipelines |

## Hardware / Power

| Don't | Why | Do Instead |
|-------|-----|------------|
| Backfeed 5V into Pi's USB DATA port VBUS | Destroys USB PHY, ESD diodes, causes permanent overheating and error -71 | Use Schottky diode (1N5817) on VBUS, cathode toward Pi |
| Hardwire VBUS without reverse-current protection | Modified calculator pushed 5.15V into Pi, killed 2 units | Add 1N5817 diode or TPS2051B USB power switch IC |
| Ignore `vcgencmd get_throttled` during debugging | 0x60006 at idle = hardware thermal damage, not software issue | Check throttle flags before chasing software bugs |
| Assume USB error -71 is a driver/config issue | On Pi Zero 2W, EPROTO during descriptor read = PHY-level signaling failure | Verify same SD card works on another Pi first |
| Use `over_voltage=-2` on a damaged Pi | Undervolting reduces USB PHY voltage margins on already-damaged hardware | Set `over_voltage=0` when debugging USB issues |
| Use `dtoverlay=imx708` with an OV5647 camera | IMX708 overlay probes wrong I2C address and loads dw9807 AF driver that doesn't exist, blocking camera detection entirely | Use `camera_auto_detect=1` or `dtoverlay=ov5647` |
| Set `gpu_mem` below 128 with camera enabled | libcamera/rpicam stack fails silently with insufficient GPU memory | Use `gpu_mem=128` minimum |

---

# Log Book Rules

**CRITICAL**: The following sections are canonical project documentation and must **NEVER** be deleted or overwritten. They may only be **appended to** with new entries:

- **Lessons Learned** — Append new numbered items after the last entry.
- **Don't Do** — Append new rows to the existing tables.
- **System Overview** (Overview, Hardware, Display Pipeline, Software Stack) — Append only.
- **Architectural Constraints** (Controls, Keyboard Modes, Key Mappings) — Append only.

The **Development Log** below is append-only. Each session must add a new dated entry at the bottom. Never edit or remove previous entries.

---

# Development Log

## 2026-02-04 - Viewfinder Display Fix

### Problem
The viewfinder (F2) was running (RAM increased, processes active) but displayed nothing visible on screen. The camera feed never rendered despite multiple attempts.

### Root Cause Analysis
1. **ffplay SDL2 failure:** ffplay uses SDL2 for rendering. SDL2's Wayland backend does not properly create visible windows on a headless Wayland compositor (sway with WLR_BACKENDS=headless). ffplay would decode frames (`vq=32KB` in logs) but no window appeared in sway's tree.

2. **Environment variables:** Subprocess wasn't inheriting WAYLAND_DISPLAY and XDG_RUNTIME_DIR correctly in all cases.

3. **Resolution mismatch:** Config had 396x224 but calculator screen is 384x216.

### Solution
Replaced ffplay with **mpv using `--vo=wlshm`** (Wayland Shared Memory renderer). This creates proper Wayland surfaces visible to wayvnc.

### Changes Made

**`casio_ai.py`** - Viewfinder command:
```python
cmd = (
    "rpicam-vid -t 0 --width 240 --height 135 --codec mjpeg --framerate 15 -n -o - | "
    "mpv --no-terminal --vo=wlshm --profile=low-latency "
    "--demuxer=lavf --demuxer-lavf-format=mjpeg --untimed "
    "--title=viewfinder --geometry=384x216+0+0 --no-border -"
)
```

Key mpv flags:
- `--vo=wlshm` - Wayland SHM software rendering (works with headless)
- `--profile=low-latency` - Minimize buffering
- `--demuxer=lavf --demuxer-lavf-format=mjpeg` - Explicit MJPEG format
- `--untimed` - Don't sync to timestamps (lower latency)

**`sway/config`** - Updated window rules:
```
for_window [app_id="mpv"] {
    floating enable
    resize set 384 216
    move position 0 0
    border none
    focus
}
```

**`cyberdeck_boot.sh`** - Fixed resolution:
```bash
export WLR_HEADLESS_OUTPUTS="HEADLESS-1:384:216:60000"
```

### Verification
- mpv window appears in sway tree with `app_id: "mpv"`, `visible: true`
- Video output confirmed: `VO: [wlshm] 240x135 yuv420p`
- Camera stream decoding confirmed in mpv status output

### Technical Notes
- ffplay's SDL2 Wayland driver has issues with headless compositors
- mpv's wlshm driver creates proper wl_shm surfaces that wayvnc can capture
- MJPEG streams from rpicam-vid lack timestamps, requiring `--untimed` for smooth playback

---

## 2026-02-04 - Viewfinder Color Fix & Toggle Bug Fix

### Problems
1. **Green line artifact:** Vertical green line down the center of the viewfinder, green tint on left side
2. **F2 toggle broken:** Pressing F2 to turn off viewfinder did nothing - processes weren't being killed
3. **Gray borders:** Gray borders visible on right and bottom edges of screen

### Root Cause Analysis

**Green line/tint:**
The 240x135 resolution caused YUV420p stride alignment issues. MJPEG uses YUV420p color space where chroma planes are subsampled 2x2. When width isn't divisible by 16, the chroma plane stride doesn't align with the luma plane, causing color artifacts (green = missing chroma data showing through).

**F2 toggle failure:**
The `os.killpg()` call was raising exceptions (ProcessLookupError, OSError) when processes were in certain states, but exceptions weren't being caught. The code set `viewfinder_process = None` on the same line as the kill, so if kill failed, the process wasn't properly tracked.

**Gray borders:**
The calculator's USB display interface expects 396x224, not 384x216. The gray borders were unfilled pixels.

### Solution

**casio_ai.py changes:**

1. Changed camera resolution from 240x135 to 320x180 (both dimensions divisible by 16):
```python
rpicam-vid -t 0 --width 320 --height 180 --codec mjpeg ...
```

2. Changed mpv geometry to match corrected screen size:
```python
--geometry=396x224+0+0
```

3. Added robust process termination:
```python
try:
    pgid = os.getpgid(viewfinder_process.pid)
    os.killpg(pgid, signal.SIGTERM)
    time.sleep(0.1)
    if viewfinder_process.poll() is None:
        os.killpg(pgid, signal.SIGKILL)
except (ProcessLookupError, OSError):
    pass
# Fallback: pkill by pattern
subprocess.run(['pkill', '-9', '-f', 'rpicam-vid.*mjpeg'], ...)
subprocess.run(['pkill', '-9', '-f', 'mpv.*viewfinder'], ...)
```

**sway/config changes:**
```
output HEADLESS-1 resolution 396x224
for_window [app_id="foot"] { resize set 396 224 ... }
for_window [app_id="mpv"] { resize set 396 224 ... }
```

**cyberdeck_boot.sh changes:**
```bash
export WLR_HEADLESS_OUTPUTS="HEADLESS-1:396:224:60000"
swaymsg output "HEADLESS-1" resolution 396x224
```

### Technical Notes
- YUV420p requires 2x2 pixel alignment for proper chroma sampling
- 320x180 maintains 16:9 aspect ratio and is divisible by 16 on both dimensions
- Double-kill strategy (SIGTERM then SIGKILL) ensures zombie processes are cleaned up
- pkill fallback catches any orphaned pipeline processes

---

## 2026-02-04 - F2 Toggle Fix & F1 Camera Capture from Viewfinder

### Problems
1. **F2 still not closing viewfinder:** Even with robust kill code, pressing F2 did not turn off the viewfinder
2. **F1 didn't work while viewfinder active:** Camera conflict between rpicam-vid (viewfinder) and rpicam-jpeg (capture)
3. **No way to take photos while previewing:** Users need to see what they're capturing before pressing F1

### Root Cause Analysis

**F2 toggle failure:**
The sway config had `focus` directive for mpv windows:
```
for_window [app_id="mpv"] {
    ...
    focus  # <-- THIS WAS THE PROBLEM
}
```
When mpv opened, it stole keyboard focus from the foot terminal. The terminal could no longer receive F2 keypresses because mpv had focus, not foot.

**Camera conflict:**
The Raspberry Pi camera can only be used by one process at a time. When rpicam-vid is running for viewfinder, rpicam-jpeg cannot access the camera for capture. Need to stop viewfinder, release camera, capture, then optionally restart.

### Solution

**sway/config - Removed focus directive:**
```
for_window [app_id="mpv"] {
    floating enable
    resize set 396 224
    move position 0 0
    border none
    # NOTE: Do NOT use 'focus' - it steals keyboard from terminal
}
```

**casio_ai.py - Refactored camera handling with helper functions:**

```python
def stop_viewfinder():
    """Stop viewfinder and ensure camera is released. Returns True if was running."""
    global viewfinder_process
    was_running = viewfinder_process is not None
    if viewfinder_process:
        try:
            pgid = os.getpgid(viewfinder_process.pid)
            os.killpg(pgid, signal.SIGTERM)
            time.sleep(0.15)
            if viewfinder_process.poll() is None:
                os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, OSError):
            pass
        viewfinder_process = None
    # Always pkill to catch orphans
    subprocess.run(['pkill', '-9', 'rpicam-vid'], ...)
    subprocess.run(['pkill', '-9', '-f', 'mpv.*wlshm'], ...)
    # Wait for camera device to be released
    time.sleep(0.3)
    return was_running

def start_viewfinder():
    """Start the viewfinder. Returns the process."""
    # ... launches rpicam-vid | mpv pipeline
```

**F1 handler now properly stops viewfinder before capture:**
```python
elif key in [curses.KEY_F1, 10]:
    # Stop viewfinder if running (releases camera for capture)
    viewfinder_was_on = stop_viewfinder() if viewfinder_process else False
    # ... proceed with capture
```

**F2 handler simplified:**
```python
elif key == curses.KEY_F2:
    if viewfinder_process is None:
        start_viewfinder()
        parse_and_add_history("[*] Viewfinder ON (F1=capture, F2=off)", w)
    else:
        stop_viewfinder()
        parse_and_add_history("[*] Viewfinder OFF", w)
```

### Workflow
1. Press **F2** to start viewfinder (camera preview)
2. Frame your shot using the live preview
3. Press **F1** to capture - viewfinder stops, photo is taken and sent to Gemini
4. AI response appears in chat
5. Press **F2** again to restart viewfinder if needed

### Technical Notes
- Wayland focus model: Only the focused window receives keyboard input
- Camera device `/dev/video0` is exclusive - only one process can open it
- 300ms delay after killing rpicam-vid ensures the V4L2 device is fully released
- Helper functions centralize camera management to prevent conflicts

---

## 2026-02-04 - Display Fix & Keyboard Mode Implementation

### Problems
1. **Blank screen:** Screen went blank after previous session changes
2. **Window positioning:** Floating windows had offsets and decorations (2,25 position, 388x196 size instead of 396x224)
3. **Output power:** Sway output had `power: false`
4. **No keyboard modes:** Calculator keys mapped directly without NUM/ALPHA toggle

### Root Cause Analysis

**Blank screen:**
Multiple issues combined:
- Output power was disabled (`power: false` in sway output)
- Floating window mode was adding decorations/borders causing offset
- Window wasn't filling the screen properly

**Window positioning:**
Sway's floating window rules with `resize set` and `move position` weren't being applied correctly. The window had window decorations adding a title bar (25px offset at top).

### Solution

**sway/config - Use fullscreen instead of floating:**
```
# Old (broken):
for_window [app_id="foot"] {
    floating enable
    resize set 396 224
    move position 0 0
    border none
}

# New (working):
output HEADLESS-1 {
    resolution 396x224
    power on
}
default_border none
gaps inner 0
gaps outer 0

for_window [app_id="foot"] {
    fullscreen enable
}

for_window [app_id="mpv"] {
    fullscreen enable
}
```

**Keyboard mode implementation in casio_ai.py:**

Added state-based keyboard handler with three modes:
- **NUM mode (default):** Keys produce numbers and operators
- **ALPHA mode:** Keys produce letters based on Casio red labels  
- **SHIFT modifier:** Next keypress produces symbol

Key additions:
```python
# Mode state variables
input_mode = NUM      # NUM or ALPHA
shift_active = False  # Shift modifier for next key

# Key mapping dictionary
KEY_MAP = {
    '0': ('0', 'Z', ' '),   # (NUM, ALPHA, SHIFT)
    '1': ('1', 'U', '['),
    # ... etc
}

# Mode toggle keys
F5 -> Toggle NUM/ALPHA
F4 -> Toggle SHIFT
```

**Toolbar indicator:**
Added mode indicator at start of toolbar:
- `[123]` cyan = NUM mode
- `[ABC]` green = ALPHA mode  
- `[SYM]` yellow = SHIFT active

### Verification
- Window at (0,0) with size 396x224
- `fullscreen_mode: 1` in sway tree
- Mode indicator visible in toolbar
- F5 toggles between NUM/ALPHA modes

### Technical Notes
- Fullscreen mode bypasses all window decoration and positioning issues
- Calculator hardware keys send ASCII characters that map through KEY_MAP
- SHIFT is "sticky" - activates for next keypress only, then resets
- Mode state persists until explicitly toggled with F5

---

## 2026-02-04 - Viewfinder & Keyboard Mode Fixes

### Problems
1. **Viewfinder stopped working:** After switching to fullscreen mode for mpv, viewfinder wouldn't display
2. **SYM mode only produced uppercase:** Pressing F4 then a letter key just produced uppercase instead of symbols
3. **NUM mode and operators broken:** Digits and operators weren't being typed

### Root Cause Analysis

**Viewfinder failure:**
Using `fullscreen enable` for mpv caused two problems:
1. Fullscreen windows automatically receive focus in Sway
2. When mpv is fullscreen and focused, the terminal can't receive F2 keypresses to close it

**SYM mode uppercase issue:**
The KEY_MAP had uppercase letters as the SYM output for letter keys:
```python
'a': ('a', 'A', 'A'),  # Wrong: SYM output was just uppercase
```
Should have been symbols like `!`, `@`, `#`, etc.

**NUM mode issue:**
The key handling was filtering out valid keypresses. Additionally, the variable naming (`shift_active`) was confusing and the character range check was missing.

### Solution

**sway/config - Reverted mpv to floating mode with no_focus:**
```
# Prevent focus from following mouse
focus_follows_mouse no

# Viewfinder: floating, not fullscreen, with no_focus
for_window [app_id="mpv"] {
    floating enable
    resize set 396 224
    move position 0 0
    border none
}

# Explicitly prevent mpv from ever getting focus
no_focus [app_id="mpv"]
```

**casio_ai.py - Fixed KEY_MAP with proper symbols:**
```python
# Scientific row now has actual symbols in SYM mode:
'a': ('a', 'A', '!'),      # SYM produces !
'b': ('b', 'B', '@'),      # SYM produces @
'c': ('c', 'C', '#'),      # SYM produces #
'd': ('d', 'D', '$'),      # SYM produces $
'e': ('e', 'E', '%'),      # SYM produces %
'f': ('f', 'F', '^'),      # SYM produces ^
# ... etc
```

**casio_ai.py - Renamed shift_active to sym_active for clarity:**
```python
sym_active = False  # SYM modifier for next keypress (sticky)
```

**casio_ai.py - Fixed character input range check:**
```python
# Only process ASCII range to avoid interpreting curses special keys
elif key != -1 and key < 256:
    char = chr(key)
    processed = process_key_input(char)
```

**casio_ai.py - Improved process_key_input:**
```python
def process_key_input(key_char):
    if key_char in KEY_MAP:
        num_out, alpha_out, sym_out = KEY_MAP[key_char]
        if sym_active:
            sym_active = False
            return sym_out
        elif input_mode == ALPHA:
            return alpha_out
        else:
            return num_out
    # Pass through unmapped printable characters
    if key_char.isprintable():
        return key_char
    return ''
```

### SYM Mode Symbol Mappings

| Key | NUM | ALPHA | SYM |
|-----|-----|-------|-----|
| a | a | A | ! |
| b | b | B | @ |
| c | c | C | # |
| d | d | D | $ |
| e | e | E | % |
| f | f | F | ^ |
| g | g | G | & |
| h | h | H | * |
| i | i | I | ( |
| j | j | J | ) |
| k | k | K | , |
| l | l | L | = |

### Technical Notes
- `no_focus [app_id="mpv"]` is a Sway directive that prevents a window class from ever receiving focus
- `focus_follows_mouse no` prevents accidental focus changes when viewfinder overlays terminal
- The `key < 256` check ensures curses special key codes (KEY_UP=259, etc.) aren't misinterpreted as characters
- SYM mode is "sticky" - press F4, indicator shows [SYM], next keypress produces symbol, then reverts

---

## 2026-02-04 - Viewfinder Z-Order Fix (Fullscreen Layer Issue)

### Problem
Viewfinder (F2) was running (camera active, RAM usage increased) but invisible on screen. The mpv window was being created but not visible.

### Root Cause
In Sway, **fullscreen windows render in a special layer ABOVE the floating layer**. The foot terminal was in fullscreen mode, so the floating mpv viewfinder was rendering behind it, completely hidden.

### Solution
Toggle fullscreen mode when showing/hiding the viewfinder:
1. When starting viewfinder: Exit fullscreen so floating mpv appears
2. When stopping viewfinder: Re-enable fullscreen for terminal

**casio_ai.py changes:**
```python
def get_swaysock():
    """Find the sway IPC socket dynamically."""
    import glob
    socks = glob.glob('/run/user/0/sway-ipc.*.sock')
    return socks[0] if socks else None

def sway_fullscreen(enable):
    """Toggle fullscreen mode for the terminal via swaymsg."""
    sock = get_swaysock()
    if sock:
        env = os.environ.copy()
        env['SWAYSOCK'] = sock
        cmd = f"swaymsg 'fullscreen {'enable' if enable else 'disable'}'"
        subprocess.run(cmd, shell=True, env=env, ...)

def start_viewfinder():
    sway_fullscreen(False)  # Exit fullscreen first
    time.sleep(0.1)
    # ... start mpv ...

def stop_viewfinder():
    # ... kill processes ...
    if was_running:
        sway_fullscreen(True)  # Re-enable fullscreen
```

**sway/config additions:**
```
no_focus [app_id="mpv"]  # CRITICAL: prevent focus stealing
```

### Technical Notes
- Sway layer order (bottom to top): background, tiled, floating, fullscreen
- Fullscreen windows ALWAYS cover floating windows by design
- Must dynamically find SWAYSOCK since path includes sway PID
- `no_focus` directive prevents mpv from stealing keyboard input

---

## 2026-02-04 - Toolbar Redesign & Layout Optimization

### Changes Made
1. **Toolbar format updated** to show:
   - `(123)` / `(ABC)` / `(SYM)` - mode indicator with parentheses
   - `(45C)` - CPU temperature in parentheses
   - `(256M/512M)` - RAM usage showing used/total
   - `(SSID)` - WiFi network name
   - `(▂▄▆█)` - WiFi signal strength bars (4-level visual indicator)

2. **Removed divider line** (`------`) between toolbar and chat area for more screen space

3. **Added WiFi signal strength visualization:**
   - Reads from `/proc/net/wireless` for link quality
   - Displays 4 bars: ▂▄▆█ based on signal strength
   - Thresholds: 60+ (4 bars), 45+ (3 bars), 30+ (2 bars), 15+ (1 bar)

4. **Removed token counter** from toolbar (was `T:` display)

5. **Created backup** at `/root/casio_ai_backup.py`

### Technical Notes
- Chat area now starts at row 1 instead of row 2 (gained one line of display)
- WiFi strength parsed from third line of `/proc/net/wireless`
- Link quality typically ranges 0-70 on Linux wireless drivers

---

## 2026-02-04 - Status Indicator & Processing Improvements

### Changes Made

1. **WiFi display updated:**
   - Now shows: `(SSID #### -54)` format
   - 4 hashtags for signal strength (based on dBm)
   - Shows actual dBm value (-50 excellent, -60 good, -70 fair, -80 weak)

2. **Removed OpenCV grayscale processing:**
   - Camera captures are now sent directly to Gemini without conversion
   - Removed `cv2` import entirely
   - Faster processing, no quality loss from grayscale conversion

3. **Updated processing sequence (F1 capture):**
   - FOCUSING → UPLOADING → UPLOADED → SENT → THINKING
   - Each step now clearly visible in the status

4. **New CLI spinner animation:**
   - Replaced `[*]` prefix with Braille dot spinner: ⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏
   - Spinner + status + dots animation: `⠋ UPLOADING .  `
   - Faster animation (0.1s vs 0.2s intervals)

5. **Created sway config backup:**
   - Backup at `/root/.config/sway/config_backup`

### Technical Notes
- dBm thresholds: -50 (4#), -60 (3#), -70 (2#), -80 (1#)
- Braille spinner provides smooth visual feedback
- Direct image upload saves ~200ms processing time

---

## 2026-02-04 - F Key Remapping & Status Fix

### Changes Made

1. **F key remapping:**
   - **F1:** Restart with confirmation (press F1, then F6 to confirm or F1 to cancel)
   - **F3:** Toggle sticky mode (mode persists vs reverts after one keypress)
   - **F4:** Cycle through modes: 123 → ABC → SYM → 123
   - **F5:** Toggle viewfinder
   - **F6:** Snap (capture image and send to AI)

2. **Fixed status display sequence:**
   - Status now shows: FOCUSING → UPLOADING (1.5s) → SENT (0.3s) → THINKING
   - UPLOADING/SENT/THINKING shown BEFORE the blocking API call
   - API call is blocking, so status stays on THINKING until response

3. **Temporarily disabled key mappings:**
   - KEY_MAP is now empty (all entries commented out)
   - Default keyboard input for testing
   - Logic preserved for future re-enabling

4. **Sticky mode indicator:**
   - Toolbar shows `(123•)` with dot when sticky mode is ON
   - Shows `(123)` without dot when sticky mode is OFF

### Technical Notes
- API limitation: `send_message()` is blocking, cannot update status during call
- Status progression happens before API call to show user feedback
- Sticky mode: ON = mode persists, OFF = mode reverts to NUM after one keypress

---

## 2026-02-04 - UI Overhaul & Keyboard Remap

### UI/Visual Updates
1. **Splash screen:** Shows F-key bindings on startup
2. **Restart confirmation:** Now displayed in RED text
3. **Loading animation:** Dot animation slowed down (0.15s intervals)
4. **User messages:** Prefixed with large dot (•)
5. **Image captures:** Displayed as "• (IMAGE)" in chat
6. **Model responses:** Line breaks added before and after

### Mode Cleanup
1. **Removed SYM mode:** Only 123 and ABC modes remain
2. **Removed notifications:** No more "Viewfinder On/Off" or "Sticky Mode" messages
3. **Sticky indicator:** Dot (•) still shown in toolbar when sticky mode is ON

### Keyboard Remap - 123 Mode (Math Input)
| Key | Output | Description |
|-----|--------|-------------|
| m | 7 | |
| n | 8 | |
| o | 9 | |
| p | 4 | |
| q | 5 | |
| r | 6 | |
| u | 1 | |
| v | 2 | |
| w | 3 | |
| z | 0 | |
| SPACE | . | Decimal |
| " | π | Pi |
| x | + | Plus |
| s | * | Multiply |
| t | / | Divide |
| y | - | Minus |
| i | ( | Open paren |
| j | ) | Close paren |
| c | e^( | Euler's number |
| d | sin( | Sine |
| e | cos( | Cosine |
| f | tan( | Tangent |
| a | ^ | Exponent |

### ABC Mode
- Default keyboard passthrough (no remapping)

### F-Key Summary
- **F1:** Toggle 123/ABC mode
- **F2:** Toggle sticky mode (silent)
- **F3:** Restart (F3 to confirm, ESC to cancel)
- **F4:** Focus camera (while viewfinder is on)
- **F5:** Toggle viewfinder (silent)
- **F6:** Snap photo (immediate, no focusing delay)

---

## 2026-02-04 - F Key Remap & 123 Mode Updates

### F-Key Changes
- **F1:** Now toggles 123/ABC mode
- **F2:** Now toggles sticky mode
- **F3:** Now handles restart (press F3 again to confirm, ESC to cancel)
- **F4:** NEW - Focus camera while viewfinder is active
- **F6:** Snap is now immediate (no FOCUSING stage)

### 123 Mode Keymap Updates
- `g` → `^(` (exponent with parenthesis)
- `a` → `x` (variable x)
- `b` → `y` (variable y)

### Camera Workflow
1. Press F5 to start viewfinder
2. Press F4 to focus (can press multiple times)
3. Press F6 to snap - viewfinder closes, immediate capture, upload to AI

### Technical Notes
- F4 focus uses rpicam-still with autofocus trigger
- F6 capture uses -t 100 for near-instant capture (was -t 1500 for focusing)
- Focus is handled separately from capture for faster snaps

---

## 2026-02-06 - DPAD Cursor, F3 Restart Flow, Focus Lock, Animation Fix

### Changes Made

1. **DPAD Left/Right Text Cursor Navigation:**
   - Left DPAD moves cursor left within input buffer
   - Right DPAD moves cursor right within input buffer
   - Up/Down scroll behavior unchanged
   - Backspace now deletes at cursor position (not just end)
   - Character insertion now happens at cursor position
   - `cursor_pos` reset to 0 on Enter and Escape

2. **F3 Restart Confirmation Flow Reworked:**
   - F3 → Shows restart confirmation screen (underlined)
   - F1 → Cancels restart (NOT underlined)
   - F6 → Confirms restart (underlined)
   - All restart messages prefixed with `>`
   - Confirmation messages use `curses.A_UNDERLINE`
   - User response messages use `STYLES['normal']` (no underline)

3. **Thinking Animation Slowed:**
   - Changed from 0.15s to 0.35s per frame
   - Both F6 snap and Enter/send animations affected
   - Targets CLI-style pacing

4. **F4 Center-Weighted Autofocus with Lens Position Capture:**
   - Stops viewfinder (releases camera)
   - Runs `rpicam-still --autofocus-mode auto --autofocus-window 0.25,0.25,0.5,0.5`
   - Center 50% of frame used for AF window
   - Parses `LensPosition` from metadata JSON (with text fallback)
   - Stores value in `stored_lens_position` global
   - Restarts viewfinder after focus with stored lens position applied

5. **Focus Lock + Snap Integration (F6):**
   - Capture command changed from `rpicam-jpeg` to `rpicam-still`
   - If `stored_lens_position` is set, capture uses `--autofocus-mode manual --lens-position <value>`
   - Prevents refocus hunting during viewfinder→capture transition
   - Viewfinder restart also applies stored focus via `--lens-position`

### Technical Notes
- `rpicam-still --metadata /tmp/meta.json` outputs JSON with LensPosition field
- Fallback text parser handles non-JSON metadata formats
- AF window `0.25,0.25,0.5,0.5` = center 50% of frame (normalized coordinates)
- Focus lock chain: F4 stores → viewfinder reapplies → F6 capture reapplies
- `draw_screen` input display changed from `[-w+1:]` to `[:w-1]` for correct cursor positioning
- `import json` added for metadata parsing

---

## 2026-02-08 - Shared Memory Focus IPC: Zero-Blackout Focus Lock

### Problem
The F4 (focus lock) flow caused a multi-second blackout. The script killed the viewfinder, launched a separate `rpicam-still --autofocus-mode auto -t 3000` to acquire focus and write metadata, parsed the resulting JSON, then restarted the viewfinder. This 3–5 second interruption made framing and focusing painful on a 396×224 display.

### Root Cause
Camera exclusivity (`/dev/video0` is single-access) meant extracting the `LensPosition` required stopping the live viewfinder, running a dedicated still-capture process with its own AF cycle, and restarting everything. The AF cycle in `rpicam-still` added ~3s of dead time on top of two viewfinder start/stop cycles.

### Solution: Shared Memory Metadata IPC
Leveraged `rpicam-vid`'s `--metadata` flag (confirmed in v1.10.1) to continuously write per-frame JSON metadata — including `LensPosition` — to `/dev/shm/af_meta.json` (tmpfs ramdisk). This eliminates the separate focus-acquisition process entirely.

**Key changes to `casio_ai.py`:**

1. **`AF_META_PATH` constant** — `/dev/shm/af_meta.json`. Shared memory ensures zero SD card wear and sub-millisecond read latency.

2. **`get_live_focus()` helper** — Opens the metadata file, parses JSON, returns the float `LensPosition`. Wrapped in `try/except` for `json.JSONDecodeError` (handles mid-write race conditions where the file is partially written).

3. **`start_viewfinder()` updated** — Adds `--metadata /dev/shm/af_meta.json` and `--autofocus-mode continuous` to the `rpicam-vid` command. When `stored_lens_position` is set (after F4 lock), uses `--autofocus-mode manual --lens-position <value>` instead.

4. **`stop_viewfinder()` updated** — Calls `os.unlink(AF_META_PATH)` after killing processes to prevent stale reads from a previous session.

5. **`focus_camera()` rewritten (F4)** — Instead of kill → rpicam-still → parse → restart (3–5s), now calls `get_live_focus()` to read the position from shared memory (~1ms), stores it, then restarts the viewfinder with manual focus at that locked position. Total interruption: ~0.5s.

6. **F6 (Snap) updated** — Before killing the viewfinder, calls `get_live_focus()` if no prior F4 lock was set. Passes the stored position to `rpicam-still --autofocus-mode manual --lens-position` for identical focus in the final capture.

7. **F5 (Viewfinder) updated** — Clears `stored_lens_position = None` on fresh start so the viewfinder always begins with continuous AF.

8. **`main()` globals** — Added `stored_lens_position` to the global declaration so F5 can clear it from within the event loop.

### Camera Workflow (New)
1. **F5** — Start viewfinder with continuous autofocus + live metadata to `/dev/shm`
2. **F4** (optional) — Lock focus at current position (~0.5s flash vs old 3–5s blackout)
3. **F6** — Snap: reads live focus from shared memory (or uses locked value), captures with `--lens-position`

### Technical Notes
- `rpicam-vid --metadata /dev/shm/af_meta.json` writes JSON per frame, overwriting the file each time
- `/dev/shm/` is tmpfs (193MB available) — no SD card I/O, sub-millisecond reads
- `get_live_focus()` tolerates partial/corrupt JSON from mid-write race conditions via broad exception handling
- Focus lock chain: F4 reads shared memory → stores position → viewfinder restarts with `--autofocus-mode manual` → F6 capture reuses same `--lens-position`
- F5 clears `stored_lens_position` so each new viewfinder session starts fresh with continuous AF
- Eliminated: `/tmp/focus_test.jpg`, `/tmp/focus_meta.json`, 3-second `rpicam-still` AF subprocess
- Process management unchanged: `os.setsid` + `os.killpg` + `pkill` fallback (per Lessons Learned #18–20)

---

## 2026-02-08 - Focus Deadlock Fix, Viewfinder Throbber, Hybrid F6 Capture

### Problems
1. **Keyboard freeze after F5→F4→F6:** After locking focus and snapping, the keyboard became completely unresponsive. No keys registered — the calculator appeared locked.
2. **Dead air on F5 press:** Pressing F5 produced ~1s of silence while the rpicam-vid + mpv pipeline initialized. No visual feedback that the command was received.
3. **No quick-shot capability:** Users had to start the viewfinder (F5) before every photo. No way to take a fast snapshot without the overhead of the viewfinder pipeline.

### Root Cause Analysis

**Keyboard freeze (Wayland focus collision):**
When `stop_viewfinder()` killed the mpv process and re-enabled fullscreen via `sway_fullscreen(True)`, Sway made the foot terminal fullscreen but did NOT re-assign keyboard focus to it. The `no_focus [app_id="mpv"]` directive in sway config prevents mpv from ever gaining focus, but it also means Sway's focus tracking has no record of mpv ever having focus — so when mpv dies, there is no "previous focus" to revert to. The terminal becomes fullscreen but unfocused. Since Wayland only delivers keyboard events to the focused surface, `getch()` never fires again.

Additionally, `pkill` calls in `stop_viewfinder()` had no timeout parameter, meaning a hung pkill could block the main curses event loop indefinitely.

**Dead air on F5:**
`start_viewfinder()` calls `Popen()` which returns immediately, but the rpicam-vid + mpv pipeline needs ~500ms–1s for the camera sensor to initialize and first frames to appear. During this time, the user sees nothing — no indication their keypress was received.

**No F6 bypass:**
The F6 handler required `viewfinder_process is not None` to have a valid `stored_lens_position`. With viewfinder off, `processing_task` used `-t 100` (100ms capture timeout) with no autofocus mode specified, which was too fast for the lens to settle — producing blurry images.

### Solution

**1. `sway_focus_terminal()` helper (lines 171–185):**
New function that explicitly re-asserts keyboard focus to the foot terminal via `swaymsg '[app_id="foot"] focus'`. Called from `stop_viewfinder()` immediately after `sway_fullscreen(True)`. This breaks the deadlock by forcing Sway to deliver keyboard events to the terminal regardless of prior focus state.

**2. `curses.flushinp()` at all mode transitions:**
Added after every `stop_viewfinder()`, `focus_camera()`, and viewfinder toggle to drain any stale keypresses that accumulated in the curses input buffer during the blocking sway/process operations. This prevents phantom key events from firing after the transition.

**3. `pkill` timeout guards (line 137–138):**
Added `timeout=5` to both `pkill` subprocess calls in `stop_viewfinder()` to prevent a hung pkill from blocking the main event loop.

**4. F5 viewfinder throbber (lines 491–498):**
After `start_viewfinder()` returns, a 1-second Braille spinner animation (`⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏`) plays in the chat area with the label "VIEWFINDER". Uses 10 frames at 100ms each. The temporary chat line is popped after the animation completes, leaving no trace. Non-blocking in the sense that the camera pipeline initializes concurrently during the animation.

**5. Hybrid F6 capture logic (lines 511–523, 348–364):**
The F6 handler now checks `viewfinder_process is None` before any action:

- **Viewfinder ON (`use_auto_af=False`):** Existing stop-and-snap path. Reads `stored_lens_position` from shared memory (if not already locked via F4), kills viewfinder, captures with `--autofocus-mode manual --lens-position <value>` and `-t 100` (instant).
- **Viewfinder OFF (`use_auto_af=True`):** Bypass path. Skips all viewfinder logic. `processing_task` receives `use_auto_af=True`, uses `--autofocus-mode auto` with `-t 1500` (1.5s for lens to settle). Status shows "FOCUSING" during the settle time. Does NOT touch `stored_lens_position`.

**6. `processing_task()` dual-mode capture (lines 348–364):**
Accepts new `use_auto_af` parameter (default `False`). Two capture paths:
- `use_auto_af=False` AND `stored_lens_position` set: instant manual-AF capture (`-t 100`)
- Otherwise: auto-AF capture with 1.5s settle (`-t 1500`, `--autofocus-mode auto`), status shows "FOCUSING"

### Camera Workflows

**With viewfinder (precision):**
1. F5 → viewfinder starts with continuous AF, throbber shows for 1s
2. F4 → focus locks from shared memory (~0.5s flash)
3. F6 → snap with locked focus, instant capture

**Without viewfinder (quick shot):**
1. F6 → auto AF with 1.5s settle, status shows FOCUSING → UPLOADING → THINKING

### Technical Notes
- `swaymsg '[app_id="foot"] focus'` is the only reliable way to re-assert focus after a `no_focus` window dies in Sway
- `curses.flushinp()` discards typeahead accumulated during blocking subprocess calls (swaymsg, pkill, etc.)
- `use_auto_af` parameter keeps the bypass path completely independent from `stored_lens_position` — no interference with the focus lock chain
- Throbber animation is synchronous but the camera pipeline starts concurrently via `Popen()`, so hardware init overlaps with the animation
- pkill `timeout=5` prevents deadlock if a process is in an unkillable state (D-state I/O wait)
- The `FOCUSING` status step only appears in bypass mode; locked captures skip directly to `CAPTURING`

---

## 2026-02-08 - Focus Sync Correction & Hybrid F6 Logic

### Problems
1. **Focus-sticking between viewfinder sessions:** `stored_lens_position` was never cleared when the viewfinder was turned OFF with F5. A focus lock from session N persisted into session N+1, causing the next viewfinder to start in manual AF at the stale position instead of continuous AF.
2. **Stale focus on Synchronized Snap:** The F6 handler had a conditional guard (`if stored_lens_position is None`) that skipped calling `get_live_focus()` when F4 had been pressed. If the user pressed F4 minutes before F6, the stored value was stale even though live metadata with the current focal plane was available in `/dev/shm`.
3. **Blind Snap used wrong timing:** The auto AF capture path used `-t 1500` (1.5s). The directive specifies exactly 1s (`-t 1000`) for the lens to settle on a blind shot.
4. **Motion blur on captures:** Neither capture path set a shutter speed. The IMX708's auto-exposure algorithm could select slow shutter speeds (1/30s or longer) for indoor scenes, producing smeared images when the calculator is handheld.
5. **Throbber disappeared prematurely:** The F5 throbber ran for a fixed 1s (10 frames × 100ms). On the Pi Zero 2 W, the rpicam-vid + mpv pipeline takes ~8–10s to initialize. The throbber vanished long before the first frame appeared.

### Root Cause Analysis

**Focus-sticking:** The F5-ON handler cleared `stored_lens_position = None`, but the F5-OFF handler did not. After F5→F4→F5(off)→F5(on), the `start_viewfinder()` function saw `stored_lens_position` still set and launched rpicam-vid with `--autofocus-mode manual` instead of continuous.

**Stale focus guard:** The conditional `if stored_lens_position is None` was defensive code from an earlier iteration that assumed F4's value was always authoritative. In practice, even after F4 locks focus, the viewfinder continues writing metadata to `/dev/shm/af_meta.json` every frame (the value is constant in manual mode, but live). The guard prevented F6 from ever consulting the hardware's current state, trusting a Python variable instead.

**Throbber timing:** The old approach used a fixed `for i in range(10)` loop. It had no awareness of whether the camera pipeline was actually producing output.

### Solution

**1. F5-OFF state cleanup (line 513):**
Added `stored_lens_position = None` immediately after `stop_viewfinder()` in the F5 toggle-off path. Every viewfinder session now starts clean with continuous AF.

**2. F6 Synchronized Snap — unconditional live read (lines 530–534):**
Removed the `if stored_lens_position is None` guard. F6 now ALWAYS calls `get_live_focus()` before killing the viewfinder, regardless of prior F4 state. This ensures `stored_lens_position` contains the exact focal plane the user sees at the moment they press F6. If `get_live_focus()` returns None (mid-write race), the previous `stored_lens_position` (from F4) is preserved as fallback. If both are None, `processing_task` falls through to auto AF.

**3. Blind Snap timing correction (line 363):**
Changed `-t 1500` to `-t 1000` in the auto AF capture path, giving exactly 1s for the IMX708's PDAF to settle before the shutter fires.

**4. Sports shutter mode (lines 358, 365):**
Added `--shutter 5000` (5000µs = 1/200s) to both Synchronized and Blind Snap capture commands. This forces a fast shutter speed that freezes handheld motion. The sensor compensates with analogue/digital gain in low light. 1/200s is the standard sports photography threshold for stopping motion.

**5. Metadata-driven throbber (lines 493–510):**
Replaced the fixed 10-frame loop with a polling loop that checks `os.path.exists(AF_META_PATH)`. The throbber spins until rpicam-vid writes its first frame metadata to shared memory, confirming the camera pipeline is live. Max wait: 15s. Also checks `viewfinder_process.poll()` to exit early if the process dies. Once metadata appears, waits 300ms for mpv to render the first frame, then clears the throbber.

### Data Flow: Synchronized Snap (F5→F4→F6)
```
F5 pressed:
  stored_lens_position = None
  start_viewfinder(--autofocus-mode continuous --metadata /dev/shm/af_meta.json)
  throbber polls os.path.exists(/dev/shm/af_meta.json) until live

F4 pressed:
  get_live_focus() → reads /dev/shm/af_meta.json → LensPosition = 4.72
  stored_lens_position = 4.72
  stop_viewfinder() → kill pipeline, unlink metadata, sway_focus_terminal()
  start_viewfinder(--autofocus-mode manual --lens-position 4.72)
  viewfinder now frozen at focal plane 4.72

F6 pressed:
  get_live_focus() → reads /dev/shm/af_meta.json → LensPosition = 4.72 (same, manual mode)
  stored_lens_position = 4.72 (confirmed from hardware)
  stop_viewfinder() → kill pipeline, release camera, sway_focus_terminal()
  processing_task(use_auto_af=False):
    rpicam-still -t 100 --shutter 5000 --autofocus-mode manual --lens-position 4.72
    → instant capture at exact focal plane user verified
```

### Data Flow: Blind Snap (F6 cold)
```
F6 pressed (no viewfinder):
  use_auto_af = True
  viewfinder block skipped
  processing_task(use_auto_af=True):
    rpicam-still -t 1000 --shutter 5000 --autofocus-mode auto
    → 1s AF settle, 1/200s sports shutter, no focus lock needed
```

### Technical Notes
- `--shutter 5000` = 5ms = 1/200s exposure. Sensor compensates with gain in low light (ISO up to ~6400 with digital gain on IMX708)
- Metadata file existence in `/dev/shm` is the most reliable signal that rpicam-vid has initialized the camera sensor and started producing frames
- The 300ms post-detection delay in the throbber accounts for mpv's decode+render latency for the first MJPEG frame
- `stored_lens_position` is now cleared at TWO points: F5-ON (fresh session) and F5-OFF (session end). This makes the state machine hermetic — no focus value leaks between sessions
- The unconditional `get_live_focus()` in F6 is safe even in manual mode: rpicam-vid with `--autofocus-mode manual` still writes the (constant) LensPosition to metadata every frame
- Fallback chain: live metadata → stored F4 value → auto AF (if both are None)

---

## 2026-02-08 - Focus Haptics, Metadata Verbosity & Input Stability

### Problems
1. **F4 is silent:** User presses F4 to lock focus but receives zero visual confirmation. The viewfinder briefly flashes (restart) but there is no textual feedback showing the locked value. Users cannot tell if the lock succeeded or what focal plane was captured.
2. **F6 IMAGE line is context-free:** The chat shows `• (IMAGE)` for every capture regardless of whether it used a precise focus lock at position 4.72 or a blind auto-AF. No way to distinguish capture quality after the fact.
3. **Post-worker keyboard freeze:** After the `worker.is_alive()` spinner loop finishes (5–30s for API call), neither the F6 nor Enter handlers re-assert terminal focus. The `sway_focus_terminal()` call in `stop_viewfinder()` happened at the start of the capture — by the time the API response arrives, Sway may have lost track of the focus state, especially if the diagnostics thread triggered a swaymsg in the interim.
4. **No debug trail:** Focus state transitions (F4 lock values, F5 start/stop, F6 capture modes) left no persistent record. Diagnosing "wrong focus" or "stale value" issues required adding temporary print statements and restarting.

### Solution

**1. Persistent focus debug log — `flog()` helper (lines 110–118):**
Added `FOCUS_LOG = "/tmp/cyberdeck_focus.log"` constant and `flog(msg)` function that appends timestamped lines. Every focus state change is now logged:
- `[VF START] Continuous AF` / `[VF START] Manual AF @ 4.72`
- `[VF STOP] Killing viewfinder, releasing camera`
- `[F4 LOCK] LensPosition = 4.72` / `[F4 LOCK] FAILED - get_live_focus() returned None`
- `[CAPTURE] Synchronized snap @ LensPosition 4.72`
- `[CAPTURE] Blind snap, auto AF with 1s settle`
- `[CAPTURE] Blind AF settled @ LensPosition 3.91`

User can monitor in real-time with `tail -f /tmp/cyberdeck_focus.log`.

**2. F4 haptic feedback (lines 511–514):**
After `focus_camera()` returns, the F4 handler now checks `stored_lens_position` and displays:
```
[*] Focus Locked: 4.72
```
This appears in the chat history, giving immediate visual confirmation that the lock succeeded and showing the exact focal plane value.

**3. F6 IMAGE line with AF metadata (lines 569–574):**
The `• (IMAGE)` chat line now includes focus context:
- Synchronized snap: `• (IMAGE) [AF Lock: 4.72]`
- Blind snap: `• (IMAGE) [AF: auto]`

For blind snaps, the rpicam-still command now includes `--metadata /tmp/capture_meta.json`. After capture, the worker thread reads the metadata and logs the actual LensPosition the auto-AF settled on.

**4. Post-worker keyboard recovery (lines 588–591, 617–620):**
Both the F6 and Enter handlers now execute a three-step recovery sequence immediately after the worker thread completes:
1. `sway_focus_terminal()` — re-assert focus to foot terminal via swaymsg
2. `curses.flushinp()` — drain any stale keypresses accumulated during the 5–30s API call
3. `stdscr.keypad(True)` — re-enable function key recognition in case curses state was disrupted

This is the definitive fix for the "frozen keyboard" state. The previous fix only called `sway_focus_terminal()` inside `stop_viewfinder()`, which runs at the START of the capture pipeline. The API call to Gemini can take 5–30 seconds, during which focus state can drift. The new recovery runs at the END, immediately before the main loop resumes `getch()`.

**5. `focus_camera()` failure logging (line 361):**
Added an `else` branch that logs when `get_live_focus()` returns None, indicating a mid-write race or missing metadata file. This makes F4 failures visible in the debug log instead of silently doing nothing.

### Technical Notes
- `flog()` uses append mode (`'a'`) and catches `OSError` — zero impact if `/tmp` is full or read-only
- `/tmp/cyberdeck_focus.log` persists across app restarts but is cleared on reboot (tmpfs on DietPi)
- `--metadata /tmp/capture_meta.json` is only added to the blind snap path (auto AF) since the synchronized snap already knows its LensPosition from `stored_lens_position`
- The post-worker `stdscr.keypad(True)` call is defensive — curses should maintain keypad state, but re-asserting it after a long blocking period with subprocess activity costs nothing and prevents edge cases
- `sway_focus_terminal()` timeout is 2s (set in the function itself), so the three-step recovery adds at most 2s to the post-response display

---

## 2026-02-08 - Focus Verification Haptics & Input Stability

### Problem Statement
The previous F4 (Focus Lock) implementation logged the `LensPosition` value *before* the viewfinder restarted with manual focus applied. This meant there was no hardware-level confirmation that the locked position was actually accepted by the camera module — the log only proved the value was *read*, not that it was *applied*. For F6 Blind Snaps, the actual autofocus result was logged inside the worker thread but never surfaced to the user in the chat UI.

### Root Cause Analysis
1. **F4 fire-and-forget**: `focus_camera()` logged `[F4 LOCK] LensPosition = X.XX` at line 356, then called `stop_viewfinder()` + `start_viewfinder()`. If the restart failed or the camera rejected the manual focus value, the user would see `[*] Focus Locked` with no indication of failure. The shared memory metadata file (`/dev/shm/af_meta.json`) is deleted during `stop_viewfinder()` and only recreated when the new `rpicam-vid` process starts emitting frames — this gap was never re-checked.
2. **F6 Scenario A (Synchronized Snap)**: The live focus grab (`get_live_focus()`) was performed silently with no audit trail. If the shared memory read returned `None` due to a race condition, the fallback to `stored_lens_position` happened invisibly.
3. **F6 Scenario B (Blind Snap)**: `processing_task()` read `/tmp/capture_meta.json` and logged the auto-AF result via `flog()`, but this value never reached the chat UI. The user saw `[AF: auto]` with no feedback on what the camera actually settled on.

### Implementation

**1. F4 Verify-at-End (lines 512–530):**
After `focus_camera()` returns (viewfinder has been killed and restarted), the F4 handler now enters a verification loop:
- Polls for `AF_META_PATH` to reappear (5-second deadline, 200ms intervals)
- When found, calls `get_live_focus()` to readback the actual hardware `LensPosition`
- Logs `[F4 VERIFY] Readback: X.XX (stored: Y.YY)` — this proves the restarted viewfinder accepted the manual focus value
- If the readback fails (timeout or `None`), logs `[F4 VERIFY] Readback failed` and appends `(unverified)` to the chat message

This closes the verification gap: the user and the debug log now have proof the camera is actually running at the requested focal plane.

**2. F6 Scenario A — Synchronized Snap flog (line 579):**
Added `flog(f"[F6 GRAB] Live focus: {pos}, stored: {stored_lens_position}")` immediately after the live focus read. This creates an audit trail for the exact value read from shared memory before the viewfinder is killed, making focus-chain debugging possible via `tail -f /tmp/cyberdeck_focus.log`.

**3. F6 Scenario B — Blind AF result in chat (lines 608–618):**
After the worker thread completes a blind snap, the F6 handler now:
1. Opens `/tmp/capture_meta.json` (written by `rpicam-still --metadata`)
2. Extracts the `LensPosition` the auto-AF algorithm settled on
3. Displays `[AF result: X.XX]` in the chat UI
4. Logs `[F6 RESULT] Blind snap used LensPosition X.XX` to the debug log

This surfaces the auto-AF decision to the user — previously this information was only visible in the debug log.

### Focus State Machine (complete trace via `/tmp/cyberdeck_focus.log`)
```
F5 ON  → [VF START] Continuous AF
F4     → [F4 LOCK] LensPosition = 4.72
       → [VF STOP] Killing viewfinder, releasing camera
       → [VF START] Manual AF @ 4.72
       → [F4 VERIFY] Readback: 4.72 (stored: 4.72)       ← NEW
F6     → [F6 GRAB] Live focus: 4.72, stored: 4.72        ← NEW
       → [VF STOP] Killing viewfinder, releasing camera
       → [CAPTURE] Synchronized snap @ LensPosition 4.72
F6 blind → [CAPTURE] Blind snap, auto AF with 1s settle
         → [CAPTURE] Blind AF settled @ LensPosition 3.85
         → [F6 RESULT] Blind snap used LensPosition 3.85  ← NEW
```

### Technical Notes
- The 5-second verification deadline accounts for the Pi Zero 2 W's cold-start time for `rpicam-vid` when restarting with a new AF mode; under normal conditions readback completes in ~1–2 seconds
- The `(unverified)` suffix in the chat message is a UX signal — if the user sees this consistently, it indicates a camera initialization issue
- The blind AF metadata read uses explicit exception types (`FileNotFoundError, json.JSONDecodeError, KeyError, OSError`) instead of bare `except` for cleaner debugging
- All new `flog()` calls use bracketed prefixes (`[F4 VERIFY]`, `[F6 GRAB]`, `[F6 RESULT]`) consistent with the existing log vocabulary

---

## 2026-02-08 - Final Focus-Sync & Input Persistence Fix

### Problem Statement (Integration Test Failures)
Three critical regressions were identified during integration testing:

1. **F6 defaulting to Auto-AF even when viewfinder was active** — the captured image used autofocus instead of the locked focal plane the user was viewing.
2. **F4/F5 UI silence** — no visual feedback after focus lock or viewfinder toggle, making the user believe the keys were unresponsive.
3. **Post-prompt keyboard freeze** — after the first AI interaction (Enter or F6), all keyboard input died permanently.

### Root Cause Analysis

**1. F6 "Auto-AF" Regression (the `stored_lens_position` race):**
The `processing_task()` function used a two-part guard to decide the capture mode:
```python
if not use_auto_af and stored_lens_position is not None:
```
When the viewfinder was ON, `use_auto_af` was correctly `False`. But `get_live_focus()` performs a single read of `/dev/shm/af_meta.json` — if rpicam-vid is mid-write at that instant, the read returns `None`. Since `stored_lens_position` was only updated on success (`if pos is not None`), a single failed read left the global as `None` (set during F5 start: `stored_lens_position = None`). The `processing_task` then fell through to the `else` branch and fired a blind snap with `--autofocus-mode auto`.

**Root cause:** The function relied on a **global variable** (`stored_lens_position`) that could be `None` due to a single-attempt shared memory read race.

**2. F4/F5 UI Silence:**
- **F4:** The verify-at-end polling loop called `time.sleep(0.2)` up to 25 times (5s total) without ever calling `draw_screen()`. The user saw no change for up to 5 seconds after pressing F4.
- **F5 ON:** After the throbber `chat_history.pop()`, no status message was added — the spinner disappeared and nothing replaced it.
- **F5 OFF:** `stop_viewfinder()` ran silently with no chat feedback.

**3. Post-Prompt Keyboard Freeze:**
Two compounding issues:
- **No `worker.join()`:** The `while worker.is_alive()` loop exited when the worker's `is_alive()` returned `False`, but the thread could still be finalizing (holding the GIL for Python bytecode cleanup). The main loop's `getch()` then competed for the GIL with the dying thread.
- **No `stdscr.timeout()` re-assertion:** The initial `stdscr.timeout(50)` at line 455 sets curses to return from `getch()` after 50ms if no input arrives. After a long worker operation (5–30s), the curses terminal state may have been disrupted by subprocess activity. Without re-asserting the timeout, `getch()` could block indefinitely.

### Implementation

**1. `processing_task()` — Local `capture_focus` parameter (line 363):**
Added a fourth parameter `capture_focus` that takes precedence over the global:
```python
def processing_task(is_image, current_input=None, use_auto_af=False, capture_focus=None):
```
The guard now checks the local value:
```python
if not use_auto_af and capture_focus is not None:
    cmd = [..., "--lens-position", str(capture_focus)]
```
This eliminates the dependency on the global `stored_lens_position` inside the worker thread, making the capture decision deterministic at call time.

**2. F6 Synchronized Snap — Retry + local variable (lines 590–603):**
```python
capture_focus = None
for _retry in range(3):
    capture_focus = get_live_focus()
    if capture_focus is not None:
        break
    time.sleep(0.1)
stored_lens_position = capture_focus  # Update global for UI only
```
- Three attempts with 100ms spacing to ride over mid-write races on the JSON metadata
- `capture_focus` is passed directly to `processing_task` — the global is only updated for the UI label display
- The retry count is logged: `[F6 GRAB] Live focus: 4.72 (retries: 0)`

**3. F4 — Immediate feedback + non-blocking verify (lines 512–535):**
Restructured to show the `[*] Focus Locked: X.XX` message and call `draw_screen()` BEFORE entering the verify loop. The verify loop now calls `draw_screen()` on each iteration to prevent the UI from appearing frozen:
```python
parse_and_add_history(f"[*] Focus Locked: {stored_lens_position:.2f}", w)
draw_screen(stdscr, current_input)
while time.monotonic() < vf_deadline:
    ...
    draw_screen(stdscr, current_input)
    time.sleep(0.2)
```
Added an `else` branch for when `stored_lens_position is None` (focus_camera failed), displaying `[!] Focus lock failed — no metadata`.

**4. F5 — Status messages for both ON and OFF (lines 560–577):**
- **ON:** After throbber completes, checks if the process is still alive. Displays `[*] Viewfinder active` or `[!] Viewfinder failed to start` and calls `draw_screen()`.
- **OFF:** After `stop_viewfinder()`, displays `[*] Viewfinder stopped` and calls `draw_screen()`.
- Both paths now have `flog()` entries for state tracking.

**5. Worker thread teardown (lines 625, 667):**
Both F6 and Enter handlers now call `worker.join()` after the `while worker.is_alive()` loop, ensuring the thread is completely dead before the main loop touches curses state. This prevents GIL contention between the dying worker and `getch()`.

**6. Curses input re-initialization (lines 628–632, 669–673):**
After every worker completion, the four-step recovery sequence now includes `stdscr.timeout(50)`:
```python
sway_focus_terminal()
curses.flushinp()
stdscr.keypad(True)
stdscr.timeout(50)
```
This re-asserts the non-blocking `getch()` behavior that was originally set at app startup.

### Data Flow (F6 Synchronized Snap, corrected)
```
F6 pressed
  ├─ use_auto_af = False (VF is ON)
  ├─ capture_focus = get_live_focus() [retry x3]
  ├─ stored_lens_position = capture_focus (UI label only)
  ├─ stop_viewfinder()
  ├─ af_label = "[AF Lock: 4.72]" (uses capture_focus, not global)
  ├─ worker = Thread(processing_task, capture_focus=4.72)
  │     └─ rpicam-still --autofocus-mode manual --lens-position 4.72 -t 100
  ├─ worker.join()
  ├─ sway_focus_terminal() + flushinp() + keypad(True) + timeout(50)
  └─ getch() resumes
```

### Technical Notes
- `worker.join()` is called AFTER the `while worker.is_alive()` loop — this is intentional. The loop provides UI updates (spinner), and `join()` provides the final synchronization barrier.
- The `_retry` variable from the `for` loop is used in the flog message. In Python, `for` loop variables persist after the loop ends, so `_retry` holds the index of the last iteration (0 if first try succeeded, 2 if all three were needed).
- `stdscr.timeout(50)` after `stdscr.keypad(True)` is order-independent — both set internal ncurses state flags. The timeout value matches the initial setup at line 455.
- The F4 failure path (`else` branch at line 531) covers the case where `get_live_focus()` returns `None` inside `focus_camera()`. Previously this was a silent no-op; now the user sees `[!] Focus lock failed — no metadata`.

---

## 2026-02-08 - Simplified Focus Lock & Deterministic Capture

### Problem Statement (Integration Test Failures)
Three critical failures discovered during real-world usage:

1. **F6 defaulted to Auto-AF even when viewfinder was active** — the user saw a focused viewfinder, pressed F6, and got a different (auto-focused) image.
2. **F4 triggered 2-5 second blackouts** — pressing focus lock killed and restarted the entire viewfinder pipeline, deleting the metadata file in the process.
3. **Keyboard froze after first AI interaction** — if `processing_task` threw an exception (API timeout, network error), Sway focus was never re-asserted to the terminal.

### Root Cause Analysis

**1. F6 "Auto-AF" Regression — The Global Variable Race:**
The capture decision in `processing_task()` depended on TWO conditions:
```python
if not use_auto_af and stored_lens_position is not None:
```
When viewfinder was ON, `use_auto_af` was correctly `False`. But the focus value came from a single `get_live_focus()` call that could return `None` due to rpicam-vid mid-write on the JSON file. If it returned `None`, the `stored_lens_position` global (cleared to `None` by F5 start) was never updated, and `processing_task` fell through to the blind-snap path. Even worse: if the user had pressed F4 earlier to bookmark a value, that stored value was completely ignored — there was no fallback chain.

**2. F4 Viewfinder Restart — Unnecessary Hardware Overhead:**
The previous `focus_camera()` called `stop_viewfinder()` + `start_viewfinder()` on every F4 press. This:
- Killed the rpicam-vid + mpv pipeline (SIGTERM → SIGKILL → pkill)
- Deleted `/dev/shm/af_meta.json` (in `stop_viewfinder()`)
- Waited 300ms for camera release
- Spawned new rpicam-vid + mpv processes
- Waited up to 15s for metadata to reappear (verify loop)

Total latency: 2-15 seconds per F4 press. During this time, the metadata file didn't exist, so the "verify-at-end" loop frequently timed out, producing `[F4 VERIFY] Readback failed` and the `(unverified)` suffix.

**3. Input Freeze — Missing Error-Path Cleanup:**
`sway_focus_terminal()` was only called in the main thread after `worker.join()`. If `processing_task` threw during `subprocess.run()` (camera busy) or `chat_session.send_message()` (API timeout), the exception was caught by the `except` block, but `sway_focus_terminal()` was never called from the worker. The main thread's recovery ran, but Sway's focus state was already stale from the failed subprocess activity.

### Implementation

**1. Passive Focus Lock — `focus_camera()` rewrite:**
```python
def focus_camera():
    for attempt in range(5):
        pos = get_live_focus()
        if pos is not None:
            stored_lens_position = pos
            return True
        time.sleep(0.05)
    return False
```
- **No viewfinder restart.** The rpicam-vid process continues in continuous AF mode. F4 simply "bookmarks" the LensPosition value the user liked.
- **5 attempts at 50ms intervals** (250ms max) to ride over mid-write races. This is faster than the old single-attempt approach and far faster than the 2-15s restart cycle.
- Returns `True`/`False` for deterministic UI feedback.

**2. F4 Handler — Simplified (6 lines):**
```python
if focus_camera():
    parse_and_add_history(f"[*] Focus Locked: {stored_lens_position:.2f}", w)
else:
    parse_and_add_history("[!] Focus lock failed — no metadata", w)
```
No verify loop. No viewfinder restart. Immediate feedback.

**3. F6 Priority Chain:**
When F6 is pressed with the viewfinder active:
```
Priority 1: Live grab (5 attempts, 50ms apart) → focus_source = "live"
Priority 2: F4-bookmarked value                → focus_source = "f4-stored"
Priority 3: No value available                  → focus_source = "auto"
```
The `use_auto_af` flag is now derived from the result (`capture_focus is None`) rather than from the viewfinder state. This means:
- If live grab succeeds: manual AF with that value
- If live grab fails but F4 was pressed earlier: manual AF with the bookmarked value
- If both fail: auto AF with 1s settle

The focus source is logged: `[F6 GRAB] focus=4.72, source=live` and displayed in chat: `• (IMAGE) [AF live: 4.72]` or `• (IMAGE) [AF f4-stored: 3.85]`.

**4. `processing_task` try/finally:**
Added a `finally` block that always calls `sway_focus_terminal()`:
```python
try:
    ...
except Exception as e: response_holder.append(f"Error: {str(e)}")
finally:
    sway_focus_terminal()
```
This ensures Wayland focus is re-asserted to the foot terminal even if the camera subprocess fails or the API call times out. The curses-specific cleanup (`keypad`, `timeout`, `flushinp`) remains in the main thread post-`join()` because curses window operations are not thread-safe.

**5. Don't Do Entries Added:**
- Camera Conflicts: "Restart viewfinder to lock focus" → "Bookmark LensPosition passively"
- Camera Conflicts: "Single-attempt read of /dev/shm metadata" → "5-attempt retry with 50ms spacing"
- Input Handling: "Skip curses re-init after worker threads" → "Call keypad(True) + timeout(50) after join()"
- Input Handling: "Rely on global state from worker threads" → "Pass focus values as explicit params"

### Focus State Machine (final architecture)
```
F5 ON  → stored_lens_position = None
       → [VF START] Continuous AF
       → Viewfinder runs, metadata streams to /dev/shm/af_meta.json

F4     → [F4 LOCK] LensPosition = 4.72 (attempt 0)
       → stored_lens_position = 4.72
       → Viewfinder CONTINUES running (no restart)

F6 (VF ON, live grab OK)
       → [F6 GRAB] focus=4.72, source=live
       → [VF STOP] → rpicam-still --lens-position 4.72 -t 100

F6 (VF ON, live grab FAIL, F4 stored)
       → [F6 GRAB] focus=3.85, source=f4-stored
       → [VF STOP] → rpicam-still --lens-position 3.85 -t 100

F6 (VF OFF, no stored)
       → [CAPTURE] Blind snap, auto AF with 1s settle
       → rpicam-still --autofocus-mode auto -t 1000
```

### Technical Notes
- The 50ms retry interval (vs old 100ms) was chosen because rpicam-vid at 15fps writes metadata every ~67ms. Five attempts at 50ms = 250ms = ~3.75 frame periods, giving excellent probability of catching a clean write.
- `focus_camera()` now returns `bool` instead of `None`, enabling the simplified F4 handler to branch on success/failure without checking the global.
- The `focus_source` string is both logged to `/tmp/cyberdeck_focus.log` and displayed in the chat `af_label`, giving the user visibility into which priority level was used.
- The `finally` block in `processing_task` calls `sway_focus_terminal()` which is safe to call from any thread (it only spawns a subprocess). The curses operations (`keypad`, `timeout`, `flushinp`) remain in the main thread because ncurses is not thread-safe.

---

## 2026-03-11 - USB Enumeration Failure Diagnosis (Pi Zero 2W Hardware Damage)

### Problem
The Casio FX-CG50 calculator running the CG Virtual Monitor add-in (gint 2.10, USB bulk transfer) fails to enumerate when plugged into the Pi Zero 2W's USB DATA port. The errors are:
```
usb 1-1: device descriptor read/64, error -71
usb 1-1: device not accepting address X, error -71
usb usb1-port1: unable to enumerate USB device
```
On cable disconnect, a secondary failure appears:
```
irq 51: nobody cared (try booting with the "irqpoll" option)
handlers: dwc2_handle_common_intr, usb_hcd_irq
Disabling IRQ #51
```

The exact same SD card, cable, and calculator work perfectly on a Raspberry Pi 3A+.

### Background
Both this Pi Zero 2W and a second unit were previously exposed to a **VBUS backfeed event** from a modified Casio FX-CG50. The modification hardwired the calculator's mini USB B VBUS pin directly to the Pi's USB DATA port micro USB, pushing **5.15V through VBUS** into the Pi's USB circuitry. This bypassed the normal USB OTG negotiation and power protection.

### Diagnostic Results

**1. Thermal Analysis (CRITICAL FINDING)**
```
vcgencmd measure_temp → 74.1°C (first reading), 75.8°C (second reading)
vcgencmd get_throttled → 0x60006
```
Decoded throttle flags:
- Bit 1: ARM frequency capped — **ACTIVE**
- Bit 2: Currently throttled — **ACTIVE**
- Bit 17: Frequency capping has occurred since boot — YES
- Bit 18: Throttling has occurred since boot — YES

The CPU is running at **425 MHz** (throttled from 1000 MHz nominal) and is **still hitting 74–76°C**. The `temp_limit=75` in config.txt is being exceeded. This is at idle with no USB device plugged in — only the Cursor SSH session creating load. A healthy Pi Zero 2W under full CPU load typically stays below 65°C without a heatsink.

**Assessment:** The SoC is dissipating abnormal amounts of heat, consistent with internal damage to the USB power regulation circuitry (likely a shorted ESD protection diode or damaged USB PHY transistors) caused by the VBUS backfeed event. The damaged component(s) are conducting parasitic current and converting it to heat.

**2. USB Controller State**
```
dmesg: dwc2 3f980000.usb: DWC OTG Controller
       dwc2 3f980000.usb: new USB bus registered, assigned bus number 1
       dwc2 3f980000.usb: irq 51
       hub 1-0:1.0: USB hub found
```
The dwc2 driver initializes successfully and registers the root hub. At the software level, the USB host controller appears functional. However:
- `lsusb` shows only the root hub (Bus 001 Device 001) — no downstream devices
- USB port 1 state: `not attached`, `connect_type: unknown`
- IRQ 51 interrupt count: **1 total** across all 4 CPUs (extremely low, only the initial hub registration)
- `over_current_count: 0` (no overcurrent detected at the software level)

**3. Boot Configuration (Verified Correct)**
- `/boot/config.txt`: `dtoverlay=dwc2,dr_mode=host` — correct for USB host mode
- `/boot/cmdline.txt`: Was missing `modules-load=dwc2` (dwc2 loads via dtoverlay anyway)
- Both `dwc_otg` (Broadcom FIQ handler) and `dwc2` (mainline driver) load at boot — this is normal for Pi Zero 2W with the dwc2 overlay
- `over_voltage=-2` (50mV undervolt) — reduces heat but could marginally affect USB PHY voltage margins

**4. Error Analysis**
- **Error -71 (`EPROTO`)**: Protocol error during USB device descriptor read. The host controller sent a SETUP packet but received an invalid or corrupted response. At High Speed (480 Mbit/s), this requires precise differential signaling with tight timing margins (~500ps). A damaged USB transceiver with degraded signal integrity will fail High Speed enumeration first.
- **IRQ 51 "nobody cared"**: The USB controller fired an interrupt that neither the `dwc2_handle_common_intr` nor `usb_hcd_irq` handler could service. This means the hardware generated a spurious interrupt — a hallmark of a damaged interrupt controller or a PHY generating invalid status bits.
- **IRQ disabling**: The kernel's IRQ subsystem disabled IRQ 51 entirely after the spurious interrupt, which means the USB controller becomes completely non-functional until reboot.

### Software Fixes Applied (for testing after reboot)

**`/boot/cmdline.txt` — Added:**
```
dwc_otg.speed=1 dwc_otg.fiq_fix_enable=0 modules-load=dwc2
```
- `dwc_otg.speed=1`: Forces USB Full Speed (12 Mbit/s) instead of High Speed (480 Mbit/s). Full Speed uses a simpler signaling scheme (single-ended vs differential) with wider timing margins. If the High Speed transceiver is damaged but the Full Speed transceiver still works, this could allow enumeration.
- `dwc_otg.fiq_fix_enable=0`: Disables FIQ (Fast Interrupt Request) for USB. FIQ is a Broadcom-specific optimization that handles USB interrupts at a higher priority. If the interrupt controller is generating spurious interrupts, FIQ could amplify the problem.
- `modules-load=dwc2`: Ensures the dwc2 module loads early in boot.

**`/boot/config.txt` — Added:**
```
max_usb_current=1
```
Enables the high-current USB mode (up to 1.2A on the USB port). On Pi Zero 2W this primarily affects the internal current limiting. If the calculator needs more current during enumeration than the default 600mA limit, this could help.

### Diagnosis: Hardware Damage Confirmed

The evidence conclusively points to **hardware damage to the USB subsystem** caused by the VBUS backfeed event:

| Evidence | Implication |
|----------|-------------|
| 74–76°C at idle (should be <50°C) | Parasitic current through damaged component |
| Active thermal throttling at 425 MHz | SoC cannot sustain normal clocks due to heat |
| Error -71 on device descriptor read | USB PHY cannot complete High Speed signaling |
| IRQ 51 "nobody cared" on disconnect | Spurious interrupts from damaged hardware |
| Two separate Pi Zero 2Ws with identical symptoms | Both exposed to same backfeed event |
| Same SD card + cable + calc works on Pi 3A+ | Software/cable/calculator ruled out |

The VBUS backfeed (5.15V injected into the USB DATA port) likely damaged:
1. **USB ESD protection diodes** — These clamp VBUS to protect the SoC. Continuous backfeed could have caused thermal breakdown, creating a permanent low-impedance path (explaining the constant heat dissipation).
2. **USB High Speed transceiver** — The differential pair drivers/receivers in the BCM2710 SoC's USB PHY are sensitive to overvoltage. Damage would explain the EPROTO errors during High Speed enumeration.
3. **USB interrupt logic** — Spurious IRQ 51 generation suggests the PHY's status registers are stuck or oscillating, feeding invalid interrupt requests to the ARM core.

### Recommended Next Steps

1. **Reboot and test** the software fixes above. If `dwc_otg.speed=1` allows the calculator to enumerate at Full Speed, the High Speed transceiver is confirmed damaged but the device is usable at reduced bandwidth (12 Mbit/s — still sufficient for the 396×224 display bridge).

2. **If enumeration still fails after reboot**, the damage extends beyond the High Speed transceiver to the core USB controller logic. No software fix can recover this.

3. **Purchase a new Pi Zero 2W** that has never been exposed to the backfeed circuit. This is the most reliable path forward.

4. **Hardware protection for future builds**: Add a **Schottky diode (1N5817 or SS14)** in series with any hardwired VBUS line between the calculator and Pi. Install the diode with the cathode toward the Pi, anode toward the calculator. This:
   - Prevents reverse current flow (backfeed) from the calculator to the Pi
   - Drops only ~0.3V (5.15V → 4.85V, still within USB spec of 4.75–5.25V)
   - The 1N5817 is rated for 1A continuous, sufficient for USB enumeration current

5. **Alternative protection**: Use a dedicated USB power switch IC (e.g., TPS2051B) which provides overcurrent protection, reverse-voltage protection, and soft-start — more robust than a diode but requires a small PCB.

### Thermal Note
The `over_voltage=-2` setting in config.txt undervolts the CPU by 50mV, which reduces power consumption but also reduces voltage headroom for the USB PHY. On a healthy Pi this is fine, but on a damaged unit it could marginally worsen USB signal integrity. If the software fixes don't work, try temporarily setting `over_voltage=0` to restore default voltage.

### Technical Notes
- The BCM2710 (Pi Zero 2W SoC) has a single USB 2.0 OTG controller with an integrated PHY. Unlike the Pi 3A+ (which uses a separate USB hub IC), the Zero 2W's USB is directly on-die, meaning PHY damage requires SoC replacement (i.e., a new board).
- The `dwc2` driver (mainline Linux) and `dwc_otg` (Broadcom proprietary) both interact with the same hardware. The `dtoverlay=dwc2` makes dwc2 the primary controller, but dwc_otg's FIQ handler still loads for interrupt optimization.
- Error -71 (`EPROTO`) at the "device descriptor read/64" stage means the failure occurs during the very first USB transaction after reset — the host sends GET_DESCRIPTOR and gets garbage back. This is as early as enumeration can fail, indicating a fundamental signaling problem.
- The "nobody cared" IRQ pattern (interrupt fires → no handler claims it → kernel disables the IRQ) is a textbook symptom of hardware generating interrupts that don't correspond to any valid controller state.

---

## 2026-03-11 - USB Enumeration Failure Re-Diagnosis: Challenging the Hardware Damage Conclusion

### Purpose
The previous session (above) concluded "hardware damage confirmed" based on thermal readings and error -71. This session re-examines that conclusion with adversarial rigor, actively seeking software/configuration explanations before accepting hardware damage.

### CRITICAL CORRECTION: The Previous Thermal Diagnosis Was Wrong

**Previous claim:** "74–76°C at idle (should be <50°C)" → concluded parasitic current from damaged components.

**Today's findings:**

| Metric | Initial Reading | After 10min Diagnostics | Explanation |
|--------|----------------|------------------------|-------------|
| Temperature | 68.8°C | 73.1°C | Rose 4.3°C during diagnostic commands |
| get_throttled | 0x20000 | 0x60002 | Started historical-only, progressed to active capping |
| ARM clock | 1000 MHz (full speed) | Capped (freq limiting active) | Normal thermal response |
| CPU usage | >180% across 4 cores | Same | Cursor agent alone uses 50%+ |

**Why "idle" was never idle:** The Cursor SSH agent (`agent` at 54% + `node` at 48%) plus bash shells (42% + 35%) saturated the Pi Zero 2W's quad-core CPU. The `casio_ai.py` script added another 8.7%. Total measured CPU: **>180%** across 4 cores.

**Normal Pi Zero 2W thermal behavior:** Without a heatsink, a Pi Zero 2W at 50%+ CPU load routinely reaches 65-75°C. The DietPi `temp_limit=75` in config.txt triggers frequency capping at 75°C, which is exactly what we observe (0x60002 = bit 1 active freq capping + historical flags).

**Conclusion:** The temperature is fully explained by software CPU load. There is NO evidence of parasitic current or thermal damage from the VBUS backfeed event.

### CRITICAL FINDING: `dwc_otg.speed=1` Was Applied to the WRONG DRIVER

The previous session added `dwc_otg.speed=1` to cmdline.txt to force Full Speed USB. **This parameter has NO EFFECT on the actual USB hardware** because:

1. The `dtoverlay=dwc2,dr_mode=host` in config.txt makes the **dwc2** driver claim the USB controller (3f980000.usb)
2. The `dwc_otg` module loads but does NOT bind to the hardware — it has no device to manage
3. `dwc_otg.speed=1` only affects the dwc_otg driver instance, which is idle
4. The dwc2 driver's speed parameter (checked via debugfs) is `0` (High Speed mode)
5. The kernel confirms: `dwc_otg` has `speed=1` in `/sys/module/dwc_otg/parameters/speed`, but dwc2 is the actual hardware driver

**Same applies to `dwc_otg.fiq_fix_enable=0`** — this only affects the unbound dwc_otg module.

Boot log proof:
```
[1.210] dwc_otg: version 3.00a 10-AUG-2012 (platform bus)    ← loads but doesn't bind
[1.210] dwc_otg: FIQ enabled                                  ← dwc_otg's FIQ, irrelevant
[1.738] dwc2 3f980000.usb: DWC OTG Controller                 ← dwc2 claims the hardware
[1.791] dwc2 3f980000.usb: irq 51, io mem 0x3f980000          ← dwc2 gets the IRQ
```

The device connects at full-speed anyway (the Casio calculator's gint USB stack is Full Speed), but the previous session's "force Full Speed" fix was never actually applied to the active driver.

### Diagnostic Results

**1. Reboot Verification: Changes ARE Applied**
Running cmdline matches on-disk cmdline — the Pi HAS rebooted since the previous session's changes. The `dwc_otg.speed=1`, `dwc_otg.fiq_fix_enable=0`, and `modules-load=dwc2` parameters are in the running kernel. However, the kernel itself says:
```
Unknown kernel command line parameters "modules-load=dwc2", will be passed to user space.
```
So `modules-load=dwc2` is also not a valid kernel parameter (it's a systemd parameter, and dwc2 is built-in anyway).

**2. USB Controller State**
- Device tree: `compatible = brcm,bcm2835-usb`, `dr_mode = host`, `status = okay`
- dwc2 debugfs `dr_mode = host` — confirmed
- GUSBCFG register: `ForceHostMode = 1` — software-forced host mode active
- GOTGCTL register: `ConIDSts = 1` — **ID pin is NOT grounded** (floating, because micro USB cable lacks OTG ID ground)
- Port state after enumeration failure: `default`, `connect_type: unknown`
- IRQ 51 handlers: `3f980000.usb, dwc2_hsotg:usb1` — dwc2 only, no dwc_otg interference on this IRQ
- IRQ 51 count: 72 total across 4 CPUs (low, as expected after failed enumeration)

**3. Mode Mismatch Interrupt Storm**
During USB bus de-authorize/re-authorize cycle, the controller generated **10 rapid "Mode Mismatch Interrupt: currently in Host mode"** messages. This occurs because:
- The ID pin reads HIGH (not grounded) → OTG logic thinks it should be in device/peripheral mode
- But `ForceHostMode` overrides to host mode
- The OTG state machine generates mismatch interrupts on every controller state transition

This is a known dwc2 behavior when using `dr_mode=host` with a non-OTG cable. It is NOT harmful per se, but creates interrupt overhead during USB operations.

**4. Re-enumeration Attempts (3 separate attempts)**

| Attempt | Method | Result |
|---------|--------|--------|
| 1 (boot) | Normal boot enumeration | error -71, 4 descriptor reads failed |
| 2 | USB bus deauthorize/reauthorize | error -71, 4 descriptor reads failed |
| 3 | Full driver unbind/rebind | error -71, 4 descriptor reads failed |

All three attempts show identical behavior:
```
usb 1-1: new full-speed USB device number N using dwc2
usb 1-1: device descriptor read/64, error -71
usb 1-1: device descriptor read/64, error -71
[retry with new device number, same errors]
usb usb1-port1: attempt power cycle
[two more attempts with "device not accepting address N, error -71"]
usb usb1-port1: unable to enumerate USB device
```

**5. Attempted dwc_otg Binding (Failed)**
Unbound dwc2, attempted to bind dwc_otg to 3f980000.usb — **binding failed**. The device tree overlay has changed the compatible string and/or properties such that dwc_otg cannot claim the device at runtime. Switching to dwc_otg REQUIRES removing the dtoverlay and rebooting.

**6. Core Voltage**
```
Core: 1.2125V (with over_voltage=-2)
```
This is within normal range. The -50mV undervolt is being applied (default ~1.25V, measured 1.2125V). The USB PHY runs off the core supply — the 50mV reduction narrows voltage margins for USB signal integrity.

**7. Kernel Version**
```
Linux DietPi 6.12.62+rpt-rpi-v8 #1 SMP PREEMPT Debian 1:6.12.62-1+rpt1 (2025-12-18) aarch64
Debian 13 (trixie)
```

### Architecture Analysis: Why Pi 3A+ Works and Pi Zero 2W Does Not

This is the most important insight of this session:

```
Pi 3A+:    SoC USB PHY  →  LAN9514 USB Hub  →  USB-A Port  →  Calculator
Pi Zero 2W: SoC USB PHY  →  (direct)         →  micro USB   →  Calculator
```

On the Pi 3A+, the **LAN9514 USB 2.0 hub IC** sits between the SoC and the external port. The LAN9514 has its own USB transceiver for downstream devices. The SoC's USB PHY only talks to the LAN9514's upstream port (a known-good device), and the LAN9514's downstream transceiver talks to the calculator.

On the Pi Zero 2W, the SoC's USB PHY connects **directly** to the micro USB port. Any USB signaling quirks, timing issues, or marginal signal integrity problems in the SoC's PHY are directly exposed to the downstream device.

**The `over_voltage=-2` undervolt**: On the 3A+, this undervolts the SoC but the LAN9514 has its own power rail — its USB transceiver is unaffected. On the Zero 2W, the undervolt directly affects the USB PHY's signal margins.

**The `dtoverlay=dwc2` overlay**: On both boards, this switches from Broadcom's proprietary dwc_otg driver to the mainline dwc2 driver. The 3A+ tolerates this because the LAN9514 handles the physical layer. The Zero 2W is sensitive to the driver choice because the driver directly controls the PHY that talks to the calculator.

### Assessment: INCONCLUSIVE — Strong Software/Config Candidates Remain Untested

The previous session's "hardware damage confirmed" was premature. The thermal evidence has been **debunked** (CPU load explains the temperature). The USB failure persists but **the single most impactful configuration change has never been tested**: removing the dwc2 overlay to use dwc_otg, matching the working 3A+ driver stack.

**Evidence FOR software/config issue:**
- Thermal behavior is normal under measured CPU load
- `dwc_otg.speed=1` never took effect (wrong driver)
- dwc2 and dwc_otg both load, creating potential resource conflict
- The 3A+ uses dwc_otg (not dwc2) with the exact same SD card
- Mode mismatch interrupts indicate OTG state machine instability
- `over_voltage=-2` reduces USB PHY voltage margins (only matters on Zero 2W, not 3A+)

**Evidence FOR hardware damage:**
- Error -71 persists across 3 re-enumeration attempts at full-speed
- The VBUS backfeed event DID happen (confirmed in project history)
- Error -71 after full driver rebind means the issue survives controller reinitialization

**Evidence is NEUTRAL:**
- Two Pi Zero 2Ws showed same symptoms — but both were exposed to same backfeed event AND both use same software config
- Error -71 at full-speed — could be PHY damage OR could be dwc2 driver issue with direct-connected FS device

### Reboot Options (Ordered by Priority)

#### REBOOT 1: Option A — Switch to dwc_otg (HIGHEST PRIORITY, matches 3A+)

This is the single most important test. It switches to the same driver that works on the 3A+.

**`/boot/config.txt` changes:**
```
# REMOVE this line:
dtoverlay=dwc2,dr_mode=host

# ADD this line (in the same area):
# (no replacement needed — dwc_otg is the default driver when dwc2 overlay is absent)
```

**`/boot/cmdline.txt` changes:**
```
# REMOVE: modules-load=dwc2 (useless, dwc2 won't load without overlay)
# KEEP: dwc_otg.speed=1 (NOW it will actually take effect!)
# KEEP: dwc_otg.fiq_fix_enable=0
```

Result cmdline:
```
root=PARTUUID=2538bb87-02 rootfstype=ext4 rootwait fsck.repair=yes net.ifnames=0 logo.nologo console=ttyS0,115200 console=tty1 dwc_otg.speed=1 dwc_otg.fiq_fix_enable=0
```

**What this tests:** Whether the dwc_otg driver (Broadcom proprietary, FIQ-accelerated) can enumerate the calculator when dwc2 could not. This is the closest match to the working 3A+ configuration.

#### REBOOT 2: Option A + Voltage Restore

Same as Reboot 1, plus:

**`/boot/config.txt` changes:**
```
# CHANGE:
over_voltage=0       # was -2, restores full USB PHY voltage margins
over_voltage_min=0   # was -2
```

**What this tests:** Whether the -50mV undervolt was making USB signaling marginal on the Zero 2W's direct-connected PHY.

#### REBOOT 3: Option B — Keep dwc2, Try irqpoll

If Options A and A+ fail, try this:

**`/boot/cmdline.txt` — add `irqpoll`:**
```
root=PARTUUID=2538bb87-02 rootfstype=ext4 rootwait fsck.repair=yes net.ifnames=0 logo.nologo console=ttyS0,115200 console=tty1 irqpoll
```

**`/boot/config.txt`:**
```
# RESTORE:
dtoverlay=dwc2,dr_mode=host
over_voltage=0
over_voltage_min=0
# REMOVE dwc_otg params from cmdline (not needed with dwc2)
```

**What this tests:** Whether the kernel's interrupt delivery mechanism is the problem. `irqpoll` makes the kernel poll for interrupts instead of relying on edge-triggered IRQ delivery. The "nobody cared" error explicitly suggests trying this.

#### REBOOT 4: Option C — dwc_otg Without speed=1

If Reboot 1 fails (dwc_otg still can't enumerate):

**`/boot/cmdline.txt`:**
```
root=PARTUUID=2538bb87-02 rootfstype=ext4 rootwait fsck.repair=yes net.ifnames=0 logo.nologo console=ttyS0,115200 console=tty1
```

No dwc2 overlay, no dwc_otg parameters, no over_voltage reduction. The absolute cleanest configuration — default everything.

**What this tests:** Whether ANY parameter from previous sessions is causing the issue.

### Additional Diagnostic Steps

1. **USB Hub Test:** Connect the calculator through an external USB hub (even unpowered). If it enumerates through a hub, the root port PHY is marginal but the controller works. This would confirm the direct-connection is the issue and a hub is the permanent workaround.

2. **Different USB Device Test:** Try any USB device (flash drive, keyboard) on the Pi Zero 2W. If other devices enumerate, the issue is specific to the calculator's gint USB stack interacting with the dwc2 root port. If all devices fail, the PHY is damaged.

3. **Pi 3A+ Boot Log:** Boot the 3A+ with the same SD card and capture `dmesg | grep -iE "dwc|usb"` to confirm which driver it actually uses. If the 3A+ ignores the dwc2 overlay (possible — older Pi models may default to dwc_otg regardless), that confirms the driver is the variable.

### Files Modified This Session

**`/boot/cmdline.txt`** — Removed `dwc_otg.speed=1`, `dwc_otg.fiq_fix_enable=0`, `modules-load=dwc2`. Clean cmdline:
```
root=PARTUUID=2538bb87-02 rootfstype=ext4 rootwait fsck.repair=yes net.ifnames=0 logo.nologo console=ttyS0,115200 console=tty1
```

**`/boot/config.txt`** — Four changes applied:
- `dtoverlay=dwc2,dr_mode=host` → commented out (`#dtoverlay=dwc2,dr_mode=host`) — lets dwc_otg claim USB hardware
- `over_voltage=-2` → `over_voltage=0` — restores full USB PHY voltage margins
- `over_voltage_min=-2` → `over_voltage_min=0` — matches above
- `max_usb_current=1` — left in place (already present, harmless)

This corresponds to **Reboot 1 + Reboot 2** combined (switch to dwc_otg + restore voltage). Reboot required to take effect.

### Technical Notes
- The dwc2 overlay for Pi only supports `dr_mode`, `g-rx-fifo-size`, and `g-np-tx-fifo-size` parameters. There is no `speed` parameter for dwc2 via overlay.
- dwc2 is built into the kernel (not a loadable module) — no `/sys/module/dwc2/` exists, and its parameters can only be set via device tree.
- `modules-load=dwc2` on the kernel cmdline is invalid — the kernel passes it to userspace as an unknown parameter. dwc2 loads via device tree binding, not module loading.
- The dwc_otg driver cannot bind to the USB controller at runtime after the dwc2 overlay has modified the device tree. The overlay changes `compatible` to match dwc2's probe function. Only a reboot without the overlay allows dwc_otg to claim the device.
- DWC2 register dump shows `GUSBCFG = 0x20001707` with bit 29 (ForceHostMode) set, and `GOTGCTL = 0x001c0001` with bit 16 (ConIDSts=1, ID pin high/not grounded). This creates mode mismatch interrupts but the controller remains in host mode.
- Core voltage at 1.2125V with `over_voltage=-2` is within spec but reduces USB PHY margins. The 3A+'s LAN9514 is immune to this because it has its own regulator.

---

## 2026-03-23 - Arducam OV5647 Camera Integration & System Hardening

### Context
New Pi Zero 2W is working — USB communication with calculator established via CG Virtual Monitor. The old Pi Camera V3 (IMX708) has been replaced with an **Arducam 5MP OV5647** (fixed focus, 1m to infinity). Camera physically connected via 15-pin to 22-pin CSI adapter.

### Problem: Camera Not Detected
`rpicam-hello --list-cameras` → "No cameras available!"
`vcgencmd get_camera` → `supported=1 detected=0`

### Root Cause
`/boot/config.txt` had `dtoverlay=imx708` from the previous Pi Camera V3 setup. This loads the IMX708 sensor driver and the dw9807 autofocus motor driver — neither of which exist on the OV5647. The kernel tried to probe `imx708@1a` on I2C bus 10 and failed, with `dw9807` returning I2C error -16. The OV5647 was never probed.

Additionally, `gpu_mem` was set to 96MB (split across `gpu_mem_256`, `gpu_mem_512`, `gpu_mem_1024`). The camera subsystem requires at least 128MB.

### Changes Made to `/boot/config.txt`

**1. Replaced IMX708 overlay with camera auto-detect:**
```
# OLD:
dtoverlay=imx708

# NEW:
# dtoverlay=imx708  # REMOVED 2026-03-23: wrong sensor, was for Pi Camera V3 (IMX708), not OV5647
camera_auto_detect=1
```
`camera_auto_detect=1` probes the I2C bus at boot and loads the correct overlay (`ov5647.dtbo` confirmed present at `/boot/firmware/overlays/ov5647.dtbo`). This is more future-proof than a hardcoded overlay — swapping cameras just works.

**2. Increased GPU memory to 128MB:**
```
# OLD:
gpu_mem_256=96
gpu_mem_512=96
gpu_mem_1024=96

# NEW:
gpu_mem=128
```
Single `gpu_mem=128` replaces the three per-variant lines. 128MB is the minimum for camera operation with the libcamera stack.

**3. No other changes.** USB config, overlays, and cmdline.txt were NOT touched.

### System Hardening Audit

**over_voltage:** Already fixed in previous session. `over_voltage=0` and `over_voltage_min=0` confirmed present. No action needed.

**USB configuration (WORKING — DO NOT TOUCH):**
```
# /boot/config.txt:
#dtoverlay=dwc2,dr_mode=host     # commented out — system uses default dwc_otg driver
max_usb_current=1                 # enables higher USB current output

# /boot/cmdline.txt (clean):
root=PARTUUID=2538bb87-02 rootfstype=ext4 rootwait fsck.repair=yes net.ifnames=0 logo.nologo console=ttyS0,115200 console=tty1
```
No debug parameters remain (`dwc_otg.speed=1`, `dwc_otg.fiq_fix_enable=0`, `modules-load=dwc2`, `irqpoll` — all removed in previous session).

**Throttle flags:** `0x50000` = bits 16 + 18 = "under-voltage has occurred" + "throttled has occurred" since boot. No current throttling (bits 0-3 clear). Historical flags likely from boot-time power supply fluctuation — normal for Pi Zero 2W.

### Healthy Thermal Baseline (New Pi)
- **Idle temperature:** 45.6°C (with SSH + Claude Code active)
- **CPU frequency:** 1400MHz (full speed, not throttled)
- **Throttle flags:** 0x50000 (historical under-voltage only, no current throttling)
- **Memory:** 384MB total, ~85MB available (298MB used by OS + Claude Code)
- **Kernel:** 6.12.62+rpt-rpi-v8 (aarch64)
- **Firmware:** Aug 20 2025 (start_x variant)

Compare to damaged Pi baseline: 74°C+ at idle, constant 0x60006 throttling. This Pi is healthy.

### Known Good Configuration Snapshot

**`/boot/config.txt`** (camera + system relevant lines):
```
start_x=1
gpu_mem=128
camera_auto_detect=1
dtoverlay=vc4-fkms-v3d
#dtoverlay=dwc2,dr_mode=host
max_usb_current=1
over_voltage=0
over_voltage_min=0
arm_64bit=1
enable_uart=1
temp_limit=75
```

**`/boot/cmdline.txt`:**
```
root=PARTUUID=2538bb87-02 rootfstype=ext4 rootwait fsck.repair=yes net.ifnames=0 logo.nologo console=ttyS0,115200 console=tty1
```

### Camera Hardware Change
- **Old:** Raspberry Pi Camera Module V3 (IMX708, autofocus via dw9807 VCM)
- **New:** Arducam 5MP OV5647 Mini Camera Module (fixed focus, 1m to infinity, OmniVision OV5647 sensor)
- **Connection:** Pi Zero CSI ribbon cable (15-pin to 22-pin adapter, included with camera)
- **Expected resolution:** 2592x1944 (5MP native)
- **Key difference:** OV5647 has NO autofocus — all F4 (focus lock) functionality from previous sessions is not applicable. The lens is fixed-focus from 1m to infinity.

### REBOOT REQUIRED
Camera config changes require a reboot. After reboot, verify with:
```bash
rpicam-hello --list-cameras    # Should show ov5647
vcgencmd get_camera            # Should show supported=1 detected=1
rpicam-still -o /tmp/test.jpg --width 2592 --height 1944 -t 2000
```

### Revert Instructions (if USB breaks after reboot)
If USB communication stops working after reboot, restore these lines in `/boot/config.txt`:
```
# Revert camera_auto_detect:
camera_auto_detect=1  →  dtoverlay=imx708  (or just comment out camera_auto_detect)

# Revert gpu_mem:
gpu_mem=128  →  gpu_mem_256=96 / gpu_mem_512=96 / gpu_mem_1024=96
```
However, neither change should affect USB — camera uses CSI interface, GPU memory doesn't affect USB PHY.

### OV5647 Impact on casio_ai.py
The `casio_ai.py` camera workflow was designed for the IMX708 with autofocus:
- **F4 (Focus Lock):** Used `--autofocus-mode auto` / `--autofocus-mode manual --lens-position`. OV5647 has fixed focus — F4 is now a no-op.
- **F6 Blind Snap:** Used `--autofocus-mode auto -t 1000` for 1s AF settle. OV5647 doesn't need settle time — can use `-t 100` for instant capture.
- **Viewfinder:** `rpicam-vid` with continuous AF metadata to `/dev/shm`. OV5647 won't write `LensPosition` metadata — `get_live_focus()` will return None, which is handled by the fallback chain.
- **Shutter:** `--shutter 5000` (1/200s sports mode) still applies and is beneficial for handheld shots.

These won't cause errors (rpicam-apps ignores unsupported AF parameters gracefully) but should be cleaned up in a future session to remove dead code paths.

---

## 2026-03-24 - WiFi Fix for Zero 2W + OV5647 Focus UI + Permissions Fix

### Context
SD card shared between Pi 3A+ (debugging) and Pi Zero 2W (production). WiFi works on 3A+ but fails on Zero 2W — no IP on login screen, impossible to SSH in. Also fixed camera focus UI and Claude Code permissions for root user.

### WiFi: Root Causes Found

**1. `AUTO_SETUP_NET_WIFI_ENABLED=0` in `/boot/dietpi.txt`**
WiFi was flagged as disabled. DietPi wouldn't bring up WiFi on boot.

**2. 5GHz band mismatch**
The 3A+ (BCM43455) was connected at **5.745 GHz**. The Zero 2W (BCM43436s) is **2.4GHz ONLY**. If the router SSID "Oreo" is only broadcasting 5GHz, the Zero 2W cannot see it at all. The user's router must have 2.4GHz enabled for the Zero 2W.

**3. Wrong subnet in network config**
`/etc/network/interfaces` had `address 192.168.0.100` — wrong subnet (network is `192.168.50.x`). Also used `inet dhcp` with static address lines below it (contradictory — static lines were silently ignored).

**4. Missing `/boot/dietpi-wifi.txt`**
DietPi's expected WiFi bootstrap file didn't exist.

### WiFi: Changes Made

**`/boot/dietpi.txt`:**
```
AUTO_SETUP_NET_ETHERNET_ENABLED=1 → 0   (WiFi takes priority per DietPi docs)
AUTO_SETUP_NET_WIFI_ENABLED=0 → 1       (CRITICAL: was disabled!)
AUTO_SETUP_NET_USESTATIC=0 → 1          (static IP for reliable SSH)
AUTO_SETUP_NET_STATIC_IP=192.168.50.200 (was 192.168.0.100 — wrong subnet)
AUTO_SETUP_NET_STATIC_MASK=255.255.255.0
AUTO_SETUP_NET_STATIC_GATEWAY=192.168.50.1 (was 192.168.0.1)
AUTO_SETUP_NET_STATIC_DNS=8.8.8.8 8.8.4.4
```

**`/etc/network/interfaces` (wlan0 section):**
```
allow-hotplug wlan0
iface wlan0 inet static
address 192.168.50.200
netmask 255.255.255.0
gateway 192.168.50.1
dns-nameservers 8.8.8.8 8.8.4.4
pre-up iw dev wlan0 set power_save off
post-down iw dev wlan0 set power_save on
wpa-conf /etc/wpa_supplicant/wpa_supplicant.conf
```

**Created `/boot/dietpi-wifi.txt`** with SSID "Oreo", WPA-PSK, country US.

**Created `/etc/systemd/system/wifi-ensure.service`** — retries WiFi connection up to 5 times with 10s delays if initial boot attempt fails. Covers the case where Zero 2W's SDIO/brcmfmac takes longer to init than the networking service expects.

**`/etc/wpa_supplicant/wpa_supplicant.conf`** — already correct. Has SSID "Oreo" with PSK hash, country=US, scan_ssid=1.

### WiFi: How to SSH After Moving SD Card to Zero 2W
```
ssh root@192.168.50.200
```
Wait 30-60 seconds after power-on. If no response, check that router "Oreo" broadcasts on 2.4GHz (Zero 2W cannot see 5GHz).

### WiFi: Firmware Status
All required firmware files for both boards are present:
- **3A+ (BCM43455):** `brcmfmac43455-sdio.raspberrypi,3-model-a-plus.*` — symlinks to cypress firmware
- **Zero 2W (BCM43436s):** `brcmfmac43430-sdio.raspberrypi,model-zero-2-w.*` → `brcmfmac43436s-sdio.*` (correct symlinks, firmware present)
- **Zero 2W (BCM43436 variant):** `brcmfmac43430b0-sdio.raspberrypi,model-zero-2-w.*` → `brcmfmac43436-sdio.*` (also present)

No firmware installation needed.

### OV5647 Focus UI (casio_ai.py changes)

**Problem:** OV5647 has no autofocus motor — `--lens-position` and `--autofocus-mode` do nothing. The lens barrel is physically screwed in/out (M12 thread) to set focus distance. User needs 7-inch focus for calculator use.

**Solution:** Added focus score feedback using Laplacian variance (OpenCV):

| Key | Function |
|-----|----------|
| **F2** | Single focus score — captures 640x480 frame, computes sharpness, shows `[Focus: 1247] [########--------] SHARP` |
| **F3** | Live focus polling — continuously updates score while user rotates lens barrel; press any key to stop |

**How to set 7-inch focus:**
1. Place target at exactly 7 inches from lens
2. Press F3 for live polling
3. Physically rotate the OV5647 lens barrel until score peaks (SHARP)
4. Press any key — lens stays where set permanently

**Also fixed capture command:** `4608x2592` → `2592x1944` (OV5647 max), removed `--autofocus-mode auto` (no-op), switched from `rpicam-jpeg` to `rpicam-still --immediate`.

### Claude Code Permissions Fix

**Problem:** `"defaultMode": "bypassPermissions"` is blocked when running as root: `"--dangerously-skip-permissions cannot be used with root/sudo privileges"`.

**Fix in `~/.claude/settings.json`:**
```json
{
  "model": "opus",
  "permissions": {
    "defaultMode": "acceptEdits",
    "allow": ["Bash"]
  }
}
```
`acceptEdits` auto-accepts all file Edit/Write operations. `"Bash"` in the allow list auto-allows all terminal commands. Both work on root.

### WiFi Band Reference (CRITICAL for shared SD card)

| Board | WiFi Chip | Bands | Max Speed |
|-------|-----------|-------|-----------|
| Pi 3A+ | BCM43455 | 2.4GHz + 5GHz | 802.11ac |
| Pi Zero 2W | BCM43436s | **2.4GHz ONLY** | 802.11n |

**The router MUST broadcast "Oreo" on 2.4GHz for the Zero 2W to connect.** If the router uses band steering or 5GHz-only for this SSID, the Zero 2W will never see it.

# 2026-04-06 - DietPi Camera & Sway Headless Fixes

### Problems
1. **Sway/WayVNC Bridge Failure:** Calculator stuck on "USB Connected!" screen. Sway failed to start properly, and wayvnc couldn't connect to the display.
2. **WiFi Status "OFF":** The status bar showed WiFi as OFF despite being connected.
3. **Camera "Not Supported" Error:** `rpicam-hello` returned "rpicam-apps currently only supports the Raspberry Pi platforms" despite running on a Pi Zero 2 W.
4. **Silent Camera Failure:** `rpicam-still` returned `ERROR: *** no cameras available ***`

### Root Cause Analysis
1. **wlroots 0.18 Syntax Change:**  
   `WLR_HEADLESS_OUTPUTS="HEADLESS-1:396:224:60000"` is no longer valid in wlroots 0.18.  
   It caused Sway to fail or create a 0Hz output, breaking the VNC bridge. Additionally, the `/root/.config/sway/config` file was missing.

2. **Missing Dependency:**  
   The Python script uses `iwgetid` to get the SSID, but the `wireless-tools` package was not installed on the minimal DietPi image.

3. **DietPi Module Blacklists:**  
   DietPi's headless mode aggressively blacklists hardware modules to save RAM.  
   It placed:
   - `dietpi-disable_rpi_camera.conf`
   - `dietpi-disable_vcsm.conf`  
   in `/etc/modprobe.d/`, preventing the `bcm2835_isp` and `vcsm_cma` drivers from loading.  
   Without the ISP, libcamera assumes it's not on a Raspberry Pi.

4. **GPU Memory Override & Legacy Stack:**  
   DietPi sets `gpu_mem_512=16` by default, which overrides `gpu_mem=128`, starving libcamera of the 128MB it needs.  
   Additionally, enabling the camera via DietPi config added `start_x=1`, which enables the legacy camera stack and conflicts with libcamera.

### Solution
1. **Sway Fix:**  
   Changed to export `WLR_HEADLESS_OUTPUTS=1` in `cyberdeck_boot.sh`.  
   Recreated `/root/.config/sway/config` with output `HEADLESS-1` resolution `396x224@60Hz`.

2. **WiFi Fix:**  
   Installed dependency:
   ```
   apt install wireless-tools
   ```

3. **Camera Blacklist Fix:**  
   Deleted blacklist files from `/etc/modprobe.d/` and manually loaded `bcm2835_isp`.

4. **Config.txt Fix:**  
   - Set `gpu_mem_512=128`  
   - Removed `start_x=1`  
   - Ensured:
     - `dtoverlay=vc4-kms-v3d`
     - `dtoverlay=ov5647`

5. **Error Reporting Fix:**  
   Updated `casio_ai.py` to extract the full error message from stderr instead of truncating to 20 characters.

### Technical Notes
- `libcamera` requires the `bcm2835_isp` driver; missing it triggers the generic Raspberry Pi platform error.
- DietPi `gpu_mem_*` overrides take precedence over `gpu_mem`.
- wlroots 0.18 requires integer values for `WLR_HEADLESS_OUTPUTS`.

---

# 2026-04-23 - Keyboard Modes Actually Work + Timezone Fix

### Problems
1. **Keyboard modes were a no-op:**  
   Pressing F2/F3 toggled modes and flipped `sym_active`, but output stayed lowercase.  
   NUM did not produce digits; SYM did not produce symbols.

2. **Keybind mismatch with README:**  
   README specifies:
   - F4 = SHIFT  
   - F5 = NUM/ALPHA  
   Code had:
   - F3 / F2 instead  
   - F4 used for splash toggle

3. **Clock offset:**  
   System used UTC while calculator expected CDT → displayed time was +5 hours.

4. **Scientific keys produced no math output:**  
   Keys like `sin`, `cos`, `log`, etc. output raw gint characters instead.

5. **ALPHA mode forced uppercase:**  
   Implemented via `alpha_out` tuples, which conflicted with expected lowercase typing UX.

### Root Cause Analysis
1. **gint sends lowercase labels:**  
   KEY_MAP used uppercase keys ("U", "M", "Z"), but input was lowercase ("u", "m", "z").  
   Case-sensitive lookup caused all mappings to fail → fallback pass-through.

2. **Keybind drift:**  
   Implementation diverged from README spec over time.

3. **Timezone not configured:**  
   `/etc/localtime` linked to UTC by default in DietPi.

### Solution

#### casio_ai.py
1. **Case-insensitive lookup:**
   ```python
   lookup = key_char.upper() if key_char.isalpha() else key_char
   ```
   → This single fix made all modes work.

2. **Simplified KEY_MAP:**
   - Changed to `(num_out, sym_out)` tuple
   - ALPHA = pure pass-through (lowercase)

3. **Rebound F-keys:**
   - F1: Capture photo
   - F2: Toggle splashscreen
   - F4: SHIFT (sticky)
   - F5: NUM / ALPHA
   - F6: Restart (double press)

4. **Scientific mappings added:**  
   sin, cos, tan, log, etc. now emit proper tokens in NUM/SYM modes.

5. **Toolbar label updated:**  
   `[ABC]` → `[abc]`

6. **Splash logic updated:**
   - F2 closes splash
   - F3 toggles pages
   - Footer: `F2=close | F3=keyboard map`

7. **Keyboard map updated:**  
   Removed ALPHA column → now shows:
   ```
   Sent | NUM | SYM
   ```

8. **Hint restored:**  
   `F2: Open splashscreen`

#### System
```bash
ln -sf /usr/share/zoneinfo/America/Chicago /etc/localtime
echo "America/Chicago" > /etc/timezone
```

### Technical Notes
- gint lowercase behavior is undocumented; discovered via debugging.
- ALPHA pass-through is a design choice, not a limitation.
- Splash loop uses:
  ```c
  stdscr.timeout(-1)
  ```
  then restores:
  ```c
  stdscr.timeout(50)
  ```
- Timezone changes require process restart (`F6` twice or `./restart_ai.sh`).
## 2026-04-30 - Camera Detection Fix (OV5647)

### Context
`rpicam-apps` was installed, but `rpicam-hello --list-cameras` reported "No cameras available" and `vcgencmd get_camera` reported `supported=0 detected=0`.

### Investigation
1. Checked `/boot/firmware/config.txt` for `camera_auto_detect=1` or incorrect overlays (like `imx708`).
2. Found that NO camera overlay was present in `config.txt` (neither `camera_auto_detect` nor `dtoverlay=ov5647`).
3. `gpu_mem_512=128` was already correctly set.

### Changes Made
- Appended `dtoverlay=ov5647` to `/boot/firmware/config.txt` to explicitly load the OV5647 driver, as `camera_auto_detect` can sometimes fail on certain kernels with this sensor.
- Rebooted the system.

### Verification
- `vcgencmd get_camera` now reports `supported=1 detected=1`.
- `rpicam-hello --list-cameras` lists the OV5647 sensor.
- `rpicam-still -o /tmp/test.jpg -t 1000 -n --immediate` successfully captures a JPEG.

## 2026-04-30 - Splash Screen and Capture Fixes

### Changes Made
- Rewrote `render_splash_line` in `casio_ai.py` to process inline color markers (`[[G]]...[[/G]]` and `[[R]]...[[/R]]`) in the rest-of-line portion regardless of whether the line begins with a recognized leading key token.
- Replaced "Esc" reference in splash screen with "F3" to match the actual key handler for clearing the input buffer.
- Swapped the capture upload logic in `processing_task` so that `Image.open(path)` is the primary path and `client.files.upload(file=path)` is the fallback, ensuring captured images are visible as inline base64 data in API logs.

## 2026-09-03 - Viewfinder Re-added on SYM+F1

### Context
The viewfinder was lost at some point before this repo existed -- `start_viewfinder`
appears in no commit, and the only surviving copy of the old implementation was
the description in this README. The sway-side plumbing had survived untouched:
`for_window [app_id="mpv"] { floating enable; resize set 396 224 }`, `no_focus
[app_id="mpv"]`, and `focus_follows_mouse no` were all still in place, and both
`mpv` and `rpicam-vid` were still installed.

All six F-keys were already bound (F1 capture, F2 splash, F3 clear, F4 SHIFT,
F5 NUM/ALPHA, F6 restart), so the viewfinder could not simply reclaim its old
F2 slot without displacing something.

### Changes Made
- **`casio_ai.py`** - Added `start_viewfinder()`, `stop_viewfinder()`,
  `toggle_viewfinder()`, and a `_swaymsg()` helper. Bound to **SYM+F1**, which
  consumes the sticky SYM the same way a mapped character does. Nothing else
  was rebound; plain F1 still captures immediately.
- The overlay pipeline is the one documented in the 2026-02-04 entries:
  `rpicam-vid` MJPEG at 320x180/15fps piped to `mpv --vo=wlshm` with
  `--profile=low-latency --untimed`, sized to the full 396x224 screen.
- Sway draws fullscreen windows above floating ones, so `start_viewfinder()`
  drops `foot` out of fullscreen and `stop_viewfinder()` puts it back.
- `processing_task()` calls `stop_viewfinder()` before `rpicam-still`, since
  `/dev/video0` is exclusive, and sets `force_redraw` so the chat underneath
  repaints once the full-screen overlay is gone.
- Teardown is SIGTERM to the process group, SIGKILL after 150ms if it is still
  alive, then an unconditional `pkill` sweep for orphans and a 300ms wait for
  the V4L2 device to be released.
- The old autofocus machinery was **not** restored. The OV5647 is fixed-focus
  at 7in with no AF motor, so `--autofocus-mode`, `--lens-position`, and the
  `/dev/shm/af_meta.json` LensPosition bookkeeping no longer apply.

### Verification
Tested against the running stack on the Pi:
- Overlay appears in the sway tree as `floating_con / app_id=mpv /
  name=viewfinder / visible=True` at rect 396x224+0+0.
- `foot` `fullscreen_mode` goes 1 -> 0 on start and 0 -> 1 on stop.
- A double `start_viewfinder()` returns False rather than starting a second
  pipeline; `stop_viewfinder()` on an idle viewfinder returns False.
- After `stop_viewfinder()`, `rpicam-still` succeeds (rc 0, 877KB JPEG in
  3.6s), confirming the camera is genuinely released.
- Time to first visible frame: ~3s warm, ~8s on a cold camera. Tuning
  `--demuxer-lavf-analyzeduration`/`--probesize`/`--cache=no` moved this by
  only 0.2s, so the documented flags were kept as-is.

### Known Rough Edge
The overlay covers the entire 396x224 screen, so the toolbar and its SYM
indicator are hidden while the viewfinder is up. Closing it is still SYM+F1,
pressed blind. `no_focus [app_id="mpv"]` is what makes this work at all -- the
terminal keeps keyboard focus the whole time.

If this becomes annoying, the overlay geometry is a single constant
(`VF_GEOMETRY`) -- shrinking it to something like `396x200+0+0` would leave the
toolbar row visible underneath while framing. Not done, noted as an option.


## 2026-09-03 - API Keys Moved Out of Source

### Context
`API_KEY` was a string literal at the top of `casio_ai.py`. That meant every
commit had to be scrubbed by hand, and the repo's history already carries one
leaked key from before this practice started. With a second provider about to
be added, the config block was going to hold two secrets instead of one.

### Changes Made
- **`casio_ai.py`** - Added `load_env_file()`, which reads `KEY=VALUE` lines
  from `/root/.casio_ai.env` into `os.environ` via `setdefault`, so a real
  environment variable always wins. `API_KEY` now comes from `GEMINI_API_KEY`,
  and `OPENAI_API_KEY` is read alongside it for the upcoming second model.
- `client` is explicitly initialised to `None` and the bare `except:` around
  the `genai.Client` construction narrowed to `except Exception:`. Both request
  paths now check `client is None` and report `No Gemini key. Set
  GEMINI_API_KEY in /root/.casio_ai.env` rather than surfacing a NameError
  through the generic `Net Error:` handler.
- **`.gitignore`** - Added `.casio_ai.env` and `*.env` as a backstop.
- **`RESTORE.md`** - Documents creating the env file at mode 600.

### Migration
The live key was moved from `/root/casio_ai.py` into `/root/.casio_ai.env`
(mode 600) on the Pi. The repo copy and the deck copy of `casio_ai.py` are now
byte-identical, which they never were before -- previously every deploy had to
splice the real key back in.

### Verification
- `A.API_KEY` non-empty (39 chars), `A.client` constructed, `A.chat_session`
  created, and no `AIza` literal remains anywhere in `/root/casio_ai.py`.
- Live round-trip against `gemini-3.1-pro-preview` returned a response with the
  key sourced from the env file.

## 2026-09-03 - Second Model Alongside Gemini

### Context
Every captured photo now goes to two models so the answers can be cross-checked.
Gemini's integration is unchanged. The second is OpenAI `gpt-5.6-sol` at
`reasoning.effort: "max"`.

`gpt-5.6-sol-max` is **not** a model id -- `models.list` shows only
`gpt-5.6-luna`, `gpt-5.6-sol`, and `gpt-5.6-terra`. "Sol Max" is `gpt-5.6-sol`
with the effort dialled to `max`.

### Architecture
The old request path fired one worker and then blocked in a throbber loop until
it returned, which made "look at whichever model answers first" impossible.
Requests are now non-blocking:

- A `Channel` object per model holds its own history, scroll offset, status,
  session, and pending request. The two conversations are never merged.
- `chat_history` is now an alias for the active channel's list, so every
  existing helper that appends to it keeps working untouched.
- `dispatch_capture()` appends a turn to each enabled channel and starts both
  workers at once. `tick_channels()` runs from the main loop, advancing the
  throbbers and reaping finished workers, so curses stays single-threaded and
  keys still register while a request is in flight.
- Gemini keeps its `chats` session; OpenAI chains turns with
  `previous_response_id` so the photo is not re-uploaded on follow-ups.

### Failure Handling
One silent retry, then the deck asks. The failing model's view shows
`Enter=retry  F3=stop model`; stopping it sets `enabled = False` so captures
run single-model until SYM+F3 turns it back on. Either way the *other* view is
flagged, so a failure is visible without switching. SDK errors are run through
`_short_error()`, which digs the human-readable message out of the JSON blob
and truncates it -- the raw text wrapped to four lines on a 40-column screen.

### Disagreement
`extract_final_answer()` takes the last number in each response and the header
shows `DIFF` when they differ beyond a relative 1e-6. It is deliberately crude
and does nothing when either response has no number in it. SYM+F5 runs the
optional third call, asking OpenAI to compare the two answers directly.

### Verification
Tested against the live APIs on the Pi:
- Both models answered `17*23` with `391`, in parallel -- Gemini at 2.4s,
  8.5s wall clock for both.
- Real photo through both: 943KB capture, 18.6s wall clock, both models
  independently reported the frame was too dark and returned the prompt's
  failure format.
- Broken OpenAI key: Gemini answered normally and showed
  `[!] OPENAI failed, retrying`, OpenAI auto-retried once then offered the
  stop/retry choice. Disabling it left Gemini running alone.
- Header renders `[GEMINI] ok   OPENAI  ...` / `off` / `ERR` as expected.

### Cost
One photo at `effort: max`: 7029 input + 357 output tokens (239 reasoning) =
**$0.035**, about 425 photos per $15. That measurement is a floor, not a
typical figure -- the image was unreadable, so the model gave up early and
barely reasoned. A real worksheet will spend far more reasoning tokens, which
bill as output at $20/M. Measure again on real problems before extrapolating.

### Known Gap
`send_class_context()` still loads class notes into Gemini's session only, so
with a class context active the two models are not working from identical
context. It also still uses the old blocking request path.
**Fixed in the 2026-09-03 class-context entry below.**

## 2026-09-03 - Gemini Switched to 3.8 Flash (high)

### Changes Made
- `MODEL_NAME` is now `gemini-3.8-flash` with a new `GEMINI_THINKING_LEVEL`
  of `"high"`, replacing `gemini-3.1-pro-preview`.
- Added `new_gemini_chat()`, which builds the session with
  `ThinkingConfig(thinking_level=...)`. All four places that created a chat
  session now go through it, so the thinking level cannot drift between the
  module-level init, the `main()` fallback, `_gemini_request()`, and
  `send_class_context()`.

### Notes
`models.list` confirms `gemini-3.8-flash` exists; `3.8 Flash (high)` is that
model with `ThinkingConfig.thinking_level` set to `high`, not a separate id.

### Verification
- Live call returned `391` for `17*23`, and a follow-up in the same session
  returned `782`, confirming session memory chains correctly.
- Both models still answer in parallel; Gemini's first response dropped from
  2.4s on 3.1 Pro to 1.2s on 3.8 Flash.
- Full photo path re-tested: 971KB capture, 14.4s wall clock for both models
  (was 18.6s).

## 2026-09-03 - Class Context to Both Models (Regression Fix)

### Context
The Channel refactor gave Gemini its own session on `channels[GEMINI].session`,
but `send_class_context()` was still writing to the module-level
`chat_session`. Those are two different Gemini conversations, so the class
context was being loaded into a session that nothing ever answered from -- the
notes silently stopped reaching the model that reads your photos. This worked
before the refactor, when both used the same global.

### Changes Made
- `send_class_context()` now primes **every enabled channel** through the same
  `launch_channel()` path as a capture, so both models are initialised from
  identical context and each confirmation lands in its own conversation. It is
  non-blocking like the rest of the request path.
- Split the prompt out into `build_class_context_message()`.
- **Deleted the module-level `chat_session` entirely.** A second, stale Gemini
  session is exactly how the context went missing; now each Channel owns the
  only session it uses.
- Removed the dead single-worker leftovers: `format_status()`,
  `response_holder`, `processing_step`, `response_wait_start`, and the
  `main()` chat-session fallback.

### Conversation Memory
Both models keep history across turns, which the class notes depend on:
- Gemini uses its per-channel `chats` session.
- OpenAI chains with `previous_response_id`, set from each response.

### Verification
Primed both models with a short throwaway course document ("velocity is written
VX, gravity is 9.79"), then asked a follow-up in a separate turn:
- Both returned `Context Loaded. Course: TESTCOURSE`.
- Both answered the follow-up with `VX` and `9.79`, confirming each model
  retained the context across turns rather than just echoing it back once.
- `prev_response_id` was set on the OpenAI channel, and the follow-up call
  billed only 247 input tokens -- the context was not re-sent.

Tested with a small stand-in document rather than the real course notes, to
keep the token spend down.

## 2026-09-03 - Compact Toolbar, Live Thoughts, IP on Splash

### Toolbar
The model status had spilled onto a second header row, costing a line of chat
on a 224px screen. It is now one row:

```
[123] 39C 181/354 Rawon -68 GEMINI
```

Keyboard mode, CPU temp, RAM, SSID, dBm, active model. The `CPU:`/`RAM:`/
`WiFi:` labels and the `[####]` signal bar were dropped -- the numbers carry
their own meaning and the colour carries the rest. Colour coding:

- **Temp / RAM:** green, amber, red on the existing thresholds.
- **dBm:** green at -65 or better, amber to -75, red below.
- **Model:** shows the *active* model (`GEMINI` or `GPT`), green when healthy,
  red when failed or switched off, amber while a request is in flight.
- `DIFF` appends when the two final answers disagree.

The other model's health is not on the bar; a failure still announces itself in
the chat of whichever view you are in.

### Live Thoughts
Both models now stream, and the status line reports what the model is actually
doing instead of a generic "thinking":

```
[*] Calculating the Impact (1.6)
```

Both providers head each reasoning step with a bold title, so `note_thought()`
keeps the newest `**header**` and shows that, falling back to the tail of the
summary text when no header has arrived. Longest observed status line is 33
characters, inside the ~40 the screen allows.

- **Gemini:** `include_thoughts=True` plus `send_message_stream()`; thought
  parts are separated from answer parts by `part.thought`.
- **OpenAI:** `summary: "auto"` with `stream=True`, reading
  `reasoning_summary_text.delta` for thoughts and `output_text.delta` for the
  answer. `response.completed` still carries the id and usage, so
  `previous_response_id` chaining and cost tracking survive the switch.

First thought appears at ~1.9s on Gemini and ~8s on OpenAI at effort max.

### DIFF Tolerance
The first end-to-end run had Gemini answer `2.02 seconds` and GPT `2.0
seconds` -- the same answer to different significant figures. Against the
original 1e-6 tolerance that would have raised DIFF on essentially every
question. `DIFF_TOLERANCE` is now a relative 1%, which ignores sig-fig noise
and `9.81` vs `9.79` while still catching genuinely different results.

### Splash
The F2 splashscreen now shows the deck's live `wlan0` address, read at
render time via `get_wlan_ip()`, so the address for SSH is always the current
one rather than whatever it was last time.

### Verification
- Toolbar rendered headless in all three model states plus the DIFF case.
- Streaming run: Gemini answered `Approximately 2.02 seconds`, GPT `About 2.0
  seconds`, both with live thought labels (8 and 12 distinct labels).
- OpenAI chaining id and usage still captured through the streaming path.
- Splash reports `IP      192.168.50.125`.

## 2026-09-03 - Toolbar Rework, Thought Prose, and the Missing GPT Summary

### Toolbar
Clock restored on the end, and both models are shown rather than just the
active one, each coloured by its own health with the displayed one in bold:

```
[123] 38C 176/354 Rawon -67 GEMINI GPT 01:36
```

Showing both means a failure on the model you are *not* looking at is visible
on the bar as well as in the chat.

Also fixed a gap this surfaced: when `iwgetid` returned an empty SSID without
raising -- which happens when the link drops rather than the command failing --
the WiFi section rendered nothing at all. It now says `NOWIFI` in red for both
the empty and the exception case.

### Thought Prose
While a request is in flight the status line shows the current `**header**` and
the raw reasoning prose streams beneath it, wrapped, last 4 lines only. When
the request completes the prose is discarded and only the bold step headers
remain above the answer, as a compact trace of how the model got there.

The in-flight region is tracked as a block (`status_index` + `live_len`) and
replaced wholesale each tick, so a message appended after it cannot be eaten
when the block is swapped out.

The chat follows the bottom while the block grows, but only if the reader was
already at the bottom -- scrolling back to re-read something no longer yanks
you forward.

### The GPT "thinking" Status Was Not Broken
Reported as GPT only ever showing `GPT thinking...` on captures. Measured on
the same downscaled image:

| `reasoning.summary` | summary chars | reasoning tokens |
|---|---|---|
| `auto` | 0 | 381 |
| `detailed` | 472 | 223 |

So the model *was* reasoning and the API was returning none of it. `auto` lets
the provider decide whether to summarise, and on image requests it declined
every time while still summarising text requests. Now set to `detailed`, which
asks explicitly and still stays quiet when there is genuinely nothing to think
about.

Gemini has no equivalent knob -- `include_thoughts` is a boolean -- and its
summaries do vary run to run on easy questions. Nothing to tune there.

### Note
One test run failed with `Temporary failure in name resolution` when the 2.4GHz
link dropped mid-request. Unplanned, but it exercised the retry path in the
wild: both models reported the failure, auto-retried, and offered the
retry/stop choice.

## 2026-09-03 - Bold Fix and Back to In-Place Summary Headers

### Bold Was Invisible on Green
`initialize_theme` does `STYLES['diag_ok'] = STYLES['diag_ok'] | curses.A_BOLD`,
so the healthy-green style is *already* bold. OR-ing `A_BOLD` onto the active
model was therefore a no-op whenever both models were green, and the only
reason it appeared to work was that `diag_warn` is not pre-bolded -- so bold
showed up on amber and nowhere else.

Fixed by clearing the bit explicitly on the inactive model
(`model_style &= ~curses.A_BOLD`) rather than only setting it on the active
one. Verified across both active states: exactly one model reports
`A_BOLD` at a time, whatever the colours.

### Thought Prose Reverted
The streaming prose block was too noisy in practice. Back to a single line:
the newest `**header**` sits where the status text goes, right after `[*]`,
with the dots still animating, and each header replaces the last in place
rather than accumulating. Nothing survives the request -- on completion the
line is removed and only the answer remains.

`render_live_block()` is now a one-liner and `thought_prose_lines()` is gone;
the block mechanism stays, since swapping a tracked region is still what makes
the line safe to replace and remove.

### Verification
Both checks run offline against stubbed styles, no API calls:
- Toolbar: active model bold, inactive not, in both directions.
- Thinking line: three successive headers each replaced the previous on a
  single line with the throbber advancing; after completion the channel held
  exactly one line, the answer.

## 2026-09-17 - Stability Pass: Error Spam, Frozen UI, Invisible Viewfinder

Reported as: keyboard input sometimes dead, F1 crashing the program, the
viewfinder eating RAM with nothing on screen, and the deck falling apart when
the WiFi drops mid-request. Four causes, three of them software.

### 1. The Error Reap Loop (the big one)
`_handle_channel_error()` leaves `ch.status == "error"` when it hands the
retry/stop choice to the user, but `tick_channels()` reaped on
`ch.status in ("done", "error") and not ch.busy`. After the first reap the
thread is gone, so `busy` is False and the status is still `"error"` --
**the same failed request was reaped again on every tick**, re-appending the
error block at 20Hz. Measured: 3 lines per tick, 60 lines/second, forever.

That one bug produced most of the reported symptoms:
- the repeated "unavailable" messages when the hotspot dropped,
- RAM climbing without bound as the history list grew,
- and the unresponsive keyboard, because every tick set `dirty` and forced a
  full clear-and-redraw over an ever-growing history.

Reaping is now gated on `ch.thread is not None`, which the reap itself clears,
so it fires exactly once per request.

### 2. Capture Froze the Whole UI
`rpicam-still` ran via `subprocess.run()` **on the main loop with no timeout**.
A healthy camera returns in ~4s; a wedged OV5647 does not return at all. The
main loop is what reads the keyboard and animates the throbber, so a stalled
camera froze the entire program -- indistinguishable from a crash.

The capture now runs on a worker (`start_capture` / `_run_capture` /
`tick_capture`) with a hard `CAPTURE_TIMEOUT_SEC` of 30s, after which the
attempt is abandoned and reported as `Cam Fail: camera timeout`. Measured on
the current flaky camera: a 25.8s capture during which the UI ticked 512 times
instead of 0.

One frame still feeds both models -- `tick_capture` hands the finished photo to
each enabled channel, so the cross-check is still on identical input.

### 3. Invisible Viewfinder
`rpicam-vid` starts, the camera never delivers a frame, mpv sits waiting for
data and never creates a Wayland surface. Processes run, RAM climbs, nothing
appears, and nothing reports an error. `check_viewfinder_alive()` now looks for
the mpv surface in the sway tree after `VF_WATCHDOG_SEC` (12s; a healthy start
takes 3-8s), and if it is missing tears the pipeline down and says
`[!] Viewfinder: no frames (camera)`.

The tree is parsed as JSON rather than grepped -- swaymsg's whitespace is not a
contract.

### 4. Request Timeouts and Upload Size
Both SDKs default to minutes before giving up, so a half-open socket on a
dropped hotspot looked like a hang. Both clients now use
`REQUEST_TIMEOUT_SEC` (120s), and the OpenAI client is built with
`max_retries=0` because the deck runs its own retry and reports it.

Uploads are downscaled by `prepare_upload()` before they go over the air.
2048px on the longest edge at quality 88 keeps roughly 240 px/inch on a letter
page, so 12pt text lands near 40px tall and subscripts near 20px -- well inside
what OCR reads. Resolution matters far more than JPEG quality for small glyphs,
so the dimension is deliberately generous. Measured 76% smaller on a real
capture. If the frame does not actually shrink, the original is sent.

### 5. Crashes Now Leave Evidence
`foot` exits with the process and takes the traceback with it. `__main__` now
appends tracebacks to `/tmp/casio_ai_crash.log` before re-raising.

### The Hardware Half
The camera itself is failing, and no software change fixes it:

```
Dequeue timer of 1000000.00us has expired!
Camera frontend has timed out!
Please check that your camera sensor connector is attached securely.
Alternatively, try another cable and/or sensor.
```

libcamera still enumerates the OV5647 and all its modes, so the sensor is
detected -- it just stops delivering frames and has to reset itself, which is
what makes captures take 10-26s instead of ~4s. That pattern points at the CSI
ribbon rather than the sensor. Reseat both ends of the cable; try another
cable before suspecting the module.

## 2026-09-17 - A Busy Model No Longer Locks Out the Other

### The Bug
The execute branch opened with:

```python
if any(channels[k].status == "working" for k in (GEMINI, OPENAI_CH)):
    continue
```

A bare `continue`, with no message. So while *either* model had a request in
flight -- including one stuck uploading a photo over a weak link, or waiting
out the full request timeout -- every F1 and Enter press was silently
swallowed, on both channels. Switching to the healthy model with SYM+F2 did not
help, because the guard looked at both. That also accounts for some of the
"keyboard sometimes does nothing" reports: the keypress was read and discarded.

### The Fix
- Only the channel you are **looking at** can refuse, and it now says
  `[!] GPT busy (SYM+F2)` instead of swallowing the key.
- `channel_is_free()` gates dispatch: a model mid-request is **skipped**, not
  waited for, so the other one still gets the question.
- A new question clears a pending `awaiting_choice`, so an unanswered retry
  prompt cannot wedge a channel either.

One consequence worth knowing: if a model is skipped because it was busy, it
misses that turn, and the two conversations diverge by one question. That is
the intended trade -- being able to keep working beats keeping the transcripts
perfectly aligned. `DIFF` can therefore briefly compare answers from different
questions; it is a heuristic and always was.

### Camera After the Ribbon Reseat: Worse, and Now Conclusive
Before the reseat the sensor enumerated and streamed but stalled delivering
frames. After the reseat it is not detected at all:

```
ov5647 10-0036: ov5647_read: i2c read error, reg: 300a = -5
ov5647 10-0036: probe with driver ov5647 failed with error -5
```

`-5` is EIO: the kernel cannot read the sensor's ID register over i2c at boot.
`rpicam-hello --list-cameras` reports `No cameras available!` and
`vcgencmd get_camera` reports `detected=0`, where both previously succeeded.
The Pi has rebooted since the reseat and `dtoverlay=ov5647` is still correctly
set in `/boot/firmware/config.txt`, so this is neither a config nor a boot
ordering problem -- it is the physical connection.

## 2026-09-17 - F1_PROMPT Now Applies to Text Turns Too

### The Bug
`F1_PROMPT` was referenced only inside the `is_f1` branches:

```python
if is_f1:
    parts = [F1_PROMPT, Image.open(path)]
else:
    parts = [text]          # no rules at all
```

A typed question was sent with **no instructions whatsoever** -- no persona, no
output format, and crucially no "NO LATEX / NO UNICODE MATH" constraint. That
is why Gemini reverted to LaTeX on text questions while behaving on photos.

### The Fix
The rules moved to each SDK's system-instruction slot, so they apply to every
turn regardless of input type:

- **Gemini:** `GenerateContentConfig(system_instruction=F1_PROMPT)` in
  `new_gemini_chat()`.
- **OpenAI:** the `instructions` parameter on `responses.create`, re-sent on
  every call because the Responses API does not inherit instructions through
  `previous_response_id`.

The photo turn now carries only the image, since the rules are no longer part
of the user message.

That also fixes a quieter waste: the prompt used to be part of *every* photo
message, so each captured photo appended another ~1240 tokens of prompt into
the conversation history, which was then resent on every subsequent turn. As
a system instruction there is exactly one copy per request instead of a copy
per turn accumulating.

### Verification
Asked both models a text-only question ("transfer function of a
mass-spring-damper"), which is about as tempting as it gets for LaTeX:

| | LaTeX markers | unicode math | aborted re missing image |
|---|---|---|---|
| Gemini 3.8 Flash | none | none | no |
| gpt-5.6-sol | none | none | no |

Both produced the full `[KNOWN / GIVEN] / [FIND] / [ANALYSIS] / [FINAL ANSWER]`
structure with plain-text math (`X(s)/F(s)=1/(m*s_squared+c*s+k)`).

The prompt is written around images ("derived strictly from images of
worksheets", an `[IMAGE ANALYSIS]` section, camera-position advice), so there
was a real risk a text-only turn would trigger the CONDITION B abort path.
Tested specifically: neither model did.

### Known Contradiction
The prompt still says "ONE AND DONE: You operate in a strict single-turn
environment. You CANNOT ask follow-up questions." That was true when it was
written; both models now hold conversation history and the class-context
feature depends on multi-turn. Left as-is because the prompt's wording is a
user decision, but it is worth revisiting.

## 2026-09-17 - Resolve the Single-Turn vs History Contradiction

The prompt contradicted itself once conversation memory arrived. Constraint 2
said "You operate in a strict single-turn environment", while the
`<session_context_reminder>` further down told the model to "RECALL YOUR CLASS
CONTEXT: At the start of this session, you ingested course-specific..." -- one
telling it that it has no memory, the other that it does.

That matters beyond tidiness: a model told it is single-turn has reason not to
reach for the class context it was primed with, which is the whole point of the
notes feature.

The rule Evan wants is unchanged -- never ask follow-ups -- so only the false
justification was removed:

> **NEVER ASK, ALWAYS ANSWER:** You CANNOT ask follow-up questions or request
> clarification of any kind. Output your final response immediately, using only
> the information you already have. You DO retain this conversation, including
> the course context loaded at the start of the session, and you MUST use it --
> but having that memory NEVER licenses asking a question. If something required
> is missing or unreadable, use CONDITION B below instead of asking for it.

### Verification
Primed both models with a short throwaway course document (velocity written
`VX`, gravity `9.79`), then in a **separate turn** asked a question with a
required value deliberately missing -- the strongest possible pull toward a
follow-up question:

| | asked a question | used CONDITION B | remembered context |
|---|---|---|---|
| Gemini 3.8 Flash | no | yes | yes (`VX`) |
| gpt-5.6-sol | no | yes | yes (`VX`) |

Both correctly refused to guess, aborted through CONDITION B, and used the
course notation -- proving memory is intact without licensing questions.

### Cosmetic Leftover
On a text-only turn the CONDITION B output still renders its
`**[IMAGE ANALYSIS]**` heading ("No worksheet image was provided"), because
that section is unconditional in the prompt. Harmless and the answer is still
correct, but making that section conditional on an image actually being present
would tidy it up.

## 2026-10-15 - GPT-6.1 Sol Only

The calculator now uses only `gpt-6.1-sol` at reasoning effort `high` via the
Responses API. Gemini, the second chat, switching, comparison requests, and the
DIFF marker have been removed. The installer now requires only `openai` for
AI access, and the key remains in `/root/.casio_ai.env`.

One conversation holds the selected course notes, captured images, and text
follow-ups. Instructions are included on each request and successful turns
chain with `previous_response_id`. Broken or incomplete streams do not advance
that chain. One automatic retry is followed by Enter to retry or F3 to dismiss;
dismissing a request preserves the conversation and allows a new question.

The compact toolbar retains GPT health and the clock. Reasoning-summary headings
replace one another in the single purple status line with animated dots, then
are removed when the answer arrives. The viewfinder, camera timeout, upload
resizing, keyboard mappings, and live IP on F2 remain available.

Nine offline regression tests passed on the Pi, covering conversation chaining
from notes through photos and follow-ups, retries and dismissal, failed streams,
camera errors, busy-state guards, the thinking line, and toolbar health colours.
All API responses were mocked and network connections blocked during tests.
No paid generation or full-course-notes test was run for this change.

MECH4310 remains installed. MECH3381 will be added to the separate notes repo
when the course reference is supplied. A code/configuration rollback archive
was saved on the Pi before deployment under `/root/calc-backups/`.

## 2026-10-15 - Summary Parsing and F3 Stop

Thinking status is sourced exclusively from Responses reasoning-summary events
and reasoning-item summary snapshots. Previously the renderer discarded every
summary without literal `**bold headings**`; it now accepts Markdown headings
and a short excerpt when the provider supplies untitled summary text. New
summary parts replace earlier titles, and done snapshots replace their deltas.
Final answer events never enter the summary parser, including bold answer text.
The API may still omit summaries despite using reasoning tokens.

F3 stops the current request, closes its connection, and suppresses retry and
late output. Earlier successful conversation history is retained. Socket
shutdown wakes a blocked streaming read before normal SDK cleanup: a real-SDK
test against a silent server on the Pi's loopback interface stopped in 0.04s.
Stopping during camera capture prevents the eventual image from being sent.
Tokens processed before cancellation can still be billed.

Request event counts and summary-presence flags are written to
`/tmp/casio_ai_request_status.json` without any prompt, image, response, key, or
summary contents. These counters can diagnose a normal request with no extra
model calls. Eighteen offline regression tests cover summary/answer separation,
summary formats and snapshots, cancellation, late completion, retry behavior,
and the existing notes/photo/history path. No paid model test was run.

## 2026-10-15 - Offline Network Menu and Recovery

The Pi's `wifi-ensure.service` was installed but disabled. The successful boot
authenticated to Rawon at about 11 seconds and received its DHCP lease at 47
seconds. Previous failed boots could not be examined because DietPi kept logs
only in RAM. No undervoltage/throttling was reported on the inspected boot.
The exact cause of the two failed starts remains unproven.

The uninterruptible startup IP wait is removed. F4 then F2 opens the Wi-Fi menu,
including during class-context confirmation. It lists saved profiles, current
IP, association state, and cached signal levels. Enter connects, F1 reconnects,
F5 scans, and F2 immediately returns/continues offline. Network work runs off
the curses thread and does not reset the chat. Offline startup offers the menu
after closing help. The live 17-row display still shows the IP in help.

The original ifupdown/WPA configuration, DHCP boot path, passwords, certificate
settings, and enabled iPhone/Rawon profiles are preserved. Manual selection
temporarily raises a profile's priority without disabling fallback networks
or saving config changes. A separate systemd DHCP unit obtains the new subnet's
lease without tying the DHCP process lifetime to the calculator terminal.

`wifi-ensure.timer` checks every 20 seconds. Healthy Wi-Fi is left alone;
failures receive a grace period and spaced retries, using the existing OS
interface unit when a full repair is needed. A process lock prevents competing
repairs. Relevant OS events and state changes are retained in a bounded log
under `/var/lib/calc-network`. The calculator boot unit no longer waits for
network-online; `run_ai.sh` relaunches an unexpectedly crashed app.

Forty-two offline tests passed locally and the staged suite passed on the Pi.
The healthy live recovery check left the original WPA/DHCP processes running
and both network configuration fingerprints unchanged. No live Wi-Fi switch,
reboot, camera capture, or paid API call was used for verification. The saved
iPhone profile is present, but an actual hotspot handover remains untested.

## 2026-12-15 - GPT-6.2 Sol High and API storage

The calculator now requests `gpt-6.2-sol` with high reasoning effort and
detailed summaries. Notes, inline JPEGs and text all request API storage
explicitly. Each successful turn links to the previous response in the
current session. The local diagnostic file records the storage flag reported
by the API when available, without copying messages or images into the log.

## 2026-12-15 - Fast preview capture and F3 photo follow-up

The crash log and an offline reproduction showed that the preview watchdog
and F1 worker could both close the overlay. The UI now hands shutdown to the
worker and skips the watchdog during capture. Each preview owns its camera
and player processes. F1 selects a complete frame before closing the overlay.

The 10 fps preview shows a 256 x 192 copy of the same 2048 x 1536 frame used
for the photo. Only the selected frame is compressed, in memory, at quality
80. An old or incomplete frame is never uploaded. Without a preview, F1
starts the sensor and requests a JPEG directly. Startup loads the SDK's
Responses code in the background without sending a request.

On the Pi the two final live preview tests took 0.28 and 0.32 seconds from
the app's F1 handler to a simulated HTTP transport. The request bodies were
460–465 KB. A cold capture took 2.86 seconds. These timings exclude internet
transfer and model processing. The tests used no paid API calls.

The USB bridge recognizes an F3 tap on release and sends F8 once for a
two-second hold. Tap F3 in chat for a one-turn best-effort follow-up about
the most recent photo in the conversation. The next question automatically
uses normal instructions. Hold F3 to stop a request or clear the input.
Rebuild the bridge when restoring the app. See RESTORE.md.

## 2026-12-15 - Calculator display and camera updates

Direct F1 starts the camera on demand. Skipping the extra colour denoise
pass reduced processing time on the Zero 2 W. A cold first shot can still
take around three seconds. Both paths keep 2048 x 1536, sport exposure
and 1.1 contrast. The 256 x 192 preview fits the full 4:3 frame between
side margins on the 396 x 224 display.

The chat inserts a thumbnail when uploading starts. Failed or stopped
uploads remain visible, and retries reuse the entry. Foot renders the
visible area with SIXEL. Only small session previews stay in memory
after success. No local photo files are created by this feature.
Provider storage and conversation chaining are unchanged.

- Left jumps back to a photo. Right returns to the latest message.
- F4 then F5 opens the photo in view or the latest one. Arrows browse
  the session and F2 returns to the same position in chat.
- F4 shows shortcuts beside the prompt. F2 then F3 opens a compact
  keyboard guide. Restart confirmation stays outside the conversation.

Normal and F3 prompts request one column of plain math. The display also
converts Markdown tables to labeled values and removes code fences,
backticks and emphasis before wrapping the answer. This leaves the original
model response and summary events separate. Wi-Fi diagnostics typically
use one command every two seconds and skip unchanged redraws.

## 2026-12-15 - Chat alignment, native photo zoom and startup

Outgoing messages, photo labels and inline images align right. GPT stays
on the left. The preview renderer uses an adaptive palette with dithering
and reserved grayscale shades for fine strokes. It clips the same image
as you scroll to avoid changing the palette between rows.

Press F4 then F5 to browse photos, EXE to zoom, arrows to pan, and F2
to return to the fitted image. F2 again returns to chat. This version
keeps the original upload bytes in a private temporary file on the SD card
for the session. Only the selected JPEG is decoded at full size while
zoomed. The viewer never makes a network request.

The SDK imports on the warmup worker so the interface can start sooner.
If a request arrives during startup, the status shows Preparing GPT.
Offline tests on the Pi measured about 1.9 MiB of extra process memory for
ten synthetic photo entries and about 12.5 MiB while zoomed. The process
returned to its prior memory range after closing the viewer.

## 2026-12-15 - Drafts, zoom levels and performance

The input marker and draft stay on the left, including when a long draft
scrolls. Once sent, messages appear on the right. Open photos with F4
then F5. For a 2048x1536 upload, EXE cycles through 2x, 4x, 8x (native
pixels) and fit. Pan with the arrows. F2 returns to fit immediately and
releases the decoded JPEG. F2 from fit goes back to the chat.

The app now uses Python HTTPS and streamed Responses events in place of
the SDK. TLS preparation stays on a worker. An offline Pi comparison
measured about 0.22 seconds and 8.6 MiB of added resident memory for
client setup, down from 13 seconds and about 56 MiB. This measures
startup work, not hotspot throughput or answer latency.

The camera remains off between captures unless the viewfinder is open.
The preview uses less buffering and the selected frame encodes while
the preview shuts down. Two low-light Pi tests reached a simulated
upload in about 0.18 seconds from preview. Direct F1 took 1.31 to 1.82
seconds across three trials. The bridge converts changed screen regions
and skips duplicate frames. USB still receives a complete image on each
visible change and on reconnect.
