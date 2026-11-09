export interface Product {
  id: string;
  /** place by review count, the product's number everywhere on the page */
  rank: number;
  name: string;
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
