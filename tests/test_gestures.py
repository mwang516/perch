import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import config
import gestures
from gestures import GestureTrigger, Reviver


def fires(trigger, frames):
    return [(t, g) for t, name, score in frames if (g := trigger.feed(name, score, t))]


def test_a_held_gesture_fires_once():
    t = GestureTrigger(hold_s=0.5, cooldown_s=2.0, min_score=0.6)
    frames = [(i * 0.125, "Victory", 0.9) for i in range(40)]
    assert fires(t, frames) == [(0.5, "Victory")]


def test_a_brief_flash_does_not_fire():
    t = GestureTrigger(0.5, 2.0, 0.6)
    assert fires(t, [(0.0, "Victory", 0.9), (0.125, "Victory", 0.9), (0.25, None, 0.0), (0.375, "Victory", 0.9)]) == []


def test_low_confidence_is_ignored():
    t = GestureTrigger(0.5, 2.0, 0.6)
    assert fires(t, [(i * 0.125, "Victory", 0.4) for i in range(20)]) == []


def test_refires_only_after_release_and_cooldown():
    t = GestureTrigger(0.5, 2.0, 0.6)
    hold = lambda start: [(start + i * 0.125, "Victory", 0.9) for i in range(8)]
    # Released and shown again 1 s later: still inside the cooldown.
    assert fires(t, hold(0.0) + [(1.0, None, 0.0)] + hold(1.125)) == [(0.5, "Victory")]
    # Shown again after the cooldown.
    assert fires(t, [(3.0, None, 0.0)] + hold(3.125)) == [(3.625, "Victory")]


def test_config_mapping_is_valid(monkeypatch):
    gestures.validate()
    monkeypatch.setattr(config, "GESTURE_ACTIONS", {"Wave": "play_pause"})
    with pytest.raises(ValueError):
        gestures.validate()
    monkeypatch.setattr(config, "GESTURE_ACTIONS", {"Victory": "launch_rocket"})
    with pytest.raises(ValueError):
        gestures.validate()


class FlakyRecognizer:
    """Fails on the calls numbered in `bad` (counted across every instance), and stays broken once it has."""
    calls, made = 0, 0

    def __init__(self, bad):
        self.bad, self.broken = bad, False
        FlakyRecognizer.made += 1

    def recognize(self, image):
        FlakyRecognizer.calls += 1
        if self.broken or FlakyRecognizer.calls in self.bad:
            self.broken = True
            raise RuntimeError("CalculatorGraph::Run() failed:\nPacket isn't the sole owner of the holder.")
        return image

    def close(self):
        if self.broken:
            raise RuntimeError("can't close a failed graph")


@pytest.fixture
def flaky():
    FlakyRecognizer.calls, FlakyRecognizer.made = 0, 0
    return FlakyRecognizer


def test_a_failed_recognizer_is_replaced_and_the_watcher_carries_on(flaky):
    r = Reviver(lambda: flaky({3}))
    assert [r.recognize(i, float(i)) for i in range(1, 6)] == [1, 2, None, 4, 5]
    assert flaky.made == 2 and r.failures == 1


def test_a_recognizer_that_keeps_failing_is_given_up_on(flaky):
    r = Reviver(lambda: flaky(set(range(1, 100))), limit=3, window_s=60.0)
    assert [r.recognize(i, float(i)) for i in range(3)] == [None, None, None]
    with pytest.raises(RuntimeError):
        r.recognize(3, 3.0)


def test_occasional_failures_never_add_up_to_giving_up(flaky):
    r = Reviver(lambda: flaky(set(range(1, 100))), limit=3, window_s=60.0)
    assert [r.recognize(i, i * 30.0) for i in range(20)] == [None] * 20


def test_mic_mute_explains_a_microphone_with_no_volume(monkeypatch):
    monkeypatch.setattr(gestures, "_osascript", lambda script: "missing value")
    with pytest.raises(RuntimeError, match="no input volume"):
        gestures._mic_mute()
