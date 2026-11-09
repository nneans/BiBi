import { onMisread } from "@/components/bibi/report-misread";
import { useTranslations } from "@/i18n";
import { percent, useInsights, useSelectedProduct } from "@/lib/bibi";
import { cn } from "@/utils";
import { useEffect, useState, type ReactNode } from "react";
import CardSkeleton from "../card-skeleton";
import {
  CARD,
  COMPLAINT_TEXT,
  MUTED_TEXT,
  baseKey,
  monthRange,
  pointText,
  shownDelta,
} from "../tone";

/** rising products shown before "+n개 더 보기" (every analysed product is tested) */
const RISING_CHIPS = 8;

// Two rows of product chips: complaints rising lately, and the highest complaint share.
export default function InsightsCard() {
  const t = useTranslations("ecommerce.insights");
  const tSummary = useTranslations("ecommerce.summary");
  // a "잘못 분류" report can change what is listed here: fetch again
  const [version, setVersion] = useState(0);
  useEffect(
    () =>
      onMisread((e) => {
        if (e.settled !== false) setVersion((v) => v + 1);
      }),
    [],
  );
  const fresh = useInsights(version);
  const { products, select } = useSelectedProduct();
  const [last, setLast] = useState(fresh);
  const [allRising, setAllRising] = useState(false);
  if (fresh && fresh !== last) setLast(fresh);
  const insights = fresh === undefined ? last : fresh;
  // hold the card's place so the blocks below do not jump
  if (insights === undefined)
    return <CardSkeleton className="mb-6 min-h-[188px] sm:min-h-[148px]" />;
  if (!insights) return null;

  const imageOf = (id: string) =>
    products?.find((p) => p.product_id === id)?.image ?? null;
  const chip = (id: string, name: string, value: string, rise: boolean) => {
    const image = imageOf(id);
    return (
      <button
        key={id}
        type="button"
        onClick={() => select(id)}
        title={name}
        className="inline-flex min-h-9 max-w-full shrink-0 items-center gap-2 rounded-full border border-gray-200 bg-white py-1 ps-1 pe-3 text-sm hover:border-brand-500 focus-visible:outline-2 focus-visible:outline-brand-500 dark:border-gray-700 dark:bg-white/3 dark:hover:border-brand-400"
      >
        {image ? (
          <img
            src={image}
            alt=""
            className="h-7 w-7 shrink-0 rounded-full object-cover"
          />
        ) : (
          <span className="h-7 w-7 shrink-0 rounded-full bg-gray-100 dark:bg-gray-800" />
        )}
        <span className="max-w-[11rem] truncate font-medium text-gray-800 dark:text-white/90">
          {name}
        </span>
        <span
          className={cn(
            "font-semibold whitespace-nowrap tabular-nums",
            rise ? COMPLAINT_TEXT : "text-gray-700 dark:text-gray-300",
          )}
        >
          {value}
        </span>
      </button>
    );
  };

  const rise = (p: (typeof insights.rising_products)[number]) =>
    shownDelta(p.complaint_recent, p.complaint_earlier);
  const rising = [...insights.rising_products].sort(
    (a, b) => rise(b) - rise(a),
  );
  // compared with something other than last year: marked *, and the header says with what
  const other = rising.find((p) => p.baseline && p.baseline !== "last_year");
  const highest = insights.highest ?? [];
  const seasonal = rising.some((r) => r.baseline === "last_year");
  const row = (label: string, body: ReactNode) => (
    <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:gap-4">
      <p className={cn("w-28 shrink-0 text-xs font-medium", MUTED_TEXT)}>
        {label}
      </p>
      <div className="-mx-5 flex min-w-0 gap-2 overflow-x-auto px-5 pb-1 sm:mx-0 sm:flex-wrap sm:overflow-visible sm:px-0 sm:pb-0">
        {body}
      </div>
    </div>
  );

  return (
    <div className={cn(CARD, "mb-6")}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="text-lg font-semibold text-gray-800 dark:text-white/90">
          {t("title")}
        </h3>
        {insights.recent_months.length > 0 && (
          <p className={cn("text-xs", MUTED_TEXT)}>
            {t(seasonal ? "period" : "periodEarlier", {
              recent: monthRange(insights.recent_months),
            })}
            {seasonal &&
              other &&
              t("periodOther", { base: tSummary(baseKey(other.baseline)) })}
          </p>
        )}
      </div>
      <div className="mt-4 space-y-3">
        {row(
          t("rising"),
          rising.length ? (
            <>
              {(allRising ? rising : rising.slice(0, RISING_CHIPS)).map((p) =>
                chip(
                  p.product_id,
                  p.name,
                  `▲ ${pointText(rise(p))}%p${p.baseline && p.baseline !== "last_year" ? "*" : ""}`,
                  true,
                ),
              )}
              {rising.length > RISING_CHIPS && (
                <button
                  type="button"
                  onClick={() => setAllRising(!allRising)}
                  className="shrink-0 rounded-full px-3 py-1.5 text-sm font-medium text-brand-600 hover:bg-brand-50 dark:text-brand-400 dark:hover:bg-brand-500/10"
                >
                  {allRising
                    ? t("fewerRising")
                    : t("moreRising", { n: rising.length - RISING_CHIPS })}
                </button>
              )}
            </>
          ) : (
            <span className={cn("text-sm", MUTED_TEXT)}>{t("noneRising")}</span>
          ),
        )}
        {highest.length > 0 &&
          row(
            t("highest"),
            highest.map((p) =>
              chip(p.product_id, p.name, percent(p.complaint_rate), false),
            ),
          )}
      </div>
    </div>
  );
}
