import {
  ReportMisread,
  misreadText,
  useMisread,
} from "@/components/bibi/report-misread";
import { useTranslations } from "@/i18n";
import { dotMonth, percent, useProducts, type Summary } from "@/lib/bibi";
import { cn } from "@/utils";
import { useEffect, useState } from "react";
import InfoTip from "../info-tip";
import {
  CARD,
  COMPLAINT_CHIP,
  COMPLAINT_TEXT,
  MUTED_TEXT,
  PRAISE_TEXT,
  complaintStanding,
  complaintVerdict,
  sumMonths,
  cleanQuote,
  baseKey,
  monthRange,
  pointText,
} from "../tone";

export default function SummaryCard({
  summary,
  onComplaint,
}: {
  summary: Summary;
  /** a top complaint was clicked: its sentence as the API gave it and its complaint-map group */
  onComplaint?: (text: string, group?: number) => void;
}) {
  const t = useTranslations("ecommerce.summary");
  const misread = useMisread(summary.product_id);
  const products = useProducts();
  const { avg, n, rank } = complaintStanding(products, summary.product_id);
  // rank 1 = most complaints; thirds of the list read as high / middle / low
  const level =
    rank == null
      ? null
      : rank <= n / 3
        ? "high"
        : rank > (2 * n) / 3
          ? "low"
          : "mid";
  const { verdict, delta } = complaintVerdict(summary);
  const rate = summary.complaint_rate;
  const top = summary.top_complaints
    .filter((c, i, all) => all.findIndex((o) => o.text === c.text) === i)
    .slice(0, 3);
  // after a report the next group moves up into the same place: its "불만 아님" stays inert for a
  // second so a double click cannot report it by accident
  const topKey = top.map((c) => c.text).join("|");
  const [shownKey, setShownKey] = useState(topKey);
  const [locked, setLocked] = useState(false);
  if (topKey !== shownKey) {
    setShownKey(topKey);
    setLocked(true);
  }
  useEffect(() => {
    if (!locked) return;
    const timer = setTimeout(() => setLocked(false), 1000);
    return () => clearTimeout(timer);
  }, [locked]);
  const recentText = monthRange(summary.recent_months) || "–";
  const base = t(baseKey(summary.baseline));
  const baseRange = monthRange(summary.earlier_months);

  return (
    <div className={cn(CARD, "flex h-full flex-col")}>
      <h3 className="text-lg font-semibold text-gray-800 dark:text-white/90">
        {t("title")}
      </h3>
      <Takeaway summary={summary} base={base} />

      <div className="mt-4 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div>
          <p className={cn("flex items-center gap-0.5 text-sm", MUTED_TEXT)}>
            {t("rate")}
            <InfoTip text={t("rateHint")} />
          </p>
          <div className="mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <span className="text-3xl font-bold text-gray-800 tabular-nums dark:text-white/90">
              {percent(rate)}
            </span>
            {avg != null && (
              <span className={cn("text-sm", MUTED_TEXT)}>
                ({t("avg", { n, avg: percent(avg) })})
              </span>
            )}
          </div>
          <p className="mt-1.5 flex flex-wrap items-center gap-x-2 text-sm">
            <span
              className={cn(
                "font-medium",
                verdict === "up"
                  ? COMPLAINT_TEXT
                  : verdict === "down"
                    ? PRAISE_TEXT
                    : verdict === "same"
                      ? "text-gray-700 dark:text-gray-300"
                      : // a change of 1%p or more without a test behind it
                        "font-normal text-gray-500 dark:text-gray-400",
              )}
            >
              {verdict === "same" || delta == null
                ? t("same", { base })
                : t(verdict, { x: pointText(delta), base })}{" "}
              <InfoTip
                text={`${t("compareHint", {
                  recent: recentText,
                  base,
                  range: baseRange,
                })} ${t("compareReviews", {
                  base,
                  recent: sumMonths(
                    summary,
                    summary.recent_months,
                    summary.reviews_by_month,
                  ).toLocaleString(),
                  earlier: sumMonths(
                    summary,
                    summary.earlier_months,
                    summary.reviews_by_month,
                  ).toLocaleString(),
                })}`}
                className="-ms-0.5 align-top"
              />
            </span>
            {summary.complaint_recent != null &&
              summary.complaint_earlier != null && (
                <span
                  className={cn(
                    "w-full text-xs whitespace-nowrap sm:w-auto",
                    MUTED_TEXT,
                  )}
                >
                  {t("compareNumbers", {
                    base,
                    recent: percent(summary.complaint_recent),
                    earlier: percent(summary.complaint_earlier),
                  })}
                </span>
              )}
          </p>
        </div>
        {rank != null && (
          <p className="rounded-lg bg-gray-100 px-3 py-1.5 text-sm font-medium text-gray-700 dark:bg-gray-800 dark:text-gray-300">
            {t("rank", {
              n,
              rank,
              level: t(
                `level${level === "high" ? "High" : level === "low" ? "Low" : "Mid"}`,
              ),
            })}
          </p>
        )}
      </div>

      <div className="mt-5 border-t border-gray-100 pt-4 dark:border-gray-800">
        <h4 className="flex items-center gap-0.5 text-sm font-semibold whitespace-nowrap text-gray-800 dark:text-white/90">
          {t("top")}
          <InfoTip text={t("topUnit")} />
        </h4>
        {top.length === 0 ? (
          <p className={cn("mt-2 text-sm", MUTED_TEXT)}>{t("noTop")}</p>
        ) : (
          <ol className="mt-2 space-y-1" data-top-complaints>
            {top.map((c, i) => (
              <li
                key={c.text}
                className="group/misread flex items-center gap-1"
              >
                <button
                  type="button"
                  onClick={() => onComplaint?.(c.text, c.group)}
                  className="grid min-w-0 flex-1 grid-cols-[1.25rem_1fr] items-start gap-x-3 rounded-lg px-2 py-2 text-start hover:bg-gray-50 sm:grid-cols-[1.25rem_1fr_auto] dark:hover:bg-white/5"
                >
                  <span className="pt-0.5 text-sm font-semibold text-gray-500 tabular-nums dark:text-gray-400">
                    {i + 1}
                  </span>
                  <span className="min-w-0">
                    <span className="flex flex-wrap items-center gap-2">
                      <span className={cn("text-xs", MUTED_TEXT)}>
                        {c.aspect}
                      </span>
                      {c.rising && (
                        <span className={COMPLAINT_CHIP}>{t("rising")}</span>
                      )}
                    </span>
                    <span
                      className={cn(
                        "mt-0.5 block text-sm text-gray-800 dark:text-white/90",
                        misreadText(misread.isReported(c.text, "complaint")),
                      )}
                    >
                      “{cleanQuote(c.text)}”
                    </span>
                  </span>
                  <span className="col-start-2 text-xs text-gray-500 tabular-nums sm:col-start-auto sm:pt-0.5 sm:text-sm dark:text-gray-400">
                    {t(
                      c.unit === "complaint_reviews"
                        ? "complaintReviews"
                        : "count",
                      {
                        count: c.voices.toLocaleString(),
                      },
                    )}
                  </span>
                </button>
                <ReportMisread
                  misread={misread}
                  text={c.text}
                  said="complaint"
                  where="summary"
                  className={cn(
                    "print:hidden",
                    locked && "pointer-events-none opacity-30",
                  )}
                />
              </li>
            ))}
          </ol>
        )}
      </div>

      <div className={cn("mt-auto pt-4 text-xs leading-5", MUTED_TEXT)}>
        <p>
          {t("meta", {
            recent: recentText,
            base,
            range: baseRange,
          })}
        </p>
        {summary.partial_month && summary.data_until && (
          <p>
            {t("partial", {
              month: dotMonth(summary.partial_month),
              date: summary.data_until.replaceAll("-", "."),
            })}
          </p>
        )}
      </div>
    </div>
  );
}

// The aspect whose complaint share rose most among those the API flags as rising.
function Takeaway({
  summary,
  base,
}: {
  summary: Summary;
  /** "작년 같은 기간", "직전 3개월" or "그 전 기간" */
  base: string;
}) {
  const t = useTranslations("ecommerce.summary");
  const worst = (summary.aspects ?? [])
    .filter(
      (a) =>
        a.rising &&
        a.aspect !== "overall_satisfaction" &&
        a.complaint_recent != null &&
        a.complaint_earlier != null,
    )
    .sort(
      (a, b) =>
        (b.complaint_recent ?? 0) -
        (b.complaint_earlier ?? 0) -
        ((a.complaint_recent ?? 0) - (a.complaint_earlier ?? 0)),
    )[0];
  if (!worst) return null;

  return (
    <p className={cn("mt-2 text-sm leading-6 font-medium", COMPLAINT_TEXT)}>
      {t("worst", {
        name: worst.name,
        base,
        earlier: percent(worst.complaint_earlier),
        recent: percent(worst.complaint_recent),
      })}
    </p>
  );
}
