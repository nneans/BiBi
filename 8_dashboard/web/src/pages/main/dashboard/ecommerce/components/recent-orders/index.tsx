import { useTranslations } from "@/i18n";
import { percent, useSelectedProduct } from "@/lib/bibi";
import { cn } from "@/utils";
import { useRef, useState } from "react";
import {
  COMPLAINT_TEXT,
  baseKey,
  complaintStanding,
  monthRange,
} from "../tone";
import { recentOrdersData, sortRows } from "./data";
import ProductTile from "./product-tile";
import type { SortKey } from "./types";

/** tiles shown before "n개 모두 보기"; fewer on a phone */
const TILES = 30;
const PHONE_TILES = 10;

// The products as tiles; one tab stop, the arrow keys move between them (also up and down a column).
export default function RecentOrders() {
  const t = useTranslations("ecommerce.recentOrders");
  const tBibi = useTranslations("bibi");
  const tSummary = useTranslations("ecommerce.summary");
  const { products, id, select } = useSelectedProduct();
  const [sort, setSort] = useState<SortKey>("reviews");
  const [showAll, setShowAll] = useState(false);
  const all = recentOrdersData(products ?? []);
  const rows = sortRows(all, sort);
  const { avg } = complaintStanding(products, null);
  const grid = useRef<HTMLDivElement>(null);
  // ← → one tile, ↑ ↓ one row (the column count is read from the grid, it changes with the width)
  const move = (from: HTMLElement, key: string) => {
    const box = grid.current;
    if (!box) return;
    const tiles = [...box.querySelectorAll<HTMLElement>("[data-tile]")].filter(
      (el) => el.offsetParent !== null,
    );
    const cols = getComputedStyle(box).gridTemplateColumns.split(" ").length;
    const step =
      key === "ArrowRight"
        ? 1
        : key === "ArrowLeft"
          ? -1
          : key === "ArrowDown"
            ? cols
            : -cols;
    const next = tiles[tiles.indexOf(from) + step];
    next?.focus();
    next?.scrollIntoView({ block: "nearest" });
  };

  const sorts: [SortKey, string][] = [
    ["reviews", t("sortReviews")],
    ["rate", t("sortRate")],
    ["change", t("sortChange")],
  ];

  return (
    <div
      id="product-list"
      className="scroll-mt-24 rounded-2xl border border-gray-200 bg-white px-4 pt-4 pb-4 sm:px-6 sm:pt-5 dark:border-gray-800 dark:bg-white/3"
    >
      <div className="mb-4 flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
        <div>
          <h3 className="text-lg font-semibold text-gray-800 dark:text-white/90">
            {t("title", { n: rows.length })}
          </h3>
          {avg != null && (
            <p className={cn("mt-0.5 text-sm", COMPLAINT_TEXT)}>
              {t("aboveAvg", { avg: percent(avg) })}
            </p>
          )}
        </div>
        <div
          role="group"
          aria-label={t("sortLabel")}
          className="flex w-full rounded-lg bg-gray-100 p-0.5 sm:inline-flex sm:w-auto dark:bg-gray-900"
        >
          {sorts.map(([key, label]) => (
            <button
              key={key}
              type="button"
              aria-pressed={sort === key}
              onClick={() => setSort(key)}
              className={cn(
                "min-h-8 flex-1 rounded-md px-1.5 text-sm font-medium whitespace-nowrap focus-visible:outline-2 focus-visible:outline-brand-500 2xsm:px-3 sm:flex-none",
                sort === key
                  ? "bg-white text-gray-900 shadow-theme-xs dark:bg-gray-800 dark:text-white"
                  : "text-gray-500 hover:text-gray-900 dark:text-gray-400 dark:hover:text-white",
              )}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <div
        ref={grid}
        className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-5 lg:grid-cols-6"
      >
        {rows.map((p, i) => (
          <ProductTile
            key={p.id}
            product={p}
            selected={p.id === id}
            tabStop={id ? p.id === id : i === 0}
            className={cn(
              !showAll && p.id !== id && i >= TILES && "hidden",
              !showAll && p.id !== id && i >= PHONE_TILES && "max-sm:hidden",
            )}
            average={avg}
            labels={{
              rate: t("rate"),
              waiting: tBibi("analyzing"),
              rising: t("risingBadge"),
              unsure: t("unsure"),
              noLastYear: (row) =>
                t("noLastYear", {
                  base: tSummary(baseKey(row.baseline)),
                  range: monthRange(row.baselineMonths),
                }),
            }}
            onSelect={() => select(p.id)}
            onArrow={(key, el) => move(el, key)}
          />
        ))}
      </div>

      {rows.length > PHONE_TILES && (
        <button
          type="button"
          onClick={() => setShowAll(!showAll)}
          className={cn(
            "mt-3 w-full rounded-lg border border-gray-200 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 focus-visible:outline-2 focus-visible:outline-brand-500 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-white/5",
            rows.length <= TILES && "sm:hidden",
          )}
        >
          {showAll ? t("showFewer") : t("showAll", { n: rows.length })}
        </button>
      )}
    </div>
  );
}
