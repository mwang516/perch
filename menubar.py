"""Menu bar app: the agent plus the dashboard server, with Pause / Resume / Quit.

Run through alwayson/install.sh, which wraps it in Perch.app so macOS can grant it camera access under
its own name and start it at login. For a quick look without installing: `python menubar.py` from a
terminal that already has camera permission.
"""

import os
import signal
import subprocess
import sys
import webbrowser

import rumps
from AppKit import NSApplication, NSApplicationActivationPolicyAccessory

import config
from desk import Agent

DASHBOARD_URL = f"http://localhost:{config.DASHBOARD_PORT}"
LAUNCHD_LABEL = "com.perch.agent"
ICONS = {"computer": "💻", "gaming": "🎮", "other": "☕", "away": "🚪", "unknown": "❔"}
# Drop a PNG here to replace the bird emoji. It is scaled to menu bar size.
ICON_PATH = config.BASE_DIR / "assets" / "menubar.png"


def is_silhouette(path) -> bool:
    """A single-colour shape on a transparent background can be a template image, which macOS recolours
    to suit a light or dark menu bar. A full-colour picture is shown as it is."""
    from PIL import Image

    img = Image.open(path).convert("RGBA").resize((32, 32))
    raw = img.tobytes()
    solid = [tuple(raw[i:i + 3]) for i in range(0, len(raw), 4) if raw[i + 3] > 128]
    if not solid or len(solid) == 32 * 32:
        return False
    return all(max(px) - min(px) < 40 and max(px) < 110 for px in solid)


class PerchApp(rumps.App):
    def __init__(self):
        self.has_icon = ICON_PATH.exists()
        if self.has_icon:
            super().__init__("Perch", icon=str(ICON_PATH), template=is_silhouette(ICON_PATH), quit_button=None)
        else:
            super().__init__("Perch", title="🐦", quit_button=None)
        self.agent = Agent()
        self.end_reason = "quit"
        self.status_item = rumps.MenuItem("Starting…")
        self.pause_item = rumps.MenuItem("Pause tracking", callback=self.toggle_pause)
        self.menu = [
            self.status_item,
            None,
            self.pause_item,
            rumps.MenuItem("Open dashboard", callback=lambda _: webbrowser.open(DASHBOARD_URL)),
            None,
            rumps.MenuItem("Restart Perch", callback=self.restart),
            rumps.MenuItem("Quit Perch", callback=self.quit),
        ]
        # The dashboard API as a child process, so one app gives both. If the port is taken (a dev server
        # is already running) the child just exits and that server is used instead.
        self.api = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "api:app", "--port", str(config.DASHBOARD_PORT)],
            cwd=config.BASE_DIR, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        # A restart (alwayson/restart.sh) or logout sends SIGTERM. Python only notices it on the next tick,
        # where the app leaves through quit() so the session is closed cleanly.
        self.stop_requested = False
        signal.signal(signal.SIGTERM, lambda *_: setattr(self, "stop_requested", True))
        self.timer = rumps.Timer(self.tick, config.TICK_S)
        self.timer.start()

    def tick(self, _) -> None:
        if self.stop_requested:
            self.quit(None)
            return
        try:
            self.agent.tick()
        except Exception as e:
            # Leave through the normal quit path so the session is closed with reason "error";
            # launchd restarts the app after a failure.
            print(f"agent error: {type(e).__name__}: {e}")
            self.end_reason = "error"
            self.quit(None)
            return
        status = self.agent.status
        if self.status_item.title != status:
            self.status_item.title = status
        mode = self.agent.live_mode.state.mode
        if self.has_icon:
            # The picture is the icon; the mode sits beside it as a small emoji, nothing while waiting.
            title = "⏸" if self.agent.paused else ICONS.get(mode) if self.agent.connected else None
        else:
            title = "⏸" if self.agent.paused else ICONS.get(mode, "🐦") if self.agent.connected else "🐦"
        if self.title != title:
            self.title = title

    def toggle_pause(self, sender) -> None:
        if self.agent.paused:
            self.agent.resume()
            sender.title = "Pause tracking"
        else:
            self.agent.pause()
            sender.title = "Resume tracking"

    def restart(self, _) -> None:
        """Picks up code, config and icon changes. Installed: alwayson/restart.sh rebuilds the dashboard and
        has launchd restart the app, which arrives here as SIGTERM. Run by hand: start over in place."""
        installed = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{LAUNCHD_LABEL}"],
                                   capture_output=True).returncode == 0
        if installed:
            subprocess.Popen(["/bin/zsh", str(config.BASE_DIR / "alwayson" / "restart.sh")], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        self.timer.stop()
        self.agent.close("quit")
        self.api.terminate()
        self.api.wait(timeout=5)
        os.execv(sys.executable, [sys.executable, str(config.BASE_DIR / "menubar.py")])

    def quit(self, _) -> None:
        self.timer.stop()
        self.agent.close(self.end_reason)
        self.api.terminate()
        rumps.quit_application()
        if self.end_reason == "error":
            sys.exit(1)


if __name__ == "__main__":
    # No Dock icon: this is a menu bar app.
    NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    PerchApp().run()
