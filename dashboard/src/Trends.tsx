import { useEffect, useState } from "react";

import { type DaySummary, fetchDays, type Mode, MODE_LABEL } from "./api";
import { duration, isoDate, parseDate, shiftDate } from "./format";
import { Week } from "./Week";

const RANGES = [7, 30, 90];
const ROWS: (Mode | "coding")[] = ["computer", "coding", "gaming", "other", "away"];
const ROW_LABEL: Record<string, string> = { ...MODE_LABEL, coding: "of which coding" };
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
type Key = keyof DaySummary["totals"];

const sum = (days: DaySummary[], key: Key) => days.reduce((total, d) => total + d.totals[key], 0);
// A day counts as tracked once Perch ran for a minute; averages leave the other days out.
const tracked = (days: DaySummary[]) => days.filter((d) => d.totals.tracked >= 60);

function change(now: number, before: number, hasBefore: boolean, n: number): string {
  if (!hasBefore) return `nothing tracked in the ${n} days before`;
  const diff = now - before;
  if (Math.abs(diff) < 60) return `same as the ${n} days before`;
  return `${diff > 0 ? "up" : "down"} ${duration(Math.abs(diff))} on the ${n} days before`;
}

function rangeText(days: DaySummary[]): string {
  const fmt = (iso: string) => parseDate(iso).toLocaleDateString([], { month: "short", day: "numeric" });
  return `${fmt(days[0].date)} to ${fmt(days[days.length - 1].date)}`;
}

function downloadCsv(days: DaySummary[]) {
  const keys: Key[] = ["computer", "coding", "gaming", "other", "away", "unknown", "tracked", "at_desk"];
  const lines = [["date", ...keys.map((k) => `${k}_seconds`)].join(",")];
  for (const d of days) lines.push([d.date, ...keys.map((k) => Math.round(d.totals[k]))].join(","));
  const url = URL.createObjectURL(new Blob([lines.join("\n") + "\n"], { type: "text/csv" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = `perch-${days[0].date}-to-${days[days.length - 1].date}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

/** Totals and patterns over a week, a month or a quarter, against the same length of time before it. */
export function TrendsPage({ query }: { query: string }) {
  const today = isoDate(new Date());
  const [n, setN] = useState(7);
  const [until, setUntil] = useState(today);
  const [all, setAll] = useState<DaySummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const ctl = new AbortController();
    // Twice the range: the second half is shown, the first half is what it is compared against.
    fetchDays(until, n * 2, query, ctl.signal).then(
      (d) => {
        setAll(d);
        setError(null);
      },
      (e: Error) => e.name !== "AbortError" && setError(e.message),
    );
    return () => ctl.abort();
  }, [n, until, query]);

  if (error) return <p className="error">Couldn't load trends: {error}</p>;
  if (!all) return null;
  // While a new range loads, the old one stays up; slice by what actually arrived.
  const half = all.length / 2;
  const before = all.slice(0, half);
  const days = all.slice(half);
  const active = tracked(days);
  const hasBefore = tracked(before).length > 0;
  const atDesk = sum(days, "at_desk");
  const totalTracked = sum(days, "tracked");
  const best = active.reduce<DaySummary | null>((top, d) => (!top || d.totals.at_desk > top.totals.at_desk ? d : top), null);

  const byWeekday = WEEKDAYS.map((name, i) => {
    const hits = active.filter((d) => (parseDate(d.date).getDay() + 6) % 7 === i);
    return { name, days: hits.length, average: hits.length ? sum(hits, "at_desk") / hits.length : 0 };
  });
  const maxWeekday = Math.max(1, ...byWeekday.map((w) => w.average));

  const label = (date: Date) => {
    if (half <= 7) return `${date.toLocaleDateString([], { weekday: "short" })} ${date.getDate()}`;
    const show = half <= 31 ? date.getDay() === 1 : date.getDate() === 1 || date.getDate() === 15;
    return show ? date.toLocaleDateString([], { month: "short", day: "numeric" }) : "";
  };

  return (
    <>
      <div className="daybar">
        <span className="progress">{rangeText(days)}</span>
        <nav>
          <button onClick={() => setUntil(shiftDate(until, -n))} aria-label="Earlier period">
            ‹
          </button>
          <select value={n} onChange={(e) => setN(Number(e.target.value))} aria-label="Period length">
            {RANGES.map((r) => (
              <option key={r} value={r}>
                {r} days
              </option>
            ))}
          </select>
          <button
            onClick={() => setUntil(shiftDate(until, n) > today ? today : shiftDate(until, n))}
            disabled={until >= today}
            aria-label="Later period"
          >
            ›
          </button>
          <button onClick={() => setUntil(today)} disabled={until === today}>
            Latest
          </button>
        </nav>
      </div>

      {active.length === 0 ? (
        <section className="card">
          <p className="empty">Nothing tracked in this period.</p>
        </section>
      ) : (
        <>
          <section className="tiles">
            <div className="tile">
              <div className="tile-label">At desk</div>
              <div className="tile-value">{duration(atDesk)}</div>
              <div className="tile-note">{change(atDesk, sum(before, "at_desk"), hasBefore, half)}</div>
            </div>
            <div className="tile">
              <div className="tile-label">Average day</div>
              <div className="tile-value">{duration(atDesk / active.length)}</div>
              <div className="tile-note">
                over the {active.length} of {half} days Perch was running
              </div>
            </div>
            <div className="tile">
              <div className="tile-label">Coding</div>
              <div className="tile-value">{duration(sum(days, "coding"))}</div>
              <div className="tile-note">{change(sum(days, "coding"), sum(before, "coding"), hasBefore, half)}</div>
            </div>
            <div className="tile">
              <div className="tile-label">Gaming</div>
              <div className="tile-value">{duration(sum(days, "gaming"))}</div>
              <div className="tile-note">{change(sum(days, "gaming"), sum(before, "gaming"), hasBefore, half)}</div>
            </div>
          </section>

          <section className="card">
            <h3>Each day</h3>
            <Week
              days={days}
              selected=""
              onSelect={(date) => (window.location.hash = `day/${date}`)}
              label={label}
              dense={half > 7}
            />
            <p className="hint">
              Click a day to open it.
              {best && ` Longest day at the desk: ${parseDate(best.date).toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}, ${duration(best.totals.at_desk)}.`}
            </p>
          </section>

          <div className="columns">
            <section className="card">
              <h3>Time by mode</h3>
              <table>
                <thead>
                  <tr>
                    <th>Mode</th>
                    <th className="num">Total</th>
                    <th className="num">Average day</th>
                    <th className="num">Share</th>
                    <th className="num">Before</th>
                  </tr>
                </thead>
                <tbody>
                  {ROWS.map((m) => (
                    <tr key={m} className={m === "coding" ? "sub-row" : undefined}>
                      <td>{ROW_LABEL[m]}</td>
                      <td className="num">{duration(sum(days, m))}</td>
                      <td className="num">{duration(sum(days, m) / active.length)}</td>
                      <td className="num">{totalTracked > 0 ? `${Math.round((sum(days, m) / totalTracked) * 100)}%` : "–"}</td>
                      <td className="num">{hasBefore ? duration(sum(before, m)) : "–"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="hint">
                Share is of the {duration(totalTracked)} Perch was running. "Before" is the {half} days before this
                period.{" "}
                <button className="link" onClick={() => downloadCsv(days)}>
                  Download these days as CSV
                </button>
              </p>
            </section>
            <section className="card">
              <h3>Average at desk by weekday</h3>
              <div className="totals">
                {byWeekday.map((w) => (
                  <div className="total-row" key={w.name}>
                    <span className="total-label">{w.name}</span>
                    <span className="total-bar">
                      <span className="fill mode-computer" style={{ width: `${(w.average / maxWeekday) * 100}%` }} />
                      <span className="total-value">
                        {w.days ? duration(w.average) : "–"}
                        {w.days > 1 && <span className="total-note"> · {w.days} days</span>}
                      </span>
                    </span>
                  </div>
                ))}
              </div>
              <p className="hint">Only days Perch was running are averaged.</p>
            </section>
          </div>
        </>
      )}
    </>
  );
}
