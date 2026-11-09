/** What a CSV would add, by the DB import's own rules (nothing written yet). */
export type Preview =
  | {
      ok: true;
      upload_id: string;
      file: string;
      rows: number;
      new: number;
      updated: number;
      unchanged: number;
      stale: number;
      blind_rows: number;
      reviews_from: string | null;
      reviews_to: string | null;
      products_changed: number;
      top_products_changed: {
        product_id: string;
        name: string;
        reviews: number;
      }[];
      estimated_minutes: number;
      /** an earlier update is not finished (its remaining steps can be redone) */
      unfinished?: boolean;
    }
  | { ok: false; error: "already_added"; added: string; file: string }
  | { ok: false; error: "format"; detail: string };

export type StepState = "waiting" | "running" | "done" | "failed" | "skipped";

export interface Job {
  file: string;
  state: "running" | "done" | "failed";
  started: string;
  finished: string | null;
  steps: {
    key: string;
    name: string;
    state: StepState;
    detail: string | null;
  }[];
  counts: {
    rows: number;
    new: number;
    updated: number;
    unchanged: number;
    stale: number;
  } | null;
  products: { product_id: string; name: string }[];
  products_done: number;
  error: string | null;
  missing_photos: string[];
  /** stopped after the DB import: the remaining steps can be redone without the CSV */
  can_retry?: boolean;
}

export interface Delivery {
  file: string;
  added: string;
  rows: number;
  reviews_from: string;
  reviews_to: string;
  new: number;
  updated: number;
  unchanged: number;
}

async function answer<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const uploadCsv = (file: File) =>
  fetch(`/api/uploads?name=${encodeURIComponent(file.name)}`, {
    method: "POST",
    body: file,
  }).then((r) => answer<Preview>(r));

export const applyUpload = (id: string) =>
  fetch(`/api/uploads/${encodeURIComponent(id)}/apply`, {
    method: "POST",
  }).then((r) => answer<Job>(r));

export const retryUpload = () =>
  fetch("/api/uploads/retry", { method: "POST" }).then((r) => answer<Job>(r));

export const dropUpload = (id: string) =>
  fetch(`/api/uploads/${encodeURIComponent(id)}`, { method: "DELETE" });

export const fetchJob = () =>
  fetch("/api/uploads/job").then((r) => answer<Job | null>(r));

export const fetchHistory = () =>
  fetch("/api/uploads/history").then((r) => answer<Delivery[]>(r));
