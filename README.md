# Raspberry Pi 5 + RealSense D456 Recorder

A headless Intel RealSense D456 recorder and watchdog for Raspberry Pi 5.

## Features

- Keeps the D456 pipeline open continuously.
- Starts a 20-second capture at `:00` and `:30` of every minute.
- Saves RGB, colorized depth, and infrared video at 5 FPS.
- Saves an emitter-OFF infrared snapshot immediately before each recording.
- Saves camera calibration metadata and DM point-cloud MAT data.
- Restarts the D456 capture subprocess after a crash or native SDK stall.
- Restarts the main recorder if it exits unexpectedly.
- Supports SSH-only and systemd operation without a monitor or desktop login.

The default deployment configuration is:

```python
ENABLE_ARDUCAM = False
ENABLE_HIGH_RATE_CLIPS = False
RECORD_VDA = False
```

`v4l2_sequence_capture.py` is retained for optional future Arducam support. It is not loaded while `ENABLE_ARDUCAM` is `False`.

## Tested Environment

- Raspberry Pi 5
- 64-bit Raspberry Pi OS / Debian 13
- Python 3.13
- Intel RealSense D456 connected through USB 3.2
- librealsense `v2.59.2`, built with the RSUSB backend
- D456 firmware `5.16.0.1`, verified with simultaneous depth, color, and infrared capture
- Intel RealSense D435 and D436 (firmware `5.17.3.10`) on Debian 12 / Python 3.11. These cameras have no 5 FPS mode, so they stream at 15 FPS and clips are still saved at 5 FPS.

The librealsense `v2.59.2` release notes recommend D456 USB firmware `5.17.3.10` or later. Firmware updates are deliberately excluded from the automated installer because power or USB interruption during an update can damage the device configuration.

## Documentation

1. [Installation from a blank SD card](docs/INSTALL.md)
2. [Operation, logs, and service management](docs/OPERATIONS.md)
3. [Troubleshooting](docs/TROUBLESHOOTING.md)

## Clone the Repository

```bash
git clone https://github.com/Smart-Swine/piglet-monitoring.git
cd piglet-monitoring
```

## Repository Layout

```text
src/
  D456_pig_recorder.py
  monitor_d456_rgb_recorder.py
  camera_control.py
  v4l2_sequence_capture.py
scripts/
  build_librealsense.sh
  install_recorder.sh
  install_control_panel.sh
  uninstall_recorder.sh
  run_preview.sh
  enable_preview_autostart.sh
  disable_preview_autostart.sh
  smoke_test.py
systemd/
  camera.service.in
docs/
  INSTALL.md
  OPERATIONS.md
  TROUBLESHOOTING.md
```

## Data Directory

Data is saved by default under:

```text
~/Pictures/farrow_data/
```

Override the location with:

```bash
export D456_DATA_ROOT=/path/to/data
```

Recordings and calibration files may contain experimental data and camera serial numbers. They are excluded by `.gitignore` and should not be committed to a public repository.

## Choose a Launch Mode

The installer creates a systemd service that starts the watchdog at boot:

```text
Raspberry Pi boot
  -> camera.service
  -> monitor_d456_rgb_recorder.py
  -> D456_pig_recorder.py
```

The service is installed but not enabled automatically. Complete a manual recording test first, then enable it:

```bash
sudo systemctl enable --now camera.service
```

This headless mode is recommended for unattended operation. It does not open a terminal or video preview.

For a visible terminal and `RealSense Depth` preview after graphical login, use desktop autostart instead:

```bash
chmod +x scripts/enable_preview_autostart.sh scripts/run_preview.sh
./scripts/enable_preview_autostart.sh
sudo systemctl disable --now camera.service
```

Do not enable both modes at the same time. To switch back:

```bash
./scripts/disable_preview_autostart.sh
sudo systemctl enable --now camera.service
```

## Camera Control Panel

A small desktop app for the Pi's screen. It starts and stops recording, shows the camera status and a frame from the last saved clip, and has a live view (color and depth with crosshairs and the distance at the center) for aiming the camera. Live view pauses recording while it is open and resumes it afterwards.

Install it after the recorder:

```bash
./scripts/install_control_panel.sh
```

This copies `camera_control.py` to the install directory, adds a **Camera Control** icon to the desktop and app menu, and installs a polkit rule (`/etc/polkit-1/rules.d/50-camera-service.rules`) that lets the current user start, stop and restart `camera.service` without a password. Turning autostart on or off still requires `sudo systemctl enable|disable camera.service`.

## Important Notes

- Connect the D456 directly to a Raspberry Pi 5 USB 3 port with a reliable USB 3 cable.
- RealSense Viewer may fail with a GLX 1.3 error inside RealVNC Virtual Mode. This does not affect headless Python capture.
- Test `D456_pig_recorder.py` manually before enabling the watchdog service.
- The watchdog redirects recorder output to log files; it does not provide a full graphical recording interface.

## Upstream Documentation

- [Raspberry Pi headless setup](https://www.raspberrypi.com/documentation/computers/getting-started.html)
- [librealsense Linux installation](https://github.com/realsenseai/librealsense/blob/master/doc/installation.md)
- [librealsense RSUSB backend](https://github.com/realsenseai/librealsense/blob/master/doc/installation_jetson.md)
- [librealsense v2.59.2 release](https://github.com/realsenseai/librealsense/releases/tag/v2.59.2)

## License

[MIT License](LICENSE)

