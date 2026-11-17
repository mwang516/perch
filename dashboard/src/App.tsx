import { useEffect, useMemo, useState } from "react";

import { AccuracyPage } from "./Accuracy";
import { fetchMeta, type Meta } from "./api";
import { DayPage } from "./Day";
import { LabelPage } from "./Label";
import { LivePage } from "./Live";
import { StatsPage } from "./Stats";
import { TrendsPage } from "./Trends";
import { Tuning } from "./Tuning";

const PAGES = { day: "Day", trends: "Trends", live: "Live", label: "Label", accuracy: "Accuracy", stats: "Stats" } as const;
type Page = keyof typeof PAGES;

// "#trends", or "#day/2026-11-14" to open the Day page on a date.
function pageFromHash(): Page {
  const key = window.location.hash.slice(1).split("/")[0];
  return key in PAGES ? (key as Page) : "day";
}

function dateFromHash(): string | undefined {
  const date = window.location.hash.slice(1).split("/")[1];
  return /^\d{4}-\d{2}-\d{2}$/.test(date ?? "") ? date : undefined;
}

export function App() {
  const [page, setPage] = useState<Page>(pageFromHash);
  const [openDate, setOpenDate] = useState(dateFromHash);
  const [meta, setMeta] = useState<Meta | null>(null);
  // Engine thresholds changed in the tuning panel. They only affect what this browser tab shows.
  const [overrides, setOverrides] = useState<Record<string, number>>({});

  useEffect(() => {
    fetchMeta().then(setMeta, () => {});
    const onHash = () => {
      setPage(pageFromHash());
      setOpenDate(dateFromHash());
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const query = useMemo(
    () =>
      Object.entries(overrides)
        .map(([k, v]) => `&${k}=${v}`)
        .join(""),
    [overrides],
  );

  return (
    <main>
      <header>
        <h1>Perch</h1>
        {meta?.synthetic && <span className="badge">Synthetic data</span>}
        <div className="tabs" role="tablist">
          {(Object.keys(PAGES) as Page[]).map((p) => (
            <a key={p} href={`#${p}`} role="tab" aria-selected={p === page} className={p === page ? "tab active" : "tab"}>
              {PAGES[p]}
            </a>
          ))}
        </div>
      </header>

      {meta && (page === "day" || page === "trends" || page === "live" || page === "accuracy") && (
        <Tuning defaults={meta.params} overrides={overrides} onChange={setOverrides} />
      )}
      {page === "day" && <DayPage key={openDate ?? "today"} query={query} initialDate={openDate} />}
      {page === "trends" && <TrendsPage query={query} />}
      {page === "live" && <LivePage query={query} />}
      {page === "label" && <LabelPage />}
      {page === "accuracy" && <AccuracyPage query={query} />}
      {page === "stats" && <StatsPage />}
    </main>
  );
}
