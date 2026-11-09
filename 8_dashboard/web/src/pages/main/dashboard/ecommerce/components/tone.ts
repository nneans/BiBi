// Colour classes (praise = teal, complaint = vermilion) and how a change in the complaint share is judged.
import { dotMonth, type Product, type Summary } from "@/lib/bibi";

export const COMPLAINT_TEXT = "text-red-600 dark:text-red-500";
export const PRAISE_TEXT = "text-brand-500 dark:text-brand-400";
export const MUTED_TEXT = "text-gray-500 dark:text-gray-400";
export const COMPLAINT_CHIP =
  "rounded-full bg-red-50 px-2 py-0.5 text-[11px] font-medium text-red-600 dark:bg-red-500/15 dark:text-red-500";
export const CARD =
  "rounded-2xl border border-gray-200 bg-white px-5 pt-5 pb-5 sm:px-6 sm:pt-6 dark:border-gray-800 dark:bg-white/3";

/** recent - earlier of the shares as shown (one decimal of %), so "19.3% vs 9.9%" reads +9.4, not +9.3 */
export const shownDelta = (recent: number, earlier: number) =>
  (Math.round(recent * 1000) - Math.round(earlier * 1000)) / 1000;

/** "1.7" for a 0.017 difference */
export const pointText = (d: number) => Math.abs(d * 100).toFixed(1);

/** 1.96 = two-sided 5%: a fall is called a fall only when it is clear, like the server's rise test */
const clearlyLower = (
  recentNeg: number,
  recentN: number,
  earlierNeg: number,
  earlierN: number,
) => {
  if (recentN < 30 || earlierN < 30) return false;
  const p1 = recentNeg / recentN;
  const p0 = earlierNeg / earlierN;
  const pool = (recentNeg + earlierNeg) / (recentN + earlierN);
  const se = Math.sqrt(pool * (1 - pool) * (1 / recentN + 1 / earlierN));
  return se > 0 && (p1 - p0) / se < -1.96;
};

type Verdict = "up" | "upUnsure" | "down" | "downUnsure" | "same";

/** below this the change is called "비슷해요" whatever a test says */
export const NOTABLE = 0.01;

/**
 * Rise when the API's test says so; fall when a two-proportion test says so. A change of 1%p or more
 * without a test behind it is named with its size and "확실하지 않아요" (never "비슷해요": a +9%p change on
 * few reviews is not "the same"); below 1%p it is "same".
 */
export function complaintVerdict(s: Summary): {
  verdict: Verdict;
  delta: number | null;
} {
  const recent = s.complaint_recent ?? null;
  const earlier = s.complaint_earlier ?? null;
  const delta =
    recent != null && earlier != null ? shownDelta(recent, earlier) : null;
  if (delta == null) return { verdict: "same", delta };
  if (s.complaints_rising) return { verdict: "up", delta };
  if (Math.abs(delta) < NOTABLE) return { verdict: "same", delta };
  if (delta > 0) return { verdict: "upUnsure", delta };
  const rNeg = sumMonths(s, s.recent_months, s.complaints_by_month);
  const rN = rNeg + sumMonths(s, s.recent_months, s.praise_by_month);
  const eNeg = sumMonths(s, s.earlier_months, s.complaints_by_month);
  const eN = eNeg + sumMonths(s, s.earlier_months, s.praise_by_month);
  return {
    verdict: clearlyLower(rNeg, rN, eNeg, eN) ? "down" : "downUnsure",
    delta,
  };
}

/** a by-month series summed over some of the summary's months */
export const sumMonths = (
  s: Summary,
  months: string[] | undefined,
  by: number[],
) => (months ?? []).reduce((a, m) => a + (by[s.months.indexOf(m)] ?? 0), 0);

/** Plain mean of the analysed products' complaint share and this product's place (1 = most complaints). */
/** a product's complaint rate is ranked and averaged only with this many opinions (api.MIN_RANKED_OPINIONS) */
export const MIN_RANKED_OPINIONS = 100;

export const ranked = (p: Product) =>
  p.complaint_rate != null && (p.opinions ?? 0) >= MIN_RANKED_OPINIONS;

export function complaintStanding(
  products: Product[] | null | undefined,
  id: string | null,
) {
  const rated = (products ?? []).filter(ranked);
  const avg = rated.length
    ? rated.reduce((a, p) => a + (p.complaint_rate ?? 0), 0) / rated.length
    : null;
  const order = [...rated].sort(
    (a, b) => (b.complaint_rate ?? 0) - (a.complaint_rate ?? 0),
  );
  const at = order.findIndex((p) => p.product_id === id);
  return { avg, n: rated.length, rank: at < 0 ? null : at + 1 };
}

/** A complaint-group label for display: no leading punctuation/spaces, no trailing ㅠㅜㅋㅎ~ or dots. */
export const cleanQuote = (s: string) =>
  s
    .replace(/^[\s.,·~!?\-"'“”]+/, "")
    .replace(/[\sㅠㅜㅋㅎ~^.!,]+$/, "")
    .trim() || s;

type Baseline = "last_year" | "previous" | "earlier";

/** the ecommerce.summary key naming a baseline: 작년 같은 기간 / 직전 3개월 / 그 전 기간 */
export const baseKey = (b: Baseline | undefined) =>
  b === "last_year"
    ? "baseLastYear"
    : b === "previous"
      ? "basePrevious"
      : "baseEarlier";

/** "2025.07~09", or "2024.11~2025.01" across a year end; "" for no months */
export function monthRange(months: string[] | undefined): string {
  if (!months?.length) return "";
  const a = months[0];
  const b = months[months.length - 1];
  if (a === b) return dotMonth(a);
  return a.slice(0, 4) === b.slice(0, 4)
    ? `${dotMonth(a)}~${b.slice(5, 7)}`
    : `${dotMonth(a)}~${dotMonth(b)}`;
}
