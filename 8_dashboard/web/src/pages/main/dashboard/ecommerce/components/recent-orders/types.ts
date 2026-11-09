export interface Product {
  id: string;
  /** place in the shown order (period, then sort) */
  rank: number;
  name: string;
  /** reviews in the chosen period */
  reviews: number;
  /** share of complaint opinions; null = not analysed yet */
  rate: number | null;
  /** enough opinions to rank by rate and change (tone.MIN_RANKED_OPINIONS) */
  ranked: boolean;
  /** last 3 complete months minus the months before */
  delta: number | null;
  rising: boolean;
  /** not compared with the same months last year (too little data then): which baseline instead */
  baseline?: "last_year" | "previous" | "earlier";
  baselineMonths?: string[];
  noLastYear: boolean;
  image: string | null;
}

export type SortKey = "reviews" | "rate" | "change";

/** which reviews count for "리뷰 많은 상품": the last 3 complete months, the last 12, or all */
export type Period = "recent" | "year" | "all";
