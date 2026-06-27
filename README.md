Solar-Powered Birdhouse Camera

A solar-powered birdhouse camera built around a Raspberry Pi Zero 2 W, USB infrared webcam, INA260 current/voltage monitor, Raspberry Pi-hosted status page, and Tailscale remote access.

The system is designed to remain reachable for telemetry and control while minimizing power use. The USB webcam and its integrated IR LEDs are switched through a Pololu MOSFET power switch and can be enabled manually from the web UI or temporarily enabled for five minutes.

Features
Live USB webcam stream over Wi-Fi
Day/night webcam with integrated IR illumination
Raspberry Pi-hosted webpage for live viewing and system status
Remote access over Tailscale without router port forwarding
INA260 battery voltage, current, and power telemetry over I2C
Battery health/status labels based on measured voltage
Charging/discharging indication based on battery current direction
GPIO-controlled webcam power using a Pololu #2814 MOSFET switch
Camera power controls in the webpage:
On
Off
On for 5 minutes
Camera stream is stopped when the camera is off to save power
Optional Pi power-saving configuration:
Bluetooth disabled
HDMI blanking
Reduced CPU clock
System Architecture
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
Hardware
Core Hardware
Component	Notes
Raspberry Pi Zero 2 W	Main computer, web server, telemetry host, and camera controller
MicroSD card	Raspberry Pi OS Lite recommended
USB webcam with IR LEDs	Arducam-style UVC webcam with integrated IR illumination
USB OTG adapter	Required for connecting a USB webcam to the Pi Zero 2 W
Solar charge manager	Charges the battery from the solar panel and provides regulated output
Single-cell Li-ion battery / 18650 pack	Battery source monitored by INA260
Solar panel	Sized for expected daily energy use
INA260 I2C current/voltage sensor	Measures battery voltage, charge/discharge current, and power
Pololu #2814 MOSFET switch	GPIO-controlled high-side switch for webcam USB 5 V
Wiring, terminals, enclosure, and strain relief	Use appropriately sized wire for battery and camera current
Important Power Note

The USB webcam and integrated IR LEDs draw substantially more power than the Pi alone. In this project, continuous camera operation was not sustainable from the available solar panel and battery setup.

The intended operating mode is:

Pi, telemetry, webpage, and Tailscale: always on
Webcam and IR LEDs: off by default
Camera: turned on manually or for a short timed session
Software Components
Component	Purpose
Raspberry Pi OS Lite	Base operating system
ustreamer	Publishes the USB webcam MJPEG stream on port 8080
Nginx	Hosts the webpage and proxies camera-control API requests
Flask	Local API used by the webpage to turn camera power on/off
Tailscale	Secure remote access without exposing the Pi to the public internet
adafruit-circuitpython-ina260	Reads INA260 battery telemetry over I2C
gpiozero	Controls GPIO17, which drives the Pololu MOSFET switch
i2c-tools	Verifies I2C sensor visibility and addresses
v4l-utils	Inspects webcam formats and video devices
Repository Files

Current expected repository contents:

birdhouse/
├── README.md
├── birdhouse.html
├── write_battery_telemetry.py
├── ina260_test.py
└── camera_control_server.py

Recommended additions:

birdhouse/
├── systemd/
│   ├── battery-telemetry.service
│   ├── birdstreamer.service
│   └── camera-control.service
├── nginx/
│   └── birdhouse-nginx.conf
└── docs/
    ├── wiring.md
    └── screenshots/

The older camera_power.py helper is no longer needed. Camera GPIO control is now handled directly by the long-running camera_control_server.py process.

Raspberry Pi Setup
1. Install Base Packages
sudo apt update
sudo apt upgrade -y

sudo apt install -y \
  nginx \
  ustreamer \
  v4l-utils \
  i2c-tools \
  python3-pip \
  python3-gpiozero

Install Python packages:

python3 -m pip install --break-system-packages \
  adafruit-circuitpython-ina260 \
  flask
Enable I2C

Enable I2C:

sudo raspi-config

Navigate to:

Interface Options → I2C → Enable

Reboot:

sudo reboot

After reboot, verify the INA260 is visible:

i2cdetect -y 1

The INA260 commonly appears at:

0x40
USB Webcam Setup

Connect the webcam through the Pi Zero 2 W USB/OTG data port.

Verify the webcam is recognized:

lsusb
ls /dev/video*

Inspect supported video formats:

v4l2-ctl --device=/dev/video0 --list-formats-ext

The webcam used in this project supports MJPEG, which is preferred because the webcam performs image compression instead of requiring the Pi to process raw video.

Typical supported stream configuration:

1280x720
15 FPS
MJPEG
Webcam Stream Service

The webcam stream is served by ustreamer through a systemd service named:

birdstreamer.service

Example service file:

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

Install it:

sudo nano /etc/systemd/system/birdstreamer.service

Paste the service file, then run:

sudo systemctl daemon-reload
sudo systemctl disable birdstreamer.service

The service should remain disabled at boot because the camera is normally powered off. It is started automatically by the camera-control API only after the webcam receives power.

Useful commands:

sudo systemctl start birdstreamer.service
sudo systemctl stop birdstreamer.service
sudo systemctl status birdstreamer.service
journalctl -u birdstreamer.service -f

When camera power is on, the raw stream should be available at:

http://birdhouse.local:8080/stream

or:

http://<PI_LAN_IP>:8080/stream

or over Tailscale:

http://birdhouse:8080/stream
INA260 Wiring
Raspberry Pi I2C Wiring
INA260 Pin	Raspberry Pi Zero 2 W Pin
VCC	3.3 V, physical pin 1
GND	Ground, physical pin 6
SDA	GPIO2 / SDA, physical pin 3
SCL	GPIO3 / SCL, physical pin 5

Use 3.3 V for INA260 logic power so the I2C bus remains compatible with the Pi GPIO voltage level.

Battery Current Path

The INA260 must be placed in series with the battery positive lead.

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

The exact current sign depends on physical orientation. In this project, the wiring convention is:

Negative current = battery charging
Positive current = battery discharging

The telemetry code treats current more negative than approximately -20 mA as charging.

INA260 Test

Run:

python3 ~/ina260_test.py

Expected output resembles:

Voltage: 4.010 V
Current: -185.0 mA
Power:   -0.742 W
Battery Telemetry

write_battery_telemetry.py reads the INA260 and writes JSON for the webpage.

Expected telemetry path:

/var/www/html/data/telemetry.json

Create the writable data directory:

sudo mkdir -p /var/www/html/data
sudo chown -R pi:pi /var/www/html/data

Example output:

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
Battery Status Thresholds

These thresholds are intended for a single-cell Li-ion battery and are approximate. Voltage under load or during charging is not a precise state-of-charge measurement.

Battery Voltage	Status
>= 4.20 V	Full
>= 3.70 V	Nominal
>= 3.40 V	Getting low
>= 3.20 V	Very low
>= 3.00 V	Critical
< 3.00 V	Stop / protect battery
Battery Telemetry Service

Create:

sudo nano /etc/systemd/system/battery-telemetry.service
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

Enable and start:

sudo systemctl daemon-reload
sudo systemctl enable battery-telemetry.service
sudo systemctl start battery-telemetry.service

Check status:

sudo systemctl status battery-telemetry.service
journalctl -u battery-telemetry.service -f

Verify the webpage data file:

cat /var/www/html/data/telemetry.json
Pololu #2814 MOSFET Switch Wiring

The Pololu #2814 is used as a high-side switch for webcam USB power.

Only the USB 5 V line is switched. USB ground and data lines remain connected.

Power Wiring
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
GPIO Control Wiring
Raspberry Pi GPIO17, physical pin 11
    │
    └──> Pololu ON

Raspberry Pi ground
    │
    └──> Pololu GND

The Pi ground, Pololu ground, and webcam USB ground must share a common reference.

Important Notes
Use the Pololu ON input for GPIO control.
Do not switch USB D+ or D- through the MOSFET board.
Do not use a low-side MOSFET switch for the webcam USB ground.
Set the Pololu onboard switch position so the ON input controls the power state.
GPIO17 high turns the webcam power on.
GPIO17 low turns the webcam power off.
Why Camera Power Must Be Controlled by a Long-Running Service

A short-lived Python script can briefly set GPIO17 high, then release the GPIO when the script exits. This causes the Pololu switch to turn off after a second or two.

The fix is for the always-running Flask control service to own GPIO17 continuously.

camera_control_server.py performs all camera power control directly and should remain running as a systemd service.

Do not use the older camera_power.py helper.

Camera Control API

The Flask service runs locally on:

127.0.0.1:5000

Nginx proxies browser requests from /api/ to Flask.

Available endpoints:

Endpoint	Method	Description
/api/camera/on	POST	Enables camera power, waits for USB enumeration, starts birdstreamer.service
/api/camera/off	POST	Stops birdstreamer.service, then disables camera power
/api/camera/status	GET	Returns camera power state

Test locally on the Pi:

curl -X POST http://127.0.0.1/api/camera/on
curl http://127.0.0.1/api/camera/status
curl -X POST http://127.0.0.1/api/camera/off
Camera Control Service

Create:

sudo nano /etc/systemd/system/camera-control.service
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

Enable and start:

sudo systemctl daemon-reload
sudo systemctl enable camera-control.service
sudo systemctl start camera-control.service

Check logs:

sudo systemctl status camera-control.service
journalctl -u camera-control.service -f
Passwordless Stream-Service Control

The Flask process runs as user pi and needs permission to control birdstreamer.service.

Check the systemctl path:

which systemctl

Then edit sudoers safely:

sudo visudo

For a typical Raspberry Pi OS installation:

pi ALL=NOPASSWD: /usr/bin/systemctl restart birdstreamer.service, /usr/bin/systemctl stop birdstreamer.service

Use the path returned by which systemctl.

Nginx Setup

Install and enable Nginx:

sudo apt install -y nginx
sudo systemctl enable nginx
sudo systemctl start nginx

The webpage is hosted at:

/var/www/html/index.html

Copy the repository webpage into the web root:

sudo cp ~/birdhouse/birdhouse.html /var/www/html/index.html

If your repository lives somewhere else, update the source path accordingly.

Nginx API Proxy

Edit:

sudo nano /etc/nginx/sites-available/default

Inside the server { ... } block, add:

location /api/ {
    proxy_pass http://127.0.0.1:5000/;
    proxy_set_header Host $host;
}

Test and reload:

sudo nginx -t
sudo systemctl restart nginx

The page should be available locally at:

http://birdhouse.local/

or:

http://<PI_LAN_IP>/
Web UI Behavior

birdhouse.html provides:

Live camera stream when the camera is powered on
“Camera is powered off to save battery” message when the camera is off
Camera On button
Camera Off button
Camera On 5 min button
Local Pacific time
Battery voltage and voltage-status label
Solar charging / idle / discharging state
Battery current and power

The webpage uses:

/data/telemetry.json
/api/camera/on
/api/camera/off
/api/camera/status
http://<current-hostname>:8080/stream

Because the camera stream uses the current webpage hostname, the page works through both local networking and Tailscale.

Tailscale Remote Access

Tailscale provides private remote access without router port forwarding.

Install Tailscale:

curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up

Authorize the device in the Tailscale login flow.

Check status:

tailscale status
tailscale ip -4

From another device signed into the same Tailscale account:

http://birdhouse/

or:

http://<TAILSCALE_IP>/

Do not expose the raw webcam stream or camera-control endpoints directly to the public internet.

Local Network Access

Tailscale does not remove local access.

Find local IP addresses:

hostname -I

Typical output includes:

192.168.x.x 100.x.x.x

Usually:

192.168.x.x = local LAN address
100.x.x.x = Tailscale address

Local access examples:

http://birdhouse.local/
http://birdhouse/
http://192.168.x.x/

Raw stream while camera power is on:

http://birdhouse.local:8080/stream
Optional Pi Power Saving

The Pi remains online for Tailscale access, webpage hosting, battery telemetry, and remote camera control. It cannot achieve microcontroller-like sleep current, but several settings can reduce idle power.

Edit:

sudo nano /boot/firmware/config.txt

Add:

# Birdhouse power saving
dtoverlay=disable-bt
hdmi_blanking=2
arm_freq=600

Reboot:

sudo reboot

Disable Bluetooth services:

sudo systemctl disable --now bluetooth

Verify:

systemctl status bluetooth
vcgencmd measure_clock arm
vcgencmd get_throttled

Expected CPU clock with the configuration above:

frequency(48)=600000000

Expected healthy voltage/throttling state:

throttled=0x0
Notes
arm_freq=600 reduces CPU performance. Remove it if video control, Tailscale, or webpage responsiveness becomes unreliable.
Disabling avahi-daemon can save some resources, but will likely remove birdhouse.local hostname discovery.
Reducing telemetry updates from every 5 seconds to every 30–60 seconds slightly reduces background activity.
The largest power savings come from keeping the USB webcam and IR LEDs off when not actively needed.
Common Commands
Check Services
sudo systemctl status nginx
sudo systemctl status battery-telemetry.service
sudo systemctl status camera-control.service
sudo systemctl status birdstreamer.service
View Logs
journalctl -u battery-telemetry.service -f
journalctl -u camera-control.service -f
journalctl -u birdstreamer.service -f
Check Camera Device
ls /dev/video*
v4l2-ctl --device=/dev/video0 --list-formats-ext
Check I2C Sensor
i2cdetect -y 1
python3 ~/ina260_test.py
Check Battery Telemetry
cat /var/www/html/data/telemetry.json
Check Power/Undervoltage Status
vcgencmd get_throttled
vcgencmd measure_temp
Check Listening Web/Stream Ports
sudo ss -tlnp | grep -E "80|8080|5000"
Troubleshooting
Webpage Shows an Older Version

The root URL serves:

/var/www/html/index.html

If the updated page exists only as birdhouse.html, copy it:

sudo cp /var/www/html/birdhouse.html /var/www/html/index.html

Use a cache-busting URL while testing:

http://birdhouse/?v=1

Increase the version number whenever needed.

Battery Telemetry Does Not Display

Check that the script and webpage use the same path:

/var/www/html/data/telemetry.json

Check:

ls -l /var/www/html/data/telemetry.json
cat /var/www/html/data/telemetry.json
sudo systemctl status battery-telemetry.service

Ensure the directory is writable by user pi:

sudo mkdir -p /var/www/html/data
sudo chown -R pi:pi /var/www/html/data
Camera Turns On Briefly Then Turns Off

This normally means GPIO control is being performed by a short-lived script that exits and releases the pin.

Use the persistent camera-control.service / camera_control_server.py configuration. The long-running Flask process must own GPIO17 continuously.

Camera Stream Does Not Work

Check:

sudo systemctl status birdstreamer.service
sudo ss -tlnp | grep 8080
ls /dev/video*

The stream only works when:

Camera power is on
GPIO17 is high
Pololu VIN has sufficient voltage
The webcam is detected
birdstreamer.service is running
Port 8080 is listening
Camera Does Not Reappear at /dev/video0

After USB power cycling, a webcam can occasionally reappear under a different /dev/videoX path.

Use a stable device path where possible:

ls -l /dev/v4l/by-id/

Then update birdstreamer.service to use the matching /dev/v4l/by-id/... device path rather than /dev/video0.

Webpage Displays Â· Instead of ·

Add UTF-8 encoding near the top of the <head> section:

<meta charset="UTF-8">

For maximum compatibility, plain hyphens can also be used instead of special separator characters.

Security Notes
Do not port-forward the Pi web server or raw camera stream directly to the public internet.
Keep Tailscale enabled for remote access.
Restrict physical access to the battery, wiring, and Pi enclosure.
Use a weather-resistant enclosure and cable glands for outdoor operation.
Use appropriately sized wire and secure terminals for battery and load paths.
Do not run high-current battery/load wiring through breadboards.
The Raspberry Pi GPIO pins are 3.3 V logic only.
