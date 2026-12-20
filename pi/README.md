# Raspberry Pi Birdhouse Node

A solar-powered birdhouse camera built around a **Raspberry Pi Zero 2 W**, an IR-capable USB webcam, an **INA260** I2C current/voltage monitor, a solar charge manager, and a **Pololu #2814** high-side MOSFET power switch.

The Pi hosts a local status page, exposes a live camera stream when the camera is powered, records battery telemetry, and supports secure remote access through Tailscale. To preserve battery power, the USB webcam and its integrated IR LEDs are normally off and can be enabled from the web UI.

## Features

- Live USB webcam stream over Wi-Fi
- IR-capable camera for low-light viewing
- Pi-hosted web UI for video, telemetry, and camera control
- Private remote access through Tailscale; no router port forwarding
- INA260 battery voltage, charge/discharge current, and power monitoring
- Battery voltage status labels and charge/discharge indication
- GPIO-controlled camera power through a Pololu #2814 MOSFET switch
- Web controls for:
  - Camera on
  - Camera off
  - Camera on for 5 minutes
- Camera stream service stopped while the camera is off
- Optional Pi power-saving settings

---

## System Architecture

```text
                         ┌──────────────────────┐
                         │     Solar Panel      │
                         └──────────┬───────────┘
                                    │
                         ┌──────────▼───────────┐
                         │ Solar Charge Manager │
                         └──────────┬───────────┘
                                    │
                         ┌──────────▼───────────┐
                         │      Li-ion Battery  │
                         └──────────┬───────────┘
                                    │ Battery positive path
                         ┌──────────▼───────────┐
                         │      INA260 Sensor   │
                         │ voltage/current/power│
                         └──────────┬───────────┘
                                    │
                         ┌──────────▼───────────┐
                         │ Raspberry Pi Zero 2 W│
                         │                      │
                         │ • Nginx web server   │
                         │ • Tailscale          │
                         │ • Flask control API  │
                         │ • INA260 telemetry   │
                         │ • ustreamer          │
                         └───────┬────────┬─────┘
                                 │        │
                       GPIO17 ───┘        │ USB data
                                 │        │
                         ┌───────▼────────▼─────┐
                         │ Pololu #2814 MOSFET   │
                         │ Switches USB 5 V only │
                         └──────────┬───────────┘
                                    │
                         ┌──────────▼───────────┐
                         │ USB IR Webcam         │
                         │ Camera + IR LEDs      │
                         └──────────────────────┘
```

## Design Intent

The webcam and its built-in IR LEDs consume much more power than the always-on Pi services. Continuous camera operation was not sustainable with the original solar/battery capacity.

Normal operation is therefore:

```text
Pi + Tailscale + website + telemetry: always on
USB webcam + integrated IR LEDs: off by default
Camera: enabled manually or for a short timed viewing session
```

---

## Hardware

| Component | Purpose / notes |
|---|---|
| Raspberry Pi Zero 2 W | Main controller, web host, telemetry reader, camera controller |
| MicroSD card | Raspberry Pi OS Lite recommended |
| USB IR webcam | UVC-compatible USB camera with integrated IR LEDs |
| USB OTG adapter | Connects webcam to Pi Zero 2 W USB data port |
| Solar charge manager | Charges battery from panel and provides regulated output |
| Single-cell Li-ion battery / 18650 pack | System energy storage |
| Solar panel | Must be sized for target daily energy budget |
| INA260 module | I2C voltage, current, and power measurement |
| Pololu #2814 MOSFET switch | High-side switching of webcam USB 5 V |
| Wiring, terminals, enclosure | Use appropriately sized wire for battery/load paths |

---

## Repository Layout

Current project files:

```text
pi/
├── app/
│   ├── birdhouse_camera.py
│   ├── camera_control_server.py
│   └── upload_event_clips.py
├── telemetry/
│   └── write_battery_telemetry.py
├── diagnostics/
│   ├── ina260_test.py
│   └── pir_test.py
├── web/
│   └── birdhouse.html
├── deploy/
│   ├── battery-telemetry.service
│   ├── birdhouse-uploader.service
│   ├── birdhouse.env.example
│   ├── birdstreamer.service
│   ├── camera-control.service
│   └── nginx-birdhouse-api.conf
└── tests/
    └── test_camera_manager.py
```

---

# Setup

## 1. Base Raspberry Pi Setup

Install Raspberry Pi OS Lite, enable SSH and Wi-Fi, and create/use a `pi` user. If your username differs, update `/home/pi/...` paths in the service files below.

Update the OS:

```bash
sudo apt update
sudo apt upgrade -y
```

Install packages:

```bash
sudo apt install -y \
  nginx \
  ustreamer \
  ffmpeg \
  curl \
  v4l-utils \
  i2c-tools \
  python3-pip \
  python3-gpiozero
```

Install Python dependencies:

```bash
python3 -m pip install --break-system-packages \
  adafruit-circuitpython-ina260 \
  flask
```

---

## 2. Enable I2C

```bash
sudo raspi-config
```

Navigate to:

```text
Interface Options → I2C → Enable
```

Reboot:

```bash
sudo reboot
```

Verify the INA260:

```bash
i2cdetect -y 1
```

The INA260 commonly appears at address `0x40`.

---

## 3. USB Webcam Setup

Connect the webcam through the Pi Zero 2 W **USB data/OTG** port.

Verify detection:

```bash
lsusb
ls /dev/video*
```

Inspect supported modes:

```bash
v4l2-ctl --device=/dev/video0 --list-formats-ext
```

MJPEG is preferred because compression happens in the webcam, minimizing Pi CPU load. A practical starting stream configuration is:

```text
1280x720
15 FPS
MJPEG
```

---

# INA260 Battery Monitoring

## I2C Wiring

| INA260 pin | Raspberry Pi Zero 2 W |
|---|---|
| VCC | 3.3 V, physical pin 1 |
| GND | Ground, physical pin 6 |
| SDA | GPIO2 / SDA, physical pin 3 |
| SCL | GPIO3 / SCL, physical pin 5 |

Use **3.3 V** logic power so the I2C bus remains Pi-compatible.

## Current Path Wiring

Install the INA260 in series with the **battery positive** lead:

```text
Battery positive
    │
    ├──> INA260 VIN+
    │
INA260 VIN-
    │
    └──> Solar charge manager BAT+

Battery negative
    │
    └──> Solar charge manager BAT-
```

This project uses the convention:

```text
Negative current = battery charging
Positive current = battery discharging
```

If readings are reversed, either swap the current path orientation or invert the charge/discharge logic in `write_battery_telemetry.py`.

## Test the INA260

See [Hardware Diagnostic Scripts](#hardware-diagnostic-scripts) for the safe test
procedure, expected readings, and troubleshooting guidance.

---

## Battery Telemetry Writer

`write_battery_telemetry.py` writes JSON for the webpage.

Create a writable web data directory:

```bash
sudo mkdir -p /var/www/html/data
sudo chown -R pi:pi /var/www/html/data
```

Expected JSON destination:

```text
/var/www/html/data/telemetry.json
```

Example JSON:

```json
{
  "timestamp": "2026-06-13T14:35:00+00:00",
  "voltage_v": 4.16,
  "current_ma": -180.5,
  "power_w": -0.751,
  "voltage_status": {
    "label": "NOMINAL",
    "detail": "3.70 V nominal-ish",
    "level": "nominal"
  },
  "charge_status": {
    "label": "CHARGING",
    "detail": "Solar appears to be charging the battery",
    "is_charging": true
  }
}
```

### Battery Voltage Status Thresholds

These are approximate thresholds for a **single-cell Li-ion battery**. They are not a precise state-of-charge measurement because voltage changes with load, temperature, and charging state.

| Battery voltage | Status |
|---:|---|
| `>= 4.20 V` | Full |
| `>= 3.70 V` | Nominal |
| `>= 3.40 V` | Getting low |
| `>= 3.20 V` | Very low |
| `>= 3.00 V` | Critical |
| `< 3.00 V` | Stop / protect battery |

### Camera battery cutoff

Set `BIRDHOUSE_CAMERA_CUTOFF_V=3.40` in `/etc/birdhouse.env` to change the
default cutoff of 3.40 V, then restart `camera-control.service`. Below the
cutoff, the Pi ignores PIR triggers, ends manual sessions, finalizes any
active clip and powers the camera down. It accepts new requests once the
voltage reaches 0.10 V above the cutoff (3.50 V by default). Recovery alone
does not restart the camera.

The manager reads `/var/www/html/data/telemetry.json` before activation and
during housekeeping. Missing, invalid or older than 20-second readings
also pause camera use until fresh telemetry returns. The writer samples
every five seconds. Camera status reports `battery_locked` and a reason in
`detail`. Blocked activation requests return HTTP 423.
The Off endpoint remains available.

### battery-telemetry.service

The authoritative systemd unit is `pi/deploy/battery-telemetry.service`. Install
and enable it from the repository root:

```bash
sudo install -m 0644 pi/deploy/battery-telemetry.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now battery-telemetry.service
```

Check status and output:

```bash
sudo systemctl status battery-telemetry.service
journalctl -u battery-telemetry.service -f
cat /var/www/html/data/telemetry.json
```

---

# Camera Power Switching

## Pololu #2814 Wiring

The Pololu #2814 is used as a **high-side switch** for the webcam USB 5 V rail.

Only USB 5 V is switched. USB ground and data lines remain connected.

### USB Power Path

```text
Pi / USB source 5 V
    │
    └──> Pololu VIN

Pololu VOUT
    │
    └──> Webcam USB 5 V / red wire

Pi USB ground / black wire
    │
    └──> Webcam USB ground / black wire

Pi USB D+
    │
    └──> Webcam USB D+

Pi USB D-
    │
    └──> Webcam USB D-
```

Do **not** route USB D+ or D- through the Pololu board.

### GPIO Control

```text
Raspberry Pi GPIO17, physical pin 11
    │
    └──> Pololu ON

Raspberry Pi GND
    │
    └──> Pololu GND
```

The Pi ground, Pololu ground, and webcam USB ground must have a common reference.

### Important Notes

- Use the Pololu **ON** pin for Raspberry Pi GPIO control.
- Configure the Pololu's onboard switch for external ON-pin control.
- GPIO17 high enables webcam power.
- GPIO17 low disables webcam power.

---

# Camera Streaming

## birdstreamer.service

The USB camera stream is served by `ustreamer` on TCP port `8080`.
The authoritative unit is `pi/deploy/birdstreamer.service`. It deliberately uses
a `/dev/v4l/by-id/` placeholder rather than the unstable `/dev/video0` name. Find
the camera's stable path, replace the placeholder, and install the unit:

```bash
ls -l /dev/v4l/by-id/
sudo install -m 0644 pi/deploy/birdstreamer.service /etc/systemd/system/
sudo systemctl daemon-reload
```

Keep it disabled at boot because the camera is normally off:

```bash
sudo systemctl disable birdstreamer.service
```

Useful commands:

```bash
sudo systemctl start birdstreamer.service
sudo systemctl stop birdstreamer.service
sudo systemctl status birdstreamer.service
journalctl -u birdstreamer.service -f
```

When the camera is powered and `birdstreamer.service` is running, the raw stream is available at:

```text
http://birdhouse.local:8080/stream
```

or:

```text
http://<PI_LAN_IP>:8080/stream
```

Do not enable this service at boot. The camera manager starts and stops it only
when manual viewing or event recording needs the camera.

---

# Camera Control API

`camera_control_server.py` is a persistent Flask service that:

1. Holds GPIO17 high or low for the Pololu.
2. Owns manual sessions, timed sessions, and motion recording.
3. Monitors the AM312 PIR on GPIO27.
4. Powers the camera and waits for USB enumeration.
5. Starts and stops `birdstreamer.service`.
6. Records motion clips from the shared MJPEG stream.
7. Removes camera power after manual sessions and recording have ended.

A long-running process is important. A one-shot Python script releases GPIO when it exits, which can cause the MOSFET to switch off after a second or two.

## API Endpoints

| Endpoint | Method | Action |
|---|---|---|
| `/api/camera/on` | `POST` | Enables camera power and restarts streaming |
| `/api/camera/on-for/<seconds>` | `POST` | Acquires a server-side timed manual lease |
| `/api/camera/heartbeat` | `POST` | Returns status for older dashboards without affecting power |
| `/api/camera/off` | `POST` | Ends all manual sessions, finalizes any current clip and powers down |
| `/api/camera/status` | `GET` | Returns power, mode, owners, recording, and queue status |

The localhost-only `/camera/test-motion` diagnostic simulates a PIR trigger. The
supplied nginx configuration intentionally does not expose it.

Test locally:

```bash
curl -X POST http://127.0.0.1/api/camera/on
curl http://127.0.0.1/api/camera/status
curl -X POST http://127.0.0.1/api/camera/off
```

## camera-control.service

The authoritative unit is `pi/deploy/camera-control.service`. Install and enable
it from the repository root:

```bash
sudo install -m 0644 pi/deploy/camera-control.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now camera-control.service
```

Check it:

```bash
sudo systemctl status camera-control.service
journalctl -u camera-control.service -f
```

## Allow the API to Control birdstreamer.service

The Flask process runs as user `pi`, so it needs passwordless permission to control the streamer service.

Find the systemctl path:

```bash
which systemctl
```

Edit sudoers:

```bash
sudo visudo
```

For a typical Raspberry Pi OS install:

```text
pi ALL=NOPASSWD: /usr/bin/systemctl restart birdstreamer.service, /usr/bin/systemctl stop birdstreamer.service
```

Use the exact path returned by `which systemctl`.

---

# Web UI and Nginx

## Nginx Setup

Install and enable Nginx:

```bash
sudo apt install -y nginx
sudo systemctl enable nginx
sudo systemctl start nginx
```

Copy the webpage to the Nginx root:

```bash
sudo cp ~/birdhouse/pi/web/birdhouse.html /var/www/html/index.html
```

Update the source path if your repository lives elsewhere.

## Proxy the Flask API

Edit `/etc/nginx/sites-available/default`.

Inside its `server { ... }` block, add:

```nginx
location /api/ {
    proxy_pass http://127.0.0.1:5000/;
    proxy_set_header Host $host;
}
```

Validate and reload:

```bash
sudo nginx -t
sudo systemctl restart nginx
```

The page uses the camera status endpoint without heartbeats. Leaving the dashboard open does not extend camera power. The Events link opens the NAS dashboard over Tailscale.

The page uses:

```text
/data/telemetry.json
/api/camera/on
/api/camera/off
/api/camera/status
http://<current-hostname>:8080/stream
```

Using the page's current hostname allows the same `birdhouse.html` to work over LAN and Tailscale.

## Local Web Access

```text
http://birdhouse.local/
http://birdhouse/
http://<PI_LAN_IP>/
```

If you see a cached/old page, use a cache-busting URL:

```text
http://birdhouse/?v=1
```

---

# Remote Access with Tailscale

Install Tailscale:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
```

Authorize the Pi through the URL printed in the terminal.

Check status:

```bash
tailscale status
tailscale ip -4
```

From another device logged into the same Tailscale account:

```text
http://birdhouse/
```

or:

```text
http://<TAILSCALE_IP>/
```

## Local Network Still Works

Tailscale does not disable LAN access.

```bash
hostname -I
```

Typical output:

```text
192.168.x.x 100.x.x.x
```

Usually:

```text
192.168.x.x = local LAN IP
100.x.x.x = Tailscale IP
```

---

# Optional Pi Power Savings

The Pi remains powered to provide telemetry, the website, Tailscale, and camera control. It cannot achieve microcontroller-like sleep current, but these settings can reduce idle consumption.

Edit:

```bash
sudo nano /boot/firmware/config.txt
```

Add:

```ini
# Birdhouse power saving
dtoverlay=disable-bt
hdmi_blanking=2
arm_freq=600
```

Reboot:

```bash
sudo reboot
```

Disable Bluetooth service:

```bash
sudo systemctl disable --now bluetooth
```

Verify:

```bash
systemctl status bluetooth
vcgencmd measure_clock arm
vcgencmd get_throttled
```

Expected CPU clock:

```text
frequency(48)=600000000
```

Healthy voltage/throttling state:

```text
throttled=0x0
```

## Notes

- `arm_freq=600` reduces CPU performance. Remove it if the Pi becomes unreliable or sluggish.
- Disabling Avahi can save a small amount of power but may disable `birdhouse.local`.
- Increasing INA260 telemetry intervals from 5 seconds to 30–60 seconds reduces background activity slightly.
- The largest savings come from leaving the USB camera and IR LEDs off except when needed.

---

# Common Commands

## Services

```bash
sudo systemctl status nginx
sudo systemctl status battery-telemetry.service
sudo systemctl status camera-control.service
sudo systemctl status birdstreamer.service
```

## Logs

```bash
journalctl -u battery-telemetry.service -f
journalctl -u camera-control.service -f
journalctl -u birdstreamer.service -f
```

## Camera and Video Device

```bash
ls /dev/video*
v4l2-ctl --device=/dev/video0 --list-formats-ext
ls -l /dev/v4l/by-id/
```

## Sensor and Power

```bash
i2cdetect -y 1
python3 ~/birdhouse/pi/diagnostics/ina260_test.py
cat /var/www/html/data/telemetry.json
vcgencmd get_throttled
vcgencmd measure_temp
```

## Listening Ports

```bash
sudo ss -tlnp | grep -E "80|8080|5000"
```

---

# Hardware Diagnostic Scripts

Both scripts run continuously until Ctrl-C and are intended to be executed directly
on the Raspberry Pi from the checked-out repository. They do not modify persistent
configuration.

## INA260 voltage/current diagnostic

The INA260 diagnostic reads voltage, current, and power directly from I2C. Stop the
normal telemetry writer first so the diagnostic is the only process polling the
sensor:

```bash
sudo systemctl stop battery-telemetry.service
python3 ~/birdhouse/pi/diagnostics/ina260_test.py
```

Expected output repeats every two seconds:

```text
Voltage: 4.010 V
Current: -185.0 mA
Power:   -0.742 W
------------------------------
```

This project interprets negative current as charging and positive current as
discharging. If the sensor cannot be opened, verify that I2C is enabled and that it
appears—commonly at address `0x40`:

```bash
i2cdetect -y 1
```

Press Ctrl-C when finished, then restore the telemetry service:

```bash
sudo systemctl start battery-telemetry.service
sudo systemctl status battery-telemetry.service
```

## AM312 PIR motion diagnostic

The diagnostic samples the active-high AM312 on BCM GPIO27 with a pull-down
at 10 Hz. It reports raw transitions without confirmation or cooldown. Stop the
camera manager first so two processes do not claim the same GPIO:

```bash
sudo systemctl stop camera-control.service
python3 ~/birdhouse/pi/diagnostics/pir_test.py
```

The script ignores sensor output for ten seconds while the AM312 stabilizes. After
`READY` appears, move across—not directly toward—the sensor's field of view:

```text
Using AM312 active-high PIR on BCM GPIO27
Settling for 10 seconds; ignore motion during this period...
2026-08-01T14:20:12-07:00  READY   initial state: CLEAR
2026-08-01T14:20:18-07:00  MOTION  GPIO went active-high
2026-08-01T14:20:20-07:00  CLEAR   GPIO returned low
```

`MOTION` means the output changed high; `CLEAR` means it returned low. Repeated
movement while the AM312 output remains high does not create additional rising-edge
messages.

Press Ctrl-C to close the GPIO device, then restore normal camera operation:

```bash
sudo systemctl start camera-control.service
sudo systemctl status camera-control.service
```

For alternate wiring or a shorter bench-test settling period:

```bash
python3 ~/birdhouse/pi/diagnostics/pir_test.py --gpio 27 --settle-seconds 2
python3 ~/birdhouse/pi/diagnostics/pir_test.py --help
```

Do not leave either production service stopped after testing. If a script fails
with a GPIO or I2C permission error, run it as the same `pi` user used by the
services and verify that user's hardware-access group membership before resorting
to `sudo`.

---

# Future Improvements

- Add day/night scheduling
- Log telemetry to CSV, SQLite, InfluxDB, or Grafana
- Add alerts for sustained low battery or failed charging
- Replace integrated-IR webcam with a lower-power camera and independently switched IR illuminator
- Add a low-power microcontroller to wake the Pi only when needed
- Add optional periodic health-check stills
- Add a configurable local disk-retention policy

---

# Motion-Triggered Event Recording

The motion-recording implementation keeps the existing webpage and `ustreamer`
feed. `camera-control.service` is the single owner of camera power and coordinates
two kinds of camera use:

- explicit manual use (`On` or `On 5 min`), and
- automatic PIR-triggered event recording.

Viewing the dashboard never keeps the camera on. Explicit On lasts until
Off or battery lockout. Off applies across browsers and ends any active
recording, starting its normal cooldown. The event
recorder reads the existing localhost MJPEG stream, so it does not open
`/dev/video*` or compete with the webpage for the webcam.

## AM312 PIR wiring

The referenced HiLetgo module is an **AM312** active-high PIR module. It accepts a
2.7-12 V supply. Powering it from 3.3 V keeps both its supply and digital output in
the Raspberry Pi's safe logic range.

| AM312 | Raspberry Pi |
|---|---|
| `VCC` / `+` | 3.3 V, physical pin 1 or 17 |
| `OUT` | GPIO27, physical pin 13 |
| `GND` / `-` | Ground, for example physical pin 14 |

Confirm the labels printed on the specific board before applying power; clone
board pin order can vary. Do not power the output above 3.3 V. PIR sensors detect
changes in heat, and a small bird is a harder target than a person, so placement
and real-world sensitivity testing are important. Aim across the bird's expected
path rather than directly toward it where possible.

At startup, the service ignores the PIR for ten seconds to let it settle. GPIO,
settling time and recording settings are configurable in `/etc/birdhouse.env`.
Restart `camera-control.service` after editing. The defaults are

```ini
BIRDHOUSE_PIR_CONFIRM_SECONDS=0.5
BIRDHOUSE_PIR_COOLDOWN_SECONDS=120
BIRDHOUSE_MOTION_TAIL_SECONDS=10
BIRDHOUSE_MAX_CLIP_SECONDS=60
```

Confirmation filters short glitches. A full pulse from outside the birdhouse
can still trigger a recording. The dashboard shows the current PIR state and
remaining cooldown. Manual controls bypass cooldown and respect battery lockout.
The test-motion endpoint skips signal confirmation and returns HTTP 429 during cooldown.

The standalone test procedure is documented under
[Hardware Diagnostic Scripts](#hardware-diagnostic-scripts).

## Recording lifecycle

1. A signal held high for 0.5 seconds triggers once until it goes low again.
2. If needed, GPIO17 powers the USB camera and the manager waits for enumeration.
3. `birdstreamer.service` starts and remains the only process opening the webcam.
4. `ffmpeg` copies the localhost MJPEG feed into a Matroska event clip.
5. Each confirmed event resets the 10-second inactivity deadline.
6. At 60 seconds or inactivity, the clip ends and a 120-second cooldown begins. Motion during cooldown is discarded.
7. The finalized `.mkv` and `.json` sidecar are atomically placed in `queued/`.
8. Camera power is removed unless a manual session still needs it.

Because the camera starts cold, the first several seconds after a trigger cannot
be captured. Mounting the PIR where it sees an approaching bird provides useful
lead time. Pre-roll would require leaving a camera capture pipeline powered.

## Install the motion services

Use a stable camera device path:

```bash
ls -l /dev/v4l/by-id/
```

Replace `/dev/v4l/by-id/BIRDHOUSE_CAMERA` in
`pi/deploy/birdstreamer.service` with the actual path. Then install the files
from the repository root:

```bash
sudo install -d -o pi -g pi /var/lib/birdhouse/events
sudo install -m 0644 pi/deploy/birdstreamer.service /etc/systemd/system/
sudo install -m 0644 pi/deploy/camera-control.service /etc/systemd/system/
sudo install -m 0644 pi/deploy/battery-telemetry.service /etc/systemd/system/
sudo install -m 0644 pi/deploy/birdhouse-uploader.service /etc/systemd/system/
sudo install -m 0644 pi/deploy/birdhouse.env.example /etc/birdhouse.env
sudo systemctl daemon-reload
sudo systemctl disable birdstreamer.service
sudo systemctl enable --now camera-control.service
sudo systemctl enable birdhouse-uploader.service
```

Copy `pi/deploy/nginx-birdhouse-api.conf` into the nginx server configuration. The
existing broad `/api/` proxy also remains compatible. Copy the updated
`pi/web/birdhouse.html` to `/var/www/html/index.html` as before.

The sudoers rule for the `pi` user remains narrowly scoped to restarting and
stopping `birdstreamer.service`.

To simulate a trigger locally on the Pi without touching GPIO:

```bash
curl -X POST http://127.0.0.1:5000/camera/test-motion
```

That diagnostic route is intentionally excluded from the supplied nginx proxy.

## Local queue and homelab upload

Completed events are stored under:

```text
/var/lib/birdhouse/events/
├── recording/   # incomplete/current recordings
└── queued/      # finalized .mkv clips and .json metadata
```

The uploader is safe to install before the homelab endpoint exists. If
`BIRDHOUSE_UPLOAD_URL` is blank, it checks `~/.config/birdhouse/uploader.json`
for `url` and `token` under the service account. Keep the file private (0600).
Without either configuration it exits without modifying the queue. For a fresh install, set these values in `/etc/birdhouse.env` and start the service:

```text
BIRDHOUSE_UPLOAD_URL=http://<NAS_TAILSCALE_IP>:8000/api/birdhouse/events
BIRDHOUSE_UPLOAD_TOKEN=replace-with-a-secret
```

```bash
sudo systemctl enable --now birdhouse-uploader.service
```

The receiver contract is a multipart `POST` containing `metadata` (JSON)
and `clip` (Matroska video). The uploader supplies the event ID as an
`Idempotency-Key` header and an optional bearer token. It deletes both local files only
after the receiver returns JSON with `ok: true`, a matching `event_id`, a matching SHA-256 digest, and either HTTP 201 with `duplicate: false` or HTTP 200 with `duplicate: true`.
Redirects, invalid acknowledgements and errors leave both files queued for retry.

For a nonempty clip with an empty sidecar, a timestamp and ID are recovered
from a standard recorder filename for the request only. The original pair is removed after confirmation. Empty clips stay queued. Use `--one EVENT_ID` for a single upload when the regular uploader is stopped. A spool lock prevents concurrent uploaders.

The service runs as `pi`, and the settings file belongs to that account. There is no age-based deletion of unconfirmed uploads. Monitor SD space and back up the NAS separately. The upload acknowledgement confirms storage before
thumbnail processing or analysis.

The matching deployable receiver lives in the repository's `homelab/` directory.
See `../homelab/README.md` for Docker Compose installation, authentication, storage,
dashboard, processing-worker, backup, and Pi connection instructions.
