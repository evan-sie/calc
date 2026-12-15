# DietPi Restore Notes

This repo is the file bundle for restoring the Casio FX-CG50 cyberdeck after a
fresh DietPi image. Install packages/toolchains separately, then copy these
runtime files into place.

## Important Files

- `casio_ai.py` -> `/root/casio_ai.py`
- `photo_history.py` -> `/root/photo_history.py`
- `responses_client.py` -> `/root/responses_client.py`
- `wifi_manager.py` -> `/root/wifi_manager.py`
- `run_ai.sh` -> `/root/run_ai.sh`
- `setup_calc.sh` -> `/root/setup_calc.sh`
- `cyberdeck_boot.sh` -> `/root/cyberdeck_boot.sh`
- `restart_ai.sh` -> `/root/restart_ai.sh`
- `autostart_cyberdeck.sh` -> `/root/autostart_cyberdeck.sh`
- `config/sway/config` -> `/root/.config/sway/config`
- `config/wayvnc/config` -> `/root/.config/wayvnc/config`
- `systemd/cyberdeck.service` -> `/etc/systemd/system/cyberdeck.service`
- `systemd/wifi-ensure.service` -> `/etc/systemd/system/wifi-ensure.service`
- `systemd/wifi-ensure.timer` -> `/etc/systemd/system/wifi-ensure.timer`
- `systemd/calc-wifi-dhcp.service` -> `/etc/systemd/system/calc-wifi-dhcp.service`
- `cg-virtual-monitor/vnc-client` -> `/root/cg-virtual-monitor/vnc-client`

## Copy Files On The Pi

Run these commands from the cloned repo on the Raspberry Pi:

```bash
install -m 755 casio_ai.py /root/casio_ai.py
install -m 644 photo_history.py /root/photo_history.py
install -m 644 responses_client.py /root/responses_client.py
install -m 644 wifi_manager.py /root/wifi_manager.py
install -m 755 run_ai.sh /root/run_ai.sh
install -m 755 setup_calc.sh /root/setup_calc.sh
install -m 755 cyberdeck_boot.sh /root/cyberdeck_boot.sh
install -m 755 restart_ai.sh /root/restart_ai.sh
install -m 755 autostart_cyberdeck.sh /root/autostart_cyberdeck.sh

mkdir -p /root/.config/sway /root/.config/wayvnc
install -m 644 config/sway/config /root/.config/sway/config
install -m 644 config/wayvnc/config /root/.config/wayvnc/config

mkdir -p /root/cg-virtual-monitor
cp -a cg-virtual-monitor/vnc-client /root/cg-virtual-monitor/
cmake -S /root/cg-virtual-monitor/vnc-client -B /root/cg-virtual-monitor/vnc-client/build -DCMAKE_C_FLAGS=-O2
cmake --build /root/cg-virtual-monitor/vnc-client/build -j2

install -m 644 systemd/cyberdeck.service /etc/systemd/system/cyberdeck.service
install -m 644 systemd/wifi-ensure.service /etc/systemd/system/wifi-ensure.service
install -m 644 systemd/wifi-ensure.timer /etc/systemd/system/wifi-ensure.timer
install -m 644 systemd/calc-wifi-dhcp.service /etc/systemd/system/calc-wifi-dhcp.service
systemctl daemon-reload
systemctl enable cyberdeck.service
systemctl disable wifi-ensure.service || true
systemctl enable --now wifi-ensure.timer
```

## Offline checks

From the repository root on the Pi, with bridge dependencies installed,
run these checks without opening the camera or sending an API request.

```bash
python3 -m unittest discover -s tests -q
checks=$(mktemp -d)
cc -std=c11 -O2 tests/test_frame.c -o "$checks/frame" && "$checks/frame"
cc -std=gnu11 -O2 $(pkg-config --cflags libusb-1.0 sdl2 libvncclient) \
    tests/test_bridge.c /usr/local/lib/libfxlink.a \
    $(pkg-config --libs libusb-1.0 sdl2 libvncclient) -lm \
    -o "$checks/bridge" && "$checks/bridge"
```

## OpenAI API Key

The key is not in the source and never committed. `casio_ai.py` reads it from
`/root/.casio_ai.env`, which you must create by hand after a restore:

```bash
cat > /root/.casio_ai.env <<'EOF'
# API keys for casio_ai.py. Never commit this file.
OPENAI_API_KEY=your-openai-key-here
EOF
chmod 600 /root/.casio_ai.env
```

A real environment variable of the same name takes precedence over the file.
If a key is missing, the deck still starts and says so in the chat rather than
failing silently.

The only backend is `gpt-6.2-sol` at reasoning effort `high`, using the OpenAI
Responses API. The streaming HTTPS client uses Python's standard library
and the system CA certificates. Install `ca-certificates` and `python3-pil`.
Neither provider SDK is required. Existing `GEMINI_API_KEY` entries are ignored.

## Class Notes

The class-context feature reads markdown files from `/root/notes`, which is a
separate repo:

```bash
git clone https://github.com/evan-sie/casio-notes.git /root/notes
```

Without it the class selector has nothing to list.

Select a class at startup, then press Enter to load its notes into the GPT
conversation (or F2 to skip). Photos and text follow-ups continue that same
conversation. A program restart starts a fresh conversation, so load the notes
again. Restore any local-only course files such as `MECH3381.md` separately.

Every request sets `store: true` for OpenAI API storage, including class notes,
text and inline JPEGs. Project retention settings still apply. Successful turns
chain via `previous_response_id` until the app restarts. Earlier context can
still be billed as input or cached input on subsequent requests. The Pi does
not keep a separate transcript or photo archive.

## Offline Verification

From the repo, with the runtime Python dependencies installed:

```bash
python3 -m unittest discover -s tests -v
```

The tests simulate OpenAI responses and block network connections. They do not
capture photos, load real course notes into a model, or spend API credits.

## Camera and requests

Press F4 then F1 to open the live preview. Once it appears, F1 selects the
latest complete frame, closes the preview and sends a JPEG. The preview is
256 x 192 at 10 fps and the upload is 2048 x 1536. A frame older than 350 ms
is rejected. F1 without the preview starts the camera from cold. Both paths
use sport exposure and 1.1 contrast. Direct F1 skips software colour denoise
to shorten processing. The sensor is off between shots. Install
`libturbojpeg0` for fast direct JPEG encoding. Pillow is the fallback.

Use foot with SIXEL enabled (the default). Messages and photos you send
appear on the right. Left jumps to an earlier photo and Right to the latest
chat line. Press F4 then F5 to browse previews. EXE cycles through 2x,
4x, 8x and fit. The 8x view shows native pixels from the 2048 x 1536 JPEG.
Pan with the arrows. F2 returns to fit, then F2 again returns to chat.

The app holds small previews in memory. It stores the original JPEGs in
one private, anonymous temporary file under the app user's home directory
on the SD card. Keep that directory writable and disk-backed. Closing or
restarting the app releases the file. If storage fails, thumbnails and
uploads still work without zoom. A stopped or failed upload remains visible
but does not advance the model conversation.

Tap F3 in chat to attempt the last successful photo again with labeled
assumptions and conditional results. This sends a text follow-up using the
current conversation. The next normal question uses the strict prompt again.
F3 still dismisses a failed request or changes pages in help.

Hold F3 for two seconds to stop an active request or clear input when idle.
The Pi USB bridge emits F8 for this hold and F3 for a tap on release, so the
bridge must be rebuilt along with app updates. While stopping, the UI waits for the
old worker/connection to finish before accepting another request. Processing
already performed by the provider may still be billed.

Only OpenAI reasoning-summary events feed the thinking status. Answer events
feed the final answer regardless of whether that answer contains Markdown
headings. If the provider omits summaries, the status remains `GPT thinking`.

After a request, `/tmp/casio_ai_request_status.json` records event counts,
whether a summary arrived, the completed response's `store` flag
(`response_stored`, null when unavailable), and available reasoning-token usage. It is
overwritten per attempt and contains no prompts, images, keys, answers, or
summary text. This distinguishes missing provider summaries from display
problems using a normal request rather than paid diagnostic generations.

## DietPi Settings To Reapply

### Wi-Fi controls and recovery

The existing DietPi ifupdown configuration and
`/etc/wpa_supplicant/wpa_supplicant.conf` remain authoritative. This app never
reads passwords, changes that file, saves transient selections, or assigns a
static IP. Install `wpasupplicant`, `iproute2`, and `isc-dhcp-client` on restore.

Press F4 then F2 (SYM+F2) for live status/IP and saved networks. Up/Down selects,
Enter connects, F1 reconnects using the OS interface unit, F5 scans, and F2
returns immediately. Returning does not cancel a network operation or clear
chat history. This shortcut also works during the class-context confirmation.
On an offline startup, closing the normal help opens the network menu;
F2 continues offline. Neither the app nor its boot service waits for Wi-Fi.

The timer checks every 20 seconds. Healthy associations with an IPv4 address
and default route are left untouched. Failed connections get a 90-second grace
period, then bounded recovery with up to five-minute spacing. An in-progress
OS interface-start job is left alone. A shared lock prevents manual switching
and automatic repair from running together. Switching temporarily raises the
chosen profile's priority, leaves fallback profiles enabled, and obtains a new
DHCP lease for the new subnet. A separate service owns that DHCP client so
restarting the UI cannot kill it. Normal boot still uses the original DHCP
client started by ifupdown. No internet availability is inferred from Wi-Fi
association alone; API failures retain the existing retry/stop controls.

Network state transitions and relevant kernel/WPA/DHCP messages are retained
across reboot in `/var/lib/calc-network/events.log` (three files, 256 KiB each).
They contain network diagnostics, not API requests or Wi-Fi passwords.
`systemctl status wifi-ensure.timer` checks automatic recovery.
`run_ai.sh` restarts Python after an unexpected app crash while keeping the
terminal visible; it never resets the network. A crashed process loses its
in-memory chat, just as a manual program restart does.

For the saved `iPhone` hotspot, turn on Allow Others to Join and Maximize
Compatibility, and leave the Personal Hotspot screen open while connecting.
The saved SSID and password must match the phone. A new or renamed network
must first be provisioned through DietPi; the calculator menu reuses saved
profiles, including their existing enterprise certificate settings.

### Other settings

The README log notes these settings were important on DietPi:

```bash
ln -sf /usr/share/zoneinfo/America/Chicago /etc/localtime
echo "America/Chicago" > /etc/timezone
```

For the OV5647 camera, keep the DietPi camera blacklists disabled and ensure
`/boot/config.txt` has enough GPU memory and the correct overlay:

```ini
gpu_mem_512=128
dtoverlay=vc4-kms-v3d
dtoverlay=ov5647
```

The Pi Zero 2 W only supports 2.4 GHz WiFi. Make sure the hotspot SSID is
broadcasting on 2.4 GHz.
