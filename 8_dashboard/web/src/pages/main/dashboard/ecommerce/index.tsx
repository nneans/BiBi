import { onMisread } from "@/components/bibi/report-misread";
import { PageMeta } from "@/components/shared/page-meta";
import { useTheme } from "@/contexts";
import { cn } from "@/utils";
import { useTranslations } from "@/i18n";
import {
  dotMonth,
  useInsights,
  useSelectedProduct,
  useSummary,
} from "@/lib/bibi";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useLocation, useSearchParams } from "react-router";
import AspectComplaints from "./components/aspect-complaints";
import InsightsCard from "./components/insights-card";
import RecentOrders from "./components/recent-orders";
import SummaryCard from "./components/summary-card";
import CardSkeleton from "./components/card-skeleton";

// separate chunks (ApexCharts, force-graph, d3-cloud): the list on top does not wait for them
const TrendChart = lazy(() => import("./components/trend-chart"));
const DemographicCard = lazy(() => import("./components/demographic-card"));
const KeywordCloud = lazy(() => import("./components/keyword-cloud"));

export default function EcommercePage() {
  const t = useTranslations("bibi");
  const tSummary = useTranslations("ecommerce.summary");
  const { products, id } = useSelectedProduct();
  // After a "잘못 분류" report the summary is fetched again, but only after 5 s or a click outside the
  // list: until then the reported row stays (with 되돌리기) and a second click cannot hit the next row.
  const [liveVersion, setLiveVersion] = useState(0);
  useEffect(
    () =>
      onMisread((e) => {
        if (e.settled !== false) setLiveVersion((v) => v + 1);
      }, id),
    [id],
  );
  const [version, setVersion] = useState(liveVersion);
  useEffect(() => {
    if (liveVersion === version) return;
    const settle = () => setVersion(liveVersion);
    const timer = setTimeout(settle, 5000);
    const onDown = (e: PointerEvent) => {
      if (!(e.target as Element | null)?.closest?.("[data-top-complaints]"))
        settle();
    };
    document.addEventListener("pointerdown", onDown);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("pointerdown", onDown);
    };
  }, [liveVersion, version]);
  const fresh = useSummary(id, version);
  // while the next product loads, the previous one stays (dimmed): remounting the charts costs a stall
  const [last, setLast] = useState(fresh);
  if (fresh !== undefined && fresh !== last) setLast(fresh);
  const loading = fresh === undefined && !!last && last.product_id !== id;
  const summary = fresh ?? (id ? last : undefined);
  const detail = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const map = useRef<HTMLDivElement>(null);
  const product = products?.find((p) => p.product_id === id);
  const rank = products && product ? products.indexOf(product) + 1 : null;

  // 인쇄: a dark screen is switched to light for the print and back afterwards
  const { theme, themeMode, setThemeMode } = useTheme();
  const [printing, setPrinting] = useState<null | typeof themeMode>(null);
  const printPage = () => {
    if (theme === "dark") setPrinting(themeMode);
    else window.print();
  };
  useEffect(() => {
    if (printing === null) return;
    if (theme === "dark") {
      setThemeMode("light");
      return;
    }
    const timer = setTimeout(() => {
      window.print(); // blocks until the dialog closes
      setThemeMode(printing);
      setPrinting(null);
    }, 400); // let the charts redraw in light colours
    return () => clearTimeout(timer);
  }, [printing, theme, setThemeMode]);

  // Every way of picking a product ends in a navigation to ?product=: scroll to the detail (or to the
  // aspect card with &aspect=) once the cards above have their final height, so the target does not move.
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const wanted = params.get("product");
  // an unknown ?product= shows the first product: the address then says so too
  useEffect(() => {
    if (products && wanted && !products.some((p) => p.product_id === wanted))
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.delete("product");
          next.delete("aspect");
          return next;
        },
        { replace: true },
      );
  }, [products, wanted, setParams]);
  const aspect = params.get("aspect");
  const insights = useInsights();
  const pending = useRef<string | null>(null);
  useEffect(() => {
    pending.current = wanted ? location.key : null;
  }, [location.key, wanted]);
  const aboveReady = !!products && insights !== undefined;
  const aspectReady = !aspect || summary?.product_id === wanted;
  useEffect(() => {
    if (!pending.current || !aboveReady || !aspectReady) return;
    pending.current = null;
    requestAnimationFrame(() => {
      const target =
        (aspect && document.getElementById("aspect-complaints")) ||
        detail.current;
      target?.scrollIntoView({ behavior: "smooth", block: "start" });
      heading.current?.focus({ preventScroll: true });
    });
  }, [location.key, aboveReady, aspectReady, aspect]);

  return (
    <>
      <SkipLinks
        toDetail={() => {
          detail.current?.scrollIntoView({
            behavior: "smooth",
            block: "start",
          });
          heading.current?.focus({ preventScroll: true });
        }}
      />
      <PageMeta
        title={summary ? `${summary.name} | 비비수산 대시보드` : "비비수산 대시보드"}
        description="리뷰 많은 상품 30개와 상품별 리뷰 분석: 불만 비율, 불만 리뷰 지도, 리뷰 키워드"
      />

      <div className="print:hidden">
        <InsightsCard />
        <RecentOrders />
      </div>

      {/* min-h-screen: while the next product loads the page must stay long enough to scroll to it */}
      <div
        ref={detail}
        id="product-detail"
        className="min-h-screen scroll-mt-24 pt-8 print:min-h-0 print:pt-0"
      >
        {product && (
          <div className="mb-5 flex flex-wrap items-end justify-between gap-3 border-b border-gray-200 pb-4 dark:border-gray-800">
            <div className="flex min-w-0 items-start gap-4">
              {product.image && (
                <img
                  src={product.image}
                  alt=""
                  className="h-20 w-20 shrink-0 rounded-xl border border-gray-200 object-cover sm:h-24 sm:w-24 dark:border-gray-800"
                />
              )}
              <div className="min-w-0">
                {rank && (
                  <p className="text-xs font-medium text-brand-500 dark:text-brand-400">
                    {tSummary("rankLabel", { rank })}
                  </p>
                )}
                <h2
                  ref={heading}
                  tabIndex={-1}
                  className="mt-1 scroll-mt-24 rounded-sm text-2xl font-semibold tracking-tight text-gray-800 outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 lg:text-[28px] lg:leading-9 dark:text-white/90"
                >
                  {product.name}
                </h2>
                <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
                  {[
                    product.category !== "-" ? product.category : null,
                    t("reviews", { count: product.reviews.toLocaleString() }),
                    summary
                      ? t("period", {
                          from: dotMonth(summary.period[0]),
                          to: dotMonth(summary.period[1]),
                        })
                      : null,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
                {product.store_name && product.store_name !== product.name && (
                  <p
                    className="mt-0.5 line-clamp-1 text-xs text-gray-500 dark:text-gray-400"
                    title={product.store_name}
                  >
                    {tSummary("storeName", { name: product.store_name })}
                  </p>
                )}
                <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm print:hidden">
                  {product.homepage && (
                    <a
                      href={product.homepage.url}
                      target="_blank"
                      rel="noreferrer"
                      title={product.homepage.name}
                      className="font-medium text-brand-600 hover:underline dark:text-brand-400"
                    >
                      {tSummary(
                        product.homepage.same_item
                          ? "homepage"
                          : "homepageSimilar",
                      )}
                      {product.homepage.price != null &&
                        ` · ${product.homepage.price.toLocaleString()}원`}{" "}
                      ↗
                    </a>
                  )}
                  <a
                    href={`https://smartstore.naver.com/main/products/${product.product_id}`}
                    target="_blank"
                    rel="noreferrer"
                    className="font-medium text-brand-600 hover:underline dark:text-brand-400"
                  >
                    {tSummary("smartstore")} ↗
                  </a>
                </p>
                {summary?.data_until && (
                  <p className="mt-1 hidden text-xs text-gray-500 print:block">
                    {tSummary("printed", {
                      today: new Date()
                        .toLocaleDateString("sv")
                        .replaceAll("-", "."),
                      until: summary.data_until.replaceAll("-", "."),
                    })}
                  </p>
                )}
              </div>
            </div>
            <div className="flex items-center gap-4 print:hidden">
              <button
                type="button"
                onClick={printPage}
                className="min-h-9 rounded-lg border border-gray-200 px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50 focus-visible:outline-2 focus-visible:outline-brand-500 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-white/5"
              >
                {tSummary("print")}
              </button>
              <button
                type="button"
                onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}
                className="inline-flex min-h-9 items-center px-2 text-sm text-gray-500 hover:text-brand-500 dark:text-gray-400"
              >
                ↑ {t("backToList")}
              </button>
            </div>
          </div>
        )}

        {summary === undefined ? (
          <p className="text-sm text-gray-500 dark:text-gray-400">
            {id ? t("loading") : t("pickProduct")}
          </p>
        ) : !summary ? (
          <p className="rounded-2xl border border-gray-200 bg-white p-6 text-sm text-gray-500 dark:border-gray-800 dark:bg-white/3 dark:text-gray-400">
            {t("noAnalysis")}
          </p>
        ) : (
          <div className="relative" aria-busy={loading}>
            {loading && (
              <p className="absolute top-4 right-4 z-10 rounded-full border border-gray-200 bg-white px-3 py-1 text-xs text-gray-600 shadow-theme-xs dark:border-gray-700 dark:bg-gray-800 dark:text-gray-300 print:hidden">
                {t("loading")}
              </p>
            )}
            <div
              className={cn(
                "grid grid-cols-12 gap-4 transition-opacity md:gap-6 print:gap-4",
                loading && "pointer-events-none opacity-60",
              )}
            >
              <div className="col-span-12 break-inside-avoid xl:col-span-7 print:col-span-7">
                <SummaryCard
                  summary={summary}
                  onComplaint={(text, group) => {
                    map.current?.scrollIntoView({
                      behavior: "smooth",
                      block: "start",
                    });
                    window.dispatchEvent(
                      new CustomEvent("bibi:focus-complaint", {
                        detail: { productId: summary.product_id, text, group },
                      }),
                    );
                  }}
                />
              </div>

              <div className="col-span-12 break-inside-avoid xl:col-span-5 print:col-span-5">
                <Suspense
                  fallback={<CardSkeleton className="h-full min-h-[445px]" />}
                >
                  <TrendChart summary={summary} />
                </Suspense>
              </div>

              {/* not break-inside-avoid: it may run over a page break, so no half-empty page before it */}
              <div className="col-span-12">
                <AspectComplaints summary={summary} highlight={aspect} />
              </div>

              <div
                ref={map}
                id="complaint-map"
                className="col-span-12 scroll-mt-24 break-inside-avoid"
              >
                <Suspense
                  fallback={
                    <CardSkeleton className="min-h-[1100px] lg:min-h-[722px]" />
                  }
                >
                  <DemographicCard summary={summary} />
                </Suspense>
              </div>

              <div className="col-span-12 print:hidden">
                <Suspense
                  fallback={
                    <CardSkeleton className="min-h-[889px] lg:min-h-[534px]" />
                  }
                >
                  <KeywordCloud productId={summary.product_id} />
                </Suspense>
              </div>
            </div>
          </div>
        )}
      </div>
    </>
  );
}

// Skip links, put at the start of <body> so they come before the page frame in the tab order.
function SkipLinks({ toDetail }: { toDetail: () => void }) {
  const t = useTranslations("ecommerce.summary");
  const [host] = useState(() => document.createElement("div"));
  useEffect(() => {
    document.body.prepend(host);
    return () => host.remove();
  }, [host]);
  const link =
    "sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-[100] focus:rounded-lg focus:bg-white focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-gray-900 focus:shadow-theme-lg focus:outline-2 focus:outline-brand-500 dark:focus:bg-gray-800 dark:focus:text-white";
  return createPortal(
    <nav aria-label={t("skipNav")} className="print:hidden">
      <a
        href="#product-list"
        className={link}
        onClick={(e) => {
          e.preventDefault();
          const row = document.querySelector<HTMLElement>(
            '#product-list [data-tile][tabindex="0"]',
          );
          document
            .getElementById("product-list")
            ?.scrollIntoView({ behavior: "smooth", block: "start" });
          row?.focus({ preventScroll: true });
        }}
      >
        {t("skipList")}
      </a>
      <a
        href="#product-detail"
        className={link}
        onClick={(e) => {
          e.preventDefault();
          toDetail();
        }}
      >
        {t("skipDetail")}
      </a>
      <a
        href="#complaint-map"
        className={link}
        onClick={(e) => {
          e.preventDefault();
          const map = document.getElementById("complaint-map");
          map?.scrollIntoView({ behavior: "smooth", block: "start" });
          map
            ?.querySelector<HTMLElement>("input, button")
            ?.focus({ preventScroll: true });
        }}
      >
        {t("skipMap")}
      </a>
    </nav>,
    host,
  );
}
