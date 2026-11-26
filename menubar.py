"""Menu bar app: the agent plus the dashboard server, with Pause / Resume / Restart / Quit.

Run through alwayson/install.sh, which wraps it in Perch.app so macOS can grant it camera access under
its own name and start it at login. For a quick look without installing: `python menubar.py` from a
terminal that already has camera permission.
"""

import math
import os
import signal
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import rumps
from AppKit import NSApplication, NSApplicationActivationPolicyAccessory

import config
from desk import Agent

DASHBOARD_URL = f"http://localhost:{config.DASHBOARD_PORT}"
LAUNCHD_LABEL = "com.perch.agent"
ICONS = {"computer": "💻", "gaming": "🎮", "other": "☕", "away": "🚪", "unknown": "❔"}
# Drop a PNG here to replace the bird emoji. It is scaled to menu bar size.
ICON_PATH = config.BASE_DIR / "assets" / "menubar.png"
PAUSE_CHOICES = (("For 30 minutes", 30 * 60), ("For 1 hour", 3600), ("For 2 hours", 2 * 3600), ("Until I resume", None))
# Words beside the icon while nothing is being recorded, so a stopped Perch can't be mistaken for a running one.
PROBLEM_TITLES = {"setup": "Set up", "permission": "No camera access", "camera": "No camera", "jev": "Jev down",
                  "framing": "Can't see you"}
PROBLEM_SHOWN_AFTER_S = 10  # the camera takes a few seconds to connect at start and after a pause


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


def faded_icon(path: Path) -> str | None:
    """A see-through copy of the icon, shown while paused."""
    from PIL import Image

    try:
        out = Path.home() / "Library" / "Caches" / "Perch" / "menubar-paused.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        img = Image.open(path).convert("RGBA")
        img.putalpha(img.getchannel("A").point(lambda a: a * 35 // 100))
        img.save(out)
        return str(out)
    except OSError:
        return None


class PerchApp(rumps.App):
    def __init__(self):
        self.has_icon = ICON_PATH.exists()
        if self.has_icon:
            super().__init__("Perch", icon=str(ICON_PATH), template=is_silhouette(ICON_PATH), quit_button=None)
        else:
            super().__init__("Perch", title="🐦", quit_button=None)
        self.paused_icon = faded_icon(ICON_PATH) if self.has_icon else None
        self.shown_icon = str(ICON_PATH)
        self.agent = Agent()
        self.end_reason = "quit"
        self.status_item = rumps.MenuItem("Starting…")
        self.pause_menu = rumps.MenuItem("Pause tracking")
        for label, seconds in PAUSE_CHOICES:
            self.pause_menu.add(rumps.MenuItem(label, callback=lambda _, s=seconds: self.agent.pause(s)))
        self.resume_item = rumps.MenuItem("Resume tracking", callback=lambda _: self.agent.resume())
        self.focus_menu = rumps.MenuItem("Start focus session")
        for minutes in config.FOCUS_MINUTES:
            self.focus_menu.add(rumps.MenuItem(f"{minutes} minutes", callback=lambda _, m=minutes: self.agent.start_focus(m)))
        self.focus_menu.add(rumps.MenuItem("Until I stop", callback=lambda _: self.agent.start_focus(None)))
        self.stop_focus_item = rumps.MenuItem("End focus session", callback=lambda _: self.agent.stop_focus())
        self.menu = [
            self.status_item,
            None,
            self.focus_menu,
            self.stop_focus_item,
            None,
            self.pause_menu,
            self.resume_item,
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
        self.resume_item.hide()
        self.stop_focus_item.hide()
        self.was_paused = False
        self.was_focusing = False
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
        focus = self.agent.focus
        if focus.active:
            left = focus.left_s(time.time())
            status = f"Focus: {'%d min left' % round(left / 60) if left is not None else 'until you stop'} · {status}"
        if focus.active != self.was_focusing:
            self.was_focusing = focus.active
            (self.stop_focus_item.show if focus.active else self.stop_focus_item.hide)()
            self.focus_menu.title = "Start a new focus session" if focus.active else "Start focus session"
        if self.status_item.title != status:
            self.status_item.title = status
        # A timed pause ends by itself, so the menu follows the agent rather than the last click.
        if self.agent.paused != self.was_paused:
            self.was_paused = self.agent.paused
            (self.resume_item.show if self.agent.paused else self.resume_item.hide)()
            self.pause_menu.title = "Pause for longer" if self.agent.paused else "Pause tracking"
        title = self.title_text()
        if self.title != title:
            self.title = title
        icon = self.paused_icon if self.agent.paused and self.paused_icon else str(ICON_PATH)
        if self.has_icon and icon != self.shown_icon:
            self.shown_icon = self.icon = icon

    def title_text(self) -> str | None:
        """The words or emoji beside the icon. With no icon picture, a bird emoji stands in for it."""
        agent = self.agent
        if agent.paused:
            until = agent.pause_until
            return "Paused" if until is None else f"Paused til {time.strftime('%-I:%M', time.localtime(until))}"
        problem = agent.problem
        if problem and agent.watchdog.lasted(time.monotonic()) >= PROBLEM_SHOWN_AFTER_S:
            return PROBLEM_TITLES[problem]
        if agent.darkness.dark:
            return "🌙"
        if agent.focus.active:
            left = agent.focus.left_s(time.time())
            return f"🎯 {math.ceil(left / 60)}m" if left is not None else "🎯"
        mode = ICONS.get(agent.live_mode.state.mode) if agent.connected else None
        return mode if self.has_icon else mode or "🐦"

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
