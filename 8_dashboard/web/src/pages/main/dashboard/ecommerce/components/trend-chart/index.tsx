import { useTheme } from "@/contexts";
import { useTranslations } from "@/i18n";
import { percent, type Summary } from "@/lib/bibi";
import { FONT_FAMILY, usePalette } from "@/lib/palette";
import { cn } from "@/utils";
import type { ApexOptions } from "apexcharts";
import { useEffect, useRef, useState } from "react";
import ReactApexChart from "react-apexcharts";
import { CARD, MUTED_TEXT } from "../tone";

// The month the data ends in is still being collected: its bar is faded and its point hangs off a
// dashed piece of line, so a short month does not read as a drop.

/** fewer opinions than this in a month: no complaint share for it (a gap in the line) */
const MIN_OPINIONS = 20;

export default function TrendChart({ summary }: { summary: Summary }) {
  const p = usePalette();
  const body = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState(320);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = body.current;
    if (!el) return;
    const observer = new ResizeObserver(() => {
      setHeight(Math.max(320, Math.floor(el.clientHeight)));
      setWidth(el.clientWidth);
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const { theme } = useTheme();
  const t = useTranslations("ecommerce.trend");
  const months = summary.months;
  const partial = summary.partial_month
    ? months.indexOf(summary.partial_month)
    : -1;
  const reviews = summary.reviews_by_month;
  const rate = months.map((_, i) => {
    const pos = summary.praise_by_month[i] ?? 0;
    const neg = summary.complaints_by_month[i] ?? 0;
    return pos + neg >= MIN_OPINIONS
      ? Number(((neg / (pos + neg)) * 100).toFixed(1))
      : null;
  });
  const overall = summary.complaint_rate;
  const solid = rate.map((v, i) => (i === partial ? null : v));
  const tail = rate.map((v, i) =>
    partial > 0 && (i === partial || i === partial - 1) ? v : null,
  );
  const maxReviews = Math.max(...reviews);
  const maxAt = reviews.indexOf(maxReviews);
  const maxRate = Math.max(5, ...rate.map((v) => v ?? 0));
  // an axis top with 4 round steps
  const niceTop = (v: number) => {
    const raw = v / 4;
    const pow = 10 ** Math.floor(Math.log10(raw));
    const step =
      [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]
        .map((k) => k * pow)
        .find((k) => k >= raw) ?? raw;
    return step * 4;
  };

  // ticks: every January (with its year) and every 3rd month counting back from the newest (every 6th
  // when that is too tight), except close to a January; the first tick also gets its year
  const last = months.length - 1;
  const isJan = (i: number) => months[i]?.slice(5) === "01";
  const every = width && ((width - 90) / months.length) * 3 < 30 ? 6 : 3;
  const nearJan = (i: number) =>
    Array.from({ length: every >> 1 }, (_, k) => k + 1).some(
      (k) => isJan(i - k) || isJan(i + k),
    );
  const shown = months.map(
    (_, i) =>
      isJan(i) || ((last - i) % every === 0 && (i === last || !nearJan(i))),
  );
  const firstTick = shown.indexOf(true);
  const label = (m: string) => {
    const i = months.indexOf(String(m));
    if (i < 0 || !shown[i]) return "";
    const month = t("month", { m: Number(m.slice(5)) });
    if (i === partial) return [month, t("partial")] as unknown as string;
    return isJan(i) || i === firstTick
      ? ([month, m.slice(0, 4)] as unknown as string)
      : month;
  };
  const partialName = `${t("rate")} (${t("partial")})`;
  const card = theme === "dark" ? "#242321" : "#FFFFFF"; // the card colour, ring around the points

  const options: ApexOptions = {
    chart: {
      fontFamily: FONT_FAMILY,
      type: "line",
      height,
      toolbar: { show: false },
      zoom: { enabled: false },
      animations: { enabled: false },
    },
    colors: [
      ({ dataPointIndex }: { dataPointIndex: number }) =>
        dataPointIndex === partial ? `${p.volume}55` : p.volume,
      p.complaint.fill,
      p.complaint.fill,
    ],
    plotOptions: {
      bar: {
        columnWidth: "60%",
        borderRadius: 2,
        borderRadiusApplication: "end",
        dataLabels: { position: "top" },
      },
    },
    fill: { type: "solid", opacity: [0.7, 1, 1] },
    stroke: { width: [0, 2.5, 2], curve: "straight", dashArray: [0, 0, 4] },
    markers: {
      size: [0, 3, 0],
      strokeColors: card,
      strokeWidth: 1.5,
      hover: { size: 5 },
      discrete:
        partial >= 0 && rate[partial] != null
          ? [
              {
                seriesIndex: 2,
                dataPointIndex: partial,
                size: 3.5,
                fillColor: card,
                strokeColor: p.complaint.fill,
              },
            ]
          : [],
    },
    dataLabels: {
      enabled: true,
      enabledOnSeries: [0],
      formatter: (val: number, o?: { dataPointIndex: number }) =>
        o?.dataPointIndex === maxAt && val != null ? val.toLocaleString() : "",
      // the one label at either end grows inwards, clear of the axis labels
      textAnchor: maxAt === 0 ? "start" : maxAt === last ? "end" : "middle",
      offsetY: -18,
      style: {
        fontSize: "11px",
        fontFamily: FONT_FAMILY,
        fontWeight: 500,
        colors: [p.inkMuted],
      },
      background: { enabled: false },
      dropShadow: { enabled: false },
    },
    legend: { show: false },
    grid: {
      borderColor: p.grid,
      padding: { left: 4, right: 4 },
      xaxis: { lines: { show: false } },
      yaxis: { lines: { show: true } },
    },
    xaxis: {
      categories: months,
      axisBorder: { show: false },
      axisTicks: { show: false },
      tooltip: { enabled: false },
      labels: {
        rotate: 0,
        hideOverlappingLabels: false,
        trim: false,
        formatter: label,
        style: {
          colors: p.inkMuted,
          fontSize: "11px",
          fontFamily: FONT_FAMILY,
        },
      },
    },
    yaxis: [
      {
        seriesName: t("reviews"),
        min: 0,
        max: niceTop(maxReviews * 1.15),
        tickAmount: 4,
        labels: {
          formatter: (v: number) =>
            v == null ? "" : Math.round(v).toLocaleString(),
          style: {
            colors: p.inkMuted,
            fontSize: "11px",
            fontFamily: FONT_FAMILY,
          },
        },
      },
      {
        seriesName: [t("rate"), partialName],
        opposite: true,
        min: 0,
        max: niceTop(maxRate * 1.15),
        tickAmount: 4,
        labels: {
          formatter: (v: number) =>
            v == null ? "" : `${Number.isInteger(v) ? v : v.toFixed(1)}%`,
          style: {
            colors: p.complaint.text,
            fontSize: "11px",
            fontFamily: FONT_FAMILY,
          },
        },
      },
    ],
    annotations: {
      yaxis:
        overall == null
          ? []
          : [
              {
                y: overall * 100,
                yAxisIndex: 1,
                borderColor: p.inkMuted,
                strokeDashArray: 4,
                opacity: 0.6,
              },
            ],
    },
    tooltip: {
      shared: true,
      intersect: false,
      custom: ({ dataPointIndex: i }: { dataPointIndex: number }) => {
        const m = months[i];
        if (!m) return "";
        const head = `${m.slice(0, 4)}.${m.slice(5)}${i === partial ? ` (${t("partial")})` : ""}`;
        const note =
          i === partial && summary.data_until
            ? `<p class="mt-1 text-[10px] text-gray-500 dark:text-gray-400">${t("tooltipPartial", { date: summary.data_until.replaceAll("-", ".") })}</p>`
            : "";
        return `<div class="px-3 py-2 text-xs">
            <p class="mb-1 text-[11px] text-gray-500 dark:text-gray-400">${head}</p>
            <p class="text-gray-800 dark:text-white/90">${t("tooltipReviews", { count: reviews[i].toLocaleString() })}</p>
            <p class="${rate[i] == null ? "text-gray-500 dark:text-gray-400" : "text-red-600 dark:text-red-500"}">${rate[i] == null ? t("fewOpinions") : t("tooltipRate", { rate: `${rate[i]}%` })}</p>
            ${note}
          </div>`;
      },
    },
  };

  const series = [
    { name: t("reviews"), type: "column", data: reviews },
    { name: t("rate"), type: "line", data: solid },
    { name: partialName, type: "line", data: tail },
  ];

  return (
    <div className={cn(CARD, "flex h-full flex-col")}>
      <div>
        <h3 className="text-lg font-semibold text-gray-800 dark:text-white/90">
          {t("title")}
        </h3>
        <p className={cn("mt-1 text-sm", MUTED_TEXT)}>
          {t("subtitle")}
          {overall != null && ` · ${t("average", { rate: percent(overall) })}`}
        </p>
      </div>
      {/* absolutely placed: the chart fills the card's height without feeding back into it */}
      <div
        ref={body}
        className="relative -mx-2 mt-4 min-h-[320px] min-w-0 flex-1 print:min-h-0"
      >
        <div className="absolute inset-0 print:static print:[zoom:0.75]">
          <ReactApexChart
            options={options}
            series={series}
            type="line"
            height={height}
          />
        </div>
      </div>
    </div>
  );
}
