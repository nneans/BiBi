// 리뷰 추가: the server first previews what a store CSV would add; on 반영 it adds it and refreshes the
// analysis in the background, polled here while it runs.
import { PageBreadcrumb } from "@/components/shared/page-breadcrumb";
import { PageMeta } from "@/components/shared/page-meta";
import { useTranslations } from "@/i18n";
import {
  applyUpload,
  dropUpload,
  fetchHistory,
  fetchJob,
  retryUpload,
  uploadCsv,
  type Delivery,
  type Job,
  type Preview,
  type StepState,
} from "@/lib/uploads";
import { cn } from "@/utils";
import { useCallback, useEffect, useRef, useState } from "react";

const CARD =
  "rounded-2xl border border-gray-200 bg-white p-5 sm:p-6 dark:border-gray-800 dark:bg-white/3";
const MUTED = "text-gray-500 dark:text-gray-400";
const n = (v: number) => v.toLocaleString();
const dot = (d: string | null | undefined) => (d ?? "").replaceAll("-", ".");
const clock = (iso: string | null) =>
  iso ? iso.slice(5, 16).replace("T", " ").replace("-", ".") : "";

export default function UploadPage() {
  const t = useTranslations("upload");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [history, setHistory] = useState<Delivery[]>([]);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const refresh = useCallback(async () => {
    const [j, h] = await Promise.all([fetchJob(), fetchHistory()]);
    setJob(j);
    setHistory(h);
  }, []);
  useEffect(() => {
    refresh().catch(() => {});
  }, [refresh]);
  // while a job runs: ask every 3 s; the history is read again when it ends
  const running = job?.state === "running";
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => {
      fetchJob()
        .then((j) => {
          setJob(j);
          if (j?.state !== "running") fetchHistory().then(setHistory);
        })
        .catch(() => {});
    }, 3000);
    return () => clearInterval(timer);
  }, [running]);

  const send = async (file: File | undefined) => {
    if (!file) return;
    setError(null);
    if (preview?.ok) dropUpload(preview.upload_id).catch(() => {});
    setPreview(null);
    if (!file.name.toLowerCase().endsWith(".csv")) {
      setError(t("notCsv"));
      return;
    }
    setBusy(true);
    try {
      setPreview(await uploadCsv(file));
    } catch (e) {
      setError(String((e as Error).message));
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  };
  const apply = async () => {
    if (!preview?.ok) return;
    setBusy(true);
    try {
      setJob(await applyUpload(preview.upload_id));
      setPreview(null);
    } catch (e) {
      setError(String((e as Error).message));
    } finally {
      setBusy(false);
    }
  };
  const retry = async () => {
    setBusy(true);
    setError(null);
    try {
      setJob(await retryUpload());
    } catch (e) {
      setError(String((e as Error).message));
    } finally {
      setBusy(false);
    }
  };
  const cancel = () => {
    if (preview?.ok) dropUpload(preview.upload_id).catch(() => {});
    setPreview(null);
  };

  return (
    <>
      <PageMeta
        title={`${t("title")} | 비비수산 대시보드`}
        description={t("intro")}
      />
      <PageBreadcrumb pageTitle={t("title")} />

      <div className="grid gap-6 xl:grid-cols-[3fr_2fr]">
        <div className="space-y-6">
          <section className={CARD}>
            <h3 className="text-lg font-semibold text-gray-800 dark:text-white/90">
              {t("pickTitle")}
            </h3>
            <p className={cn("mt-1 text-sm leading-6", MUTED)}>{t("intro")}</p>
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragging(false);
                if (!busy) send(e.dataTransfer.files[0]);
              }}
              className={cn(
                "mt-4 flex flex-col items-center justify-center gap-3 rounded-xl border-2 border-dashed px-4 py-10 text-center transition-colors",
                dragging
                  ? "border-brand-500 bg-brand-50 dark:bg-brand-500/10"
                  : "border-gray-300 dark:border-gray-700",
              )}
            >
              {busy && !preview ? (
                <p className="text-sm font-medium text-gray-700 dark:text-gray-300">
                  {t("checking")}
                </p>
              ) : (
                <>
                  <p className="text-sm text-gray-700 dark:text-gray-300">
                    {t("drop")}
                  </p>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => input.current?.click()}
                    className="min-h-10 rounded-lg bg-brand-500 px-4 text-sm font-medium text-white hover:bg-brand-600 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 disabled:opacity-50"
                  >
                    {t("choose")}
                  </button>
                </>
              )}
              <input
                ref={input}
                type="file"
                accept=".csv,text/csv"
                className="hidden"
                onChange={(e) => send(e.target.files?.[0])}
              />
            </div>
            {error && (
              <p
                role="alert"
                className="mt-3 text-sm text-red-600 dark:text-red-500"
              >
                {error}
              </p>
            )}
          </section>

          {preview && (
            <PreviewCard
              preview={preview}
              busy={busy}
              blocked={running}
              onApply={apply}
              onCancel={cancel}
            />
          )}

          {job && <JobCard job={job} busy={busy} onRetry={retry} />}
        </div>

        <section className={cn(CARD, "self-start")}>
          <h3 className="text-lg font-semibold text-gray-800 dark:text-white/90">
            {t("historyTitle")}
          </h3>
          <ul className="mt-3 divide-y divide-gray-100 dark:divide-gray-800">
            {history.map((d) => (
              <li key={d.file} className="py-3 text-sm">
                <p className="font-medium break-all text-gray-800 dark:text-white/90">
                  {d.file}
                </p>
                <p className={cn("mt-0.5 text-xs", MUTED)}>
                  {t("historyLine", {
                    added: dot(d.added),
                    from: dot(d.reviews_from),
                    to: dot(d.reviews_to),
                  })}
                </p>
                <p className="mt-1 text-xs text-gray-700 tabular-nums dark:text-gray-300">
                  {t("historyCounts", {
                    rows: n(d.rows),
                    new: n(d.new),
                    updated: n(d.updated),
                    unchanged: n(d.unchanged),
                  })}
                </p>
              </li>
            ))}
            {history.length === 0 && (
              <li className={cn("py-3 text-sm", MUTED)}>{t("historyNone")}</li>
            )}
          </ul>
        </section>
      </div>
    </>
  );
}

function Stat({
  label,
  value,
  strong,
}: {
  label: string;
  value: number;
  strong?: boolean;
}) {
  return (
    <div className="rounded-xl bg-gray-50 px-4 py-3 dark:bg-white/5">
      <p className={cn("text-xs", MUTED)}>{label}</p>
      <p
        className={cn(
          "mt-1 text-2xl font-semibold tabular-nums",
          strong
            ? "text-brand-600 dark:text-brand-400"
            : "text-gray-800 dark:text-white/90",
        )}
      >
        {n(value)}
      </p>
    </div>
  );
}

function PreviewCard({
  preview,
  busy,
  blocked,
  onApply,
  onCancel,
}: {
  preview: Preview;
  busy: boolean;
  blocked: boolean;
  onApply: () => void;
  onCancel: () => void;
}) {
  const t = useTranslations("upload");
  if (!preview.ok)
    return (
      <section
        role="alert"
        className={cn(CARD, "border-red-200 dark:border-red-500/30")}
      >
        <h3 className="text-base font-semibold text-red-600 dark:text-red-500">
          {preview.error === "already_added"
            ? t("alreadyAdded", { added: dot(preview.added.slice(0, 10)) })
            : t("badFormat")}
        </h3>
        <p className={cn("mt-1 text-sm", MUTED)}>
          {preview.error === "already_added"
            ? preview.file
            : t("badFormatHint", { detail: preview.detail })}
        </p>
      </section>
    );
  const nothing = preview.new + preview.updated === 0;
  const products = preview.top_products_changed;
  return (
    <section className={CARD}>
      <h3 className="text-lg font-semibold text-gray-800 dark:text-white/90">
        {t("previewTitle")}
      </h3>
      <p className={cn("mt-1 text-sm", MUTED)}>
        {t("previewFile", {
          file: preview.file,
          rows: n(preview.rows),
          from: dot(preview.reviews_from),
          to: dot(preview.reviews_to),
        })}
      </p>
      <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label={t("new")} value={preview.new} strong />
        <Stat label={t("updated")} value={preview.updated} />
        <Stat label={t("unchanged")} value={preview.unchanged} />
        <Stat label={t("stale")} value={preview.stale} />
      </div>
      <p className={cn("mt-2 text-xs", MUTED)}>{t("rulesHint")}</p>

      {nothing ? (
        <p className="mt-4 text-sm font-medium text-gray-700 dark:text-gray-300">
          {t("nothingNew")}
          {preview.unfinished && ` ${t("unfinishedHint")}`}
        </p>
      ) : (
        <>
          <p className="mt-4 text-sm text-gray-700 dark:text-gray-300">
            {products.length
              ? t("productsToAnalyse", {
                  n: products.length,
                  minutes: preview.estimated_minutes,
                })
              : t("noTopProducts")}
          </p>
          {products.length > 0 && (
            <p className={cn("mt-1 text-xs leading-5", MUTED)}>
              {products.map((p) => `${p.name} (+${n(p.reviews)})`).join(" · ")}
            </p>
          )}
          <p className={cn("mt-2 text-xs", MUTED)}>{t("keepOn")}</p>
        </>
      )}
      <div className="mt-5 flex flex-wrap gap-2">
        {!nothing && (
          <button
            type="button"
            disabled={busy || blocked}
            onClick={onApply}
            className="min-h-10 rounded-lg bg-brand-500 px-4 text-sm font-medium text-white hover:bg-brand-600 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 disabled:opacity-50"
          >
            {t("apply")}
          </button>
        )}
        <button
          type="button"
          onClick={onCancel}
          className="min-h-10 rounded-lg border border-gray-200 px-4 text-sm text-gray-700 hover:bg-gray-50 focus-visible:outline-2 focus-visible:outline-brand-500 dark:border-gray-700 dark:text-gray-300 dark:hover:bg-white/5"
        >
          {nothing ? t("close") : t("cancel")}
        </button>
      </div>
      {blocked && !nothing && (
        <p className="mt-2 text-xs text-red-600 dark:text-red-500">
          {t("blocked")}
        </p>
      )}
    </section>
  );
}

const MARK: Record<StepState, string> = {
  done: "✓",
  running: "…",
  waiting: "",
  skipped: "–",
  failed: "!",
};

function JobCard({
  job,
  busy,
  onRetry,
}: {
  job: Job;
  busy: boolean;
  onRetry: () => void;
}) {
  const t = useTranslations("upload");
  const total = job.products.length;
  const share = total ? job.products_done / total : 0;
  return (
    <section className={CARD} aria-live="polite">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-lg font-semibold text-gray-800 dark:text-white/90">
          {t("jobTitle")}
        </h3>
        <span
          className={cn(
            "rounded-full px-2.5 py-0.5 text-xs font-medium",
            job.state === "running"
              ? "bg-brand-50 text-brand-600 dark:bg-brand-500/15 dark:text-brand-400"
              : job.state === "done"
                ? "bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300"
                : "bg-red-50 text-red-600 dark:bg-red-500/15 dark:text-red-500",
          )}
        >
          {t(`state.${job.state}`)}
        </span>
      </div>
      <p className={cn("mt-1 text-sm", MUTED)}>
        <span className="break-all">{job.file}</span> ·{" "}
        {job.finished
          ? t("ranFromTo", {
              from: clock(job.started),
              to: clock(job.finished),
            })
          : t("ranFrom", { from: clock(job.started) })}
      </p>

      {job.steps.length === 0 && (
        <p className={cn("mt-4 text-sm", MUTED)}>{t("starting")}</p>
      )}
      <ol className="mt-4 space-y-2.5">
        {job.steps.map((s) => (
          <li key={s.key} className="flex items-start gap-3 text-sm">
            <span
              aria-hidden
              className={cn(
                "mt-0.5 inline-flex size-5 shrink-0 items-center justify-center rounded-full text-xs font-semibold",
                s.state === "done" && "bg-brand-500 text-white",
                s.state === "running" &&
                  "animate-pulse bg-brand-100 text-brand-600 dark:bg-brand-500/20 dark:text-brand-400",
                s.state === "waiting" &&
                  "border border-gray-300 dark:border-gray-700",
                s.state === "skipped" &&
                  "bg-gray-100 text-gray-500 dark:bg-gray-800",
                s.state === "failed" && "bg-red-600 text-white",
              )}
            >
              {MARK[s.state]}
            </span>
            <span className="min-w-0">
              <span
                className={cn(
                  "font-medium",
                  s.state === "waiting" || s.state === "skipped"
                    ? "text-gray-500 dark:text-gray-400"
                    : "text-gray-800 dark:text-white/90",
                )}
              >
                {s.name}
              </span>
              <span className="sr-only"> ({t(`step.${s.state}`)})</span>
              {s.detail && (
                <span className={cn("ms-2 text-xs", MUTED)}>{s.detail}</span>
              )}
              {s.key === "analyse" && s.state === "running" && total > 0 && (
                <span className="mt-1.5 block h-1.5 w-56 max-w-full overflow-hidden rounded-full bg-gray-100 dark:bg-gray-800">
                  <span
                    className="block h-full rounded-full bg-brand-500 transition-[width]"
                    style={{ width: `${Math.max(3, share * 100)}%` }}
                  />
                </span>
              )}
            </span>
          </li>
        ))}
      </ol>

      {job.state === "running" && (
        <p className={cn("mt-4 text-xs", MUTED)}>{t("runningHint")}</p>
      )}
      {job.state === "done" && (
        <p className="mt-4 text-sm text-gray-700 dark:text-gray-300">
          {t("doneHint")}
          {job.missing_photos.length > 0 &&
            ` ${t("missingPhotos", { names: job.missing_photos.join(", ") })}`}
        </p>
      )}
      {job.error && (
        <p role="alert" className="mt-4 text-sm text-red-600 dark:text-red-500">
          {job.error}
        </p>
      )}
      {job.can_retry && (
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <button
            type="button"
            disabled={busy}
            onClick={onRetry}
            className="min-h-10 rounded-lg bg-brand-500 px-4 text-sm font-medium text-white hover:bg-brand-600 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500 disabled:opacity-50"
          >
            {t("retry")}
          </button>
          <span className={cn("text-xs", MUTED)}>{t("retryHint")}</span>
        </div>
      )}
    </section>
  );
}
