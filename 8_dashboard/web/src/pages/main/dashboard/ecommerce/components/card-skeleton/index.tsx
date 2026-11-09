import { cn } from "@/utils";

// Stand-in for a lazy card, about as tall as the real one so nothing below it jumps.
export default function CardSkeleton({ className }: { className?: string }) {
  return (
    <div
      aria-hidden
      className={cn(
        "rounded-2xl border border-gray-200 bg-white px-5 pt-5 pb-5 sm:px-6 sm:pt-6 dark:border-gray-800 dark:bg-white/3",
        className,
      )}
    >
      <div className="h-5 w-40 animate-pulse rounded bg-gray-100 dark:bg-gray-800" />
      <div className="mt-2 h-4 w-64 max-w-full animate-pulse rounded bg-gray-100 dark:bg-gray-800" />
    </div>
  );
}
