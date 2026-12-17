#!/usr/bin/env bash
# Install the Camera Control panel:
#  - copies src/camera_control.py into the recorder's install directory,
#  - adds a polkit rule so this user can start/stop/restart camera.service
#    without a password (needed by the panel's buttons),
#  - adds a "Camera Control" launcher to the desktop and the app menu.
set -euo pipefail

REPO_ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
INSTALL_DIR="${D456_INSTALL_DIR:-$HOME/python_code}"
SERVICE_NAME="camera.service"
RULE_FILE="/etc/polkit-1/rules.d/50-camera-service.rules"
TARGET_USER="$(id -un)"

if [[ "$TARGET_USER" == "root" ]]; then
  echo "Run this as your normal user (it uses sudo where needed)." >&2
  exit 1
fi
if [[ ! -f "$INSTALL_DIR/D456_pig_recorder.py" ]]; then
  echo "Install the recorder first: ./scripts/install_recorder.sh" >&2
  exit 1
fi

install -m 0755 "$REPO_ROOT/src/camera_control.py" "$INSTALL_DIR/camera_control.py"

echo "Allowing $TARGET_USER to start/stop $SERVICE_NAME without a password"
sudo tee "$RULE_FILE" > /dev/null <<EOF
// Installed by piglet-monitoring scripts/install_control_panel.sh.
// Lets $TARGET_USER start, stop and restart $SERVICE_NAME without a password.
polkit.addRule(function(action, subject) {
    if (action.id == "org.freedesktop.systemd1.manage-units" &&
        action.lookup("unit") == "$SERVICE_NAME" &&
        subject.user == "$TARGET_USER") {
        var verb = action.lookup("verb");
        if (verb == "start" || verb == "stop" || verb == "restart") {
            return polkit.Result.YES;
        }
    }
});
EOF
sudo chmod 0644 "$RULE_FILE"

LAUNCHER_CONTENT="[Desktop Entry]
Type=Application
Name=Camera Control
Comment=Start/stop recording and aim the camera with a live view
Exec=/usr/bin/python3 $INSTALL_DIR/camera_control.py
Icon=camera-video
Terminal=false
Categories=Utility;"

mkdir -p "$HOME/.local/share/applications" "$HOME/Desktop"
printf '%s\n' "$LAUNCHER_CONTENT" > "$HOME/.local/share/applications/camera-control.desktop"
printf '%s\n' "$LAUNCHER_CONTENT" > "$HOME/Desktop/camera-control.desktop"
chmod 0755 "$HOME/Desktop/camera-control.desktop"

echo
echo "Camera Control installed."
echo "Open it from the desktop icon or the app menu (Accessories)."
