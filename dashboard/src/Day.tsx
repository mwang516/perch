import { useEffect, useState } from "react";

import { type Day, type DaySummary, fetchDay, fetchDays, fetchFocus, type FocusSession, MODE_LABEL, MODES } from "./api";
import { clock, duration, isoDate, longDate, shiftDate } from "./format";
import { Timeline } from "./Timeline";
import { Totals } from "./Totals";
import { Week } from "./Week";

const REFRESH_MS = 30_000;

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="tile">
      <div className="tile-label">{label}</div>
      <div className="tile-value">{value}</div>
      {note && <div className="tile-note">{note}</div>}
    </div>
  );
}

function Legend() {
  return (
    <div className="legend">
      {MODES.map((m) => (
        <span key={m}>
          <span className={`swatch mode-${m}`} />
          {MODE_LABEL[m]}
        </span>
      ))}
      <span>
        <span className="swatch coding lane-key" />
        Coding (lower strip)
      </span>
      <span>
        <span className="swatch focus-key" />
        Focus session (thin band), with nudges marked
      </span>
      <span>Blank: not tracked (Perch off or paused, no camera, or the Mac asleep)</span>
    </div>
  );
}

const END_TEXT: Record<string, string> = {
  done: "finished",
  stopped: "ended early",
  paused: "ended by pausing",
  quit: "ended by quitting",
  replaced: "replaced by a new one",
  error: "ended by an error",
};

function FocusCard({ sessions }: { sessions: FocusSession[] }) {
  return (
    <section className="card">
      <h3>Focus sessions</h3>
      <table>
        <thead>
          <tr>
            <th>Started</th>
            <th className="num">Length</th>
            <th className="num">At the computer</th>
            <th className="num">Off it</th>
            <th className="num">Away</th>
            <th className="num">Not seen</th>
            <th className="num">Nudges</th>
          </tr>
        </thead>
        <tbody>
          {sessions.map((f) => {
            const t = f.totals;
            const share = t.length > 0 ? Math.round((t.computer / t.length) * 100) : 0;
            return (
              <tr key={f.id}>
                <td>
                  {clock(f.start)}
                  <span className="total-note">
                    {" "}
                    · {f.end === null ? "running" : (END_TEXT[f.end_reason ?? ""] ?? "no clean end")}
                  </span>
                </td>
                <td className="num">
                  {duration(t.length)}
                  {f.planned_s != null && <span className="total-note"> of {duration(f.planned_s)}</span>}
                </td>
                <td className="num">
                  {duration(t.computer)} <span className="total-note">({share}%)</span>
                </td>
                <td className="num">{duration(t.other + t.gaming)}</td>
                <td className="num">{duration(t.away)}</td>
                <td className="num">{duration(t.unwatched + t.unknown)}</td>
                <td className="num">{f.nudges.length || "–"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="hint">
        "Off it" is time in the chair doing something else (phone, eating, gaming). "Not seen" is time with no
        camera, the Mac asleep, or a camera that couldn't see the chair. Focus sessions are started from the menu bar.
      </p>
    </section>
  );
}

export function DayPage({ query, initialDate }: { query: string; initialDate?: string }) {
  const today = isoDate(new Date());
  const [date, setDate] = useState(initialDate && initialDate <= today ? initialDate : today);
  const [day, setDay] = useState<Day | null>(null);
  const [week, setWeek] = useState<DaySummary[]>([]);
  const [focus, setFocus] = useState<FocusSession[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const ctl = new AbortController();
    // The week strip ends today unless the selected day is older than that.
    const weekEnd = date < shiftDate(today, -6) ? date : today;
    const load = () =>
      Promise.all([
        fetchDay(date, query, ctl.signal),
        fetchDays(weekEnd, 7, query, ctl.signal),
        fetchFocus(date, query, ctl.signal),
      ]).then(
        ([d, w, f]) => {
          setDay(d);
          setWeek(w);
          setFocus(f);
          setError(null);
        },
        (e: Error) => {
          if (e.name !== "AbortError") setError(e.message);
        },
      );
    load();
    const timer = date === today ? setInterval(load, REFRESH_MS) : undefined;
    return () => {
      ctl.abort();
      clearInterval(timer);
    };
  }, [date, today, query]);

  const t = day?.totals;
  const stats = day?.stats;
  return (
    <>
      <div className="daybar">
        <nav>
          <button onClick={() => setDate(shiftDate(date, -1))} aria-label="Previous day">
            ‹
          </button>
          <input
            type="date"
            value={date}
            max={today}
            onChange={(e) => e.target.value && setDate(e.target.value)}
            aria-label="Day"
          />
          <button onClick={() => setDate(shiftDate(date, 1))} disabled={date >= today} aria-label="Next day">
            ›
          </button>
          <button onClick={() => setDate(today)} disabled={date === today}>
            Today
          </button>
        </nav>
      </div>

      {error && <p className="error">Couldn't load the day: {error}</p>}

            {day && t && stats && (
        // The previous day stays up, dimmed, while the next one loads.
        <div className={day.date === date ? undefined : "stale"}>
          <h2>{longDate(day.date)}</h2>
          <section className="tiles">
            <Tile label="At desk" value={duration(t.at_desk)} note={`${duration(t.tracked)} tracked`} />
            <Tile
              label="Coding"
              value={duration(t.coding)}
              note={t.computer > 0 ? `${Math.round((t.coding / t.computer) * 100)}% of computer time` : undefined}
            />
            <Tile label="Gaming" value={duration(t.gaming)} />
            <Tile label="Away" value={duration(t.away)} note="while the agent was running" />
          </section>

          <section className="card">
            <h3>Timeline</h3>
            {day.segments.length === 0 ? (
              <p className="empty">Nothing tracked on this day.</p>
            ) : (
              <>
                <Timeline day={day} focus={focus} />
                <Legend />
              </>
            )}
          </section>

          {focus.length > 0 && <FocusCard sessions={focus} />}

          <div className="columns">
            <section className="card">
              <h3>Time by mode</h3>
              <Totals totals={t} />
            </section>
            <section className="card">
              <h3>Seven days</h3>
              <Week days={week} selected={date} onSelect={setDate} />
            </section>
          </div>

          {day.segments.length > 0 && (
            <details className="card">
              <summary>Segments table ({day.segments.length})</summary>
              <table>
                <thead>
                  <tr>
                    <th>Start</th>
                    <th>End</th>
                    <th>Mode</th>
                    <th className="num">Duration</th>
                  </tr>
                </thead>
                <tbody>
                  {day.segments.map((s) => (
                    <tr key={s.start}>
                      <td>{clock(s.start)}</td>
                      <td>{clock(s.end)}</td>
                      <td>
                        {MODE_LABEL[s.mode]}
                        {s.coding && ", coding"}
                      </td>
                      <td className="num">{duration(s.end - s.start)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          )}

          <footer>
            {stats.observations.toLocaleString()} observations · {stats.failed} failed
            {stats.observations > 0 && ` (${((stats.failed / stats.observations) * 100).toFixed(1)}%)`}
            {stats.median_latency_ms !== null && ` · median ${Math.round(stats.median_latency_ms)} ms`} · about $
            {stats.cost_usd.toFixed(2)} of Jev calls
          </footer>
        </div>
      )}
    </>
  );
}
