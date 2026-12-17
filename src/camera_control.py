#!/usr/bin/env python3
"""Camera Control: start/stop the recorder service and a live view for aiming.

- Start / Stop control the recorder's systemd service (camera.service).
- Live view shows color and depth side by side so the camera can be aimed.
  Only one program can use the camera at a time, so live view pauses
  recording while it is open and resumes it afterwards.
- While recording, the window shows a frame from the last finished clip.

Starting and stopping the service without a password needs the polkit rule
installed by scripts/install_control_panel.sh.
"""

import base64
import os
import subprocess
import threading
import time
import tkinter as tk
from tkinter import messagebox

import cv2
import numpy as np

SERVICE = os.environ.get("CAMERA_SERVICE", "camera.service")
INSTALL_DIR = os.environ.get(
    "D456_INSTALL_DIR", os.path.expanduser("~/python_code")
)
HEALTH_FILE = os.path.join(INSTALL_DIR, "recorder_camera_health.status")
RECORDER_LOG = os.path.join(INSTALL_DIR, "D456_recorder_output.log")
DATA_ROOT = os.environ.get(
    "D456_DATA_ROOT", os.path.expanduser("~/Pictures/farrow_data")
)

STREAM_W, STREAM_H, STREAM_FPS = 848, 480, 15
VIEW_W = 560  # display width of each image (color and depth)
VIEW_H = VIEW_W * STREAM_H // STREAM_W

GREEN, RED, GREY, BLUE = "#1a9c3e", "#c62828", "#757575", "#1565c0"


# --------------------------------------------------------------------------
# Service and recorder status
# --------------------------------------------------------------------------

def service_state():
    result = subprocess.run(
        ["systemctl", "is-active", SERVICE], capture_output=True, text=True
    )
    return result.stdout.strip() or "unknown"


def service_command(verb):
    """Run systemctl start/stop without prompting. Returns (ok, message)."""
    try:
        result = subprocess.run(
            ["systemctl", "--no-ask-password", verb, SERVICE],
            capture_output=True,
            text=True,
            timeout=90,
        )
    except subprocess.TimeoutExpired:
        return False, f"systemctl {verb} timed out"
    message = (result.stderr or result.stdout).strip()
    return result.returncode == 0, message


def camera_health():
    """Return 'OK', 'FAULT' or None (no fresh status from the recorder)."""
    try:
        with open(HEALTH_FILE) as handle:
            parts = handle.read().split()
        if len(parts) >= 2 and time.time() - float(parts[0]) < 10:
            return parts[1]
    except (OSError, ValueError):
        pass
    return None


def last_saved_clip():
    """Return (stem, frames) of the most recent saved clip, or None."""
    try:
        with open(RECORDER_LOG, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - 20000))
            text = handle.read().replace(b"\0", b"").decode(errors="replace")
    except OSError:
        return None
    for line in reversed(text.splitlines()):
        if "clip saved:" in line:
            detail = line.split("clip saved:", 1)[1].strip()
            stem, _, rest = detail.partition(",")
            frames = rest.strip().split(" ", 1)[0]
            return stem.strip(), frames
    return None


def clip_frame(stem):
    """Middle frame of a finished RGB clip, or None."""
    capture = cv2.VideoCapture(os.path.join(DATA_ROOT, "RGB", f"{stem}.avi"))
    try:
        count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if count > 1:
            capture.set(cv2.CAP_PROP_POS_FRAMES, count // 2)
        ok, frame = capture.read()
        return frame if ok else None
    finally:
        capture.release()


def stem_to_time(stem):
    # 20261216_180530 -> 18:05:30
    clock = stem.split("_")[-1]
    if len(clock) == 6:
        return f"{clock[:2]}:{clock[2:4]}:{clock[4:]}"
    return stem


# --------------------------------------------------------------------------
# Live camera (runs in a background thread)
# --------------------------------------------------------------------------

class LiveCamera(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.latest = None  # (color_bgr, depth_bgr, center_m, valid_pct)
        self.camera_name = ""
        self.error = None

    def run(self):
        import pyrealsense2 as rs

        pipeline = rs.pipeline()
        config = rs.config()
        config.enable_stream(
            rs.stream.color, STREAM_W, STREAM_H, rs.format.bgr8, STREAM_FPS
        )
        config.enable_stream(
            rs.stream.depth, STREAM_W, STREAM_H, rs.format.z16, STREAM_FPS
        )
        profile = None
        for _ in range(10):  # the service may take a moment to release it
            try:
                profile = pipeline.start(config)
                break
            except RuntimeError as exc:
                self.error = f"Could not open the camera: {exc}"
                if self.stop_event.wait(1.0):
                    return
        if profile is None:
            return
        self.error = None
        try:
            device = profile.get_device()
            self.camera_name = device.get_info(rs.camera_info.name)
            depth_scale = device.first_depth_sensor().get_depth_scale()
            align = rs.align(rs.stream.color)
            colorizer = rs.colorizer()
            while not self.stop_event.is_set():
                try:
                    frames = pipeline.wait_for_frames(5000)
                except RuntimeError:
                    self.error = "The camera stopped sending frames."
                    continue
                frames = align.process(frames)
                color = frames.get_color_frame()
                depth = frames.get_depth_frame()
                if not color or not depth:
                    continue
                self.error = None
                color_img = np.asanyarray(color.get_data()).copy()
                depth_raw = np.asanyarray(depth.get_data())
                depth_img = cv2.cvtColor(
                    np.asanyarray(colorizer.colorize(depth).get_data()),
                    cv2.COLOR_RGB2BGR,
                )
                h, w = depth_raw.shape
                patch = depth_raw[h // 2 - 5:h // 2 + 5, w // 2 - 5:w // 2 + 5]
                valid = patch[patch > 0]
                center_m = (
                    float(np.median(valid)) * depth_scale if valid.size else None
                )
                valid_pct = 100.0 * np.count_nonzero(depth_raw) / depth_raw.size
                with self.lock:
                    self.latest = (color_img, depth_img, center_m, valid_pct)
        finally:
            pipeline.stop()

    def snapshot(self):
        with self.lock:
            return self.latest

    def stop(self):
        self.stop_event.set()
        self.join(timeout=10)


# --------------------------------------------------------------------------
# Window
# --------------------------------------------------------------------------

def draw_crosshair(image):
    h, w = image.shape[:2]
    cv2.line(image, (w // 2, 0), (w // 2, h), (255, 255, 255), 1)
    cv2.line(image, (0, h // 2), (w, h // 2), (255, 255, 255), 1)
    cv2.rectangle(image, (w // 2 - 6, h // 2 - 6), (w // 2 + 6, h // 2 + 6),
                  (0, 255, 255), 2)


def to_photo(image_bgr):
    ok, png = cv2.imencode(".png", image_bgr)
    if not ok:
        return None
    return tk.PhotoImage(data=base64.b64encode(png.tobytes()).decode("ascii"))


class CameraControl:
    def __init__(self, root):
        self.root = root
        self.live = None
        self.resume_after_live = False
        self.busy = False
        self.shown_clip = None
        self.photo = None

        root.title("Camera Control")
        root.configure(padx=14, pady=10)
        big = ("DejaVu Sans", 14, "bold")
        normal = ("DejaVu Sans", 12)

        status = tk.Frame(root)
        status.pack(fill="x")
        self.dot = tk.Canvas(status, width=26, height=26, highlightthickness=0)
        self.dot_item = self.dot.create_oval(3, 3, 23, 23, fill=GREY, outline="")
        self.dot.pack(side="left")
        self.state_label = tk.Label(status, text="…", font=big)
        self.state_label.pack(side="left", padx=(8, 20))
        self.detail_label = tk.Label(status, text="", font=normal, anchor="w")
        self.detail_label.pack(side="left", fill="x", expand=True)

        buttons = tk.Frame(root)
        buttons.pack(fill="x", pady=10)
        self.start_btn = tk.Button(buttons, text="▶  Start recording", font=big,
                                   width=18, command=self.on_start)
        self.stop_btn = tk.Button(buttons, text="■  Stop recording", font=big,
                                  width=18, command=self.on_stop)
        self.live_btn = tk.Button(buttons, text="Live view", font=big,
                                  width=18, command=self.on_live)
        for button in (self.start_btn, self.stop_btn, self.live_btn):
            button.pack(side="left", padx=(0, 10))

        self.image_label = tk.Label(root, bg="black", width=2 * VIEW_W + 10,
                                    height=VIEW_H)
        self.image_label.pack()
        self.caption = tk.Label(root, text="", font=normal, anchor="w",
                                justify="left")
        self.caption.pack(fill="x", pady=(6, 0))

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.refresh_status()
        self.refresh_image()

    # ---- helpers ---------------------------------------------------------

    def run_in_background(self, work, done):
        """Run work() off the UI thread, then done(result) on it."""
        self.busy = True
        self.update_buttons()
        holder = {}

        def worker():
            holder["result"] = work()

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()

        def check():
            if thread.is_alive():
                self.root.after(200, check)
                return
            self.busy = False
            done(holder.get("result"))
            self.refresh_status()

        check()

    def report_failure(self, action, message):
        hint = ""
        if "authentication" in message.lower() or "access denied" in message.lower():
            hint = ("\n\nThis computer does not yet allow starting and stopping "
                    "the recorder without a password. Run once in a terminal:\n"
                    "  ~/piglet-monitoring/scripts/install_control_panel.sh")
        messagebox.showerror("Camera Control", f"Could not {action}.\n\n{message}{hint}")

    def update_buttons(self):
        state = getattr(self, "last_state", "unknown")
        live = self.live is not None
        idle = not self.busy
        recording = state in ("active", "activating")
        self.start_btn.config(state="normal" if idle and not live and not recording else "disabled")
        self.stop_btn.config(state="normal" if idle and not live and recording else "disabled")
        self.live_btn.config(state="normal" if idle else "disabled",
                             text="Close live view" if live else "Live view")

    def set_status(self, colour, text, detail):
        self.dot.itemconfig(self.dot_item, fill=colour)
        self.state_label.config(text=text, fg=colour)
        self.detail_label.config(text=detail)

    # ---- periodic updates ----------------------------------------------

    def refresh_status(self):
        state = service_state()
        self.last_state = state
        clip = last_saved_clip()
        clip_text = (f"Last clip {stem_to_time(clip[0])} ({clip[1]} frames)"
                     if clip else "No clip saved yet")
        if self.live is not None:
            self.set_status(BLUE, "LIVE VIEW", "Recording is paused while live view is open")
        elif self.busy:
            self.set_status(GREY, "PLEASE WAIT…", "")
        elif state == "active":
            health = camera_health()
            if health == "OK":
                self.set_status(GREEN, "RECORDING", f"Camera OK   ·   {clip_text}")
            elif health == "FAULT":
                self.set_status(RED, "RECORDING – CAMERA FAULT",
                                f"Check the camera and cable   ·   {clip_text}")
            else:
                self.set_status(GREEN, "RECORDING", f"Camera starting…   ·   {clip_text}")
        else:
            self.set_status(GREY, "STOPPED", clip_text)
        self.update_buttons()
        if not getattr(self, "_status_scheduled", False):
            self._status_scheduled = True

            def again():
                self._status_scheduled = False
                self.refresh_status()

            self.root.after(2000, again)

    def refresh_image(self):
        # Only one refresh loop may be scheduled at a time.
        if getattr(self, "_image_job", None) is not None:
            self.root.after_cancel(self._image_job)
        if self.live is not None:
            self.show_live_frame()
            delay = 70
        else:
            self.show_last_clip()
            delay = 2000
        self._image_job = self.root.after(delay, self.refresh_image)

    def show_image(self, image):
        photo = to_photo(image)
        if photo is not None:
            self.photo = photo
            self.image_label.config(image=photo, width=image.shape[1],
                                    height=image.shape[0])

    def show_live_frame(self):
        frame = self.live.snapshot()
        if frame is None:
            self.caption.config(text=self.live.error or "Opening the camera…")
            return
        color, depth, center_m, valid_pct = frame
        color = cv2.resize(color, (VIEW_W, VIEW_H))
        depth = cv2.resize(depth, (VIEW_W, VIEW_H))
        draw_crosshair(color)
        draw_crosshair(depth)
        gap = np.zeros((VIEW_H, 10, 3), np.uint8)
        self.show_image(np.hstack([color, gap, depth]))
        center = f"{center_m:.2f} m" if center_m else "no depth"
        text = (f"{self.live.camera_name}   ·   Distance at center: {center}"
                f"   ·   Valid depth: {valid_pct:.0f}% of image"
                "\nLeft: color   ·   Right: depth (blue = near, red = far)")
        if self.live.error:
            text = f"{self.live.error}\n" + text
        self.caption.config(text=text)

    def show_last_clip(self):
        clip = last_saved_clip()
        if clip is None:
            self.caption.config(text="No clip yet. Press Live view to aim the camera.")
            return
        if clip[0] == self.shown_clip:
            return
        frame = clip_frame(clip[0])
        if frame is None:
            return
        self.shown_clip = clip[0]
        self.show_image(cv2.resize(frame, (2 * VIEW_W + 10, (2 * VIEW_W + 10) * STREAM_H // STREAM_W)))
        self.caption.config(
            text=f"Frame from the last saved clip ({stem_to_time(clip[0])}). "
                 "Press Live view to aim the camera.")

    # ---- buttons ---------------------------------------------------------

    def on_start(self):
        def done(result):
            ok, message = result
            if not ok:
                self.report_failure("start recording", message)

        self.run_in_background(lambda: service_command("start"), done)

    def on_stop(self):
        if not messagebox.askyesno(
                "Camera Control",
                "Stop recording?\n\nA clip being recorded right now is kept "
                "but will be shorter than 20 seconds."):
            return

        def done(result):
            ok, message = result
            if not ok:
                self.report_failure("stop recording", message)

        self.run_in_background(lambda: service_command("stop"), done)

    def on_live(self):
        if self.live is not None:
            self.close_live()
            return
        recording = service_state() in ("active", "activating")
        if recording and not messagebox.askyesno(
                "Camera Control",
                "Recording will pause while live view is open, and resume "
                "when you close it.\n\nOpen live view?"):
            return

        def work():
            if recording:
                return service_command("stop")
            return True, ""

        def done(result):
            ok, message = result
            if not ok:
                self.report_failure("pause recording", message)
                return
            self.resume_after_live = recording
            self.live = LiveCamera()
            self.live.start()
            self.refresh_image()

        self.run_in_background(work, done)

    def close_live(self, on_finished=None):
        live, self.live = self.live, None
        resume = self.resume_after_live
        self.resume_after_live = False
        self.shown_clip = None

        def work():
            live.stop()
            if resume:
                return service_command("start")
            return True, ""

        def done(result):
            ok, message = result
            if not ok:
                self.report_failure("resume recording", message)
            if on_finished:
                on_finished()

        self.run_in_background(work, done)

    def on_close(self):
        if self.live is not None:
            self.close_live(on_finished=self.root.destroy)
        else:
            self.root.destroy()


def main():
    root = tk.Tk()
    CameraControl(root)
    root.mainloop()


if __name__ == "__main__":
    main()
