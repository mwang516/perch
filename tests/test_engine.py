import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import engine
import fake
import replay
from engine import Params, State

P = Params()


def obs(t, *, app="Cursor", domain=None, idle=1.0, person=0.97, tablet=0.03, controllers=0.03, camera=0.97,
        activity="computer", ok=True):
    probs = {m: 0.02 for m in ("computer", "gaming", "other", "nobody")} | {activity: 0.94}
    return {
        "id": int(t), "t": float(t), "ok": ok, "app": app, "domain": domain, "idle_s": idle,
        "nouls": {"person_present": person, "tablet_gaming": tablet, "controllers_out": controllers, "camera_ok": camera} if ok else None,
        "activity": probs if ok else None,
    }


def run(observations, state=State()):
    events = []
    for o in observations:
        state, ev = engine.step(state, o, P)
        events += ev
    return state, events


# --- fusion rules ---

def test_recent_input_uses_the_app():
    assert engine.fuse(obs(0, app="Cursor")).scores == {"computer": 1.0}
    assert engine.fuse(obs(0, app="Cursor")).coding is True
    assert engine.fuse(obs(0, app="Discord")).coding is False
    assert engine.fuse(obs(0, app="Steam")).scores == {"gaming": 1.0}


def test_coding_domains_only_count_in_chrome():
    assert engine.fuse(obs(0, app="Google Chrome", domain="github.com")).coding is True
    assert engine.fuse(obs(0, app="Google Chrome", domain="youtube.com")).coding is False


def test_tablet_gaming_overrides_a_frontmost_app():
    f = engine.fuse(obs(0, app="Cursor", idle=5, tablet=0.9))
    assert f.scores == {"gaming": 1.0} and f.rule == "tablet"


def test_controllers_on_the_desk_are_a_hint_not_proof():
    # Left out while he codes: the Mac's own input wins, fresh or up to a minute old.
    for idle in (1, 30):
        f = engine.fuse(obs(0, app="Cursor", idle=idle, controllers=0.97))
        assert f.scores == {"computer": 1.0} and f.coding is True and f.rule == "os"
    # They are for a game on the Mac, so beside any other app on an idle Mac they still mean nothing.
    f = engine.fuse(obs(0, app="Cursor", idle=120, controllers=0.97, activity="other"))
    assert f.rule == "camera" and max(f.scores, key=f.scores.get) == "other"
    # The game itself frontmost and untouched for a minute is a pause in it, whatever the camera makes of it.
    f = engine.fuse(obs(0, app="Steam", idle=120, controllers=0.97, activity="other"))
    assert f.scores == {"gaming": 1.0} and f.rule == "controllers"
    # Without the controllers out, an idle game app is left to the camera.
    assert engine.fuse(obs(0, app="Steam", idle=120, activity="other")).rule == "camera"
    # The iPad is something he is doing, so it still beats fresh input.
    assert engine.fuse(obs(0, app="Cursor", idle=1, tablet=0.9, controllers=0.97)).rule == "tablet"


def test_an_empty_chair_is_away_whatever_the_mac_says():
    assert engine.fuse(obs(0, person=0.02, idle=120, activity="nobody")).scores == {"away": 1.0}
    assert engine.fuse(obs(0, person=0.02, idle=1, activity="nobody")).scores == {"away": 1.0}
    assert "away" not in engine.fuse(obs(0, person=0.97, idle=600, activity="nobody")).scores


def test_idle_mac_with_person_defers_to_camera():
    f = engine.fuse(obs(0, app="Cursor", idle=300, activity="other"))
    assert f.rule == "camera" and max(f.scores, key=f.scores.get) == "other"


def test_confident_camera_beats_stale_input():
    # Phone in both hands 20 s after a mouse nudge: the camera's "other" wins.
    assert engine.fuse(obs(0, idle=20, activity="other")).rule == "camera_other"
    assert engine.fuse(obs(0, idle=20, activity="other")).scores == {"other": 1.0}


def test_fresh_input_beats_the_camera():
    assert engine.fuse(obs(0, idle=1, activity="other")).rule == "os"


def test_unsure_camera_does_not_override_input():
    o = obs(0, idle=20)
    o["activity"] = {"computer": 0.3, "gaming": 0.02, "other": 0.66, "nobody": 0.02}
    assert engine.fuse(o).rule == "os"


def test_bad_camera_is_unknown():
    assert engine.fuse(obs(0, camera=0.1)).scores == {"unknown": 1.0}


def test_failed_call_falls_back_to_recent_input():
    assert engine.fuse(obs(0, ok=False, idle=3)).scores == {"computer": 1.0}
    assert engine.fuse(obs(0, ok=False, idle=300)).scores == {}


# --- smoothing and switching ---

def test_smoothing_is_consistent_under_irregular_polling():
    start, _ = run([obs(0)])
    two, _ = run([obs(10, idle=300, activity="other"), obs(20, idle=300, activity="other")], start)
    one, _ = run([obs(20, idle=300, activity="other")], start)
    assert abs(two.scores["other"] - one.scores["other"]) < 1e-9


def test_single_odd_heartbeat_frame_is_absorbed():
    frames = [obs(t) for t in range(0, 200, 25)]
    frames[4] = obs(100, idle=300, activity="other")
    state, events = run(frames)
    assert state.mode == "computer" and len(events) == 1


def test_sustained_change_switches():
    frames = [obs(t) for t in range(0, 100, 25)] + [obs(t, idle=300, tablet=0.9, activity="gaming") for t in range(100, 250, 25)]
    state, events = run(frames)
    assert state.mode == "gaming" and [e["mode"] for e in events] == ["computer", "gaming"]


def test_bending_down_is_not_away():
    frames = [obs(t) for t in range(0, 100, 25)]
    frames += [obs(t, person=0.02, idle=t - 98, activity="nobody") for t in (100, 102.5, 105, 107.5, 110, 112.5)]
    frames += [obs(t) for t in range(115, 200, 25)]
    _, events = run(frames)
    assert [e["mode"] for e in events] == ["computer"]


def away_state():
    frames = [obs(0)] + [obs(t, person=0.02, idle=t, activity="nobody") for t in range(25, 300, 25)]
    state, _ = run(frames)
    assert state.mode == "away"
    return state


def test_keypress_leaves_away_instantly():
    state, events = run([obs(301, idle=0.5)], away_state())
    assert state.mode == "computer" and events[0]["t"] == 301


def test_keypress_leaves_away_even_when_jev_fails():
    state, _ = run([obs(301, idle=0.5, ok=False)], away_state())
    assert state.mode == "computer"


def test_camera_alone_leaves_away_for_ipad():
    frames = [obs(t, idle=t, tablet=0.9, activity="gaming") for t in (300, 302.5, 305, 307.5, 310, 320, 330, 340, 350)]
    state, _ = run(frames, away_state())
    assert state.mode == "gaming"


def test_failed_calls_are_absorbed_then_become_unknown():
    start, _ = run([obs(0, idle=300, activity="other"), obs(25, idle=300, activity="other")])
    state, events = run([obs(50, idle=300, ok=False)], start)
    # The mode and scores are untouched; only the record of what the latest frame said changes.
    assert state.mode == start.mode and state.scores == start.scores and state.last_t == start.last_t and not events
    assert state.verdict is None and state.rule == "jev_error"
    state, _ = run([obs(t, idle=300, ok=False) for t in range(50, 300, 25)], start)
    assert state.mode == "unknown"


def test_coding_tag_follows_the_app():
    frames = [obs(0, app="Cursor"), obs(25, app="Discord"), obs(50, app="Terminal")]
    _, events = run(frames)
    assert [(e["mode"], e["coding"]) for e in events] == [("computer", True), ("computer", False), ("computer", True)]


# --- replay ---

def session(observations, start=0.0, end=None):
    return {"id": 1, "start": start, "end": end, "end_reason": "quit" if end else None, "observations": observations}


def test_gap_inside_a_session_is_untracked():
    # Nothing observed for 49 minutes (the Mac asleep): that time is in no segment and no total.
    frames = [obs(t) for t in range(0, 100, 25)] + [obs(t) for t in range(3000, 3100, 25)]
    segs = replay.replay_session(session(frames, end=3100.0))
    assert [(s["mode"], s["start"], s["end"]) for s in segs] == [("computer", 0, 75), ("computer", 3000, 3100)]
    totals = replay.totals(segs)
    assert totals["away"] == 0 and totals["computer"] == 175


def test_silence_at_either_end_of_a_session_is_untracked():
    frames = [obs(t) for t in range(1000, 1100, 25)]
    segs = replay.replay_session(session(frames, start=0.0, end=5000.0))
    assert [(s["mode"], s["start"], s["end"]) for s in segs] == [("computer", 1000, 1075)]


def test_a_gap_does_not_swallow_the_switch_before_it():
    # He leaves, the chair is seen empty for a minute, then the Mac sleeps: the away that was seen stays.
    frames = ([obs(t) for t in range(0, 100, 25)]
              + [obs(t, person=0.02, idle=300, activity="nobody") for t in range(100, 180, 25)]
              + [obs(t) for t in range(3000, 3100, 25)])
    segs = replay.replay_session(session(frames, end=3100.0))
    assert [(s["mode"], s["start"], s["end"]) for s in segs] == [
        ("computer", 0, 100), ("away", 100, 175), ("computer", 3000, 3100)]


def test_crashed_session_stops_at_last_observation():
    segs = replay.replay_session(session([obs(t) for t in range(0, 100, 25)]))
    assert segs[-1]["end"] == 75


def test_totals_clip_to_the_window():
    segs = replay.replay_session(session([obs(t) for t in range(0, 101, 25)], end=100.0))
    assert replay.totals(segs, 50, 80)["computer"] == 30
    assert replay.totals(segs)["coding"] == 100


def test_fake_week_end_to_end(tmp_path):
    path = tmp_path / "fake.db"
    assert fake.generate(days=3, seed=7, path=path) > 1000
    conn = sqlite3.connect(path)
    result = replay.score_labels(conn)
    # The fused engine should beat the camera alone (osu! looks like computer use to the camera).
    assert result["fused"]["accuracy"] > 0.93
    assert result["fused"]["accuracy"] > result["camera"]["accuracy"]
    segs = replay.replay(replay.load(conn))
    assert all(s["end"] > s["start"] for s in segs)
    conn.close()


def test_wilson_interval_brackets_the_rate():
    lo, hi = replay.wilson(90, 100)
    assert 0.82 < lo < 0.9 < hi < 0.95
    assert replay.wilson(0, 0) is None


def test_reliability_bins_and_error():
    # Says 0.9 and is right 9 times in 10: perfectly calibrated.
    good = replay.reliability([(0.9, True)] * 9 + [(0.9, False)])
    assert good["ece"] < 1e-9 and good["bins"][0]["n"] == 10
    # Says 0.95 but is right half the time.
    bad = replay.reliability([(0.95, True), (0.95, False)])
    assert abs(bad["ece"] - 0.45) < 1e-9
    assert replay.reliability([])["ece"] is None


# --- fairer scoring ---

def test_frame_weights_follow_the_time_each_frame_stands_for():
    # Three quick frames then a long quiet stretch: the last frames carry the time, capped at 60 s a gap.
    w = replay.frame_weights([{"t": t} for t in (0, 2, 4, 29, 529)])
    assert w == [1.0, 2.0, 13.5, 42.5, 30.0]
    assert replay.frame_weights([{"t": 5}]) == [1.0]


def test_switch_delay_runs_from_the_first_disagreeing_frame():
    trace = [
        {"t": 0, "mode": "computer", "verdict": "computer"},
        {"t": 10, "mode": "computer", "verdict": "other"},
        {"t": 20, "mode": "computer", "verdict": "computer"},  # a blip: the clock starts over
        {"t": 30, "mode": "computer", "verdict": "other"},
        {"t": 40, "mode": "computer", "verdict": None},  # a failed call says nothing either way
        {"t": 55, "mode": "other", "verdict": "other"},
        {"t": 60, "mode": "computer", "verdict": "computer"},  # instant (a keypress out of away, say)
    ]
    assert replay.switch_delays(trace) == [25, 0.0]


def test_score_labels_splits_misses_into_lag_and_misread(tmp_path):
    import db

    conn = db.connect(tmp_path / "s.db")
    sid = db.start_session(conn)
    seen = {"computer": 0.02, "gaming": 0.02, "other": 0.94, "nobody": 0.02}
    for i in range(8):
        # Idle Mac throughout, so the camera decides: four frames at the computer, then four doing something else.
        probs = seen if i >= 4 else {**seen, "computer": 0.94, "other": 0.02}
        db.add_observation(
            conn, sid,
            {"ts": f"2026-11-14T18:00:{i * 5:02d}.000+00:00", "trigger": "fast", "score": 1.0, "app": "Cursor",
             "domain": None, "idle_s": 300.0, "thumb_path": None},
            {"ok": True, "latency_ms": 150.0, "tokens": 4400, "model": "jev", "activity": max(probs, key=probs.get),
             "confidence": 0.94, "probabilities": probs,
             "nouls": {"person_present": 0.97, "tablet_gaming": 0.02, "controllers_out": 0.02, "camera_ok": 0.98}},
        )
    db.end_session(conn, sid, "quit")
    db.set_label(conn, 2, "computer")
    db.set_label(conn, 5, "other")  # read correctly, but 5 s after the change the mode is still computer
    db.set_label(conn, 6, "away")  # the frame itself is misread
    r = replay.score_labels(conn)
    assert r["n"] == 3 and r["fused"]["accuracy"] == 1 / 3 and r["verdict"]["accuracy"] == 2 / 3
    assert r["misses"] == {"lag": 1, "evidence": 1, "rescued": 0}
    assert r["fused"]["weighted_accuracy"] == 1 / 3 and r["reaction"]["switches"] == 0


# --- backdating: the record moves a switch to where the evidence changed ---

def away_then_back():
    # At the computer, then the chair is empty from t=100 (Mac idle), with a frame every 5 s.
    seq = [obs(t, idle=1.0) for t in range(0, 100, 5)]
    seq += [obs(t, idle=300.0, person=0.02, activity="nobody") for t in range(100, 200, 5)]
    return {"id": 1, "start": 0.0, "end": 200.0, "end_reason": "quit", "observations": seq}


def test_switch_is_backdated_to_the_first_frame_that_said_so():
    session = away_then_back()
    live = replay.replay_session(session, P, backdate=False)
    recorded = replay.replay_session(session, P)
    assert [s["mode"] for s in live] == [s["mode"] for s in recorded] == ["computer", "away"]
    assert live[1]["start"] > 120  # the engine needed some 30 s of evidence
    assert recorded[1]["start"] == 100 and recorded[0]["end"] == 100
    assert replay.totals(recorded)["away"] == 100


def test_trace_keeps_both_the_recorded_and_the_live_mode():
    trace = []
    replay.replay_session(away_then_back(), P, trace)
    at = {tr["t"]: tr for tr in trace}
    assert at[100]["mode"] == "away" and at[100]["live_mode"] == "computer"
    assert at[95]["mode"] == at[95]["live_mode"] == "computer"
    # Reaction time is still measured on the live mode.
    assert replay.switch_delays(trace) == [live_start - 100 for live_start in
                                           [replay.replay_session(away_then_back(), P, backdate=False)[1]["start"]]]


def test_a_blip_is_not_backdated_across():
    session = away_then_back()
    session["observations"][22] = obs(110, idle=300.0)  # someone visible at the computer for one frame
    recorded = replay.replay_session(session, P)
    assert recorded[1]["mode"] == "away" and recorded[1]["start"] == 115


def test_segments_never_overlap_after_backdating(tmp_path):
    path = tmp_path / "f.db"
    fake.generate(3, 7, path)
    conn = sqlite3.connect(path)
    for session in replay.load(conn):
        segments = replay.replay_session(session, P)
        assert all(a["end"] <= b["start"] for a, b in zip(segments, segments[1:]))
        assert all(s["end"] > s["start"] for s in segments)
        # Backdating moves boundaries, never the amount of time covered.
        plain = replay.replay_session(session, P, backdate=False)
        assert abs(sum(s["end"] - s["start"] for s in segments) - sum(s["end"] - s["start"] for s in plain)) < 1e-6


def test_load_one_session_by_id(tmp_path):
    path = tmp_path / "f.db"
    fake.generate(2, 7, path)
    conn = sqlite3.connect(path)
    everything = replay.load(conn)
    assert len(everything) > 1
    assert replay.load(conn, session_id=everything[-1]["id"]) == [everything[-1]]


# --- framing check: a camera that can't see the chair ---

def typing_unseen(t):
    """Someone is typing (input a second ago), but the camera calls the chair empty."""
    return obs(t, idle=1.0, person=0.05, activity="nobody")


def test_a_camera_that_never_sees_the_typist_is_flagged_and_believed():
    # Hard rule: a camera that can't see him means away, even while typing. The framing check only flags
    # it, so the "Can't see you" notice can ask for the camera to be fixed.
    state, _ = run([typing_unseen(t) for t in range(0, 60, 5)])
    assert engine.is_blind(state.seen, P) and state.mode == "away"


def test_input_does_not_end_away_while_the_chair_looks_empty():
    state, _ = run([obs(t, idle=300.0, person=0.02, activity="nobody") for t in range(0, 100, 5)])
    assert state.mode == "away"
    state, _ = run([typing_unseen(t) for t in range(100, 120, 5)], state)
    assert state.mode == "away"
    state, events = run([obs(120, idle=1.0)], state)
    assert state.mode == "computer" and events[0]["t"] == 120


def test_away_waits_for_the_chair_to_stay_empty():
    frames = [obs(t) for t in range(0, 100, 25)]
    frames += [obs(t, person=0.02, idle=t - 98, activity="nobody") for t in (100, 105, 110, 115)]
    state, _ = run(frames)
    assert state.mode == "computer"  # 15 s empty
    state, _ = run([obs(t, person=0.02, idle=t - 98, activity="nobody") for t in (120, 125)], state)
    assert state.mode == "away"  # 20 s empty


def test_a_few_misses_do_not_make_the_camera_blind():
    frames = [obs(t, idle=1.0) for t in range(0, 100, 5)] + [typing_unseen(t) for t in range(100, 115, 5)]
    state, _ = run(frames)
    assert not engine.is_blind(state.seen, P)


def test_a_misaimed_camera_is_believed_again_once_the_mac_is_idle():
    frames = [typing_unseen(t) for t in range(0, 60, 5)]
    frames += [obs(t, idle=60.0 + t - 60, person=0.05, activity="nobody") for t in range(60, 200, 5)]
    state, _ = run(frames)
    assert engine.is_blind(state.seen, P)  # still known to be misaimed
    assert state.rule == "away" and state.mode == "away"


def test_framing_recovers_once_the_camera_sees_the_typist_again():
    state, _ = run([typing_unseen(t) for t in range(0, 40, 5)])
    assert engine.is_blind(state.seen, P)
    state, _ = run([obs(t, idle=1.0) for t in range(40, 140, 5)], state)
    assert not engine.is_blind(state.seen, P) and state.rule == "os"


def test_idle_frames_do_not_count_towards_framing():
    # Nobody typing and an empty chair is just an empty chair.
    state, _ = run([obs(t, idle=300.0, person=0.02, activity="nobody") for t in range(0, 200, 5)])
    assert state.seen == () and state.mode == "away"
