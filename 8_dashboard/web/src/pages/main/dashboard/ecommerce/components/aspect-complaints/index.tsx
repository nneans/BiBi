import { useTranslations } from "@/i18n";
import { percent, type Summary } from "@/lib/bibi";
import { cn } from "@/utils";
import { Link } from "react-router";
import InfoTip from "../info-tip";
import { CARD, COMPLAINT_TEXT, MUTED_TEXT, baseKey } from "../tone";

const MIN_OPINIONS = 30;
/** a verdict on the whole product, not something to fix */
const VERDICT = "overall_satisfaction";

// One row per aspect with enough opinions, most complaint opinions first; a row opens /aspects for it, with
// &from= so the comparison marks this product and links back to it.
export default function AspectComplaints({
  summary,
  highlight,
}: {
  summary: Summary;
  /** aspect code to mark (from /aspects via ?aspect=) */
  highlight?: string | null;
}) {
  const t = useTranslations("ecommerce.aspectList");
  const tSummary = useTranslations("ecommerce.summary");
  const rows = (summary.aspects ?? [])
    .filter(
      (a) => a.aspect !== VERDICT && a.pos + a.neg >= MIN_OPINIONS && a.neg > 0,
    )
    .sort((a, b) => b.neg - a.neg);

  return (
    <div id="aspect-complaints" className={cn(CARD, "scroll-mt-24")}>
      <h3 className="flex items-center gap-0.5 text-lg font-semibold text-gray-800 dark:text-white/90">
        {t("title")}
        <InfoTip text={t("unitHint")} />
      </h3>
      <p className={cn("mt-1 text-sm", MUTED_TEXT)}>
        {t("subtitle", { min: MIN_OPINIONS })}
      </p>

      {rows.length === 0 ? (
        <p className={cn("mt-4 text-sm", MUTED_TEXT)}>
          {t("none", { min: MIN_OPINIONS })}
        </p>
      ) : (
        <ul className="mt-4 grid gap-x-8 lg:grid-cols-2">
          {rows.map((a) => {
            const share = a.complaint_share ?? 0;
            return (
              <li
                key={a.aspect}
                className="break-inside-avoid border-t border-gray-100 first:border-0 lg:nth-2:border-0 dark:border-gray-800"
              >
                <Link
                  to={`/aspects?aspect=${a.aspect}&from=${summary.product_id}`}
                  aria-current={a.aspect === highlight ? "true" : undefined}
                  title={t("compare")}
                  className={cn(
                    "block rounded-md px-1 py-2.5 hover:bg-gray-50 focus-visible:outline-2 focus-visible:outline-brand-500 dark:hover:bg-white/5",
                    a.aspect === highlight &&
                      "bg-brand-50 px-2 shadow-[inset_3px_0_0_var(--color-brand-500)] dark:bg-brand-500/10",
                  )}
                >
                  <span className="flex items-baseline justify-between gap-3">
                    <span className="truncate text-sm font-medium text-gray-800 dark:text-white/90">
                      {a.name}
                    </span>
                    <span className="flex shrink-0 items-baseline gap-2 tabular-nums">
                      {a.rising && (
                        <span
                          className={cn("text-xs font-medium", COMPLAINT_TEXT)}
                          title={t("risingHint", {
                            base: tSummary(baseKey(summary.baseline)),
                          })}
                        >
                          {t("rising", { rate: percent(a.complaint_recent) })}
                        </span>
                      )}
                      <span className="text-sm font-medium text-gray-800 dark:text-white/90">
                        {percent(share)}
                      </span>
                    </span>
                  </span>
                  <span className="mt-1.5 flex flex-col gap-1 sm:flex-row sm:items-center sm:gap-3">
                    <span className="block h-1.5 w-full shrink-0 overflow-hidden rounded-full bg-gray-100 sm:w-auto sm:flex-1 dark:bg-gray-800">
                      <span
                        className="block h-full rounded-full bg-red-500"
                        style={{ width: `${Math.max(share * 100, 1)}%` }}
                      />
                    </span>
                    <span
                      className={cn(
                        "shrink-0 text-xs tabular-nums sm:min-w-[10.5rem] sm:text-end",
                        MUTED_TEXT,
                      )}
                    >
                      {t("counts", {
                        neg: a.neg.toLocaleString(),
                        total: (a.pos + a.neg).toLocaleString(),
                      })}
                    </span>
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
