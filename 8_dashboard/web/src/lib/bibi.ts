// Data from the dashboard API (8_dashboard/api.py).
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";

export interface Product {
  product_id: string;
  name: string;
  category: string;
  reviews: number;
  /** reviews in the last 3 complete months / the last 12 (the home grid's top 30 by period) */
  reviews_recent?: number;
  reviews_year?: number;
  analyzed: boolean;
  /** praise + complaint opinions: how much the rates below rest on */
  opinions?: number;
  satisfaction: number | null;
  /** share of complaint opinions (= 1 - satisfaction); recent = last 3 complete months, earlier = the baseline */
  complaint_rate?: number | null;
  complaint_recent?: number | null;
  complaint_earlier?: number | null;
  /** recent share significantly higher (two-proportion test, BH 5% over the analysed products) */
  complaints_rising?: boolean;
  top_complaint?: { aspect: string; text: string } | null;
  /** what the recent months are compared with: the same months a year earlier, else the 3 months just
   * before (too little data last year), else all earlier months */
  baseline?: "last_year" | "previous" | "earlier";
  baseline_months?: string[];
  /** the product's main photo (GET /api/products/<id>/image), null when none was saved */
  image?: string | null;
  /** the full name the product is sold under in the store */
  store_name?: string;
  /** its page on the company homepage (bbsusan.com); same_item false = a similar product's page */
  homepage?: {
    name: string;
    price: number | null;
    url: string;
    same_item: boolean;
  } | null;
}

/** One aspect (맛, 포장 ...) of one product; shares are complaint opinions / all opinions about it. */
export interface AspectStat {
  aspect: string;
  name: string;
  pos: number;
  neg: number;
  complaint_share: number | null;
  complaint_recent: number | null;
  complaint_earlier: number | null;
  recent_opinions: number;
  /** recent share significantly higher (BH over the product's aspects) */
  rising: boolean;
}

export interface Complaint {
  aspect: string;
  aspect_code: string;
  text: string;
  /** complaint reviews in the group when unit = "complaint_reviews" (map groups), else sentences */
  voices: number;
  share: number | null;
  rising?: boolean;
  /** complaint-map group (cluster id), when the item comes from the map */
  group?: number;
  recent_per_month?: number;
  earlier_per_month?: number;
  unit?: "complaint_reviews";
}

export interface Summary {
  product_id: string;
  name: string;
  category: string;
  reviews: number;
  purchases: number;
  period: [string, string];
  /** last review date, "2026-10-13" */
  data_until?: string;
  /** the month the data ends in when it is not complete ("2026-10"); kept in months[] but not in recent_months */
  partial_month?: string | null;
  /** the last 3 complete months */
  recent_months: string[];
  /** the months they are compared with (see baseline) */
  earlier_months?: string[];
  /** last_year = the same 3 months a year earlier; previous = the 3 months just before; earlier = all before */
  baseline?: "last_year" | "previous" | "earlier";
  months: string[];
  reviews_by_month: number[];
  praise_by_month: number[];
  complaints_by_month: number[];
  satisfaction: number | null;
  satisfaction_recent: number | null;
  satisfaction_earlier: number | null;
  praise: number;
  complaints_total: number;
  complaint_rate?: number | null;
  complaint_recent?: number | null;
  complaint_earlier?: number | null;
  complaints_rising?: boolean;
  /** deduped by text, most voices first */
  top_complaints: Complaint[];
  aspect_names: Record<string, string>;
  /** sorted by complaint opinions */
  aspects?: AspectStat[];
}

export interface GraphNode {
  id: string;
  /** group (ComplaintGroup.id), -1 = in no group */
  cluster: number;
  aspects: string[];
  complaint: string[];
  text: string;
  month: string;
  x: number;
  y: number;
}

/** A region of the complaint map: reviews with the same kind of complaint. */
export interface ComplaintGroup {
  id: number;
  /** its most typical complaint sentence */
  label: string;
  examples: string[];
  reviews: number;
  share: number;
  aspect: string;
  x: number;
  y: number;
  /** reviews of the group in the last 3 months, and rates per 100 purchases (recent vs before) */
  recent_reviews?: number;
  per_100_recent?: number;
  per_100_earlier?: number;
  /** significantly more frequent lately (binomial test, BH 5%), like the report's rising complaints */
  rising?: boolean;
}

export interface Graph {
  complaint_reviews: number;
  shown: number;
  unclustered: number;
  clusters: ComplaintGroup[];
  nodes: GraphNode[];
  links: { source: string; target: string; sim: number }[];
}

/** Word-cloud words of one product. Counts are purchases. */
export interface Keyword {
  word: string;
  purchases: number;
  pos: number;
  neg: number;
  score: number;
  /** sentences containing the word; [start, end) is the word inside text */
  examples?: { pos: Example[]; neg: Example[] };
}

export interface Example {
  text: string;
  start: number;
  end: number;
}

export interface Keywords {
  product_id: string;
  product_name: string;
  method: string;
  background_products: string[];
  purchases: number;
  purchases_with_words: number;
  pos_purchases: number;
  neg_purchases: number;
  excluded_name_words: string[];
  top: Keyword[];
  positive: Keyword[];
  negative: Keyword[];
}

export interface AspectInfo {
  code: string;
  name: string;
  definition: string;
  /** true for overall_satisfaction: a verdict on the whole product, not a fixable point */
  verdict: boolean;
  products_with_data: number;
}

interface AspectList {
  analysed_products: number;
  min_opinions: number;
  aspects: AspectInfo[];
}

export interface Sentence {
  text: string;
  voices: number;
  rising: boolean;
}

export interface AspectProduct {
  product_id: string;
  name: string;
  category: string;
  purchases: number;
  mentions: number;
  pos: number;
  neg: number;
  opinions: number;
  mention_share: number | null;
  pos_share: number | null;
  neg_share: number | null;
  pos_lower: number | null;
  neg_lower: number | null;
  enough_data: boolean;
  top_praise: Sentence | null;
  top_complaint: Sentence | null;
}

export interface AspectDetail {
  code: string;
  name: string;
  verdict: boolean;
  min_opinions: number;
  products: AspectProduct[];
  /** product ids with enough opinions, by Wilson lower bound of the positive / negative share */
  most_praised: string[];
  most_complained: string[];
}

/** Page-wide "what rose lately": the last 3 complete months against their baseline. */
interface Insights {
  data_until: string;
  recent_months: string[];
  rising_products: {
    product_id: string;
    name: string;
    complaint_earlier: number;
    complaint_recent: number;
    top_complaint: { aspect: string; text: string } | null;
    baseline?: "last_year" | "previous" | "earlier";
    baseline_months?: string[];
  }[];
  /** complaint-map groups that rose, largest increase first; one product each */
  rising_groups: {
    product_id: string;
    name: string;
    group: number;
    label: string;
    aspect: string;
    aspect_name: string;
    reviews: number;
    recent_reviews: number;
    per_100_recent?: number;
    per_100_earlier?: number;
    /** complaint reviews of the group per month, last 3 complete months vs the months before */
    recent_per_month?: number;
    earlier_per_month?: number;
    baseline?: "last_year" | "previous" | "earlier";
    baseline_months?: string[];
  }[];
  /** the products with the highest complaint share now */
  highest?: {
    product_id: string;
    name: string;
    complaint_rate: number;
    top_complaint: { aspect: string; text: string } | null;
  }[];
  /** aspects whose complaint share rose, with the products it rose in; most products first */
  rising_aspects: {
    aspect: string;
    name: string;
    products: {
      product_id: string;
      name: string;
      complaint_earlier: number;
      complaint_recent: number;
    }[];
  }[];
}

// One request per URL for the whole page (each answer costs the API about half a second). Failed answers
// are dropped so a later call can try again. A "잘못 분류" report changes what the server answers for that
// product, so those answers are dropped too and a card mounted later fetches them again.
const requests = new Map<string, Promise<unknown>>();
function getJson(url: string): Promise<unknown> {
  let request = requests.get(url);
  if (!request) {
    const mine = fetch(url).then((r) => (r.ok ? r.json() : null));
    // only drop this request, not a newer one made after it was invalidated
    const drop = () => requests.get(url) === mine && requests.delete(url);
    mine.then((data) => data == null && drop(), drop);
    requests.set(url, mine);
    request = mine;
  }
  return request;
}

function forgetProduct(productId: string) {
  const own = `/api/products/${productId}`;
  for (const url of [...requests.keys()]) {
    const path = url.split("?")[0];
    if (
      path === own ||
      path.startsWith(`${own}/`) ||
      path === "/api/products" ||
      path === "/api/insights" ||
      path.startsWith("/api/aspects")
    )
      requests.delete(url);
  }
}

if (typeof window !== "undefined")
  window.addEventListener("bibi:misread", (e) => {
    const productId = (e as CustomEvent<{ productId?: string }>).detail
      ?.productId;
    if (productId) forgetProduct(productId);
  });

/** `undefined` while loading, `null` when the answer is missing (404) or failed, else the data. */
function useJson<T>(url: string | null): T | null | undefined {
  const [state, setState] = useState<{ url: string | null; data: T | null }>({
    url: null,
    data: null,
  });
  useEffect(() => {
    if (!url) return;
    let alive = true;
    getJson(url)
      .then((data) => alive && setState({ url, data: data as T | null }))
      .catch(() => alive && setState({ url, data: null }));
    return () => {
      alive = false;
    };
  }, [url]);
  return state.url === url ? state.data : undefined;
}

export const useProducts = () => useJson<Product[]>("/api/products");

/** The product in the address (?product=), else the largest analysed one. */
export function useSelectedProduct() {
  const products = useProducts();
  const [params, setParams] = useSearchParams();
  const wanted = params.get("product");
  const id = products?.some((p) => p.product_id === wanted)
    ? wanted
    : (products?.find((p) => p.analyzed)?.product_id ?? null);
  const select = (next: string) => setParams({ product: next });
  return { products, id, select };
}

/** `version` > 0 adds `?v=` to fetch again (after a "잘못 분류" report). */
export const useSummary = (id: string | null, version = 0) =>
  useJson<Summary>(
    id ? `/api/products/${id}${version ? `?v=${version}` : ""}` : null,
  );
export const useGraph = (id: string | null) =>
  useJson<Graph>(id ? `/api/products/${id}/graph` : null);
export const useKeywords = (id: string | null) =>
  useJson<Keywords>(id ? `/api/products/${id}/keywords` : null);
export const useInsights = (version = 0) =>
  useJson<Insights>(`/api/insights${version ? `?v=${version}` : ""}`);
export const useAspects = () => useJson<AspectList>("/api/aspects");
export const useAspect = (code: string | null) =>
  useJson<AspectDetail>(code ? `/api/aspects/${code}` : null);

export const percent = (v: number | null | undefined, digits = 1) =>
  v == null ? "–" : `${(v * 100).toFixed(digits)}%`;

/** "2026-03" -> "2026.03" (dates in text) */
export const dotMonth = (m: string) => m.slice(0, 7).replace("-", ".");
