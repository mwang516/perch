"""Replays logged observations through the mode engine. Modes are derived at read time, never stored,
so changing a threshold re-derives every past day."""

import json
import math
import sqlite3
from datetime import datetime, timezone

import engine
from engine import Params, State


def to_epoch(iso: str) -> float:
    return datetime.fromisoformat(iso).timestamp()


def to_obs(row: sqlite3.Row | dict) -> dict:
    ok = row["status"] == "ok"
    answers = json.loads(row["answers"]) if ok else None
    return {
        "id": row["id"],
        "t": to_epoch(row["ts"]),
        "ok": ok,
        "nouls": answers["nouls"] if ok else None,
        "activity": answers["activity"]["probabilities"] if ok else None,
        "app": row["app"],
        "domain": row["chrome_domain"],
        "idle_s": row["idle_s"],
    }


def load(conn: sqlite3.Connection, start_iso: str | None = None, end_iso: str | None = None,
         session_id: int | None = None) -> list[dict]:
    """Sessions overlapping [start, end), each with its observations in time order; or just one, by id."""
    conn.row_factory = sqlite3.Row
    sessions = conn.execute(
        """SELECT * FROM sessions
           WHERE (:end IS NULL OR started_at < :end)
             AND (:start IS NULL OR ended_at IS NULL OR ended_at >= :start)
             AND (:id IS NULL OR id = :id)
           ORDER BY started_at""",
        {"start": start_iso, "end": end_iso, "id": session_id},
    ).fetchall()
    out = []
    for s in sessions:
        rows = conn.execute("SELECT * FROM observations WHERE session_id = ? ORDER BY ts", (s["id"],)).fetchall()
        out.append({
            "id": s["id"],
            "start": to_epoch(s["started_at"]),
            "end": to_epoch(s["ended_at"]) if s["ended_at"] else None,
            "end_reason": s["end_reason"],
            "setup": s["setup"] if "setup" in s.keys() else None,
            "observations": [to_obs(r) for r in rows],
        })
    return out


def replay_session(session: dict, p: Params = Params(), trace: list | None = None, backdate: bool = True) -> list[dict]:
    """Mode segments for one session: {session_id, mode, coding, start, end}.

    A gap between observations longer than reset_gap_s (the Mac asleep, the agent hung) is left out: nothing
    was observed, so that time is untracked, like time outside a session. It is never away. Walking away
    doesn't make a gap, because the camera keeps sending a frame every AWAY_HEARTBEAT_S and sees the chair.
    A session with no clean end (crash) stops at its last observation.

    The engine is causal: it switches some 20 to 30 s after the evidence changes, once it is sure. Read back
    later, that delay is known, so with `backdate` a switch is moved to the first frame of the unbroken run
    of frames that already said the new mode. The record gets the timing right without the live mode
    flickering. `trace` rows carry both: "mode" as recorded, "live_mode" as it stood at the time.
    """
    segments: list[dict] = []
    sid = session["id"]
    rows: list[dict] = []  # one per observation, in order; the trace
    floor = 0  # backdating never reaches before this row: the last switch, gap or reset

    def cut(at: float) -> None:
        """Ends the record at `at`, dropping anything that had started later (a coding split inside a run)."""
        while segments and segments[-1]["start"] >= at:
            segments.pop()
        if segments and (segments[-1]["end"] is None or segments[-1]["end"] > at):
            segments[-1]["end"] = at

    state, prev_t = State(), session["start"]
    for obs in session["observations"]:
        if obs["t"] - prev_t > p.reset_gap_s:
            cut(prev_t)  # the record stops at the last frame before the gap and starts afresh after it
            state, floor = State(), len(rows)
        before = state.mode
        state, events = engine.step(state, obs, p)
        # `verdict` is what this one frame says on its own, before smoothing; None when it says nothing.
        rows.append({"id": obs["id"], "t": obs["t"], "mode": state.mode, "live_mode": state.mode,
                     "coding": state.coding, "rule": state.rule, "verdict": state.verdict, "scores": state.scores})
        for e in events:
            at = e["t"]
            if e["mode"] != before:
                first = len(rows) - 1
                if backdate and before is not None:
                    while first > floor and rows[first - 1]["verdict"] in (e["mode"], None):
                        first -= 1
                    while rows[first]["verdict"] is None and first < len(rows) - 1:
                        first += 1  # a run doesn't start on a frame that said nothing
                    for row in rows[first:]:
                        row["mode"], row["coding"] = e["mode"], e["coding"]
                    at = rows[first]["t"]
                floor = len(rows) - 1
            cut(at)
            segments.append({"session_id": sid, "mode": e["mode"], "coding": e["coding"], "start": at, "end": None})
        prev_t = obs["t"]

    if trace is not None:
        trace.extend(rows)
    end = session["end"]
    if end is not None and end - prev_t > p.reset_gap_s:
        cut(prev_t)
    elif segments and segments[-1]["end"] is None:
        segments[-1]["end"] = prev_t if end is None else end
    return [s for s in segments if s["end"] is not None and s["end"] > s["start"]]


def replay(sessions: list[dict], p: Params = Params()) -> list[dict]:
    return [seg for s in sessions for seg in replay_session(s, p)]


def totals(segments: list[dict], start: float | None = None, end: float | None = None) -> dict:
    """Seconds per mode within [start, end), with coding split out of computer."""
    out = {m: 0.0 for m in engine.MODES} | {"coding": 0.0}
    for s in segments:
        a = s["start"] if start is None else max(s["start"], start)
        b = s["end"] if end is None else min(s["end"], end)
        if b > a:
            out[s["mode"]] += b - a
            if s["coding"]:
                out["coding"] += b - a
    return out


def focus_summary(conn: sqlite3.Connection, focus: sqlite3.Row | dict, p: Params = Params(),
                  now: float | None = None) -> dict:
    """What a focus session looked like, re-derived from the observations: seconds per mode inside it, and
    "unwatched" for the part with no tracking (camera gone, paused, the Mac asleep). A session still running,
    or cut short by a crash, runs to `now` or to its last observation."""
    start = to_epoch(focus["started_at"])
    if focus["ended_at"]:
        end = to_epoch(focus["ended_at"])
    else:
        end = now if now is not None else start
    sessions = load(conn, focus["started_at"], datetime.fromtimestamp(end, timezone.utc).isoformat(timespec="milliseconds"))
    t = totals(replay(sessions, p), start, end)
    watched = sum(t[m] for m in engine.MODES)
    return {**t, "length": end - start, "unwatched": max(0.0, end - start - watched)}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """95% Wilson score interval for k successes in n trials."""
    if n == 0:
        return None
    phat = k / n
    denom = 1 + z * z / n
    centre = (phat + z * z / (2 * n)) / denom
    half = z * math.sqrt(phat * (1 - phat) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def reliability(points: list[tuple[float, bool]], bins: int = 10) -> dict:
    """Calibration of (stated probability, was it true) pairs: per-bin rates and the expected calibration error."""
    out, ece = [], 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        inside = [(prob, hit) for prob, hit in points if lo <= prob < hi or (b == bins - 1 and prob == 1.0)]
        if not inside:
            continue
        mean_p = sum(prob for prob, _ in inside) / len(inside)
        rate = sum(hit for _, hit in inside) / len(inside)
        ece += len(inside) / len(points) * abs(mean_p - rate)
        out.append({"lo": lo, "hi": hi, "n": len(inside), "mean_p": mean_p, "rate": rate})
    return {"n": len(points), "ece": ece if points else None, "bins": out}


WEIGHT_CAP_S = 60.0


def frame_weights(observations: list[dict]) -> list[float]:
    """Seconds of the session each observation stands for: half the gap to each neighbour, each gap capped.
    Frames come every 2.5 s around movement and every 25 s when nothing changes, so counting frames equally
    over-counts moments of change; weighting by time undoes that."""
    ts = [o["t"] for o in observations]
    out = []
    for i, t in enumerate(ts):
        before = min(t - ts[i - 1], WEIGHT_CAP_S) if i else 0.0
        after = min(ts[i + 1] - t, WEIGHT_CAP_S) if i + 1 < len(ts) else 0.0
        out.append((before + after) / 2 or 1.0)
    return out


def switch_delays(trace: list[dict]) -> list[float]:
    """For each mode switch in one session's trace: seconds from the first frame whose own verdict disagreed
    with the mode (in the unbroken run leading up to the switch) until the mode changed."""
    delays, diverged_at, prev = [], None, None
    for tr in trace:
        mode = tr.get("live_mode", tr["mode"])
        if prev is not None and mode != prev:
            delays.append(tr["t"] - diverged_at if diverged_at is not None else 0.0)
            diverged_at = None
        if tr["verdict"] is not None:
            if tr["verdict"] == mode:
                diverged_at = None
            elif diverged_at is None:
                diverged_at = tr["t"]
        prev = mode
    return delays


def quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, round(q * (len(values) - 1)))]


def score_labels(conn: sqlite3.Connection, p: Params = Params(), sampled: str | None = None,
                 setup: str | None = None) -> dict:
    """Accuracy against hand labels, three ways: the engine's final (smoothed) mode, each frame's own verdict
    before smoothing, and the camera's activity answer alone.

    `sampled` keeps only labels picked that way ("random" gives an unbiased headline number).
    Labels marked "skip" (frame too unclear to judge) are left out.
    """
    conn.row_factory = sqlite3.Row
    labels = {
        r["observation_id"]: r["mode"]
        for r in conn.execute("SELECT observation_id, mode, sampled FROM labels")
        if r["mode"] != "skip" and (sampled is None or r["sampled"] == sampled)
    }
    pairs = []  # (truth, fused, camera, verdict, weight)
    activity_points, person_points = [], []
    delays: list[float] = []
    for session in load(conn):
        if setup is not None and (session["setup"] or "-") != setup:
            continue
        trace: list = []
        replay_session(session, p, trace)
        delays += switch_delays(trace)
        weights = frame_weights(session["observations"])
        for obs, tr, w in zip(session["observations"], trace, weights):
            if obs["id"] not in labels:
                continue
            truth = labels[obs["id"]]
            pairs.append((truth, tr["mode"], engine.camera_mode(obs), tr["verdict"], w))
            if obs["ok"]:
                activity_points.append((max(obs["activity"].values()), engine.camera_mode(obs) == truth))
                person_points.append((obs["nouls"]["person_present"], truth != "away"))

    def summarize(idx: int) -> dict:
        confusion: dict = {}
        for pair in pairs:
            row = confusion.setdefault(pair[0], {})
            pred = pair[idx] or "unknown"
            row[pred] = row.get(pred, 0) + 1
        correct = sum(row.get(truth, 0) for truth, row in confusion.items())
        per_mode = {}
        for mode in engine.MODES:
            support = sum(confusion.get(mode, {}).values())
            predicted = sum(row.get(mode, 0) for row in confusion.values())
            hit = confusion.get(mode, {}).get(mode, 0)
            if support or predicted:
                per_mode[mode] = {
                    "support": support,
                    "predicted": predicted,
                    "recall": hit / support if support else None,
                    "precision": hit / predicted if predicted else None,
                }
        # Time-weighted: each frame counts for the seconds it stands for. The interval uses the effective
        # sample size, which is smaller than the frame count when a few frames carry most of the time.
        total = sum(pair[4] for pair in pairs)
        right = sum(pair[4] for pair in pairs if pair[idx] == pair[0])
        n_eff = total * total / sum(pair[4] ** 2 for pair in pairs) if pairs else 0.0
        return {
            "accuracy": correct / len(pairs) if pairs else None,
            "interval": wilson(correct, len(pairs)),
            "weighted_accuracy": right / total if pairs else None,
            "weighted_interval": wilson(right / total * n_eff, n_eff) if pairs else None,
            "confusion": confusion,
            "per_mode": per_mode,
        }

    wrong = [pair for pair in pairs if pair[1] != pair[0]]
    return {
        "n": len(pairs),
        "fused": summarize(1),
        "camera": summarize(2),
        "verdict": summarize(3),
        # Why the final mode was wrong: the frame's own verdict was right and the smoothed mode hadn't caught
        # up ("lag"), or the verdict itself was wrong ("evidence"). "rescued" is smoothing fixing a bad frame.
        "misses": {
            "lag": sum(pair[3] == pair[0] for pair in wrong),
            "evidence": sum(pair[3] != pair[0] for pair in wrong),
            "rescued": sum(pair[1] == pair[0] and pair[3] != pair[0] for pair in pairs),
        },
        # Label-free, over every session: how long the mode takes to follow a change in the evidence.
        "reaction": {"switches": len(delays), "median_s": quantile(delays, 0.5), "p90_s": quantile(delays, 0.9)},
        "calibration": {"activity": reliability(activity_points), "person_present": reliability(person_points)},
    }
