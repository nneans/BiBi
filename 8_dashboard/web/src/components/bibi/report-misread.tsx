// "불만 아님" / "칭찬 아님" (⚑): staff mark a quoted sentence as misread. POST /api/feedback keeps it as a label
// for the next model, and the server stops quoting it. Reports are optimistic in the card that made them and
// rolled back if the POST fails; after each write the window event "bibi:misread" goes out, and cards that
// show server data refetch on it (useMisreadVersion / onMisread). The flag button shows fully when an
// ancestor with `group/misread` is hovered or focused.
import { useTranslations } from "@/i18n";
import { READONLY } from "@/lib/readonly";
import { cn } from "@/utils";
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";

export type Said = "complaint" | "praise";

interface MisreadEvent {
  productId: string;
  text: string;
  said: Said;
  undo: boolean;
  /** false when a later report/undo of the same sentence is still being written (its event will follow) */
  settled?: boolean;
}

const EVENT = "bibi:misread";

/** The server's own normalisation (api.clean): runs of whitespace -> one space, trimmed. */
export const cleanText = (text: string) =>
  text.split(/\s+/).filter(Boolean).join(" ");

const keyOf = (productId: string, said: Said, text: string) =>
  `${productId}|${said}|${cleanText(text)}`;

/** Listen to every report/undo on the page (all products, or one). Returns the unsubscribe function. */
export function onMisread(
  listener: (e: MisreadEvent) => void,
  productId?: string | null,
) {
  const handler = (e: Event) => {
    const detail = (e as CustomEvent<MisreadEvent>).detail;
    if (!productId || detail.productId === productId) listener(detail);
  };
  window.addEventListener(EVENT, handler);
  return () => window.removeEventListener(EVENT, handler);
}

// written reports/undos per product in this session; a product nobody reported stays at 0 (its cached URL is used)
const versions = new Map<string, number>();
let allVersions = 0;

/** Goes up after each written report/undo of this product (of any product without an id): a refetch key. */
export function useMisreadVersion(productId?: string | null) {
  // useSyncExternalStore, not a render-time read of the Map: the React Compiler memoizes plain reads, so a
  // re-render would still return the old number and nothing would refetch.
  const subscribe = useCallback(
    (onChange: () => void) => onMisread(onChange, productId),
    [productId],
  );
  return useSyncExternalStore(subscribe, () =>
    productId ? (versions.get(productId) ?? 0) : allVersions,
  );
}

/** Tell the page a sentence's state as written on the server (bumps the versions first). */
function announce(detail: MisreadEvent) {
  versions.set(detail.productId, (versions.get(detail.productId) ?? 0) + 1);
  allVersions += 1;
  window.dispatchEvent(new CustomEvent<MisreadEvent>(EVENT, { detail }));
}

export interface Misread {
  isReported: (text: string, said: Said, productId?: string) => boolean;
  report: (text: string, said: Said, where: string, productId?: string) => void;
  undo: (text: string, said: Said, where: string, productId?: string) => void;
}

/** The last POST per sentence key (product|said|text), so writes of one sentence never overtake each other. */
const pending = new Map<string, Promise<void>>();
/** The undo flag of the last write of a sentence that the server accepted in this session. */
const lastWritten = new Map<string, boolean>();

/** Reported sentences of one product (loaded from the API) plus this session's reports, kept in sync page-wide. */
export function useMisread(productId?: string | null): Misread {
  // key -> reported; only keys that were loaded or touched
  const [state, setState] = useState<Record<string, boolean>>({});

  useEffect(() => {
    if (!productId) return;
    let alive = true;
    fetch(`/api/feedback/${productId}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data: Record<Said, string[]> | null) => {
        if (!alive || !data) return;
        const loaded: Record<string, boolean> = {};
        for (const said of ["complaint", "praise"] as Said[])
          for (const text of data[said] ?? [])
            loaded[keyOf(productId, said, text)] = true;
        setState((old) => ({ ...loaded, ...old }));
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [productId]);

  // another card (or another button of this one) reported or undid a sentence
  useEffect(
    () =>
      onMisread((e) => {
        // an older write of a sentence that was clicked again since: its state would flash back
        if (e.settled === false) return;
        setState((old) => ({
          ...old,
          [keyOf(e.productId, e.said, e.text)]: !e.undo,
        }));
      }),
    [],
  );

  const send = useCallback(
    (
      text: string,
      said: Said,
      where: string,
      product: string | null | undefined,
      undo: boolean,
    ) => {
      if (!product) return;
      const key = keyOf(product, said, text);
      setState((old) => ({ ...old, [key]: !undo })); // optimistic: this card shows it at once
      // POSTs of one sentence go one after another, and the page-wide event goes out only once the server
      // has written it: a refetch before the write would cache the old answer.
      const write = (pending.get(key) ?? Promise.resolve())
        .then(() =>
          fetch("/api/feedback", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              product_id: product,
              text: cleanText(text),
              said,
              where: where.slice(0, 40),
              undo,
            }),
          }),
        )
        .then((r) => {
          if (!r.ok) throw new Error(String(r.status));
          lastWritten.set(key, undo);
          announce({
            productId: product,
            text: cleanText(text),
            said,
            undo,
            settled: pending.get(key) === write,
          });
        })
        .catch(() => {
          // not written: this card goes back to what the server has. If an earlier write of this sentence went out
          // as "not settled" (it waited for this one), say it again as settled so the other cards apply it.
          // A later click of the same sentence is still queued: it decides the state.
          if (pending.get(key) !== write) return;
          const written = lastWritten.get(key);
          setState((old) => ({
            ...old,
            [key]: written === undefined ? undo : !written,
          }));
          if (written !== undefined)
            announce({
              productId: product,
              text: cleanText(text),
              said,
              undo: written,
              settled: true,
            });
        })
        .finally(() => {
          if (pending.get(key) === write) pending.delete(key);
        });
      pending.set(key, write);
    },
    [],
  );

  return {
    isReported: (text, said, product = productId ?? undefined) =>
      !!product && !!state[keyOf(product, said, text)],
    report: (text, said, where, product = productId ?? undefined) =>
      send(text, said, where, product, false),
    undo: (text, said, where, product = productId ?? undefined) =>
      send(text, said, where, product, true),
  };
}

/** Classes for a reported sentence: struck through and greyed. */
export const misreadText = (reported: boolean) =>
  reported
    ? "text-gray-500 line-through decoration-gray-400 dark:text-gray-400 dark:decoration-gray-500"
    : "";

/** The quiet flag button of one sentence; after a report, "고마워요 … · 되돌리기". */
export function ReportMisread({
  misread,
  text,
  said,
  where,
  productId,
  collapse = false,
  className,
}: {
  misread: Misread;
  text: string;
  said: Said;
  /** which card it is in, kept with the report (max 40 characters) */
  where: string;
  productId?: string;
  /** inline after a wrapping sentence: keeps the line height (negative margin) */
  collapse?: boolean;
  className?: string;
}) {
  const t = useTranslations("misread");
  const reported = misread.isReported(text, said, productId);

  if (READONLY) return null; // the published copy takes no reports

  if (reported)
    return (
      <span
        role="status"
        className={cn(
          "inline-flex shrink-0 items-center gap-1 text-xs whitespace-nowrap text-gray-500 dark:text-gray-400",
          className,
        )}
      >
        {t("done")}
        <span aria-hidden>·</span>
        <button
          type="button"
          onClick={(e) => {
            e.preventDefault(); // inside a link row: do not follow it
            e.stopPropagation();
            misread.undo(text, said, where, productId);
          }}
          className="rounded-sm font-medium text-gray-700 underline underline-offset-2 hover:text-gray-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 dark:text-gray-300 dark:hover:text-white"
        >
          {t("undo")}
        </button>
      </span>
    );

  const hint = t(said === "complaint" ? "notComplaint" : "notPraise");
  const label = t(said === "complaint" ? "buttonComplaint" : "buttonPraise");
  return (
    <button
      type="button"
      title={hint}
      aria-label={`${label}: ${hint}`}
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        misread.report(text, said, where, productId);
      }}
      className={cn(
        // faint at rest; hit area 28 px (36 px on touch)
        "inline-flex size-7 shrink-0 items-center justify-center rounded-md text-gray-500 opacity-45 transition-opacity pointer-coarse:size-9",
        "hover:bg-gray-100 hover:text-gray-800 hover:opacity-100 dark:text-gray-400 dark:hover:bg-white/5 dark:hover:text-white/90",
        "group-focus-within/misread:opacity-100 group-hover/misread:opacity-100 pointer-coarse:opacity-80",
        "focus-visible:opacity-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500",
        // inline after a wrapping sentence: do not make the line taller
        collapse && "-my-1.5 align-middle",
        className,
      )}
    >
      <FlagIcon />
      <span className="sr-only">{label}</span>
    </button>
  );
}

export function FlagIcon() {
  return (
    <svg
      aria-hidden
      viewBox="0 0 16 16"
      className="size-3.5 shrink-0"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
    >
      <path
        d="M3 14V2.5M3 2.5h8l-1.5 3L11 8.5H3"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/** One line in a card header saying what the flag is for. */
export function MisreadHint({
  said,
  className,
}: {
  said: Said;
  className?: string;
}) {
  const t = useTranslations("misread");
  return (
    <p className={cn("text-xs text-gray-500 dark:text-gray-400", className)}>
      {t(said === "complaint" ? "hintBefore" : "hintBeforePraise")}{" "}
      <span className="inline-flex items-center gap-0.5 align-middle font-medium text-gray-700 dark:text-gray-300">
        <FlagIcon />
        {t(said === "complaint" ? "buttonComplaint" : "buttonPraise")}
      </span>
      {t("hintAfter")}
    </p>
  );
}
