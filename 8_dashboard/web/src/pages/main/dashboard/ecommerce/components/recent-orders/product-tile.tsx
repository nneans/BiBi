import { percent } from "@/lib/bibi";
import { cn } from "@/utils";
import { useState } from "react";
import { COMPLAINT_TEXT, NOTABLE, pointText } from "../tone";
import type { Product } from "./types";

interface ProductTileProps {
  product: Product;
  selected?: boolean;
  /** the analysed products' mean complaint share: only tiles above it get the complaint colour */
  average: number | null;
  /** roving focus: only one tile is a tab stop, the arrow keys move between tiles */
  tabStop?: boolean;
  labels: {
    rate: string;
    /** "리뷰 1,234" for the chosen period */
    reviews: (n: number) => string;
    waiting: string;
    rising: string;
    unsure: string;
    noLastYear: (p: Product) => string;
  };
  className?: string;
  onSelect: () => void;
  onArrow: (key: string, from: HTMLElement) => void;
}

/** "+3.6%p" / "−1.2%p" (a real minus sign) */
const signed = (d: number) => `${d < 0 ? "−" : "+"}${pointText(d)}%p`;

export default function ProductTile({
  product: p,
  selected,
  average,
  tabStop,
  labels,
  className,
  onSelect,
  onArrow,
}: ProductTileProps) {
  const high = p.rate != null && average != null && p.rate > average;
  const [broken, setBroken] = useState(false);
  const photo = p.image && !broken;
  return (
    <button
      type="button"
      data-tile
      onClick={onSelect}
      onKeyDown={(e) => {
        if (e.key.startsWith("Arrow")) {
          e.preventDefault();
          onArrow(e.key, e.currentTarget);
        }
      }}
      tabIndex={tabStop ? 0 : -1}
      aria-pressed={selected}
      aria-label={`${p.rank}. ${p.name}`}
      className={cn(
        "group flex min-w-0 flex-col rounded-xl border bg-white p-2 text-start transition-[border-color,box-shadow] outline-none focus-visible:ring-2 focus-visible:ring-brand-500 dark:bg-white/3",
        selected
          ? "border-brand-500 ring-2 ring-brand-500 dark:border-brand-400 dark:ring-brand-400"
          : "border-gray-200 hover:border-gray-300 hover:shadow-theme-sm dark:border-gray-800 dark:hover:border-gray-700",
        className,
      )}
    >
      <div className="relative aspect-square w-full overflow-hidden rounded-lg bg-gray-100 dark:bg-gray-800">
        {photo ? (
          <img
            src={p.image!}
            alt=""
            loading="lazy"
            decoding="async"
            onError={() => setBroken(true)}
            className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-[1.03]"
          />
        ) : (
          // no photo: the name's first words
          <div className="flex h-full w-full items-center justify-center p-3 text-center text-base font-semibold break-keep text-gray-400 dark:text-gray-500">
            {p.name
              .replace(/^\[[^\]]*\]\s*/, "")
              .split(/\s+/)
              .slice(0, 2)
              .join(" ")}
          </div>
        )}
        <span
          className={cn(
            "absolute top-1.5 left-1.5 inline-flex h-6 min-w-6 items-center justify-center rounded-md px-1 text-xs font-semibold tabular-nums shadow-theme-xs",
            selected
              ? "bg-brand-500 text-white"
              : "bg-white/90 text-gray-800 dark:bg-gray-900/90 dark:text-white/90",
          )}
        >
          {p.rank}
        </span>
        {p.rising && (
          <span className="absolute top-1.5 right-1.5 rounded-md bg-red-600 px-1.5 py-0.5 text-[11px] font-semibold text-white shadow-theme-xs">
            ▲ {labels.rising}
          </span>
        )}
      </div>

      <span
        title={p.name}
        className={cn(
          "mt-2 line-clamp-2 min-h-10 text-sm leading-5 font-medium break-keep",
          selected
            ? "text-brand-600 dark:text-brand-400"
            : "text-gray-800 dark:text-white/90",
        )}
      >
        {p.name}
      </span>
      <span className="text-xs text-gray-500 tabular-nums dark:text-gray-400">
        {labels.reviews(p.reviews)}
      </span>

      <span className="mt-1 flex flex-wrap items-baseline justify-between gap-x-1 text-xs whitespace-nowrap tabular-nums">
        {p.rate == null ? (
          <span className="text-gray-500 dark:text-gray-400">
            {labels.waiting}
          </span>
        ) : (
          <span className="text-gray-500 dark:text-gray-400">
            {labels.rate}{" "}
            <span
              className={cn(
                "text-sm font-semibold",
                high ? COMPLAINT_TEXT : "text-gray-700 dark:text-gray-300",
              )}
            >
              {percent(p.rate)}
            </span>
          </span>
        )}
        {p.delta != null && (
          <span
            className={cn(
              "ms-auto",
              p.rising
                ? cn("font-semibold", COMPLAINT_TEXT)
                : "text-gray-500 dark:text-gray-400",
            )}
            title={
              p.noLastYear
                ? labels.noLastYear(p)
                : !p.rising && Math.abs(p.delta) >= NOTABLE
                  ? labels.unsure
                  : undefined
            }
          >
            {signed(p.delta)}
            {p.noLastYear && "*"}
          </span>
        )}
      </span>
    </button>
  );
}
