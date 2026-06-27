# Solar-Powered Birdhouse Camera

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

> **Safety:** Do not route high-current battery/load wiring through breadboards. Use secure terminals, solder joints, and suitable wire gauge.

---

## Repository Layout

Current project files:

```text
birdhouse/
├── README.md
├── birdhouse.html
├── write_battery_telemetry.py
├── ina260_test.py
└── camera_control_server.py
```

Recommended future additions:

```text
birdhouse/
├── systemd/
│   ├── battery-telemetry.service
│   ├── birdstreamer.service
│   └── camera-control.service
├── nginx/
│   └── default
└── docs/
    └── wiring.md
```

> The older `camera_power.py` helper is no longer needed. `camera_control_server.py` is the persistent process that owns GPIO17 and keeps the MOSFET enabled between requests.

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

```bash
python3 ~/ina260_test.py
```

Example:

```text
Voltage: 4.010 V
Current: -185.0 mA
Power:   -0.742 W
```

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

### battery-telemetry.service

Create `/etc/systemd/system/battery-telemetry.service`:

```ini
[Unit]
Description=Birdhouse Battery Telemetry Writer
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=/home/pi
Environment=HOME=/home/pi
ExecStart=/usr/bin/python3 /home/pi/write_battery_telemetry.py
Restart=always
RestartSec=5
User=pi

[Install]
WantedBy=multi-user.target
```

Enable it:

```bash
sudo systemctl daemon-reload
sudo systemctl enable battery-telemetry.service
sudo systemctl start battery-telemetry.service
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
- Never connect 5 V to a Raspberry Pi GPIO.
- Ensure Pololu VIN remains above its required operating voltage during webcam startup.

---

# Camera Streaming

## birdstreamer.service

The USB camera stream is served by `ustreamer` on TCP port `8080`.

Create `/etc/systemd/system/birdstreamer.service`:

```ini
[Unit]
Description=Birdhouse USB Webcam Stream
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=/usr/bin/ustreamer \
  --device /dev/video0 \
  --format MJPEG \
  --resolution 1280x720 \
  --desired-fps 15 \
  --host 0.0.0.0 \
  --port 8080
Restart=on-failure
RestartSec=5
User=pi

[Install]
WantedBy=multi-user.target
```

Load it:

```bash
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

> After USB power cycling, a webcam may occasionally return as a different `/dev/videoX` device. For a more robust configuration, use the stable path shown by `ls -l /dev/v4l/by-id/` in the `ExecStart` command.

---

# Camera Control API

`camera_control_server.py` is a persistent Flask service that:

1. Holds GPIO17 high or low for the Pololu.
2. Enables camera power.
3. Waits for USB camera enumeration.
4. Restarts `birdstreamer.service`.
5. Stops `birdstreamer.service` before disabling camera power.

A long-running process is important. A one-shot Python script releases GPIO when it exits, which can cause the MOSFET to switch off after a second or two.

## API Endpoints

| Endpoint | Method | Action |
|---|---|---|
| `/api/camera/on` | `POST` | Enables camera power and restarts streaming |
| `/api/camera/off` | `POST` | Stops streaming and removes camera power |
| `/api/camera/status` | `GET` | Returns current camera power state |

Test locally:

```bash
curl -X POST http://127.0.0.1/api/camera/on
curl http://127.0.0.1/api/camera/status
curl -X POST http://127.0.0.1/api/camera/off
```

## camera-control.service

Create `/etc/systemd/system/camera-control.service`:

```ini
[Unit]
Description=Birdhouse Camera Control API
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=/home/pi
Environment=HOME=/home/pi
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/python3 /home/pi/camera_control_server.py
Restart=always
RestartSec=5
User=pi

[Install]
WantedBy=multi-user.target
```

Enable it:

```bash
sudo systemctl daemon-reload
sudo systemctl enable camera-control.service
sudo systemctl start camera-control.service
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
sudo cp ~/birdhouse/birdhouse.html /var/www/html/index.html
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
python3 ~/ina260_test.py
cat /var/www/html/data/telemetry.json
vcgencmd get_throttled
vcgencmd measure_temp
```

## Listening Ports

```bash
sudo ss -tlnp | grep -E "80|8080|5000"
```

---

# Troubleshooting

## Battery Telemetry Missing in the Page

Ensure both the script and the webpage use:

```text
/var/www/html/data/telemetry.json
```

Check:

```bash
ls -l /var/www/html/data/telemetry.json
cat /var/www/html/data/telemetry.json
sudo systemctl status battery-telemetry.service
```

Ensure permissions:

```bash
sudo mkdir -p /var/www/html/data
sudo chown -R pi:pi /var/www/html/data
```

## Page Shows an Old Layout

The root URL serves:

```text
/var/www/html/index.html
```

Copy the latest HTML file:

```bash
sudo cp /var/www/html/birdhouse.html /var/www/html/index.html
```

Then use a cache-busting URL:

```text
http://birdhouse/?v=2
```

## Camera Turns On Briefly, Then Turns Off

This usually means GPIO control is happening in a short-lived process. Ensure `camera_control_server.py` is running under `camera-control.service` and owns GPIO17 continuously.

```bash
sudo systemctl status camera-control.service
```

## Camera Stream Does Not Work

Check:

```bash
sudo systemctl status birdstreamer.service
sudo ss -tlnp | grep 8080
ls /dev/video*
```

The stream requires:

```text
Camera power enabled
GPIO17 high
Adequate voltage at Pololu VIN
Webcam detected by Linux
birdstreamer.service running
Port 8080 listening
```

## Webcam Is Not `/dev/video0` After a Power Cycle

USB device numbering can change after cycling webcam power. Check:

```bash
ls -l /dev/v4l/by-id/
```

Update `birdstreamer.service` to use the stable `/dev/v4l/by-id/...` camera path instead of `/dev/video0`.

## `Â·` Appears in the Web Page

Ensure `birdhouse.html` includes this near the top of `<head>`:

```html
<meta charset="UTF-8">
```

---

# Security Notes

- Do not port-forward the Pi web server, camera stream, or API to the public internet.
- Use Tailscale for remote access.
- Secure the Pi and battery system in an appropriate weather-resistant enclosure.
- Protect wiring from moisture, strain, and animal damage.
- Raspberry Pi GPIO pins use 3.3 V logic only.

---

# Future Improvements

- Add battery-voltage lockout to block camera activation at low battery voltage
- Add automatic camera shutdown after a configurable interval server-side
- Add day/night scheduling
- Log telemetry to CSV, SQLite, InfluxDB, or Grafana
- Add alerts for sustained low battery or failed charging
- Replace integrated-IR webcam with a lower-power camera and independently switched IR illuminator
- Add a low-power microcontroller to wake the Pi only when needed
- Increase solar panel and/or battery capacity
- Add still-image capture or motion-triggered capture instead of continuous streaming
