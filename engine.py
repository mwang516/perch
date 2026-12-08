"""Mode engine: fuses one observation (Jev answers + Mac signals) into a mode, then smooths and switches.

Pure: no I/O and no clock. `step(state, obs, params) -> (new_state, events)` can be replayed over logged
observations, which is how the thresholds get tuned (see replay.py).

An observation is a dict:
    t        seconds (epoch) the frame was sent
    ok       False when the Jev call failed
    nouls    {"person_present", "tablet_gaming", "controllers_out", "camera_ok"} -> probability (when ok)
    activity {"computer", "gaming", "other", "nobody"} -> probability (when ok)
    app      frontmost app name or None
    domain   Chrome domain or None
    idle_s   seconds since the last keyboard or mouse input
"""

import math
from dataclasses import dataclass, field, replace

import config

MODES = ("computer", "gaming", "other", "away", "unknown")


def _d(name: str, default: float) -> float:
    return float(config.ENGINE.get(name, default))


@dataclass(frozen=True)
class Params:
    """All numbers are starting points, to be tuned by replaying real logs. An [engine] table in
    settings.toml overrides any of them by name."""

    # Smoothing time constant. Must stay above ~1.1x the heartbeat (25 s), or one odd heartbeat frame can flip the mode.
    tau_s: float = _d("tau_s", 30.0)
    switch_score: float = _d("switch_score", 0.6)  # a mode needs at least this smoothed score to take over
    switch_lead: float = _d("switch_lead", 0.15)  # ...and must lead the current mode by this much
    min_dwell_s: float = _d("min_dwell_s", 30.0)  # ...and the current mode must have lasted this long
    recent_input_s: float = _d("recent_input_s", 5.0)  # input this recent means he's certainly at the Mac
    active_input_s: float = _d("active_input_s", 60.0)  # the frontmost app is trusted only with input this recent
    # Away needs the chair to stay empty this long (from the first empty frame), so bending down or one stray
    # miss isn't away. Replay backdates the switch to that first frame.
    away_confirm_s: float = _d("away_confirm_s", 20.0)
    person_cutoff: float = _d("person_cutoff", 0.5)
    tablet_cutoff: float = _d("tablet_cutoff", 0.5)
    controllers_cutoff: float = _d("controllers_cutoff", 0.5)
    camera_cutoff: float = _d("camera_cutoff", 0.5)
    # An "other" answer this sure overrides Mac input older than recent_input_s. Above 1 turns it off.
    camera_override: float = _d("camera_override", 0.9)
    reset_gap_s: float = _d("reset_gap_s", 120.0)  # a longer gap between observations resets the smoothed scores
    stale_s: float = _d("stale_s", 90.0)  # this long with no usable evidence (failed Jev calls) means unknown
    # Framing check, for the "Can't see you" notice only. Input within recent_input_s means someone is at the
    # Mac; if the camera calls the chair empty on at least blind_share of the last blind_window such frames
    # (and at least blind_min_frames of them), it is misaimed. On the first real data this was 0-8% for a
    # camera that could see the desk and 97-100% for one pointed down at the keyboard.
    blind_window: float = _d("blind_window", 20)
    blind_min_frames: float = _d("blind_min_frames", 6)
    blind_share: float = _d("blind_share", 0.5)


@dataclass(frozen=True)
class State:
    mode: str | None = None
    coding: bool = False
    since: float = 0.0
    scores: dict = field(default_factory=dict)
    last_t: float | None = None  # time of the last observation that carried evidence
    seen: tuple = ()  # framing check: for recent frames taken during input, did the camera see someone
    rule: str | None = None  # which fusion rule decided the latest frame
    verdict: str | None = None  # what the latest frame said on its own, before smoothing; None if nothing
    empty_since: float | None = None  # first frame of the current unbroken run of empty-chair frames


@dataclass(frozen=True)
class Fused:
    scores: dict  # mode -> weight, sums to 1; empty means no evidence
    coding: bool | None  # None when the Mac signals have no opinion
    rule: str  # which rule decided, for debugging and the ablation


def is_coding(obs: dict) -> bool:
    return obs["app"] in config.CODING_APPS or (
        obs["app"] == config.CHROME_APP and obs["domain"] in config.CODING_DOMAINS
    )


def os_mode(obs: dict) -> str:
    return "gaming" if obs["app"] in config.GAME_APPS else "computer"


def camera_mode(obs: dict) -> str | None:
    """What the camera alone says, for the camera-only vs fused comparison."""
    if not obs["ok"]:
        return None
    choice = max(obs["activity"], key=obs["activity"].get)
    return "away" if choice == "nobody" else choice


def fuse(obs: dict, p: Params = Params()) -> Fused:
    if not obs["ok"]:
        # No camera answer. Recent input still says he's at the Mac; otherwise this frame is no evidence.
        if obs["idle_s"] < p.active_input_s:
            mode = os_mode(obs)
            return Fused({mode: 1.0}, is_coding(obs) if mode == "computer" else None, "os_only")
        return Fused({}, None, "jev_error")
    n = obs["nouls"]
    if n["camera_ok"] < p.camera_cutoff:
        return Fused({"unknown": 1.0}, None, "camera_bad")

    idle = obs["idle_s"]
    # Hard rule: if the camera can't see him, he's away, whatever the Mac says. step() still waits
    # away_confirm_s before switching, so a few seconds out of view (bending down, a stray miss) don't count.
    if n["person_present"] < p.person_cutoff:
        return Fused({"away": 1.0}, None, "away")
    # Tablet gaming overrides the Mac: Chrome or Cursor may sit frontmost while he taps on the iPad.
    if n["tablet_gaming"] >= p.tablet_cutoff:
        return Fused({"gaming": 1.0}, None, "tablet")
    # A confident camera beats input that isn't fresh: one mouse nudge shouldn't hide a phone in both hands
    # for the next minute. Input within recent_input_s still wins.
    a = obs["activity"]
    if p.recent_input_s <= idle < p.active_input_s and a["other"] >= p.camera_override:
        return Fused({"other": 1.0}, None, "camera_other")
    if idle < p.active_input_s:
        mode = os_mode(obs)
        return Fused({mode: 1.0}, is_coding(obs) if mode == "computer" else None, "os")

    # Idle Mac, someone in the chair. The controllers are for a game on the Mac, so playing shows up above,
    # as input in a game app. Seeing them out settles one case only: that game still frontmost with no input
    # for a minute is a pause between songs, not the end of the session. Lying on the desk beside any other
    # app they mean nothing.
    if n["controllers_out"] >= p.controllers_cutoff and os_mode(obs) == "gaming":
        return Fused({"gaming": 1.0}, None, "controllers")
    # Otherwise the camera decides. "nobody" can't mean away here, so it counts as other.
    scores = {"computer": a["computer"], "gaming": a["gaming"], "other": a["other"] + a["nobody"]}
    return Fused(scores, None, "camera")


def watch_framing(seen: tuple, obs: dict, p: Params = Params()) -> tuple:
    """`seen` updated with this frame, if it was taken while someone was certainly at the Mac."""
    if not obs["ok"] or obs["idle_s"] >= p.recent_input_s:
        return seen
    return (seen + (obs["nouls"]["person_present"] >= p.person_cutoff,))[-int(p.blind_window):]


def is_blind(seen: tuple, p: Params = Params()) -> bool:
    """The camera keeps calling the chair empty while someone is typing: it can't see the chair."""
    return len(seen) >= p.blind_min_frames and seen.count(False) >= p.blind_share * len(seen)


def step(state: State, obs: dict, p: Params = Params()) -> tuple[State, list[dict]]:
    t = obs["t"]
    seen = watch_framing(state.seen, obs, p)
    f = fuse(obs, p)
    rule = f.rule
    verdict = max(f.scores, key=f.scores.get) if f.scores else None
    gap = None if state.last_t is None else t - state.last_t
    empty_since = (state.empty_since if state.empty_since is not None else t) if f.rule == "away" else None
    if not f.scores:
        if gap is not None and gap <= p.stale_s:
            # A failed call is absorbed; the next good frame smooths over the whole gap.
            return replace(state, seen=seen, rule=rule, verdict=None), []  # empty_since is kept
        f = Fused({"unknown": 1.0}, None, f.rule)

    if gap is None or gap < 0 or gap > p.reset_gap_s:
        scores = {m: f.scores.get(m, 0.0) for m in MODES}
    else:
        # Time-weighted EMA: exp(-gap/tau) of the old score survives, so two 10 s gaps equal one 20 s gap.
        alpha = 1 - math.exp(-gap / p.tau_s)
        scores = {m: s + alpha * (f.scores.get(m, 0.0) - s) for m, s in state.scores.items()}

    mode, since, coding = state.mode, state.since, state.coding
    if mode == "away" and obs["idle_s"] < p.recent_input_s and f.rule != "away":
        # Leaving away is instant on input, even if this frame's Jev call failed, unless the camera still
        # sees an empty chair.
        mode, since = os_mode(obs), t
        scores = {m: 1.0 if m == mode else 0.0 for m in MODES}
    else:
        top = max(MODES, key=scores.get)
        if mode is None:
            mode, since = top, t
        elif (
            top != mode
            and scores[top] >= p.switch_score
            and scores[top] - scores[mode] >= p.switch_lead
            # Coming back from away shouldn't wait out the dwell.
            and (t - since >= p.min_dwell_s or mode == "away")
            and (top != "away" or (empty_since is not None and t - empty_since >= p.away_confirm_s))
        ):
            mode, since = top, t

    if mode != "computer":
        coding = False
    elif obs["idle_s"] < p.active_input_s:
        coding = is_coding(obs)
    elif state.mode != "computer":
        coding = False

    events = []
    if mode != state.mode or coding != state.coding:
        events.append({"t": t, "mode": mode, "coding": coding})
    return State(mode, coding, since, scores, t, seen, rule, verdict, empty_since), events
