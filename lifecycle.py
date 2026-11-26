"""Sessions: a session is the agent running AND the camera delivering frames (HANDOFF §11)."""

import sqlite3
from datetime import datetime, timezone

import config
import db
import engine
import replay


class SessionTracker:
    """Opens a session when the camera goes live and ends it once the camera has been gone too long.

    A short dropout (phone unlocked, Mac waking up) stays inside the session. A long one ends the session
    at the moment the camera was last live, so the time without a camera is untracked rather than away.
    `now` is monotonic, which doesn't advance while the Mac sleeps: only awake time without a camera counts.
    """

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self.session_id: int | None = None
        self._last_live: str | None = None  # UTC time the camera was last live
        self._lost_since: float | None = None

    def update(self, live: bool, now: float, lost_reason: str = "camera_lost") -> str | None:
        """Call every tick. Returns "started" or "ended" when the session changes. `lost_reason` is what an
        ending is recorded as ("dark" when the camera is there but sees nothing)."""
        if live:
            self._last_live, self._lost_since = db.utc_now(), None
            if self.session_id is None:
                self.session_id = db.start_session(self._conn, config.CAMERA_SETUP or config.CAMERA_NAME or None)
                return "started"
        elif self.session_id is not None:
            if self._lost_since is None:
                self._lost_since = now
            elif now - self._lost_since > config.CAMERA_LOST_S:
                self._end(lost_reason)
                return "ended"
        return None

    def close(self, reason: str) -> None:
        """The agent is stopping. If the camera is gone right now, the session ended when it was last live."""
        if self.session_id is not None:
            self._end(reason)

    def _end(self, reason: str) -> None:
        at = self._last_live if self._lost_since is not None else None
        db.end_session(self._conn, self.session_id, reason, at)
        self.session_id, self._lost_since = None, None


class LiveMode:
    """The engine run live, only to pace the sampler and label the console line. Nothing it decides is
    stored: modes are always re-derived from the logged observations at read time."""

    def __init__(self):
        self.state = engine.State()
        self.settled = False  # the last frame, on its own, agreed with the mode: nothing is changing

    def reset(self) -> None:
        self.state, self.settled = engine.State(), False

    def update(self, obs: dict, result: dict) -> str | None:
        frame = {
            "t": replay.to_epoch(obs["ts"]),
            "ok": result["ok"],
            "nouls": result.get("nouls"),
            "activity": result.get("probabilities"),
            "app": obs["app"],
            "domain": obs["domain"],
            "idle_s": obs["idle_s"],
        }
        self.state, _ = engine.step(self.state, frame)
        self.settled = self.state.verdict == self.state.mode
        return self.state.mode

    @property
    def blind(self) -> bool:
        """The camera keeps calling the chair empty while someone is typing (engine.is_blind)."""
        return engine.is_blind(self.state.seen)

    @property
    def away(self) -> bool:
        return self.state.mode == "away"


class TokenBudget:
    """Counts today's Jev input tokens (local day) against the daily cap."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._day = None
        self.used = 0
        self._roll()

    def _roll(self) -> None:
        now = datetime.now().astimezone()
        if now.date() != self._day:
            self._day = now.date()
            midnight = now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
            self.used = db.tokens_since(self._conn, midnight.isoformat(timespec="milliseconds"))

    def add(self, tokens: int | None) -> None:
        self._roll()
        self.used += tokens or 0

    def level(self) -> str:
        self._roll()
        if not config.DAILY_TOKEN_BUDGET:
            return "ok"
        if self.used >= config.DAILY_TOKEN_BUDGET:
            return "over"
        return "slow" if self.used >= config.DAILY_TOKEN_BUDGET * config.BUDGET_SLOW_AT else "ok"


class Watchdog:
    """Decides when to tell the user that nothing is being recorded.

    `problem` is None while recording, or a short name for why not: "setup", "permission", "camera",
    "paused" (only a pause with no end time) or "jev". A problem has to last for its delay before the
    first notice, repeats every ALERT_REPEAT_S, and is only raised while the Mac is in use, so a phone
    that died overnight is reported when the user is back rather than to an empty room.
    """

    def __init__(self):
        self._problem: str | None = None
        self._since = 0.0
        self._last: float | None = None
        self._sent = 0

    def delay(self, problem: str) -> float:
        return {"camera": config.ALERT_CAMERA_S, "paused": config.ALERT_PAUSED_S,
                "permission": config.ALERT_PERMISSION_S, "setup": config.ALERT_PERMISSION_S}.get(problem, 0)

    def check(self, problem: str | None, now: float, at_mac: bool) -> str | None:
        """Call every tick. `now` is monotonic, so time asleep doesn't count: waking the Mac, when the
        camera takes a moment to reconnect, is not a problem. Returns the problem when it is time to notify."""
        if problem != self._problem:
            self._problem, self._since, self._last, self._sent = problem, now, None, 0
        if problem is None or not at_mac or self._sent > config.ALERT_MAX_REPEATS:
            return None
        due = self._since + self.delay(problem) if self._last is None else self._last + config.ALERT_REPEAT_S
        if now < due:
            return None
        self._last = now
        self._sent += 1
        return problem

    def lasted(self, now: float) -> float:
        """How long the current problem has gone on; 0 while recording."""
        return now - self._since if self._problem else 0.0


OFF_TASK = {"other": "other", "gaming": "other", "away": "away"}


class Focus:
    """A focus session: a stretch of time meant for the computer, with a nudge when it drifts.

    Drift is judged per frame, from each frame's own verdict rather than the smoothed mode, so a phone picked
    up is noticed at the first frame that shows it; the nudge delay (FOCUS_NUDGE_S) does the smoothing.
    "other" covers the phone, eating, fiddling and gaming; "away" an empty chair, which gets a longer delay
    because stepping out is often deliberate. Frames that say nothing (failed calls, a camera that can't see
    the chair) neither start nor end drift. Nothing is nudged while no frames are arriving.

    What the session looked like is not stored: like modes, it is re-derived from the observations
    (replay.focus_summary). Only the session's start, plan, end and nudges are.
    """

    def __init__(self, conn: sqlite3.Connection | None):
        self._conn = conn
        self.id: int | None = None
        self.started = 0.0
        self.planned_s: float | None = None
        self.nudges = 0
        self._drift: str | None = None
        self._drift_since = 0.0
        self._last_nudge: float | None = None
        self._last_frame: float | None = None

    @property
    def active(self) -> bool:
        return self.id is not None

    def start(self, now: float, planned_s: float | None) -> None:
        """`now` is wall-clock (time.time()): a focus session runs across sleep like a timer."""
        if self.active:
            self.stop(now, "replaced")
        self.started, self.planned_s, self.nudges = now, planned_s, 0
        self._drift, self._last_nudge, self._last_frame = None, None, None
        self.id = db.start_focus(self._conn, now, planned_s) if self._conn else -1

    def left_s(self, now: float) -> float | None:
        return None if self.planned_s is None else max(0.0, self.started + self.planned_s - now)

    def frame(self, t: float, verdict: str | None) -> None:
        """An answered frame, with its own verdict (engine State.verdict)."""
        if not self.active or verdict is None:
            return
        self._last_frame = t
        kind = OFF_TASK.get(verdict)
        if kind != self._drift:
            self._drift, self._drift_since, self._last_nudge = kind, t, None

    def check(self, now: float) -> str | None:
        """Call every tick. Returns "done" when the planned time is up, "other" or "away" when it is time to
        nudge, else None."""
        if not self.active:
            return None
        if self.planned_s is not None and now >= self.started + self.planned_s:
            return "done"
        if self._drift is None or self._last_frame is None or now - self._last_frame > config.FOCUS_STALE_S:
            return None
        delay = config.FOCUS_AWAY_NUDGE_S if self._drift == "away" else config.FOCUS_NUDGE_S
        due = self._drift_since + delay if self._last_nudge is None else self._last_nudge + config.FOCUS_NUDGE_REPEAT_S
        if now < due:
            return None
        self._last_nudge = now
        self.nudges += 1
        if self._conn:
            db.add_focus_nudge(self._conn, self.id, now, self._drift)
        return self._drift

    def drifted_s(self, now: float) -> float:
        return now - self._drift_since if self._drift else 0.0

    def stop(self, now: float, reason: str) -> int | None:
        """Ends the session; returns its id, or None if none was running."""
        if not self.active:
            return None
        focus_id, self.id = self.id, None
        if self._conn:
            db.end_focus(self._conn, focus_id, now, reason)
        return focus_id


class Darkness:
    """Whether the camera is seeing nothing: frames below DARK_LEVEL for DARK_HOLD_S. Comes back the moment a
    frame is clearly brighter, so turning the light on resumes at once."""

    def __init__(self):
        self.dark = False
        self._since: float | None = None

    def update(self, level: float, now: float) -> bool:
        if level >= config.DARK_LEVEL + 5:
            self.dark, self._since = False, None
        elif level < config.DARK_LEVEL:
            if self._since is None:
                self._since = now
            self.dark = now - self._since >= config.DARK_HOLD_S
        return self.dark
