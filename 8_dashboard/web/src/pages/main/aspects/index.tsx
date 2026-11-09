// One aspect across the analysed products: which are praised for it and which hear complaints. Only products
// with enough opinions are ranked. Ranked by the number the row shows (share, or count with ?order=count), so
// ranks never contradict the numbers; the API's Wilson-bound order ranked 21% above 22%.
// ?from=<product_id> (set by a product page's aspect list): that product is marked in both lists, kept visible
// when it ranks below the short list, and a bar on top says where it ranks and links back to it.
import {
  MisreadHint,
  misreadText,
  ReportMisread,
  useMisread,
  type Misread,
} from "@/components/bibi/report-misread";
import { PageBreadcrumb } from "@/components/shared/page-breadcrumb";
import { PageMeta } from "@/components/shared/page-meta";
import { Button } from "@/components/ui/button";
import { useTranslations } from "@/i18n";
import {
  percent,
  useAspect,
  useAspects,
  type AspectDetail,
  type AspectInfo,
  type AspectProduct,
} from "@/lib/bibi";
import { usePalette } from "@/lib/palette";
import { cn } from "@/utils";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";

const DEFAULT_ASPECT = "packaging";
const SHORT_LIST = 5;
/** low-data products are named under the cards up to this many, else only counted */
const FEW_NAMED = 12;

type Side = "praise" | "complaint";
type Order = "share" | "count";
const ORDERS: Order[] = ["share", "count"];

const shareOf = (r: AspectProduct, side: Side) =>
  (side === "praise" ? r.pos_share : r.neg_share) ?? 0;
const countOf = (r: AspectProduct, side: Side) =>
  side === "praise" ? r.pos : r.neg;

/** Ranked rows of one side: enough opinions only, by the number the row shows (share, or count), ties by the other. */
function ranked(
  detail: AspectDetail,
  side: Side,
  order: Order,
): AspectProduct[] {
  const key = (r: AspectProduct) =>
    order === "share"
      ? [shareOf(r, side), countOf(r, side)]
      : [countOf(r, side), shareOf(r, side)];
  return detail.products
    .filter((r) => r.enough_data)
    .sort((a, b) => {
      const [a1, a2] = key(a);
      const [b1, b2] = key(b);
      return b1 - a1 || b2 - a2;
    });
}

function AspectChips({
  aspects,
  selected,
  analysed,
  onSelect,
}: {
  aspects: AspectInfo[] | null;
  selected: string;
  /** number of analysed products: a chip shows its count only when fewer have enough opinions */
  analysed: number;
  onSelect: (code: string) => void;
}) {
  const t = useTranslations("aspects");
  const chip = (a: AspectInfo) => (
    <button
      key={a.code}
      type="button"
      onClick={() => onSelect(a.code)}
      aria-pressed={a.code === selected}
      title={a.definition}
      className={cn(
        "inline-flex h-9 shrink-0 items-center gap-1.5 rounded-full border px-3.5 text-sm font-medium transition-colors",
        a.code === selected
          ? "border-brand-500 bg-brand-500 text-white dark:border-brand-400 dark:bg-brand-500"
          : "border-gray-200 text-gray-700 hover:bg-gray-50 dark:border-gray-800 dark:text-gray-300 dark:hover:bg-white/5",
      )}
    >
      {a.name}
      {a.products_with_data < analysed && (
        <span
          className={
            a.code === selected
              ? "text-white/80"
              : "text-gray-500 dark:text-gray-400"
          }
          title={t("chipCount", { count: a.products_with_data })}
        >
          {a.products_with_data}
        </span>
      )}
    </button>
  );

  if (!aspects)
    return (
      <div className="flex flex-wrap gap-2">
        {Array.from({ length: 6 }, (_, i) => (
          <span
            key={i}
            className="h-9 w-20 shrink-0 animate-pulse rounded-full bg-gray-100 dark:bg-white/5"
          />
        ))}
      </div>
    );

  // the overall verdict is a result, not a fixable point: last, set apart
  const points = aspects.filter((a) => !a.verdict);
  const verdicts = aspects.filter((a) => a.verdict);
  return (
    <div className="flex flex-wrap items-center gap-2">
      {points.map(chip)}
      {verdicts.length > 0 && (
        <>
          <span
            aria-hidden
            className="mx-1 h-6 w-px shrink-0 bg-gray-200 dark:bg-gray-800"
          />
          {verdicts.map(chip)}
        </>
      )}
    </div>
  );
}

function ShareBar({ row }: { row: AspectProduct }) {
  const p = usePalette();
  const pos = row.opinions ? (row.pos / row.opinions) * 100 : 0;
  return (
    <div className="flex h-1.5 w-full gap-0.5 overflow-hidden rounded-full">
      {row.pos > 0 && (
        <span
          className="h-full"
          style={{ width: `${pos}%`, backgroundColor: p.praise.fill }}
        />
      )}
      {row.neg > 0 && (
        <span
          className="h-full flex-1"
          style={{ backgroundColor: p.complaint.fill }}
        />
      )}
    </div>
  );
}

/** The taxonomy's definition without its internal policy notes, e.g. "(2026-10-19 정책)". */
const plainDefinition = (text: string) =>
  text.replace(/\s*\([^)]*\d{4}-\d{2}-\d{2}[^)]*\)/g, "");

/** one decimal everywhere on this page */
const share = (v: number | null) => percent(v, 1);

function RankRow({
  row,
  rank,
  side,
  code,
  order,
  misread,
  focused = false,
}: {
  row: AspectProduct;
  rank: number;
  side: Side;
  code: string;
  order: Order;
  misread: Misread;
  /** the product the page was opened from (?from=) */
  focused?: boolean;
}) {
  const t = useTranslations("aspects");
  const sentence = side === "praise" ? row.top_praise : row.top_complaint;
  const said = side === "praise" ? "praise" : "complaint";
  const reported =
    !!sentence && misread.isReported(sentence.text, said, row.product_id);
  return (
    <li
      className={cn(
        "group/misread py-1",
        focused &&
          "-mx-2 rounded-lg bg-brand-50 px-2 shadow-[inset_3px_0_0_var(--color-brand-500)] dark:bg-brand-500/10",
      )}
      aria-current={focused ? "true" : undefined}
    >
      <Link
        to={`/?product=${row.product_id}&aspect=${code}`}
        title={t("open", { name: row.name })}
        className="group -mx-2 flex gap-3 rounded-lg px-2 py-2 transition-colors hover:bg-gray-50 dark:hover:bg-white/3"
      >
        <span className="w-6 shrink-0 pt-0.5 text-sm font-semibold text-gray-500 dark:text-gray-400">
          {rank}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-start justify-between gap-3">
            <span className="text-sm font-medium text-gray-800 group-hover:text-brand-500 dark:text-white/90 dark:group-hover:text-brand-400">
              {row.name}
              {focused && (
                <span className="ms-2 inline-block rounded-full bg-brand-500 px-2 py-0.5 align-middle text-[11px] font-semibold text-white">
                  {t("fromLabel")}
                </span>
              )}
            </span>
            <span className="shrink-0 text-base font-semibold text-gray-800 tabular-nums dark:text-white/90">
              {order === "share"
                ? share(side === "praise" ? row.pos_share : row.neg_share)
                : t(
                    side === "praise" ? "praiseCountBig" : "complaintCountBig",
                    {
                      count: countOf(row, side).toLocaleString(),
                    },
                  )}
            </span>
          </div>
          <div className="mt-2 flex flex-col gap-1.5">
            <ShareBar row={row} />
            <span className="text-xs text-gray-500 tabular-nums dark:text-gray-400">
              {t(order === "share" ? "counts" : "countsWithShare", {
                share: share(side === "praise" ? row.pos_share : row.neg_share),
                total: row.opinions.toLocaleString(),
                pos: row.pos.toLocaleString(),
                neg: row.neg.toLocaleString(),
              })}
            </span>
          </div>
        </div>
      </Link>
      {/* outside the link: a button cannot be inside a link */}
      {sentence && (
        <div className="flex items-start gap-2 ps-9 pb-2">
          <p
            className={cn(
              "line-clamp-2 min-w-0 flex-1 text-sm text-gray-600 dark:text-gray-300",
              misreadText(reported),
            )}
          >{`“${sentence.text}”`}</p>
          <ReportMisread
            misread={misread}
            text={sentence.text}
            said={said}
            productId={row.product_id}
            where={`aspects:${code}`}
          />
        </div>
      )}
    </li>
  );
}

function RankCard({
  detail,
  side,
  order,
  focus,
  className,
}: {
  detail: AspectDetail | null | undefined;
  side: Side;
  order: Order;
  /** product id to mark (?from=) */
  focus?: string | null;
  className?: string;
}) {
  const t = useTranslations("aspects");
  const tBibi = useTranslations("bibi");
  const tCommon = useTranslations("common");
  const p = usePalette();
  const misread = useMisread(); // many products: nothing to load, reports are kept per product id
  const [showAll, setShowAll] = useState(false);
  const rows = detail ? ranked(detail, side, order) : [];
  const focusAt = focus ? rows.findIndex((r) => r.product_id === focus) : -1;
  const pinned = !showAll && focusAt >= SHORT_LIST; // below the short list: shown after a gap

  return (
    <div
      className={cn(
        "min-w-0 rounded-2xl border border-gray-200 bg-white px-5 pt-5 pb-2 sm:px-6 sm:pt-6 dark:border-gray-800 dark:bg-white/3",
        className,
      )}
    >
      <div className="mb-2 flex items-start justify-between gap-3">
        <div>
          <h3 className="flex items-center gap-2 text-lg font-semibold text-gray-800 dark:text-white/90">
            <span
              className="size-2 shrink-0 rounded-full"
              style={{
                backgroundColor:
                  side === "praise" ? p.praise.fill : p.complaint.fill,
              }}
            />
            {t(side === "praise" ? "praisedTitle" : "complainedTitle")}
          </h3>
          {rows.length > 0 && <MisreadHint said={side} className="mt-1" />}
        </div>
        {rows.length > SHORT_LIST && (
          <Button
            variant="outline"
            size="sm"
            onClick={() => setShowAll(!showAll)}
            aria-pressed={showAll}
          >
            {showAll ? t("showLess") : tCommon("seeAll")}
          </Button>
        )}
      </div>

      {detail === undefined ? (
        <p className="py-10 text-center text-sm text-gray-500 dark:text-gray-400">
          {tBibi("loading")}
        </p>
      ) : !rows.length ? (
        <p className="py-10 text-center text-sm text-gray-500 dark:text-gray-400">
          {t("emptyList", { min: detail?.min_opinions ?? 30 })}
        </p>
      ) : (
        <ol
          className={cn(
            "divide-y divide-gray-100 dark:divide-gray-800",
            // the whole ranking: a box with its own scroll, so the other card and the page stay in view
            showAll &&
              "max-h-[min(70vh,44rem)] overflow-y-auto overscroll-contain pe-2",
          )}
        >
          {(showAll ? rows : rows.slice(0, SHORT_LIST)).map((row, i) => (
            <RankRow
              key={row.product_id}
              row={row}
              rank={i + 1}
              side={side}
              code={detail?.code ?? ""}
              order={order}
              misread={misread}
              focused={i === focusAt}
            />
          ))}
          {pinned && (
            <>
              <li
                aria-hidden
                className="py-1 text-center text-sm leading-none text-gray-400 dark:text-gray-600"
              >
                ⋯
              </li>
              <RankRow
                row={rows[focusAt]}
                rank={focusAt + 1}
                side={side}
                code={detail?.code ?? ""}
                order={order}
                misread={misread}
                focused
              />
            </>
          )}
        </ol>
      )}
    </div>
  );
}

/** Where the product the page was opened from stands on this aspect, with the way back to it. */
function FromBar({
  detail,
  from,
  order,
  aspectName,
  onClear,
}: {
  detail: AspectDetail | null | undefined;
  from: string;
  order: Order;
  aspectName: string;
  onClear: () => void;
}) {
  const t = useTranslations("aspects");
  if (!detail) return null;
  const row = detail.products.find((r) => r.product_id === from);
  const place = (side: Side) => {
    const rows = ranked(detail, side, order);
    return t("fromRank", {
      aspect: aspectName,
      side: t(side === "praise" ? "sidePraise" : "sideComplaint"),
      rank: rows.findIndex((r) => r.product_id === from) + 1,
      total: rows.length,
    });
  };
  return (
    <div className="col-span-12 flex flex-col gap-3 rounded-2xl border border-brand-200 bg-brand-50 p-4 sm:flex-row sm:items-center sm:justify-between sm:px-5 dark:border-brand-500/30 dark:bg-brand-500/10">
      <div className="min-w-0">
        <p className="text-xs font-semibold text-brand-600 dark:text-brand-400">
          {t("fromLabel")}
        </p>
        <p className="mt-0.5 truncate text-sm font-semibold text-gray-800 dark:text-white/90">
          {row?.name ?? from}
        </p>
        <p className="mt-1 text-sm text-gray-600 tabular-nums dark:text-gray-300">
          {!row
            ? t("fromMissing")
            : !row.enough_data
              ? t("fromFew", {
                  aspect: aspectName,
                  count: row.opinions.toLocaleString(),
                  min: detail.min_opinions,
                })
              : `${place("complaint")} · ${place("praise")} · ${t("counts", {
                  total: row.opinions.toLocaleString(),
                  pos: row.pos.toLocaleString(),
                  neg: row.neg.toLocaleString(),
                })}`}
        </p>
      </div>
      <div className="flex shrink-0 gap-2">
        {row && (
          <Link
            to={`/?product=${from}&aspect=${detail.code}`}
            className="inline-flex h-9 items-center rounded-lg bg-brand-500 px-3.5 text-sm font-medium text-white hover:bg-brand-600"
          >
            {t("fromBack")}
          </Link>
        )}
        <Button variant="outline" size="sm" onClick={onClear}>
          {t("fromAll")}
        </Button>
      </div>
    </div>
  );
}

export default function AspectsPage() {
  const t = useTranslations("aspects");
  const list = useAspects();
  const [params, setParams] = useSearchParams();
  const wanted = params.get("aspect");
  const code = list?.aspects.some((a) => a.code === wanted)
    ? wanted!
    : list?.aspects.some((a) => a.code === DEFAULT_ASPECT)
      ? DEFAULT_ASPECT
      : (list?.aspects[0]?.code ?? (wanted || DEFAULT_ASPECT));
  const detail = useAspect(list ? code : null);
  const info = list?.aspects.find((a) => a.code === code);
  const few = detail ? detail.products.filter((r) => !r.enough_data) : [];
  const order: Order = params.get("order") === "count" ? "count" : "share";
  const from = params.get("from");
  const clearFrom = () => {
    const nextParams = new URLSearchParams(params);
    nextParams.delete("from");
    setParams(nextParams, { replace: true });
  };
  const setOrder = (next: Order) => {
    const nextParams = new URLSearchParams(params);
    if (next === "share") nextParams.delete("order");
    else nextParams.set("order", next);
    setParams(nextParams, { replace: true });
  };

  return (
    <>
      <PageMeta
        title={`${t("title")} | 비비수산 대시보드`}
        description={t("description")}
      />
      <PageBreadcrumb pageTitle={t("title")} />

      {list && list.analysed_products === 0 ? (
        <div className="rounded-2xl border border-gray-200 bg-white p-10 text-center text-sm text-gray-500 dark:border-gray-800 dark:bg-white/3 dark:text-gray-400">
          {t("noProducts")}
        </div>
      ) : (
        <div className="grid grid-cols-12 gap-4 md:gap-6">
          {from && (
            <FromBar
              detail={list ? detail : undefined}
              from={from}
              order={order}
              aspectName={info?.name ?? ""}
              onClear={clearFrom}
            />
          )}
          <div className="order-first col-span-12 min-w-0 rounded-2xl border border-gray-200 bg-white p-5 sm:p-6 xl:order-none dark:border-gray-800 dark:bg-white/3">
            <h3 className="text-lg font-semibold text-gray-800 dark:text-white/90">
              {t("pickTitle")}
            </h3>
            <p className="mt-1 mb-4 text-sm text-gray-500 dark:text-gray-400">
              {list
                ? t("pickSubtitle", {
                    products: list.analysed_products,
                    min: list.min_opinions,
                  })
                : " "}
            </p>
            <AspectChips
              aspects={list?.aspects ?? null}
              selected={code}
              analysed={list?.analysed_products ?? 0}
              // replace, not push: Back leaves the page instead of stepping through chips
              onSelect={(next) => {
                const nextParams = new URLSearchParams(params);
                nextParams.set("aspect", next);
                setParams(nextParams, { replace: true });
              }}
            />
            {info && (
              <p className="mt-4 text-sm text-gray-500 dark:text-gray-400">
                <span className="font-medium text-gray-800 dark:text-white/90">
                  {info.name}
                </span>
                {` · ${plainDefinition(info.definition)}`}
                {info.verdict && ` · ${t("verdictNote")}`}
              </p>
            )}
          </div>

          <div className="order-first col-span-12 flex flex-col gap-2 sm:flex-row sm:items-center sm:gap-4 xl:order-none">
            <div
              role="group"
              aria-label={t("orderLabel")}
              className="inline-flex shrink-0 gap-0.5 self-start rounded-lg bg-gray-100 p-0.5 dark:bg-gray-900"
            >
              {ORDERS.map((o) => (
                <button
                  key={o}
                  type="button"
                  aria-pressed={order === o}
                  onClick={() => setOrder(o)}
                  className={cn(
                    "h-9 rounded-md px-3 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500",
                    order === o
                      ? "bg-white text-gray-900 shadow-theme-xs dark:bg-gray-800 dark:text-white"
                      : "text-gray-500 hover:text-gray-900 dark:text-gray-400 dark:hover:text-white",
                  )}
                >
                  {t(o === "share" ? "orderShare" : "orderCount")}
                </button>
              ))}
            </div>
            <p className="text-xs text-gray-500 dark:text-gray-400">
              {t(order === "share" ? "orderShareNote" : "orderCountNote", {
                min: detail?.min_opinions ?? 30,
              })}
            </p>
          </div>

          <RankCard
            detail={list ? detail : undefined}
            side="praise"
            order={order}
            focus={from}
            className="col-span-12 xl:col-span-6"
          />
          <RankCard
            detail={list ? detail : undefined}
            side="complaint"
            order={order}
            focus={from}
            className="order-first col-span-12 xl:order-none xl:col-span-6"
          />

          {few.length > 0 && (
            <p className="col-span-12 text-xs text-gray-500 dark:text-gray-400">
              {few.length > FEW_NAMED
                ? t("fewOpinionsCount", {
                    min: detail!.min_opinions,
                    count: few.length,
                  })
                : t("fewOpinions", {
                    min: detail!.min_opinions,
                    list: few
                      .map((r) =>
                        t("fewItem", {
                          name: r.name,
                          count: r.opinions.toLocaleString(),
                        }),
                      )
                      .join(", "),
                  })}
            </p>
          )}
        </div>
      )}
    </>
  );
}
