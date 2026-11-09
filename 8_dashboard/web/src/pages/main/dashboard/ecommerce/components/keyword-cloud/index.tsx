// Word cloud of one product's review keywords. d3-cloud only computes the layout; the words are SVG text,
// one colour per tab. The 불만 tab shows only complaint sentences, the 긍정 tab only praise ones.
import { Button } from "@/components/ui/button";
import { ButtonGroup } from "@/components/ui/button-group";
import {
  MisreadHint,
  misreadText,
  ReportMisread,
  useMisread,
} from "@/components/bibi/report-misread";
import { useTranslations } from "@/i18n";
import {
  useGraph,
  useKeywords,
  type Example,
  type Keyword as ApiKeyword,
  type Keywords as ApiKeywords,
} from "@/lib/bibi";
import { useTheme } from "@/contexts/theme-context";
import { FONT_FAMILY, usePalette } from "@/lib/palette";
import { cn } from "@/utils";
import cloud, { type Cloud, type CloudWord } from "d3-cloud";
import { useEffect, useRef, useState } from "react";

/** `label` is the form staff read (짜다 -> 짜요); `word` stays the key. */
type Keyword = ApiKeyword & { label?: string };
type Keywords = Omit<ApiKeywords, "positive" | "negative"> & {
  positive: Keyword[];
  negative: Keyword[];
};

type Tab = "complaint" | "praise";
const TABS: Tab[] = ["complaint", "praise"];
const MAX_WORDS = 60;
const MIN_PX = 15;
const EXAMPLES = 5;

const shownAs = (w: Keyword) => w.label || w.word;

const HANGUL = /[가-힣]/;

/**
 * What to search the complaint sentences for, so the map's search finds the word however it is written:
 * - a negated predicate (안 늘어나다): its stem without 하 (늘어나, 바삭), which matches 안 늘어나요 and
 *   늘어나지 않아요 alike; a one-letter stem gets the 안 (안 맞), or it would match nearly everything (맞).
 * - a noun: its most common spelling in the example sentences (text.slice(start, end): 에프 for 에어프라이어).
 * - a predicate: its dictionary stem (비싸, 늘어나; 하다 words without 하) when that is found in at least as many
 *   example sentences as the most common written stem (비싼 would miss 비싸요).
 * - never shorter than 2 letters: a one-letter word or stem (녹, 짜, 물) becomes its most common two-letter written
 *   form in the examples (녹아, 짜요), else the label without 요, else the label.
 */
function searchQuery(w: Keyword): string {
  const predicate = /다$/.test(w.word);
  if (w.word.startsWith("안 ")) {
    const stem = w.word.slice(2).replace(/다$/, "");
    if (stem.length === 1) return `안 ${stem}`; // "안 맞": 3 characters with the space
    return stem.length > 2 && stem.endsWith("하") ? stem.slice(0, -1) : stem;
  }
  const examples = [
    ...(w.examples?.neg ?? []),
    ...(w.examples?.pos ?? []),
  ].filter((e) => e.start >= 0 && e.end > e.start && e.end <= e.text.length);
  const mode = (items: string[]) => {
    const counts = new Map<string, number>();
    for (const x of items) if (x) counts.set(x, (counts.get(x) ?? 0) + 1);
    let best = "";
    for (const [x, n] of counts) if (n > (counts.get(best) ?? 0)) best = x;
    return best;
  };
  // never fewer than 2 letters: 짜 would find 진짜 and 짜증
  const fallback = () => {
    const label = shownAs(w);
    const stripped = label.replace(/요$/, "");
    return stripped.length >= 2 ? stripped : label;
  };
  const surface = mode(
    examples.map((e) => e.text.slice(e.start, e.end).trim()),
  );
  if (surface.length >= 2) {
    if (!predicate) return surface;
    let stem = w.word.replace(/다$/, "");
    if (stem.length > 2 && stem.endsWith("하")) stem = stem.slice(0, -1);
    const found = (q: string) =>
      examples.filter((e) => e.text.includes(q)).length;
    return stem.length > 1 && found(stem) >= found(surface) ? stem : surface;
  }
  // a one-letter word or stem (녹, 짜, 물): its most common two-letter written form (녹아, 짜요)
  const twoLetters = mode(
    examples
      .map((e) => e.text.slice(e.start, e.start + 2))
      .filter((x) => x.length === 2 && HANGUL.test(x[0]) && HANGUL.test(x[1])),
  );
  return twoLetters || fallback();
}

// Letters that start an ending after a one-letter verb stem (녹+아, 짜+서, 작+은) and particles after a one-letter
// noun (물+이): only these extend a one-letter stem, so 짜 never becomes 짜증 and 작 never 작년.
const ENDING_START = new Set(
  "아어요서고게지은는다니면네던더기길음았었워와웠운울을".split(""),
);
const PARTICLE = new Set("이가을를은는도에만로의".split(""));
const squash = (t: string) => t.replace(/\s+/g, "");

/**
 * The map search for a word: the written forms that together match most of this product's complaint reviews,
 * joined with | (the map search matches any of them). Candidates: the stem, the stem + each ending/particle letter
 * that follows it in the reviews, the written forms in the examples, the label without 요 and searchQuery's guess,
 * 2+ letters each. Forms are added greedily while each adds at least 10% more reviews (at most 4): a one-letter
 * stem is written many ways (짜요, 짠, 짭짤), and one form alone found a quarter of the reviews.
 */
function bestQuery(w: Keyword, quotes: string[]): string {
  const guess = searchQuery(w);
  const negated = w.word.startsWith("안 ");
  const lemma = negated ? w.word.slice(2) : w.word;
  const predicate = /다$/.test(lemma);
  let stem = lemma.replace(/다$/, "");
  if (predicate && stem.length > 2 && stem.endsWith("하"))
    stem = stem.slice(0, -1);
  if (negated && stem.length === 1) return guess; // "안 맞": keep the negation, the stem alone is too short
  const texts = quotes.map(squash);
  const candidates = new Set<string>([
    guess,
    squash(shownAs(w)).replace(/요$/, ""),
  ]);
  if (stem.length >= 2) candidates.add(stem);
  for (const e of [...(w.examples?.neg ?? []), ...(w.examples?.pos ?? [])])
    if (e.start >= 0 && e.end > e.start && e.end <= e.text.length)
      candidates.add(e.text.slice(e.start, e.end).trim()); // written forms (비싼), filtered to 2+ letters below
  const allowed = predicate ? ENDING_START : PARTICLE;
  for (const text of texts)
    for (let i = text.indexOf(stem); i >= 0; i = text.indexOf(stem, i + 1)) {
      const next = text.charAt(i + stem.length);
      if (allowed.has(next)) candidates.add(stem + next);
    }
  const forms = [...new Set([...candidates].map(squash))].filter(
    (q) => q.length >= 2,
  );
  const covers = new Map(
    forms.map((q) => [q, texts.flatMap((t, i) => (t.includes(q) ? [i] : []))]),
  );
  const chosen: string[] = [];
  const found = new Set<number>();
  while (chosen.length < 4) {
    let best = "";
    let gain = 0;
    for (const q of forms) {
      if (chosen.includes(q)) continue;
      const added = covers.get(q)!.filter((i) => !found.has(i)).length;
      if (
        added > gain ||
        (added === gain && added > 0 && q.length < best.length)
      ) {
        best = q;
        gain = added;
      }
    }
    if (!best || (chosen.length && gain < Math.max(2, found.size * 0.1))) break;
    chosen.push(best);
    covers.get(best)!.forEach((i) => found.add(i));
  }
  return chosen.join("|") || guess;
}

/** Scroll to the complaint map and run its sentence search for `query`. */
function searchComplaints(productId: string, query: string) {
  document
    .getElementById("complaint-map")
    ?.scrollIntoView({ behavior: "smooth", block: "start" });
  window.dispatchEvent(
    new CustomEvent("bibi:search-complaints", { detail: { productId, query } }),
  );
}

interface Input extends CloudWord {
  text: string;
  word: Keyword;
  px: number;
}

interface Placed {
  word: Keyword;
  px: number;
  x: number;
  y: number;
}

/**
 * The words of a tab and the value that sizes them (font size is linear in it).
 * - 불만: sqrt of the complaint reviews; every listed word is already a complaint about this product.
 * - 긍정: the distinctiveness `score` (log-odds z against the other products). Sized by count, generic praise
 *   (맛있어요, 좋아요) was the biggest word and said nothing. With method "frequency" score is a count: sqrt.
 */
function wordsOf(data: Keywords, tab: Tab): { word: Keyword; value: number }[] {
  const picked =
    tab === "complaint"
      ? data.negative
          .filter((w) => w.neg > 0)
          .map((w) => ({ word: w, value: Math.sqrt(w.neg) }))
      : data.positive
          .filter((w) => w.pos > 0 && w.score > 0)
          .map((w) => ({
            word: w,
            value: data.method === "frequency" ? Math.sqrt(w.score) : w.score,
          }));
  return picked.sort((a, b) => b.value - a.value).slice(0, MAX_WORDS);
}

/** Small seeded generator, so the same product and tab always give the same picture. */
function mulberry32(seedText: string) {
  let a = 0;
  for (const ch of seedText) a = (Math.imul(a, 31) + ch.charCodeAt(0)) | 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Size of the word area. */
function useSize() {
  const ref = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useEffect(() => {
    if (!ref.current) return;
    const observer = new ResizeObserver(([entry]) => {
      // whole 8px steps, so a tiny resize does not lay the words out again
      const width = Math.floor(entry.contentRect.width / 8) * 8;
      const height = Math.floor(entry.contentRect.height / 8) * 8;
      setSize((old) =>
        old.width === width && old.height === height ? old : { width, height },
      );
    });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return [ref, size] as const;
}

/** Layout of the words; recomputed only when the product, tab or area changes (not on theme). */
function useLayout(
  data: Keywords | null | undefined,
  tab: Tab,
  width: number,
  height: number,
) {
  const [state, setState] = useState<{ key: string; placed: Placed[] }>({
    key: "",
    placed: [],
  });
  const key = data ? `${data.product_id}|${tab}|${width}x${height}` : "";

  useEffect(() => {
    if (!data || width <= 0 || height <= 0) return;
    const words = wordsOf(data, tab);
    if (!words.length) return;
    const maxPx =
      width < 480 ? 32 : Math.min(64, Math.max(44, Math.round(height / 6)));
    const lo = Math.min(...words.map((w) => w.value));
    const hi = Math.max(...words.map((w) => w.value));
    const px = (v: number) =>
      hi === lo
        ? (MIN_PX + maxPx) / 2
        : MIN_PX + ((v - lo) / (hi - lo)) * (maxPx - MIN_PX);
    const input: Input[] = words.map(({ word, value }) => ({
      text: shownAs(word),
      word,
      px: Math.round(px(value)),
    }));

    let alive = true;
    let layout: Cloud<Input> | null = null;
    // d3-cloud measures glyphs on a canvas: wait for the Pretendard pieces these words need, or it
    // measures a fallback font and the words overlap.
    const sample = input.map((w) => w.text).join("");
    void Promise.all(
      ["500", "700"].map((weight) =>
        document.fonts
          .load(`${weight} 20px "Pretendard Variable"`, sample)
          .catch(() => []),
      ),
    ).then(() => {
      if (!alive) return;
      layout = cloud<Input>()
        .size([width, height])
        .words(input)
        .padding(3)
        .rotate(() => 0)
        .font(FONT_FAMILY)
        .fontWeight((d) => (d.px >= 28 ? 700 : 500))
        .fontSize((d) => d.px)
        .spiral("archimedean")
        .random(mulberry32(key))
        .on("end", (placed) => {
          if (!alive) return;
          setState({
            key,
            placed: placed.map((d) => ({
              word: d.word,
              px: d.px,
              x: d.x ?? 0,
              y: d.y ?? 0,
            })),
          });
        })
        .start();
    });
    return () => {
      alive = false;
      layout?.stop();
    };
  }, [data, tab, width, height, key]);

  if (data && !wordsOf(data, tab).length) return []; // nothing to lay out
  return state.key === key ? state.placed : null;
}

/** The sentence with the word marked. */
function Marked({ example, colour }: { example: Example; colour: string }) {
  const { text, start, end } = example;
  const ok = start >= 0 && end > start && end <= text.length;
  return (
    <>
      “{ok ? text.slice(0, start) : text}
      {ok && (
        <mark
          className="rounded-sm bg-transparent px-0.5 font-semibold"
          style={{
            color: colour,
            boxShadow: `inset 0 -0.45em 0 color-mix(in srgb, ${colour} 13%, transparent)`,
          }}
        >
          {text.slice(start, end)}
        </mark>
      )}
      {ok ? text.slice(end) : ""}”
    </>
  );
}

export default function KeywordCloud({ productId }: { productId: string }) {
  const t = useTranslations("ecommerce.keywords");
  const tBibi = useTranslations("bibi");
  const p = usePalette();
  const { theme } = useTheme();
  const data = useKeywords(productId) as Keywords | null | undefined;
  // every complaint review's text (the map's request, shared), so "모두 보기" uses the spelling that finds most
  const graph = useGraph(productId) as
    { quotes?: { text: string }[] } | null | undefined;
  const misread = useMisread(productId);
  const [tab, setTab] = useState<Tab>("complaint");
  const [box, { width, height }] = useSize();
  const placed = useLayout(data, tab, width, height);
  const [hover, setHover] = useState<string | null>(null);
  const [pinned, setPinned] = useState<{ key: string; word: string } | null>(
    null,
  );
  // keyboard: one word is a tab stop, arrows move, Enter/Space pick
  const [focused, setFocused] = useState<string | null>(null);
  const [ring, setRing] = useState<{
    x: number;
    y: number;
    width: number;
    height: number;
  } | null>(null);
  const wordRefs = useRef(new Map<string, SVGTextElement>());
  const [copied, setCopied] = useState<number | null>(null);
  const pinKey = `${productId}|${tab}`;
  const pinnedWord = pinned?.key === pinKey ? pinned.word : null;
  // the panel shows the hovered word, else the focused one, else the clicked one, else the largest word of the tab
  const shown =
    placed?.find((w) => w.word.word === (hover ?? focused ?? pinnedWord)) ??
    placed?.[0];
  const active = hover ?? focused ?? pinnedWord;
  const tabStop = shown?.word.word;

  const moveFocus = (from: number, step: number) => {
    if (!placed?.length) return;
    const next = placed[(from + step + placed.length) % placed.length];
    wordRefs.current.get(next.word.word)?.focus();
  };

  // the same complaint / praise text colours as the rest of the page (light 600, dark 500)
  const textOf = (side: "neg" | "pos") =>
    `var(--color-${side === "neg" ? "red" : "green"}-${theme === "dark" ? 500 : 600})`;
  const colour = textOf(tab === "praise" ? "pos" : "neg");
  const dot: Record<Tab, string> = {
    praise: p.praise.fill,
    complaint: p.complaint.fill,
  };

  const wordTitle = (k: Keyword) =>
    t("wordTitle", {
      word: shownAs(k),
      count: k.purchases.toLocaleString(),
      pos: k.pos.toLocaleString(),
      neg: k.neg.toLocaleString(),
    });

  const changeTab = (next: Tab) => {
    setTab(next);
    setHover(null);
    setFocused(null);
  };

  const copyExamples = (lines: string[]) => {
    const text = lines.join("\n");
    const done = () => {
      setCopied(lines.length - 1); // the first line is the header
      window.setTimeout(() => setCopied(null), 2500);
    };
    if (navigator.clipboard?.writeText)
      navigator.clipboard.writeText(text).then(done, () => {});
    else {
      const area = document.createElement("textarea");
      area.value = text;
      area.style.position = "fixed"; // appended at the end of the page it would scroll there
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
      done();
    }
  };

  let message: string | null = null;
  if (data === undefined || (data && placed === null))
    message = tBibi("loading");
  else if (data === null) message = t("missing");
  else if (placed && !placed.length)
    message = tab === "praise" ? t("noPraise") : t("noComplaint");

  const w = shown?.word;
  // only the sentences of this tab's side: a praise sentence under 불만 reads as a complaint
  const side = tab === "praise" ? "pos" : "neg";
  const examples = (w?.examples?.[side] ?? []).slice(0, EXAMPLES);
  const said = w ? w.pos + w.neg : 0;
  const sideColour = {
    fill: (side === "neg" ? p.complaint : p.praise).fill,
    text: textOf(side),
  };

  return (
    <div className="rounded-2xl border border-gray-200 bg-white p-5 sm:p-6 dark:border-gray-800 dark:bg-white/3">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-800 dark:text-white/90">
            {t("title")}
          </h3>
          <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
            {t(`subtitle_${tab}`)}
          </p>
          <MisreadHint said={tab} className="mt-1" />
        </div>

        <ButtonGroup className="gap-0.5 self-start rounded-lg bg-gray-100 p-0.5 *:data-slot:rounded-md! dark:bg-gray-900">
          {TABS.map((name) => (
            <Button
              key={name}
              variant="ghost"
              size="sm"
              onClick={() => changeTab(name)}
              aria-pressed={tab === name}
              className={cn(
                "h-9 px-3 text-sm font-medium transition-colors",
                tab === name
                  ? "bg-white text-gray-900 shadow-theme-xs hover:bg-white hover:text-gray-900 dark:bg-gray-800 dark:text-white dark:hover:bg-gray-800 dark:hover:text-white"
                  : "text-gray-500 hover:bg-transparent hover:text-gray-900 dark:text-gray-400 dark:hover:bg-transparent dark:hover:text-white",
              )}
            >
              <span
                className="size-2 shrink-0 rounded-full"
                style={{ backgroundColor: dot[name] }}
              />
              {t(name)}
            </Button>
          ))}
        </ButtonGroup>
      </div>

      <div className="mt-5 grid grid-cols-12 gap-5">
        <div
          ref={box}
          className="relative col-span-12 h-80 w-full sm:h-96 lg:col-span-8"
        >
          {message ? (
            <p className="absolute inset-0 flex items-center justify-center px-6 text-center text-sm text-gray-500 dark:text-gray-400">
              {message}
            </p>
          ) : (
            placed && (
              <svg
                role="group"
                aria-label={t("aria", { count: placed.length })}
                width={width}
                height={height}
                viewBox={`0 0 ${width} ${height}`}
                className="absolute inset-0 block"
              >
                <g transform={`translate(${width / 2},${height / 2})`}>
                  {ring && focused && (
                    <rect
                      x={ring.x - 6}
                      y={ring.y - 3}
                      width={ring.width + 12}
                      height={ring.height + 6}
                      rx={6}
                      fill="none"
                      stroke={p.brand}
                      strokeWidth={2}
                      pointerEvents="none"
                    />
                  )}
                  {placed.map((pw, i) => {
                    const key = pw.word.word;
                    // the panel's word is bold and underlined; when one is hovered, focused or picked the others fade
                    const selected = key === shown?.word.word;
                    return (
                      <text
                        key={key}
                        ref={(el) => {
                          if (el) wordRefs.current.set(key, el);
                          else wordRefs.current.delete(key);
                        }}
                        x={pw.x}
                        y={pw.y}
                        textAnchor="middle"
                        fontFamily={FONT_FAMILY}
                        fontSize={pw.px}
                        fontWeight={selected || pw.px >= 28 ? 700 : 500}
                        style={{ fill: colour }}
                        opacity={active && !selected ? 0.25 : 1}
                        textDecoration={selected ? "underline" : undefined}
                        role="button"
                        tabIndex={key === tabStop ? 0 : -1}
                        aria-label={wordTitle(pw.word)}
                        aria-pressed={key === pinnedWord}
                        className="cursor-pointer transition-opacity duration-150 outline-none select-none"
                        onMouseEnter={() => setHover(key)}
                        onMouseLeave={() => setHover(null)}
                        onClick={() => setPinned({ key: pinKey, word: key })}
                        onFocus={(e) => {
                          setFocused(key);
                          const el = e.currentTarget;
                          const b = el.getBBox();
                          setRing(
                            el.matches(":focus-visible")
                              ? {
                                  x: b.x,
                                  y: b.y,
                                  width: b.width,
                                  height: b.height,
                                }
                              : null,
                          );
                        }}
                        onBlur={() => {
                          setFocused(null);
                          setRing(null);
                        }}
                        onKeyDown={(e) => {
                          if (e.key === "ArrowRight" || e.key === "ArrowDown")
                            moveFocus(i, 1);
                          else if (e.key === "ArrowLeft" || e.key === "ArrowUp")
                            moveFocus(i, -1);
                          else if (e.key === "Home") moveFocus(0, 0);
                          else if (e.key === "End")
                            moveFocus(placed.length - 1, 0);
                          else if (e.key === "Enter" || e.key === " ")
                            setPinned({ key: pinKey, word: key });
                          else return;
                          e.preventDefault();
                        }}
                      >
                        <title>{wordTitle(pw.word)}</title>
                        {shownAs(pw.word)}
                      </text>
                    );
                  })}
                </g>
              </svg>
            )
          )}
        </div>

        <div className="col-span-12 lg:col-span-4">
          {w && !message && (
            <div className="flex h-full flex-col gap-4 rounded-xl border border-gray-200 p-4 dark:border-gray-800">
              <div>
                <p className="text-xs text-gray-500 dark:text-gray-400">
                  {t("panelHint")}
                </p>
                <p
                  className="mt-1 text-xl font-semibold"
                  style={{ color: colour }}
                >
                  {shownAs(w)}
                </p>
              </div>
              <div>
                <p className="mb-1.5 flex flex-wrap items-center gap-x-1.5 text-xs text-gray-500 tabular-nums dark:text-gray-400">
                  <span>
                    {t("mentions", { count: w.purchases.toLocaleString() })}
                  </span>
                  <span aria-hidden>·</span>
                  <span className="flex items-center gap-1">
                    <span
                      className="size-2 rounded-full"
                      style={{ backgroundColor: p.praise.fill }}
                    />
                    {t("praiseCount", { count: w.pos.toLocaleString() })}
                  </span>
                  <span aria-hidden>·</span>
                  <span className="flex items-center gap-1">
                    <span
                      className="size-2 rounded-full"
                      style={{ backgroundColor: p.complaint.fill }}
                    />
                    {t("complaintCount", { count: w.neg.toLocaleString() })}
                  </span>
                </p>
                {said > 0 && (
                  <div className="flex h-2 overflow-hidden rounded-full bg-gray-100 dark:bg-gray-800">
                    <span
                      style={{
                        width: `${(w.pos / said) * 100}%`,
                        backgroundColor: p.praise.fill,
                      }}
                    />
                    <span
                      style={{
                        width: `${(w.neg / said) * 100}%`,
                        backgroundColor: p.complaint.fill,
                      }}
                    />
                  </div>
                )}
              </div>
              <div className="border-t border-gray-100 pt-3 dark:border-gray-800">
                <div className="mb-2 flex items-center justify-between gap-2">
                  <p className="text-xs font-medium text-gray-500 dark:text-gray-400">
                    {t(side === "neg" ? "examplesComplaint" : "examplesPraise")}
                  </p>
                </div>
                <p role="status" className="sr-only">
                  {copied != null ? t("copied", { count: copied }) : ""}
                </p>
                {copied != null && (
                  <p
                    aria-hidden
                    className="mb-2 text-xs text-gray-500 dark:text-gray-400"
                  >
                    {t("copied", { count: copied })}
                  </p>
                )}
                {examples.length > 0 ? (
                  <ul className="flex flex-col gap-2.5">
                    {examples.map((e) => {
                      const said = side === "neg" ? "complaint" : "praise";
                      const reported = misread.isReported(e.text, said);
                      return (
                        <li
                          key={e.text}
                          className="group/misread flex gap-2 text-sm leading-relaxed text-gray-700 dark:text-gray-300"
                        >
                          <span
                            className="mt-2 size-1.5 shrink-0 rounded-full"
                            style={{
                              backgroundColor: reported
                                ? "transparent"
                                : sideColour.fill,
                            }}
                          />
                          <span>
                            <span className={misreadText(reported)}>
                              {reported ? (
                                `“${e.text}”`
                              ) : (
                                <Marked example={e} colour={sideColour.text} />
                              )}
                            </span>{" "}
                            <ReportMisread
                              misread={misread}
                              text={e.text}
                              said={said}
                              where="keywords"
                              collapse
                              className="ms-0.5 align-middle"
                            />
                          </span>
                        </li>
                      );
                    })}
                  </ul>
                ) : (
                  <p className="text-sm text-gray-500 dark:text-gray-400">
                    {t("noExamples")}
                  </p>
                )}
                <div className="mt-3 flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
                  {side === "neg" && (
                    <button
                      type="button"
                      onClick={() =>
                        searchComplaints(
                          productId,
                          graph?.quotes?.length
                            ? bestQuery(
                                w,
                                graph.quotes.map((q) => q.text),
                              )
                            : searchQuery(w),
                        )
                      }
                      className="inline-flex min-h-9 items-center gap-1 rounded-sm text-sm font-medium text-brand-600 hover:text-brand-700 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 dark:text-brand-400 dark:hover:text-brand-300"
                    >
                      {t("searchAll")}
                      <span aria-hidden>↓</span>
                    </button>
                  )}
                  {examples.length > 0 && (
                    <button
                      type="button"
                      onClick={() =>
                        copyExamples([
                          t("copyHeader", {
                            product: data?.product_name ?? "",
                            word: shownAs(w),
                            count: examples.filter(
                              (e) =>
                                !misread.isReported(
                                  e.text,
                                  side === "neg" ? "complaint" : "praise",
                                ),
                            ).length,
                          }),
                          ...examples
                            .filter(
                              (e) =>
                                !misread.isReported(
                                  e.text,
                                  side === "neg" ? "complaint" : "praise",
                                ),
                            )
                            .map((e) => e.text.replace(/\s+/g, " ").trim()),
                        ])
                      }
                      className="h-9 shrink-0 rounded-md border border-gray-200 px-3 text-xs text-gray-600 hover:bg-gray-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 dark:border-gray-800 dark:text-gray-300 dark:hover:bg-white/5"
                    >
                      {t("copyShown")}
                    </button>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>

      {data && placed && placed.length > 0 && (
        <>
          <ol className="sr-only">
            {placed.slice(0, 20).map((pw) => (
              <li key={pw.word.word}>{wordTitle(pw.word)}</li>
            ))}
          </ol>
          {data.excluded_name_words.length > 0 && (
            <p className="mt-3 text-xs text-gray-500 dark:text-gray-400">
              {t("excluded", { words: data.excluded_name_words.join(", ") })}
            </p>
          )}
        </>
      )}
    </div>
  );
}
