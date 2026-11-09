// POST /api/trace: one review through the framework (8_dashboard/review_trace.py).
import type { Palette } from "@/lib/palette";

export type Sentiment = "POS" | "NEG" | "NEUTRAL" | "NONE" | "MIXED" | "REVIEW";

export interface TraceGroup {
  similarity: number;
  keywords: string[];
  representative: string[];
  voices: number;
  /** groups in this (aspect, sentiment) bucket of the product */
  groups: number;
  /** similarity to the other groups, highest first */
  others: number[];
  /** "aspect|label|topic", as in Trace.map.points */
  key: string;
  /** map positions (0..1) of some of the group's own sentences */
  points: [number, number][];
}

export interface TraceOpinion {
  aspect: string;
  name: string;
  sentiment: Sentiment;
  aspect_score: number;
  sentiment_score: number;
  sentiment_scores: Record<string, number>;
  group: TraceGroup | null;
  no_group: "no_product" | "not_clustered" | "no_groups" | null;
}

export interface TraceUnit {
  text: string;
  start: number;
  end: number;
  opinions: TraceOpinion[];
  top_aspects: { aspect: string; name: string; score: number }[];
  /** the first 16 of `dims` values */
  vector: number[];
  dims: number;
  /** where the sentence lands on the product's sentence map (0..1), and its nearest sampled sentences */
  position: { x: number; y: number; near: string[] } | null;
}

export interface Trace {
  text: string;
  units: TraceUnit[];
  threshold: number;
  ms: { split: number; classify: number; embed: number; map: number; group: number };
  product: { product_id: string; name: string } | null;
  /** the product's sampled sentences: [x, y, group key or ""] */
  map: { points: [number, number, string][]; texts: string[] } | null;
}

export interface TraceStatus {
  status: "idle" | "loading" | "ready" | "failed";
  error: string | null;
  seconds: number | null;
  /** example reviews, each with the product whose map and groups it uses */
  examples: { text: string; product: string }[];
}

export async function fetchTraceStatus(): Promise<TraceStatus | null> {
  const r = await fetch("/api/trace/status");
  return r.ok ? r.json() : null;
}

export async function runTrace(
  text: string,
  productId: string | null,
): Promise<Trace> {
  const r = await fetch("/api/trace", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, product_id: productId }),
  });
  if (!r.ok) throw new Error(`${r.status}`);
  return r.json();
}

export function sentimentTone(p: Palette, s: Sentiment) {
  return s === "POS" ? p.praise.text : s === "NEG" ? p.complaint.text : p.inkMuted;
}
