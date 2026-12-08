import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

import config
from engine import Params
from sampler import Sampler

FRAME = np.zeros((360, 640, 3), np.uint8)


def triggers(sampler, times, busy=False):
    return [(t, hit[0]) for t in times if (hit := sampler.check(FRAME, t, "Cursor", 1.0, busy))]


def test_quiet_desk_only_sends_heartbeats():
    s = Sampler()
    sent = triggers(s, [i * 0.5 for i in range(121)])
    assert sent == [(0.0, "heartbeat"), (25.0, "heartbeat"), (50.0, "heartbeat")]


def test_failed_send_is_followed_by_a_fresh_frame():
    s = Sampler()
    assert triggers(s, [0.0]) == [(0.0, "heartbeat")]
    s.failed()
    sent = triggers(s, [i * 0.5 for i in range(1, 61)])
    assert sent == [(config.FAST_INTERVAL_S, "retry"), (config.FAST_INTERVAL_S + config.HEARTBEAT_S, "heartbeat")]


def test_retry_waits_while_a_request_is_in_flight():
    s = Sampler()
    triggers(s, [0.0])
    s.failed()
    assert triggers(s, [3.0], busy=True) == []
    assert triggers(s, [3.5]) == [(3.5, "retry")]


def test_away_stretches_the_heartbeat():
    s = Sampler()
    sent = [(t, hit[0]) for i in range(201) if (hit := s.check(FRAME, t := i * 0.5, "Cursor", 1.0, False, away=True))]
    assert sent == [(0.0, "heartbeat"), (45.0, "heartbeat"), (90.0, "heartbeat")]


def test_over_budget_sends_only_slow_heartbeats():
    s = Sampler()
    apps = ["Cursor", "Chrome"]
    sent = [hit[0] for i in range(601) if (hit := s.check(FRAME, i * 0.5, apps[i // 50 % 2], 1.0, False, budget="over"))]
    assert sent == ["heartbeat"] * (int(300 // config.OVER_BUDGET_HEARTBEAT_S) + 1)


def test_near_budget_slows_the_heartbeat():
    s = Sampler()
    sent = [t for i in range(401) if s.check(FRAME, t := i * 0.5, "Cursor", 1.0, False, budget="slow")]
    assert sent == [0.0, 75.0, 150.0]


def test_rapid_app_switching_is_rate_limited_but_not_lost():
    s = Sampler()
    apps = {0.0: "Cursor", 0.5: "Chrome", 1.0: "Cursor", 1.5: "Chrome"}
    sent = [(t, hit[0]) for i in range(21) if (hit := s.check(FRAME, t := i * 0.5, apps.get(t, "Chrome"), 1.0, False))]
    assert sent == [(0.0, "heartbeat"), (config.APP_CHANGE_MIN_S, "app_change")]


def moving(i):
    """A frame that differs from the one before it by far more than the motion threshold."""
    return np.full_like(FRAME, 200 if i % 2 else 0)


def test_fast_window_closes_once_frames_agree_with_the_mode():
    s = Sampler()
    assert s.check(moving(0), 0.0, "Cursor", 1.0, False) == ("heartbeat", 0.0)
    assert s.check(moving(1), 3.0, "Cursor", 1.0, False)[0] == "motion"
    s.answered(True)
    assert s.check(moving(1), 5.5, "Cursor", 1.0, False)[0] == "fast"
    s.answered(True)
    # Two frames in a row said nothing is changing: back to heartbeats, well inside the 30 s window.
    assert s.check(moving(1), 8.0, "Cursor", 1.0, False) is None
    assert s.check(moving(1), 5.5 + config.HEARTBEAT_S, "Cursor", 1.0, False)[0] == "heartbeat"


def test_fast_window_stays_open_while_a_change_is_under_way():
    s = Sampler()
    s.check(moving(0), 0.0, "Cursor", 1.0, False)
    s.check(moving(1), 3.0, "Cursor", 1.0, False)
    sent = []
    for i in range(1, 12):
        s.answered(False)  # each frame disagrees with the mode: the engine hasn't switched yet
        hit = s.check(moving(1), 3.0 + i * config.FAST_INTERVAL_S, "Cursor", 1.0, False)
        sent.append(hit[0] if hit else None)
    assert sent == ["fast"] * 11


def test_one_disagreeing_frame_restarts_the_count():
    s = Sampler()
    s.check(moving(0), 0.0, "Cursor", 1.0, False)
    s.check(moving(1), 3.0, "Cursor", 1.0, False)
    s.answered(True)
    s.answered(False)
    s.answered(True)
    assert s.check(moving(1), 5.5, "Cursor", 1.0, False)[0] == "fast"


def test_a_blind_camera_only_sends_slow_heartbeats():
    s = Sampler()
    sent = [t for i in range(601) if s.check(moving(i), t := i * 0.5, "Cursor", 1.0, False, blind=True)]
    assert sent == [k * config.BLIND_HEARTBEAT_S for k in range(int(300 // config.BLIND_HEARTBEAT_S) + 1)]


def test_no_heartbeat_is_slow_enough_to_look_like_a_gap():
    # Replay leaves a silence longer than reset_gap_s untracked (the Mac asleep). The sampler must never
    # make one by itself: away, blind, near the token cap and past it all stay well inside it.
    limit = Params().reset_gap_s - 2 * config.JEV_TIMEOUT_S
    for kwargs in ({}, {"away": True}, {"blind": True}, {"budget": "over"}, {"budget": "slow"},
                   {"away": True, "budget": "slow"}):
        s = Sampler()
        sent = [t for i in range(1201) if s.check(FRAME, t := i * 0.5, "Cursor", 300.0, False, **kwargs)]
        assert len(sent) > 2 and max(b - a for a, b in zip(sent, sent[1:])) < limit, kwargs
