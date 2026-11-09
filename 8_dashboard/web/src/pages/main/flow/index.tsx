// 분석 과정: a review typed here runs through the real models (② Kiwi, ③ shared LoRA, ④ KURE, ⑥ the product's
// BERTopic groups) and is shown travelling through the framework figure (BiBi_Framework.pdf), stage by stage.
// Nothing is saved. The models load on the server when this page first asks (about a minute, once).
import { PageBreadcrumb } from "@/components/shared/page-breadcrumb";
import { PageMeta } from "@/components/shared/page-meta";
import { Button } from "@/components/ui/button";
import { useTranslations } from "@/i18n";
import { useProducts } from "@/lib/bibi";
import { usePalette } from "@/lib/palette";
import { cn } from "@/utils";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { READONLY } from "@/lib/readonly";
import Framework, { plan, stageAt, useTimeline } from "./framework";
import {
  fetchTraceStatus,
  runTrace,
  sentimentTone,
  type Trace,
  type TraceOpinion,
  type TraceStatus,
  type TraceUnit,
} from "./types";

const CARD =
  "rounded-2xl border border-gray-200 bg-white p-5 sm:p-6 dark:border-gray-800 dark:bg-white/3";
const MUTED = "text-gray-500 dark:text-gray-400";
const MAX_LENGTH = 500;
const SPEEDS = [0.5, 1, 1.5];
const STAGES = ["①", "②", "③", "④", "⑤", "⑥"];

function Bar({ value, color }: { value: number; color: string }) {
  return (
    <span className="block h-1.5 w-full overflow-hidden rounded-full bg-gray-100 dark:bg-gray-800">
      <span
        className="block h-full rounded-full"
        style={{
          width: `${Math.max(value * 100, 1)}%`,
          backgroundColor: color,
        }}
      />
    </span>
  );
}

function Opinion({ o }: { o: TraceOpinion }) {
  const t = useTranslations("flow");
  const p = usePalette();
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-baseline justify-between gap-2 text-sm">
        <span className="font-medium text-gray-800 dark:text-white/90">
          {o.name}{" "}
          <span style={{ color: sentimentTone(p, o.sentiment) }}>
            {t(`sentiment.${o.sentiment}`)}
          </span>
        </span>
        <span className={cn("text-xs tabular-nums", MUTED)}>
          {t("scores", {
            aspect: o.aspect_score.toFixed(2),
            sentiment: o.sentiment_score.toFixed(2),
          })}
        </span>
      </div>
      <div className="grid grid-cols-5 gap-1">
        {Object.entries(o.sentiment_scores).map(([k, v]) => (
          <div key={k} className="flex flex-col gap-0.5">
            <Bar
              value={v}
              color={
                k === o.sentiment
                  ? sentimentTone(p, k as TraceOpinion["sentiment"])
                  : p.volume
              }
            />
            <span className={cn("text-[10.5px] leading-tight", MUTED)}>
              {t(`sentiment.${k}`)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

function UnitCard({
  u,
  i,
  threshold,
}: {
  u: TraceUnit;
  i: number;
  threshold: number;
}) {
  const t = useTranslations("flow");
  const p = usePalette();
  const grouped = u.opinions.filter((o) => o.group);
  return (
    <div className={cn(CARD, "flex flex-col gap-4")}>
      <p className="text-base font-semibold text-gray-800 dark:text-white/90">
        <span className="me-2 inline-flex size-6 items-center justify-center rounded-full bg-brand-500 text-xs text-white">
          {i + 1}
        </span>
        {u.text}
      </p>
      <div className="grid gap-5 lg:grid-cols-3">
        <section className="flex flex-col gap-3">
          <h4 className="text-xs font-semibold text-brand-600 dark:text-brand-400">
            {t("detail3")}
          </h4>
          {u.opinions.length ? (
            u.opinions.map((o) => <Opinion key={o.aspect} o={o} />)
          ) : (
            <div className="flex flex-col gap-2">
              <p className="text-sm text-gray-700 dark:text-gray-300">
                {t("unassigned", { threshold: threshold.toFixed(1) })}
              </p>
              {u.top_aspects.map((a) => (
                <div key={a.aspect} className="flex items-center gap-2 text-xs">
                  <span className="w-28 shrink-0 truncate text-gray-700 dark:text-gray-300">
                    {a.name}
                  </span>
                  <Bar value={a.score} color={p.volume} />
                  <span
                    className={cn("w-10 shrink-0 text-end tabular-nums", MUTED)}
                  >
                    {a.score.toFixed(2)}
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>
        <section className="flex flex-col gap-3">
          <h4 className="text-xs font-semibold text-brand-600 dark:text-brand-400">
            {t("detail4")}
          </h4>
          <div className="flex flex-wrap gap-0.5">
            {u.vector.map((v, k) => (
              <span
                key={k}
                title={v.toFixed(3)}
                className="h-5 w-4 rounded-sm"
                style={{
                  backgroundColor: v >= 0 ? p.brand : p.complaint.fill,
                  opacity: 0.15 + Math.min(0.85, Math.abs(v) * 14),
                }}
              />
            ))}
          </div>
          <p className={cn("text-xs", MUTED)}>
            {t("vectorNote", {
              dims: u.dims.toLocaleString(),
              shown: u.vector.length,
            })}
          </p>
        </section>
        <section className="flex flex-col gap-3">
          <h4 className="text-xs font-semibold text-brand-600 dark:text-brand-400">
            {t("detail6")}
          </h4>
          {grouped.length ? (
            grouped.map((o) => (
              <div key={o.aspect} className="flex flex-col gap-1.5 text-sm">
                <span className="text-gray-800 dark:text-white/90">
                  {t("groupOf", {
                    aspect: o.name,
                    sentiment: t(`sentiment.${o.sentiment}`),
                    count: o.group!.groups,
                  })}
                </span>
                <div className="flex flex-wrap gap-1">
                  {o.group!.keywords.map((k) => (
                    <span
                      key={k}
                      className="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-700 dark:bg-white/5 dark:text-gray-300"
                    >
                      {k}
                    </span>
                  ))}
                </div>
                <ul className="flex flex-col gap-0.5 text-gray-600 dark:text-gray-300">
                  {o.group!.representative.map((r) => (
                    <li key={r} className="truncate">{`“${r}”`}</li>
                  ))}
                </ul>
                <span className={cn("text-xs tabular-nums", MUTED)}>
                  {t("similarity", {
                    sim: o.group!.similarity.toFixed(2),
                    next: o.group!.others[0]?.toFixed(2) ?? "–",
                    voices: o.group!.voices.toLocaleString(),
                  })}
                </span>
              </div>
            ))
          ) : (
            <p className="text-sm text-gray-700 dark:text-gray-300">
              {t(`noGroup.${u.opinions[0]?.no_group ?? "unassigned"}`)}
            </p>
          )}
        </section>
      </div>
    </div>
  );
}

/** One line on what the current stage does, with this review's own numbers. */
function Narration({
  trace,
  stage,
  t: time,
}: {
  trace: Trace | null;
  stage: number;
  t: number;
}) {
  const t = useTranslations("flow");
  if (!trace || stage < 0)
    return (
      <p className={cn("px-5 py-4 text-sm", MUTED)}>{t("narrationIdle")}</p>
    );
  const pl = plan(trace.units.length);
  const each = [0, 0.7, pl.each3, pl.each4, pl.each5, pl.each6][stage];
  const i = Math.min(
    trace.units.length - 1,
    Math.max(0, Math.floor((time - pl.starts[stage]) / Math.max(each, 0.001))),
  );
  const u = trace.units[i];
  const o = u?.opinions[0];
  const g = u?.opinions.find((x) => x.group);
  const detail =
    stage === 2 && u
      ? o
        ? t("detailStage3", {
            i: i + 1,
            text: u.text,
            aspect: o.name,
            as: o.aspect_score.toFixed(2),
            sentiment: t(`sentiment.${o.sentiment}`),
            ss: o.sentiment_score.toFixed(2),
          })
        : t("detailStage3None", {
            i: i + 1,
            text: u.text,
            top: u.top_aspects[0]?.name ?? "",
            score: u.top_aspects[0]?.score.toFixed(2) ?? "",
          })
      : stage === 3 && u?.position
        ? t("detailStage4", {
            i: i + 1,
            near: u.position.near
              .slice(0, 2)
              .map((x) => `“${x.replace(/^[\s,.·~]+/, "")}”`)
              .join(", "),
          })
        : stage === 5 && g?.group
          ? t("detailStage6", {
              i: i + 1,
              group: g.group.representative[0] ?? "",
              aspect: g.name,
              sentiment: t(`sentiment.${g.sentiment}`),
              sim: g.group.similarity.toFixed(2),
              count: g.group.groups,
            })
          : null;
  return (
    <div className="flex flex-col gap-1 px-5 py-4" aria-live="polite">
      <p className="text-base font-semibold text-gray-800 dark:text-white/90">
        {t(`stage.${stage}`, {
          n: trace.units.length,
          points: trace.map?.points.length ?? 0,
          product: trace.product?.name ?? "",
        })}
      </p>
      <p className={cn("min-h-5 text-sm", MUTED)}>{detail}</p>
    </div>
  );
}

export default function FlowPage() {
  const t = useTranslations("flow");
  const products = useProducts();
  const analysed = (products ?? []).filter((p) => p.analyzed);
  const [params] = useSearchParams();
  const [text, setText] = useState("");
  const [productId, setProductId] = useState<string | null>(null);
  const [status, setStatus] = useState<TraceStatus | null>(null);
  const [waited, setWaited] = useState(0);
  const [trace, setTrace] = useState<Trace | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [speed, setSpeed] = useState(1);

  // each example comes with its product (review_trace.EXAMPLES); a typed review keeps the last one used
  const examples = status?.examples ?? [];
  // the product: the last example's, else ?product= if analysed, else the first example's, else the largest
  const chosen =
    productId ??
    [params.get("product"), examples[0]?.product, analysed[0]?.product_id].find(
      (id) => id && analysed.some((p) => p.product_id === id),
    ) ??
    null;

  // poll the model status until ready (the first call starts loading)
  useEffect(() => {
    let alive = true;
    let timer = 0;
    const started = Date.now();
    const poll = async () => {
      const s = await fetchTraceStatus().catch(() => null);
      if (!alive) return;
      setStatus(s);
      setWaited(Math.round((Date.now() - started) / 1000));
      if (!s || s.status === "loading") timer = window.setTimeout(poll, 1500);
    };
    void poll();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, []);

  const run = async (input = text, pid = chosen) => {
    if (!input.trim() || status?.status !== "ready") return;
    setBusy(true);
    setError(null);
    try {
      setTrace(await runTrace(input.trim(), pid));
    } catch {
      setError(t("error"));
    } finally {
      setBusy(false);
    }
  };

  // first run on its own once the models are ready, so the page opens with something moving
  const ready = status?.status === "ready";
  const [autoRan, setAutoRan] = useState(false);
  useEffect(() => {
    if (ready && products && !autoRan) {
      setAutoRan(true);
      const first = examples[0];
      if (first) {
        setText(first.text);
        setProductId(first.product);
        void run(first.text, first.product);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, products, autoRan]);

  const n = trace?.units.length ?? 0;
  const pl = plan(n);
  const tl = useTimeline(trace, pl.end, speed);
  const stage = trace && n ? stageAt(tl.t, pl.starts) : -1;

  const overlay =
    status?.status === "failed"
      ? t("failed")
      : !ready
        ? t("loading", { seconds: waited })
        : trace && n === 0
          ? t("noUnits")
          : null;

  return (
    <>
      <PageMeta
        title={`${t("title")} | 비비수산 대시보드`}
        description={t("description")}
      />
      <PageBreadcrumb pageTitle={t("title")} />

      <div className="grid grid-cols-12 gap-4 md:gap-6">
        <form
          className={cn(CARD, "col-span-12 flex flex-col gap-4")}
          onSubmit={(e) => {
            e.preventDefault();
            void run();
          }}
        >
          <div>
            <h3 className="text-lg font-semibold text-gray-800 dark:text-white/90">
              {t("inputTitle")}
            </h3>
            <p className={cn("mt-1 text-sm", MUTED)}>{t("inputSubtitle")}</p>
          </div>
          {READONLY ? (
            <p className="rounded-lg bg-gray-50 px-4 py-3 text-base text-gray-800 dark:bg-white/5 dark:text-white/90">
              {text || "…"}
            </p>
          ) : (
            <textarea
              value={text}
              maxLength={MAX_LENGTH}
              rows={2}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (
                  e.key === "Enter" &&
                  !e.shiftKey &&
                  !e.nativeEvent.isComposing
                ) {
                  e.preventDefault();
                  void run();
                }
              }}
              aria-label={t("inputTitle")}
              className="w-full resize-y rounded-lg border border-gray-300 bg-transparent px-4 py-3 text-base text-gray-800 shadow-theme-xs placeholder:text-gray-400 focus:border-brand-300 focus:ring-3 focus:ring-brand-500/10 focus:outline-hidden dark:border-gray-700 dark:text-white/90 dark:focus:border-brand-800"
              placeholder={t("placeholder")}
            />
          )}
          <div className="flex flex-wrap items-center gap-2">
            <span className={cn("text-xs", MUTED)}>{t("examples")}</span>
            {examples.map((ex) => (
              <button
                key={ex.text}
                type="button"
                onClick={() => {
                  setText(ex.text);
                  const pid = analysed.some((p) => p.product_id === ex.product)
                    ? ex.product
                    : chosen;
                  setProductId(pid);
                  void run(ex.text, pid);
                }}
                className="max-w-full truncate rounded-full border border-gray-200 px-3 py-1 text-xs text-gray-700 hover:bg-gray-50 dark:border-gray-800 dark:text-gray-300 dark:hover:bg-white/5"
              >
                {ex.text}
              </button>
            ))}
          </div>
          <div className="flex items-center justify-end gap-3">
            <div className="flex items-center gap-3">
              {error && <span className="text-sm text-red-600">{error}</span>}
              {READONLY ? (
                <span className={cn("text-xs", MUTED)}>
                  {t("readonlyNote")}
                </span>
              ) : (
                <Button type="submit" disabled={!ready || busy || !text.trim()}>
                  {busy ? t("running") : t("run")}
                </Button>
              )}
            </div>
          </div>
        </form>

        <div className={cn(CARD, "col-span-12 overflow-hidden p-0!")}>
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-gray-100 px-5 py-3 dark:border-gray-800">
            <div className="flex flex-wrap items-center gap-1.5">
              <Button
                size="sm"
                onClick={tl.playing ? tl.pause : tl.play}
                disabled={!trace || !n}
                className="min-w-20"
              >
                {tl.playing ? t("pause") : tl.done ? t("replay") : t("play")}
              </Button>
              <div role="group" aria-label={t("stages")} className="flex gap-1">
                {STAGES.map((label, k) => (
                  <button
                    key={label}
                    type="button"
                    disabled={!trace || !n}
                    aria-current={stage === k ? "step" : undefined}
                    onClick={() => tl.seek(pl.starts[k] + 0.01)}
                    title={t(`stageName.${k}`)}
                    className={cn(
                      "size-8 rounded-full text-sm font-semibold transition-colors disabled:opacity-40",
                      stage === k
                        ? "bg-brand-500 text-white"
                        : stage > k
                          ? "bg-brand-50 text-brand-600 dark:bg-brand-500/15 dark:text-brand-400"
                          : "bg-gray-100 text-gray-500 hover:bg-gray-200 dark:bg-white/5 dark:text-gray-400",
                    )}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex items-center gap-2">
              {trace && (
                <span
                  className={cn("hidden text-xs tabular-nums lg:inline", MUTED)}
                >
                  {t("timings", trace.ms)}
                </span>
              )}
              <div
                role="group"
                aria-label={t("speed")}
                className="inline-flex gap-0.5 rounded-lg bg-gray-100 p-0.5 dark:bg-gray-900"
              >
                {SPEEDS.map((sp) => (
                  <button
                    key={sp}
                    type="button"
                    aria-pressed={speed === sp}
                    onClick={() => setSpeed(sp)}
                    className={cn(
                      "h-7 rounded-md px-2 text-xs font-medium tabular-nums",
                      speed === sp
                        ? "bg-white text-gray-900 shadow-theme-xs dark:bg-gray-800 dark:text-white"
                        : "text-gray-500 hover:text-gray-900 dark:text-gray-400 dark:hover:text-white",
                    )}
                  >
                    {sp}×
                  </button>
                ))}
              </div>
            </div>
          </div>
          <div className="h-1 bg-gray-100 dark:bg-gray-800">
            <div
              className="h-full bg-brand-500"
              style={{ width: `${(trace && n ? tl.t / pl.end : 0) * 100}%` }}
            />
          </div>
          <Narration trace={trace} stage={stage} t={tl.t} />
          <div className="overflow-x-auto px-3 pb-4 sm:px-5">
            <Framework trace={trace} t={tl.t} overlay={overlay} />
          </div>
        </div>

        {trace &&
          trace.units.map((u, i) => (
            <div key={`${u.start}-${u.text}`} className="col-span-12">
              <UnitCard u={u} i={i} threshold={trace.threshold} />
            </div>
          ))}
      </div>
    </>
  );
}
