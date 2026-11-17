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
