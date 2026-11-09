import { cleanText, useMisreadVersion } from "@/components/bibi/report-misread";
import { useTranslations } from "@/i18n";
import { useGraph, type Graph, type Summary } from "@/lib/bibi";
import { usePalette } from "@/lib/palette";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import { useSearchParams } from "react-router";
import { cleanLabel } from "./complaint-map";
import ComplaintMap from "./complaint-map";
import CountryList from "./country-list";
import { quotesOf, search, searchIndex } from "./quotes";

const NAMED = 8; // groups with a colour and a name; the rest stay grey
const HINT_KEY = "bibi.mapHint.seen";

/** how to read the map: shown once per browser and again from the map's "?" */
function MapHint({
  onClose,
  className,
}: {
  onClose: () => void;
  className?: string;
}) {
  const t = useTranslations("bibi");
  return (
    <div
      role="note"
      className={`max-w-[15rem] rounded-lg border border-gray-200 bg-white px-3 py-2 text-xs leading-snug text-gray-700 shadow-theme-sm dark:border-gray-700 dark:bg-gray-800 dark:text-gray-200 print:hidden ${className ?? ""}`}
    >
      <p>{t("hint1")}</p>
      <p>{t("hint2")}</p>
      <p>{t("hint3")}</p>
      <button
        type="button"
        onClick={onClose}
        className="-ms-2 mt-0.5 h-9 rounded-md px-2 font-medium text-brand-600 hover:underline dark:text-brand-400"
      >
        {t("hintClose")}
      </button>
    </div>
  );
}

/** fetched again after a "잘못 분류" report (the server renames reported groups); the old map stays meanwhile */
function useMapGraph(id: string) {
  const first = useGraph(id);
  const version = useMisreadVersion(id);
  const [fresh, setFresh] = useState<{ id: string; data: Graph } | null>(null);
  useEffect(() => {
    if (!version) return;
    let alive = true;
    fetch(`/api/products/${id}/graph?v=${version}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data: Graph | null) => alive && data && setFresh({ id, data }))
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [id, version]);
  const now = fresh?.id === id ? fresh.data : first;
  const [last, setLast] = useState<Graph | null>(null);
  if (now && now !== last) setLast(now);
  if (now !== undefined) return { graph: now, loading: false };
  return { graph: last ?? undefined, loading: last != null };
}

/** character pairs shared by two sentences (Dice), for matching a quote to a group name */
function likeness(a: string, b: string) {
  const pairs = (t: string) => {
    const out = new Map<string, number>();
    const s = t.replace(/\s+/g, "");
    for (let i = 0; i < s.length - 1; i++)
      out.set(s.slice(i, i + 2), (out.get(s.slice(i, i + 2)) ?? 0) + 1);
    return out;
  };
  const x = pairs(a);
  const y = pairs(b);
  let both = 0;
  let total = 0;
  for (const [k, v] of x) both += Math.min(v, y.get(k) ?? 0);
  for (const v of x.values()) total += v;
  for (const v of y.values()) total += v;
  return total ? (2 * both) / total : 0;
}

/** the review (and group) a quoted complaint sentence belongs to: same sentence, else contained, else the group
 * whose name reads most alike */
function findComplaint(
  graph: Graph,
  text: string,
): { node: string | null; group: number | null } | null {
  const want = cleanText(text);
  if (!want) return null;
  const exact = graph.nodes.find((n) =>
    n.complaint.some((c) => cleanText(c) === want),
  );
  const part =
    exact ??
    graph.nodes.find((n) =>
      n.complaint.some(
        (c) => cleanText(c).includes(want) || want.includes(cleanText(c)),
      ),
    );
  if (part)
    return { node: part.id, group: part.cluster >= 0 ? part.cluster : null };
  let best: { id: number; score: number } | null = null;
  for (const g of graph.clusters) {
    const score = likeness(cleanText(g.label), want);
    if (!best || score > best.score) best = { id: g.id, score };
  }
  return best && best.score >= 0.3 ? { node: null, group: best.id } : null;
}

export default function DemographicCard({ summary }: { summary: Summary }) {
  const t = useTranslations("bibi");
  const tCard = useTranslations("ecommerce.demographic");
  const p = usePalette();
  const { graph, loading } = useMapGraph(summary.product_id);
  // the selection belongs to one product: switching product starts clean
  const [state, setState] = useState<{
    product: string;
    id: string | null;
    group: number | null;
    mark?: string | null;
  }>({
    product: summary.product_id,
    id: null,
    group: null,
  });
  const mine = state.product === summary.product_id;
  const selected = mine ? state.id : null;
  const group = mine ? state.group : null;
  const mark = mine && state.group != null ? (state.mark ?? null) : null;
  const select = useCallback(
    (id: string | null) =>
      setState((s) => ({
        product: summary.product_id,
        id,
        group: s.product === summary.product_id ? s.group : null,
      })),
    [summary.product_id],
  );
  const choose = useCallback(
    (g: number | null) =>
      setState({ product: summary.product_id, id: null, group: g }),
    [summary.product_id],
  );
  const [preview, setPreview] = useState<number | null>(null);

  const named = useMemo(() => (graph?.clusters ?? []).slice(0, NAMED), [graph]);
  const colorOfGroup = useCallback(
    (id: number) =>
      id >= 0 && id < NAMED ? (p.groups[id] ?? p.aspectOther) : p.aspectOther,
    [p],
  );
  const ready = graph && graph.clusters;

  const [hint, setHint] = useState(() => {
    try {
      return localStorage.getItem(HINT_KEY) !== "1";
    } catch {
      return true;
    }
  });
  const closeHint = () => {
    setHint(false);
    try {
      localStorage.setItem(HINT_KEY, "1");
    } catch {
      // storage blocked: the hint simply shows again next time
    }
  };

  // the list and the map follow the search ~150 ms after typing stops
  const [typed, setTyped] = useState({ product: summary.product_id, text: "" });
  const query = typed.product === summary.product_id ? typed.text : "";
  const [searched, setSearched] = useState("");
  useEffect(() => {
    const id = setTimeout(
      () => setSearched(query.trim()),
      query.trim() ? 150 : 0,
    );
    return () => clearTimeout(id);
  }, [query]);
  // ?aspect=<code>: only that aspect's groups, until the chip is cleared
  const [params, setParams] = useSearchParams();
  const asked = params.get("aspect");
  // an unknown code, or an aspect without groups in this product, filters nothing
  const aspect =
    asked && (!ready || ready.some((g) => g.aspect === asked)) ? asked : null;
  const aspectGroups = useMemo(
    () =>
      aspect && ready
        ? new Set(
            graph.clusters.filter((g) => g.aspect === aspect).map((g) => g.id),
          )
        : null,
    [aspect, ready, graph],
  );
  const clearAspect = useCallback(
    () =>
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.delete("aspect");
          return next;
        },
        { replace: true },
      ),
    [setParams],
  );
  const quotes = useMemo(() => (ready ? quotesOf(graph) : []), [ready, graph]);
  // built on the first search, not with every product
  const searching = searched !== "";
  const index = useMemo(
    () => (searching ? searchIndex(quotes) : null),
    [quotes, searching],
  );
  const results = useMemo(
    () => (searched && index ? search(index, searched) : null),
    [index, searched],
  );
  const matches = useMemo(
    () => (results ? new Set(results.map((q) => q.id)) : null),
    [results],
  );
  const onQuery = useCallback(
    (text: string) => {
      setTyped({ product: summary.product_id, text });
      if (text.trim()) setState((s) => ({ ...s, id: null })); // the results replace an open review
    },
    [summary.product_id],
  );
  // the keyword card's "모두 보기" fills the box and runs the search at once
  useEffect(() => {
    const on = (e: Event) => {
      const { productId, query: wanted } = (
        e as CustomEvent<{ productId: string; query: string }>
      ).detail;
      if (productId !== summary.product_id || !wanted?.trim()) return;
      onQuery(wanted);
      setSearched(wanted.trim());
    };
    window.addEventListener("bibi:search-complaints", on);
    return () => window.removeEventListener("bibi:search-complaints", on);
  }, [summary.product_id, onQuery]);

  // a top complaint clicked in the summary card: show its group here
  const pending = useRef<{
    productId: string;
    text: string;
    group?: number | null;
  } | null>(null);
  const focus = useCallback(
    (want: { productId: string; text: string; group?: number | null }) => {
      if (want.productId !== summary.product_id) return;
      if (!graph || !graph.clusters || loading) {
        pending.current = want; // map still loading: do it when it arrives
        return;
      }
      pending.current = null;
      // the group if the summary card named it, else found from the sentence
      const direct =
        want.group != null && graph.clusters.some((g) => g.id === want.group);
      const hit = direct
        ? { node: null, group: want.group ?? null }
        : findComplaint(graph, want.text);
      if (!hit) return;
      setPreview(null);
      setTyped({ product: summary.product_id, text: "" });
      if (hit.group != null)
        setState({
          product: summary.product_id,
          id: null,
          group: hit.group,
          mark: hit.node,
        });
      else if (hit.node)
        setState({ product: summary.product_id, id: hit.node, group: null });
    },
    [graph, loading, summary.product_id],
  );
  useEffect(() => {
    const on = (e: Event) =>
      focus(
        (
          e as CustomEvent<{
            productId: string;
            text: string;
            group?: number | null;
          }>
        ).detail,
      );
    window.addEventListener("bibi:focus-complaint", on);
    return () => window.removeEventListener("bibi:focus-complaint", on);
  }, [focus]);
  useEffect(() => {
    if (pending.current && graph) focus(pending.current);
  }, [graph, focus]);
  const panel = useRef<HTMLDivElement>(null);
  // the list's own height (it does not stretch), for the map beside it
  const [panelHeight, setPanelHeight] = useState(520);
  useEffect(() => {
    const el = panel.current;
    if (!el) return;
    // small changes (a line more or less) keep the map as it is: resizing the canvas is not free
    const watch = new ResizeObserver(([entry]) => {
      const h = Math.round(entry.contentRect.height);
      setPanelHeight((prev) => (Math.abs(prev - h) < 24 ? prev : h));
    });
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  const mapHeight = Math.min(900, Math.max(520, panelHeight));
  const node =
    ready && selected ? graph.nodes.find((n) => n.id === selected) : undefined;
  const chosen =
    ready && group != null
      ? graph.clusters.find((g) => g.id === group)
      : undefined;
  const peek = node
    ? `“${node.complaint[0]}”`
    : chosen
      ? `“${cleanLabel(chosen.label)}”`
      : null;

  return (
    <div className="rounded-2xl border border-gray-200 bg-white p-5 sm:p-6 dark:border-gray-800 dark:bg-white/3">
      <h3 className="text-lg font-semibold text-gray-800 dark:text-white/90">
        {tCard("title")}
      </h3>

      <div className="mt-5 grid grid-cols-12 gap-5">
        {/* on lg the map is as tall as the list (520-900 px), measured and set: the columns never stretch
            to each other, so they cannot feed back */}
        <div className="col-span-12 overflow-hidden rounded-xl border border-gray-200 bg-gray-50 lg:col-span-8 lg:self-start dark:border-gray-800 dark:bg-gray-900">
          <div
            className="relative h-[360px] sm:h-[520px] lg:h-(--map-h)"
            style={{ "--map-h": `${mapHeight}px` } as CSSProperties}
          >
            {hint && (
              <MapHint
                onClose={closeHint}
                className="absolute top-3 left-3 z-20 hidden sm:block"
              />
            )}
            {ready ? (
              <ComplaintMap
                graph={graph}
                named={named}
                colorOfGroup={colorOfGroup}
                group={group}
                preview={preview}
                selected={selected}
                mark={mark}
                matches={matches}
                aspectGroups={aspectGroups}
                onHelp={() => setHint(true)}
                loading={loading}
                onSelect={select}
                onGroup={choose}
              />
            ) : null}
            {ready && peek && (
              // narrow screens: the list is below the map, so say what was tapped right here
              <div className="absolute inset-x-2 bottom-2 z-10 flex items-center gap-3 rounded-lg border border-gray-200 bg-white px-3 py-2 shadow-theme-xs lg:hidden dark:border-gray-700 dark:bg-gray-800 print:hidden">
                <p className="line-clamp-2 min-w-0 flex-1 text-sm text-gray-700 dark:text-gray-200">
                  {peek}
                </p>
                <button
                  type="button"
                  onClick={() =>
                    panel.current?.scrollIntoView({
                      behavior: "smooth",
                      block: "start",
                    })
                  }
                  className="h-9 shrink-0 rounded-lg px-2 text-sm font-medium text-brand-500 dark:text-brand-400"
                >
                  {t("showDetail")} ↓
                </button>
              </div>
            )}
            {!ready && (
              <p className="flex h-full items-center justify-center px-6 text-center text-sm text-gray-500 dark:text-gray-400">
                {graph === undefined ? t("loading") : t("noMap")}
              </p>
            )}
          </div>
        </div>

        {hint && (
          // phones: under the map, so it covers nothing
          <div className="col-span-12 -mt-2 sm:hidden">
            <MapHint onClose={closeHint} />
          </div>
        )}

        <div
          ref={panel}
          className="col-span-12 scroll-mt-24 lg:col-span-4 lg:self-start"
        >
          {ready && (
            <CountryList
              summary={summary}
              graph={graph}
              named={named}
              colorOfGroup={colorOfGroup}
              group={group}
              selected={selected}
              onSelect={select}
              onGroup={(g) => {
                setPreview(null);
                choose(g);
              }}
              onPreview={setPreview}
              aspect={aspect}
              onClearAspect={clearAspect}
              quotes={quotes}
              query={query}
              onQuery={onQuery}
              results={results}
              searched={searched}
            />
          )}
        </div>
      </div>
    </div>
  );
}
