import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import config
import db
import lifecycle
from lifecycle import SessionTracker


def rows(conn):
    return conn.execute("SELECT id, ended_at, end_reason FROM sessions ORDER BY id").fetchall()


def test_no_session_until_the_camera_is_live():
    conn = db.connect(":memory:")
    s = SessionTracker(conn)
    assert s.update(False, 0.0) is None
    assert rows(conn) == []
    assert s.update(True, 1.0) == "started"
    assert rows(conn) == [(1, None, None)]


def test_short_dropout_stays_in_the_session():
    conn = db.connect(":memory:")
    s = SessionTracker(conn)
    s.update(True, 0.0)
    assert s.update(False, 1.0) is None
    assert s.update(False, 1.0 + config.CAMERA_LOST_S) is None
    assert s.update(True, 2.0 + config.CAMERA_LOST_S) is None
    assert rows(conn) == [(1, None, None)]


def test_long_dropout_ends_the_session_when_the_camera_was_last_live():
    conn = db.connect(":memory:")
    s = SessionTracker(conn)
    s.update(True, 0.0)
    last_live = db.utc_now()
    s.update(False, 1.0)
    assert s.update(False, 2.0 + config.CAMERA_LOST_S) == "ended"
    (sid, ended_at, reason), = rows(conn)
    assert reason == "camera_lost" and ended_at <= last_live
    assert s.session_id is None
    # The camera coming back opens a new session.
    assert s.update(True, 500.0) == "started"
    assert [r[0] for r in rows(conn)] == [1, 2]


def test_quit_closes_the_open_session_and_is_a_no_op_without_one():
    conn = db.connect(":memory:")
    s = SessionTracker(conn)
    s.close("quit")
    assert rows(conn) == []
    s.update(True, 0.0)
    s.close("quit")
    assert rows(conn)[0][2] == "quit" and rows(conn)[0][1] is not None


def test_token_budget_levels(monkeypatch):
    from lifecycle import TokenBudget
    monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", 1000)
    b = TokenBudget(db.connect(":memory:"))
    assert b.level() == "ok"
    b.add(800)
    assert b.level() == "slow"
    b.add(None)
    b.add(200)
    assert b.level() == "over"
    monkeypatch.setattr(config, "DAILY_TOKEN_BUDGET", None)
    assert b.level() == "ok"


def test_live_mode_follows_the_engine():
    from lifecycle import LiveMode
    m = LiveMode()
    gone = {"ok": True, "nouls": {"person_present": 0.02, "tablet_gaming": 0.0, "controllers_out": 0.0, "camera_ok": 0.99},
            "probabilities": {"computer": 0.01, "gaming": 0.01, "other": 0.01, "nobody": 0.97}}
    obs = {"ts": "2026-11-14T18:00:00.000+00:00", "app": "Cursor", "domain": None, "idle_s": 300.0}
    assert m.update(obs, gone) == "away" and m.away
    m.reset()
    assert not m.away
    assert m.update({**obs, "idle_s": 1.0}, {"ok": False, "error": "x"}) == "computer"


# --- watchdog: when to say that nothing is being recorded ---

def test_watchdog_waits_for_the_delay_then_repeats():
    w = lifecycle.Watchdog()
    assert w.check("camera", 0, True) is None
    assert w.check("camera", config.ALERT_CAMERA_S - 1, True) is None
    assert w.check("camera", config.ALERT_CAMERA_S, True) == "camera"
    assert w.check("camera", config.ALERT_CAMERA_S + 60, True) is None
    assert w.check("camera", config.ALERT_CAMERA_S + config.ALERT_REPEAT_S, True) == "camera"


def test_watchdog_gives_up_after_a_few_reminders():
    w = lifecycle.Watchdog()
    w.check("camera", 0, True)
    sent = [w.check("camera", config.ALERT_CAMERA_S + i * config.ALERT_REPEAT_S, True) for i in range(10)]
    assert sent.count("camera") == 1 + config.ALERT_MAX_REPEATS
    # A new stretch of the problem starts the count again.
    w.check(None, 99_999, True)
    w.check("camera", 100_000, True)
    assert w.check("camera", 100_000 + config.ALERT_CAMERA_S, True) == "camera"


def test_watchdog_is_quiet_while_recording_and_resets_when_the_problem_changes():
    w = lifecycle.Watchdog()
    assert w.check(None, 0, True) is None
    assert w.check("camera", 100, True) is None
    assert w.check(None, 150, True) is None  # the camera came back before the delay ran out
    assert w.check("camera", 200, True) is None
    assert w.check("camera", 200 + config.ALERT_CAMERA_S - 1, True) is None
    assert w.lasted(260) == 60 and lifecycle.Watchdog().lasted(260) == 0


def test_watchdog_holds_the_notice_until_someone_is_at_the_mac():
    w = lifecycle.Watchdog()
    w.check("camera", 0, False)
    assert w.check("camera", 10_000, False) is None
    assert w.check("camera", 10_001, True) == "camera"


def test_watchdog_reports_failing_jev_calls_at_once_and_a_long_pause_late():
    w = lifecycle.Watchdog()
    assert w.check("jev", 5, True) == "jev"
    assert w.check("paused", 6, True) is None
    assert w.check("paused", 6 + config.ALERT_PAUSED_S, True) == "paused"


# --- focus sessions ---

def focus_at(planned_s=None):
    f = lifecycle.Focus(db.connect(":memory:"))
    f.start(1000.0, planned_s)
    return f


def test_focus_nudges_after_drifting_then_repeats():
    f = focus_at()
    f.frame(1000, "computer")
    f.frame(1010, "other")  # phone picked up
    f.frame(1040, "other")
    assert f.check(1010 + config.FOCUS_NUDGE_S - 1) is None
    assert f.check(1010 + config.FOCUS_NUDGE_S) == "other"
    f.frame(1095, "other")
    assert f.check(1110) is None
    f.frame(1010 + config.FOCUS_NUDGE_S + config.FOCUS_NUDGE_REPEAT_S - 10, "other")
    assert f.check(1010 + config.FOCUS_NUDGE_S + config.FOCUS_NUDGE_REPEAT_S) == "other"
    assert f.nudges == 2
    rows = f._conn.execute("SELECT kind FROM focus_nudges").fetchall()
    assert rows == [("other",), ("other",)]


def test_back_at_the_computer_cancels_the_drift():
    f = focus_at()
    f.frame(1000, "other")
    f.frame(1050, "computer")
    f.frame(1080, "computer")
    assert f.check(1000 + config.FOCUS_NUDGE_S + 1) is None and f.drifted_s(1100) == 0


def test_an_empty_chair_waits_longer_and_frames_that_say_nothing_change_nothing():
    f = focus_at()
    f.frame(1000, "away")
    f.frame(1030, None)  # a failed call or a camera that can't see the chair
    f.frame(1030 + config.FOCUS_NUDGE_S, "away")
    assert f.check(1000 + config.FOCUS_NUDGE_S + 30) is None
    f.frame(1000 + config.FOCUS_AWAY_NUDGE_S - 5, "away")
    assert f.check(1000 + config.FOCUS_AWAY_NUDGE_S) == "away"


def test_no_nudge_without_fresh_frames():
    f = focus_at()
    f.frame(1000, "other")
    assert f.check(1000 + config.FOCUS_STALE_S + config.FOCUS_NUDGE_S) is None


def test_a_planned_session_ends_and_is_recorded():
    f = focus_at(25 * 60)
    assert f.left_s(1000 + 60) == 24 * 60
    assert f.check(1000 + 25 * 60) == "done"
    focus_id = f.stop(1000 + 25 * 60, "done")
    row = f._conn.execute("SELECT planned_s, end_reason FROM focus_sessions WHERE id = ?", (focus_id,)).fetchone()
    assert row == (1500.0, "done") and not f.active and f.check(5000) is None
    assert f.stop(5000, "stopped") is None


def test_focus_summary_splits_the_session_by_mode(tmp_path):
    import replay

    conn = db.connect(tmp_path / "f.db")
    sid = db.start_session(conn, "test desk")
    base = 1_800_000_000.0
    seen = {"computer": 0.02, "gaming": 0.02, "other": 0.94, "nobody": 0.02}
    for i in range(25):  # one frame every 10 s: computer (typing) for 2 min, then the phone (Mac idle)
        t = base + i * 10
        phone = i >= 12
        db.add_observation(conn, sid,
                           {"ts": db.iso(t), "trigger": "heartbeat", "score": 1.0, "app": "Cursor", "domain": None,
                            "idle_s": 300.0 if phone else 1.0, "thumb_path": None},
                           {"ok": True, "latency_ms": 150.0, "tokens": 4400, "model": "jev",
                            "activity": "other" if phone else "computer", "confidence": 0.94,
                            "probabilities": seen if phone else {**seen, "computer": 0.94, "other": 0.02},
                            "nouls": {"person_present": 0.97, "tablet_gaming": 0.02, "controllers_out": 0.02,
                                      "camera_ok": 0.98}})
    db.end_session(conn, sid, "quit", db.iso(base + 240))
    focus_id = db.start_focus(conn, base, 300)
    db.end_focus(conn, focus_id, base + 300, "done")
    conn.row_factory = __import__("sqlite3").Row
    row = conn.execute("SELECT * FROM focus_sessions").fetchone()
    s = replay.focus_summary(conn, row)
    assert s["length"] == 300 and abs(s["unwatched"] - 60) < 1e-6
    assert abs(s["computer"] - 120) < 1e-6 and abs(s["other"] - 120) < 1e-6  # backdated to the first phone frame
    assert conn.execute("SELECT setup FROM sessions").fetchone()[0] == "test desk"


def test_darkness_needs_to_last_and_clears_at_once():
    d = lifecycle.Darkness()
    assert d.update(5, 0) is False  # one dark frame: a hand over the lens
    assert d.update(5, config.DARK_HOLD_S - 1) is False
    assert d.update(5, config.DARK_HOLD_S) is True
    assert d.update(config.DARK_LEVEL + 1, 100) is True  # just above the line: not enough to come back
    assert d.update(70, 101) is False
    assert d.update(5, 102) is False  # the hold starts over


def test_session_ends_as_dark():
    conn = db.connect(":memory:")
    s = SessionTracker(conn)
    s.update(True, 0.0)
    s.update(False, 1.0, "dark")
    assert s.update(False, 2.0 + config.CAMERA_LOST_S, "dark") == "ended"
    assert rows(conn)[0][2] == "dark"
