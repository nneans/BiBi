import type { Product as ApiProduct } from "@/lib/bibi";
import { ranked, shownDelta } from "../tone";
import type { Period, Product, SortKey } from "./types";

const reviewsIn = (p: ApiProduct, period: Period) =>
  period === "recent"
    ? (p.reviews_recent ?? 0)
    : period === "year"
      ? (p.reviews_year ?? 0)
      : p.reviews;

/** Every product, most reviews in the period first; rank = that place. */
export const recentOrdersData = (
  products: ApiProduct[],
  period: Period,
): Product[] =>
  [...products]
    .sort((a, b) => reviewsIn(b, period) - reviewsIn(a, period))
    .map((p, i) => {
      const rate = p.complaint_rate ?? null;
      const recent = p.complaint_recent ?? null;
      const earlier = p.complaint_earlier ?? null;
      return {
        id: p.product_id,
        rank: i + 1,
        name: p.name,
        reviews: reviewsIn(p, period),
        rate,
        ranked: ranked(p),
        delta:
          recent != null && earlier != null
            ? shownDelta(recent, earlier)
            : null,
        rising: !!p.complaints_rising,
        baseline: p.baseline,
        baselineMonths: p.baseline_months,
        noLastYear: !!p.baseline && p.baseline !== "last_year",
        image: p.image ?? null,
      };
    });

/** Largest first; for 최근 변화 the products with a tested rise come first, so the column never opens on "—".
 * By rate or change, products with too few opinions go last: 3 complaints out of 5 is not the worst product. */
export function sortRows(rows: Product[], key: SortKey): Product[] {
  const value = (r: Product) =>
    key === "reviews"
      ? r.reviews
      : !r.ranked
        ? -100
        : key === "rate"
          ? (r.rate ?? -1)
          : (r.rising ? 10 : 0) + (r.delta ?? -1);
  return [...rows].sort((a, b) => value(b) - value(a) || a.rank - b.rank);
}
