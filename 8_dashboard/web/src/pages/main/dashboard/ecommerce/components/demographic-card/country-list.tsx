import {
  misreadText,
  ReportMisread,
  useMisread,
} from "@/components/bibi/report-misread";
import { Button } from "@/components/ui/button";
import { useTranslations } from "@/i18n";
import { XIcon } from "@/icons";
import {
  percent,
  type ComplaintGroup,
  type Graph,
  type Summary,
} from "@/lib/bibi";
import { usePalette } from "@/lib/palette";
import { SearchIcon } from "@/icons";
import { useMemo } from "react";
import { cleanLabel } from "./complaint-map";
import { dotDate, QuoteList, type Quote } from "./quotes";

interface CountryListProps {
  summary: Summary;
  graph: Graph;
  named: ComplaintGroup[];
  colorOfGroup: (id: number) => string;
  group: number | null;
  selected: string | null;
  onSelect: (id: string | null) => void;
  onGroup: (id: number | null) => void;
  onPreview: (id: number | null) => void;
  /** an aspect code from the address (?aspect=, e.g. from the aspect comparison): only its groups are listed */
  aspect: string | null;
  onClearAspect: () => void;
  /** every complaint review of the product (graph.json quotes), newest first */
  quotes: Quote[];
  /** what is typed in the search box, and the reviews it finds (null = no search) */
  query: string;
  onQuery: (q: string) => void;
  results: Quote[] | null;
  /** the query the results are for (typing runs a moment ahead of it) */
  searched: string;
}

const rate = (v: number) => v.toFixed(1).replace(/\.0$/, "");

/** ["2025-07", "2025-08", "2025-09"] -> "2025.07~09"; across a year "2025.11~2026.01" */
const monthSpan = (months?: string[]) => {
  if (!months?.length) return "";
  const a = months[0].replace("-", ".");
  const b = months[months.length - 1].replace("-", ".");
  if (a === b) return a;
  return a.slice(0, 4) === b.slice(0, 4) ? `${a}~${b.slice(5)}` : `${a}~${b}`;
};

// Beside the map: the complaint groups (largest first); a chosen group lists its reviews, a clicked review
// shows its text and its most similar reviews.
export default function CountryList({
  summary,
  graph,
  named,
  colorOfGroup,
  group,
  selected,
  onSelect,
  onGroup,
  onPreview,
  aspect,
  onClearAspect,
  quotes,
  query,
  onQuery,
  results,
  searched,
}: CountryListProps) {
  const t = useTranslations("bibi");
  const p = usePalette();
  const misread = useMisread(summary.product_id);
  const drawn = useMemo(() => new Set(graph.nodes.map((n) => n.id)), [graph]);
  const box = (
    <div className="relative mb-1 print:hidden">
      <label
        htmlFor="complaint-search"
        className="mb-1.5 block text-sm font-medium text-gray-800 dark:text-white/90"
      >
        {t("searchLabel")}
      </label>
      <span className="pointer-events-none absolute bottom-0 left-3 flex h-10 items-center text-gray-400 [&_svg]:size-4">
        <SearchIcon />
      </span>
      <input
        id="complaint-search"
        type="text"
        value={query}
        onChange={(e) => onQuery(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape" && query) {
            e.preventDefault(); // the map's Escape (one step back) waits for the next press
            onQuery("");
          }
        }}
        placeholder={t("searchPlaceholder")}
        autoComplete="off"
        className="h-10 w-full rounded-lg border border-gray-300 bg-transparent ps-9 pe-10 text-sm text-gray-800 placeholder:text-gray-400 focus:border-brand-300 focus:ring-3 focus:ring-brand-500/10 focus:outline-hidden dark:border-gray-700 dark:bg-gray-900 dark:text-white/90 dark:placeholder:text-white/30"
      />
      {query && (
        <button
          type="button"
          onClick={() => onQuery("")}
          aria-label={t("clearSearch")}
          className="absolute right-0.5 bottom-0.5 flex size-9 items-center justify-center rounded-lg text-gray-400 hover:text-gray-700 dark:hover:text-white print:hidden [&_svg]:size-4"
        >
          <XIcon />
        </button>
      )}
    </div>
  );
  const node = graph.nodes.find((n) => n.id === selected);
  const chosen = graph.clusters.find((g) => g.id === group);
  const listed = aspect
    ? graph.clusters.filter((g) => g.aspect === aspect)
    : named;
  const largest = Math.max(...listed.map((g) => g.share), 0.01);
  const aspectName = (code: string) => summary.aspect_names[code] ?? code;
  const risingMark = (g: ComplaintGroup) =>
    g.rising ? (
      <span
        className="text-xs font-medium whitespace-nowrap"
        style={{ color: p.complaint.text }}
      >
        {t("rising")}
      </span>
    ) : null;

  const back = (
    <Button
      variant="ghost"
      size="icon-sm"
      onClick={() => (node ? onSelect(null) : onGroup(null))}
      aria-label={t("close")}
    >
      <XIcon />
    </Button>
  );

  if (node) {
    const similar = similarTo(graph, node.id).slice(0, 4);
    const date = (node as typeof node & { date?: string }).date ?? node.month;
    return (
      <div className="flex flex-col gap-3">
        {box}
        <div className="flex items-start justify-between gap-3">
          <p className="text-xs text-gray-500 dark:text-gray-400">
            {t("oneReview")} · {node.aspects.map(aspectName).join(" · ")} ·{" "}
            {dotDate(date)}
          </p>
          {back}
        </div>
        <p className="max-h-40 overflow-y-auto text-sm leading-relaxed text-gray-800 dark:text-white/90">
          {node.text}
        </p>
        <div className="border-t border-gray-100 pt-3 dark:border-gray-800">
          <p className="mb-2 text-xs font-medium text-gray-500 dark:text-gray-400">
            {t("readAsComplaint")}
          </p>
          <ul className="flex flex-col gap-1.5">
            {node.complaint.map((c) => (
              <li
                key={c}
                className="group/misread flex items-baseline gap-2 text-sm text-gray-600 dark:text-gray-300"
              >
                <span
                  className={misreadText(misread.isReported(c, "complaint"))}
                >{`“${c}”`}</span>
                <ReportMisread
                  misread={misread}
                  text={c}
                  said="complaint"
                  where="map"
                />
              </li>
            ))}
          </ul>
        </div>
        {similar.length > 0 && (
          <div className="border-t border-gray-100 pt-3 dark:border-gray-800">
            <p className="mb-2 text-xs font-medium text-gray-500 dark:text-gray-400">
              {t("similar")}
            </p>
            <ul className="flex flex-col gap-2">
              {similar.map((n) => (
                <li key={n.id}>
                  <button
                    type="button"
                    onClick={() => onSelect(n.id)}
                    className="text-start text-sm text-gray-600 hover:text-brand-500 dark:text-gray-300"
                  >
                    {`“${n.complaint[0]}”`}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    );
  }

  if (results) {
    const onMap = results.filter((q) => drawn.has(q.id)).length;
    return (
      <div className="flex flex-col gap-3">
        {box}
        {results.length ? (
          <>
            <p className="text-sm text-gray-700 dark:text-gray-300">
              {t("searchCount", { n: results.length.toLocaleString() })}
              {onMap < results.length && (
                <span className="text-gray-500 dark:text-gray-400">
                  {" · "}
                  {t("onMap", { n: onMap.toLocaleString() })}
                </span>
              )}
            </p>
            <QuoteList
              key={searched}
              quotes={results}
              title={t("searchList")}
              header={t("copyHeadSearch", {
                name: summary.name,
                query: searched,
                n: results.length.toLocaleString(),
              })}
              drawn={drawn}
              misread={misread}
              query={searched}
              dotOf={(q) =>
                named.some((g) => g.id === q.cluster)
                  ? colorOfGroup(q.cluster)
                  : p.inkMuted
              }
              onSelect={onSelect}
            />
          </>
        ) : (
          <p className="text-sm text-gray-500 dark:text-gray-400">
            {t("searchNone")}
          </p>
        )}
      </div>
    );
  }

  if (chosen) {
    const mine = quotes.filter((q) => q.cluster === chosen.id);
    const trend = graph as Graph & {
      recent_months?: string[];
      baseline_months?: string[];
      baseline?: string;
    };
    const span =
      trend.recent_months && trend.baseline_months
        ? `${monthSpan(trend.baseline_months)} vs ${monthSpan(trend.recent_months)}`
        : undefined;
    const perMonth = chosen as typeof chosen & {
      recent_per_month?: number;
      earlier_per_month?: number;
    };
    return (
      <div className="flex flex-col gap-3">
        {box}
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2">
            <span
              className="size-3 shrink-0 rounded-full"
              style={{ backgroundColor: colorOfGroup(chosen.id) }}
            />
            <p className="text-xs text-gray-500 dark:text-gray-400">
              {t("groupOf", {
                count: chosen.reviews.toLocaleString(),
                share: percent(chosen.share),
              })}{" "}
              ·{" "}
              <span className="whitespace-nowrap">
                {aspectName(chosen.aspect)}
              </span>
            </p>
          </div>
          {back}
        </div>
        <p className="text-base font-semibold text-gray-800 dark:text-white/90">{`“${cleanLabel(chosen.label)}”`}</p>
        {perMonth.recent_per_month != null &&
          perMonth.earlier_per_month != null && (
            <p className="flex flex-wrap items-center gap-x-2 text-xs text-gray-500 dark:text-gray-400">
              <span title={span}>
                {t(
                  trend.baseline === "last_year"
                    ? "rateLastYear"
                    : trend.baseline === "previous"
                      ? "ratePrevious"
                      : "rateEarlier",
                  {
                    earlier: rate(perMonth.earlier_per_month),
                    recent: rate(perMonth.recent_per_month),
                  },
                )}
              </span>
              {risingMark(chosen)}
            </p>
          )}
        <div className="border-t border-gray-100 pt-3 dark:border-gray-800">
          <MonthBars
            summary={summary}
            months={mine.map((q) => q.date.slice(0, 7))}
            colour={p.complaint.fill}
          />
        </div>
        <QuoteList
          key={chosen.id}
          quotes={mine}
          title={t("groupReviews", { n: mine.length.toLocaleString() })}
          header={t("copyHeadGroup", {
            name: summary.name,
            label: cleanLabel(chosen.label),
            n: mine.length.toLocaleString(),
            from: mine.length ? dotDate(mine[mine.length - 1].date) : "",
            to: mine.length ? dotDate(mine[0].date) : "",
          })}
          drawn={drawn}
          misread={misread}
          onSelect={onSelect}
        />
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-1">
      {box}
      <div aria-hidden className="h-2" />
      {aspect && (
        <div className="mb-1 flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1 rounded-full bg-brand-50 py-1 ps-3 pe-1 text-sm font-medium text-brand-700 dark:bg-brand-500/15 dark:text-brand-300">
            {t("aspectOnly", { aspect: aspectName(aspect) })}
            <button
              type="button"
              onClick={onClearAspect}
              aria-label={t("aspectClear")}
              title={t("aspectClear")}
              className="-my-1 flex size-9 items-center justify-center rounded-full hover:bg-brand-100 dark:hover:bg-brand-500/25 [&_svg]:size-3.5"
            >
              <XIcon />
            </button>
          </span>
        </div>
      )}
      {listed.length === 0 ? (
        <p className="text-sm text-gray-500 dark:text-gray-400">
          {t("aspectNone", { aspect: aspectName(aspect ?? "") })}
        </p>
      ) : (
        <ol className="flex flex-col">
          {listed.map((g) => (
            <li key={g.id}>
              <button
                type="button"
                onClick={() => onGroup(g.id)}
                onMouseEnter={() => onPreview(g.id)}
                onMouseLeave={() => onPreview(null)}
                onFocus={() => onPreview(g.id)}
                onBlur={() => onPreview(null)}
                className="group flex w-full flex-col gap-1 rounded-lg px-2 py-2 text-start hover:bg-gray-50 dark:hover:bg-white/5"
              >
                <span className="flex w-full items-center gap-3">
                  <span
                    className="size-3 shrink-0 rounded-full"
                    style={{ backgroundColor: colorOfGroup(g.id) }}
                  />
                  <span className="min-w-0 flex-1 truncate text-sm font-medium text-gray-800 group-hover:text-brand-500 dark:text-white/90">
                    {`“${cleanLabel(g.label)}”`}
                  </span>
                  <span
                    title={t("shareOf", { share: percent(g.share) })}
                    className="shrink-0 text-end text-xs text-gray-500 tabular-nums dark:text-gray-400"
                  >
                    {t("reviewsCount", { count: g.reviews.toLocaleString() })}
                  </span>
                </span>
                <span className="flex items-center gap-2 ps-6 text-xs text-gray-500 dark:text-gray-400">
                  {aspectName(g.aspect)}
                  {risingMark(g)}
                </span>
                <span className="ms-6 block h-1.5 overflow-hidden rounded-full bg-gray-100 dark:bg-gray-800">
                  <span
                    className="block h-full rounded-full"
                    style={{
                      width: `${(g.share / largest) * 100}%`,
                      backgroundColor: p.complaint.fill,
                    }}
                  />
                </span>
              </button>
            </li>
          ))}
        </ol>
      )}
      <p className="mt-2 text-xs text-gray-500 dark:text-gray-400">
        {t("shown", {
          total: graph.complaint_reviews.toLocaleString(),
          groups: graph.clusters.length.toLocaleString(),
        })}
      </p>
    </div>
  );
}

/** reviews of the group per month over the product's months, as small bars; a month still running is faded */
function MonthBars({
  summary,
  months,
  colour,
}: {
  summary: Summary;
  months: string[];
  colour: string;
}) {
  const t = useTranslations("bibi");
  const all = summary.months;
  if (all.length < 2) return null;
  const count = new Map<string, number>();
  for (const m of months) count.set(m, (count.get(m) ?? 0) + 1);
  const top = Math.max(1, ...all.map((m) => count.get(m) ?? 0));
  const W = 100 / all.length;
  return (
    <div>
      <p className="mb-1 text-xs font-medium text-gray-500 dark:text-gray-400">
        {t("monthly")}
      </p>
      <svg
        viewBox="0 0 100 28"
        preserveAspectRatio="none"
        className="h-8 w-full"
        aria-hidden="true"
      >
        {all.map((m, i) => {
          const v = count.get(m) ?? 0;
          const h = v ? Math.max(1.5, (v / top) * 28) : 0;
          return (
            <rect
              key={m}
              x={i * W + W * 0.15}
              y={28 - h}
              width={W * 0.7}
              height={h}
              fill={colour}
              opacity={m === summary.partial_month ? 0.35 : 1}
            >
              <title>{`${dotDate(m)} ${v}`}</title>
            </rect>
          );
        })}
      </svg>
      <div className="flex justify-between text-[11px] text-gray-500 tabular-nums dark:text-gray-400">
        <span>{dotDate(all[0])}</span>
        <span>{dotDate(all[all.length - 1])}</span>
      </div>
    </div>
  );
}

/** the reviews linked to this one, most similar first */
function similarTo(graph: Graph, id: string) {
  const byId = new Map(graph.nodes.map((n) => [n.id, n]));
  return graph.links
    .filter((l) => l.source === id || l.target === id)
    .sort((a, b) => b.sim - a.sim)
    .map((l) => byId.get(l.source === id ? l.target : l.source))
    .filter((n) => n !== undefined);
}
