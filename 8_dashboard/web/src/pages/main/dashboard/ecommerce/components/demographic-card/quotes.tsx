// Every complaint review of a product as a quote (newest first; the map draws only a sample), the search
// over them, and the quote list with "모두 복사".
import {
  FlagIcon,
  misreadText,
  ReportMisread,
  type Misread,
} from "@/components/bibi/report-misread";
import { Button } from "@/components/ui/button";
import { useTranslations } from "@/i18n";
import type { Graph } from "@/lib/bibi";
import { cn } from "@/utils";
import { useState } from "react";

export interface Quote {
  id: string;
  /** map group, -1 = none */
  cluster: number;
  /** "2026-09-14" */
  date: string;
  aspects: string[];
  /** its complaint sentences joined " / " */
  text: string;
}

/** all complaint reviews, newest first (graph.json `quotes`, written by build_graph.py) */
export function quotesOf(graph: Graph): Quote[] {
  return (graph as Graph & { quotes: Quote[] }).quotes;
}

/** lower case, every space removed: "안 맞" and "안맞" are the same search */
const squash = (s: string) => s.toLowerCase().replace(/\s+/g, "");

/** quotes with their text prepared once, so a search per keystroke is only `includes` */
export function searchIndex(quotes: Quote[]) {
  return quotes.map((q) => ({ q, flat: squash(q.text) }));
}

/** the search's alternatives: "짜요|짠" finds either */
const terms = (query: string) => query.split("|").map(squash).filter(Boolean);

/** substring match ignoring spaces on both sides ("녹아서" finds "녹아 서", "안 맞" finds "안맞아요") */
export function search(
  index: ReturnType<typeof searchIndex>,
  query: string,
): Quote[] {
  const any = terms(query);
  if (!any.length) return [];
  return index
    .filter((x) => any.some((t) => x.flat.includes(t)))
    .map((x) => x.q);
}

/** where the query sits in the original text with spaces ignored: [start, end) in `text`, or null */
function findIgnoringSpaces(
  text: string,
  query: string,
): [number, number] | null {
  const any = terms(query);
  if (!any.length) return null;
  let flat = "";
  const at: number[] = []; // index in `text` of every character of `flat`
  for (let i = 0; i < text.length; i++) {
    if (/\s/.test(text[i])) continue;
    for (const c of text[i].toLowerCase()) {
      flat += c;
      at.push(i);
    }
  }
  const hits = any
    .map((t) => [flat.indexOf(t), t.length])
    .filter(([k]) => k >= 0)
    .sort((a, b) => a[0] - b[0]);
  if (!hits.length) return null;
  const [k, n] = hits[0];
  return [at[k], at[k + n - 1] + 1];
}

/** "2026-09-14" -> "2026.09.14", "2026-09" -> "2026.09" */
export const dotDate = (d: string) => d.replace(/-/g, ".");

/** copies text; falls back to a hidden textarea where the clipboard API is missing (plain http) */
async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const y = window.scrollY;
    const back = document.activeElement as HTMLElement | null;
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.top = "0";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.focus({ preventScroll: true });
    area.select();
    const ok = document.execCommand("copy");
    area.remove();
    back?.focus({ preventScroll: true });
    window.scrollTo({ top: y });
    return ok;
  }
}

const STEP = 30; // quotes shown at first and added per "더 보기"

/** the matched part of a quote in bold (search results) */
function Marked({ text, query }: { text: string; query?: string }) {
  const hit = query ? findIgnoringSpaces(text, query) : null;
  if (!hit) return <>{text}</>;
  const [from, to] = hit;
  return (
    <>
      {text.slice(0, from)}
      <mark className="rounded-sm bg-transparent font-semibold text-gray-900 dark:text-white">
        {text.slice(from, to)}
      </mark>
      {text.slice(to)}
    </>
  );
}

/** a quote list: header with the count and "{n}개 모두 복사", rows with date (and group dot), "더 보기" in steps */
export function QuoteList({
  quotes,
  title,
  header,
  drawn,
  misread,
  query,
  dotOf,
  onSelect,
}: {
  quotes: Quote[];
  title: string;
  /** first line of the copied text: product, what was listed, how many, when */
  header?: string;
  /** ids drawn on the map: only those open on the map when clicked */
  drawn: Set<string>;
  misread: Misread;
  query?: string;
  /** colour dot per quote (search results span groups) */
  dotOf?: (q: Quote) => string;
  onSelect: (id: string) => void;
}) {
  const t = useTranslations("bibi");
  const [shown, setShown] = useState(STEP);
  const [toast, setToast] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null); // review whose sentences are listed for "불만 아님"
  const tm = useTranslations("misread");
  const copy = async () => {
    // one line per review, whatever line breaks the review had
    const lines = quotes
      .map((q) => `- ${dotDate(q.date)} ${q.text.replace(/\s+/g, " ").trim()}`)
      .join("\n");
    if (await copyText(header ? `${header}\n${lines}` : lines)) {
      setToast(t("copied", { n: quotes.length.toLocaleString() }));
      setTimeout(() => setToast(null), 2000);
    }
  };
  return (
    <div className="relative">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <p className="text-xs font-medium text-gray-500 dark:text-gray-400">
          {title}
        </p>
        {quotes.length > 0 && (
          <Button variant="outline" size="sm" onClick={copy}>
            {t("copyAll")}
          </Button>
        )}
      </div>
      <ul className="flex max-h-80 flex-col gap-1.5 overflow-y-auto pe-1">
        {quotes.slice(0, shown).map((q) => {
          const sentences = q.text.split(" / ");
          const reported = sentences.filter((c) =>
            misread.isReported(c, "complaint"),
          ).length;
          const onMap = drawn.has(q.id);
          const menu = open === q.id;
          return (
            <li key={q.id} className="group/misread flex flex-col">
              <div className="flex items-baseline gap-2">
                <button
                  type="button"
                  disabled={!onMap}
                  onClick={() => onSelect(q.id)}
                  title={onMap ? undefined : t("notOnMap")}
                  className="flex min-w-0 flex-1 items-baseline gap-2 py-0.5 text-start text-sm text-gray-600 enabled:hover:text-brand-500 dark:text-gray-300 pointer-coarse:py-1.5"
                >
                  <span className="w-[4.6rem] shrink-0 text-xs whitespace-nowrap text-gray-500 tabular-nums dark:text-gray-400">
                    {dotDate(q.date)}
                  </span>
                  {dotOf && (
                    <span
                      className="size-2 shrink-0 translate-y-[-1px] rounded-full"
                      style={{ backgroundColor: dotOf(q) }}
                    />
                  )}
                  <span
                    className={`min-w-0 ${misreadText(reported === sentences.length)}`}
                  >
                    &ldquo;
                    <Marked text={q.text} query={query} />
                    &rdquo;
                  </span>
                </button>
                {sentences.length === 1 ? (
                  <ReportMisread
                    misread={misread}
                    text={sentences[0]}
                    said="complaint"
                    where="map"
                    collapse
                  />
                ) : (
                  // several sentences in one review: the flag opens one control per sentence
                  <button
                    type="button"
                    aria-expanded={menu}
                    onClick={() => setOpen(menu ? null : q.id)}
                    title={tm("notComplaint")}
                    className={cn(
                      "-my-1.5 inline-flex h-7 shrink-0 items-center gap-0.5 rounded-md px-1 text-gray-500 opacity-45 transition-opacity pointer-coarse:h-9",
                      "hover:bg-gray-100 hover:text-gray-800 hover:opacity-100 dark:text-gray-400 dark:hover:bg-white/5 dark:hover:text-white/90",
                      "group-focus-within/misread:opacity-100 group-hover/misread:opacity-100 pointer-coarse:opacity-80",
                      "focus-visible:opacity-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500",
                      (menu || reported > 0) && "opacity-100",
                    )}
                  >
                    <FlagIcon />
                    <span aria-hidden className="text-[10px]">
                      {menu ? "▴" : "▾"}
                    </span>
                    <span className="sr-only">
                      {reported ? tm("done") : tm("buttonComplaint")}
                    </span>
                  </button>
                )}
              </div>
              {menu && (
                <ul className="ms-[5.1rem] mt-1 mb-1.5 flex flex-col gap-1 border-s border-gray-200 ps-3 dark:border-gray-700">
                  {sentences.map((c) => (
                    <li
                      key={c}
                      className="group/misread flex items-baseline justify-between gap-2 text-xs text-gray-600 dark:text-gray-300"
                    >
                      <span
                        className={misreadText(
                          misread.isReported(c, "complaint"),
                        )}
                      >{`“${c}”`}</span>
                      <ReportMisread
                        misread={misread}
                        text={c}
                        said="complaint"
                        where="map"
                        className="opacity-100"
                      />
                    </li>
                  ))}
                </ul>
              )}
            </li>
          );
        })}
      </ul>
      {shown < quotes.length && (
        <Button
          variant="link"
          size="xs"
          className="mt-1 h-9! text-xs"
          onClick={() => setShown((s) => s + STEP)}
        >
          {t("showMore")} ({(quotes.length - shown).toLocaleString()})
        </Button>
      )}
      {toast && (
        <p
          role="status"
          className="absolute top-9 right-0 z-10 rounded-lg bg-gray-800 px-3 py-2 text-xs text-white shadow-theme-sm dark:bg-gray-700"
        >
          {toast}
        </p>
      )}
    </div>
  );
}
