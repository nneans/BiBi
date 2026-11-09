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
import type { Period, SortKey } from "./types";

/** the top products shown by default; fewer on a phone */
const TILES = 30;
const PHONE_TILES = 10;

// The products with the most reviews in a period (last 3 months, a year, all) as tiles; "전체 보기" shows every
// product in a scrolling box. One tab stop, the arrow keys move between tiles (also up and down a column).
export default function RecentOrders() {
  const t = useTranslations("ecommerce.recentOrders");
  const tBibi = useTranslations("bibi");
  const tSummary = useTranslations("ecommerce.summary");
  const { products, id, select } = useSelectedProduct();
  const [sort, setSort] = useState<SortKey>("reviews");
  const [period, setPeriod] = useState<Period>("recent");
  const [showAll, setShowAll] = useState(false);
  const all = recentOrdersData(products ?? [], period);
  // the top 30 of the period, sorted by the chosen key; or every product. The number on a tile is its place in
  // this order, so it follows the sort.
  const rows = sortRows(showAll ? all : all.slice(0, TILES), sort).map(
    (p, i) => ({ ...p, rank: i + 1 }),
  );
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

  const periods: [Period, string][] = [
    ["recent", t("periodRecent")],
    ["year", t("periodYear")],
    ["all", t("periodAll")],
  ];
  const segment = (on: boolean) =>
    cn(
      "min-h-8 flex-1 rounded-md px-1.5 text-sm font-medium whitespace-nowrap focus-visible:outline-2 focus-visible:outline-brand-500 2xsm:px-3 sm:flex-none",
      on
        ? "bg-white text-gray-900 shadow-theme-xs dark:bg-gray-800 dark:text-white"
        : "text-gray-500 hover:text-gray-900 dark:text-gray-400 dark:hover:text-white",
    );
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
            {showAll
              ? t("titleAll", { n: all.length })
              : t("title", { n: Math.min(TILES, all.length) })}
          </h3>
          {avg != null && (
            <p className={cn("mt-0.5 text-sm", COMPLAINT_TEXT)}>
              {t("aboveAvg", { avg: percent(avg) })}
            </p>
          )}
        </div>
        <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row">
          <div
            role="group"
            aria-label={t("periodLabel")}
            className="flex w-full rounded-lg bg-gray-100 p-0.5 sm:inline-flex sm:w-auto dark:bg-gray-900"
          >
            {periods.map(([key, label]) => (
              <button
                key={key}
                type="button"
                aria-pressed={period === key}
                onClick={() => setPeriod(key)}
                className={segment(period === key)}
              >
                {label}
              </button>
            ))}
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
                className={segment(sort === key)}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div
        ref={grid}
        className={cn(
          "grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-5 lg:grid-cols-6",
          // every product: a box with its own scroll, so the analysis below stays near
          showAll &&
            "max-h-[min(75vh,52rem)] overflow-y-auto overscroll-contain rounded-lg p-1 pe-2",
        )}
      >
        {rows.map((p, i) => (
          <ProductTile
            key={p.id}
            product={p}
            selected={p.id === id}
            tabStop={id ? p.id === id : i === 0}
            className={cn(
              !showAll && p.id !== id && i >= PHONE_TILES && "max-sm:hidden",
            )}
            average={avg}
            labels={{
              rate: t("rate"),
              reviews: (n: number) => t("reviews", { n: n.toLocaleString() }),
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

      {all.length > PHONE_TILES && (
        <button
          type="button"
          onClick={() => {
            setShowAll(!showAll);
            if (showAll)
              document
                .getElementById("product-list")
                ?.scrollIntoView({ block: "start" });
          }}
          className={cn(
            "mt-3 w-full rounded-lg border border-gray-200 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 focus-visible:outline-2 focus-visible:outline-brand-500 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-white/5",
            all.length <= TILES && "sm:hidden",
          )}
        >
          {showAll ? t("showFewer") : t("showAll", { n: all.length })}
        </button>
      )}
    </div>
  );
}
