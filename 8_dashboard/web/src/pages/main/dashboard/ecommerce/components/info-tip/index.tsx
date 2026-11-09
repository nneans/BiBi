import { cn } from "@/utils";
import { useId, useState } from "react";

// ⓘ with a popover: `title` alone never shows on a phone, so a tap toggles it; hover and focus show it too.
export default function InfoTip({
  text,
  label = "ⓘ",
  className,
}: {
  text: string;
  label?: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  // moved left as far as needed to stay on screen (the popover is 15rem wide, less on a phone)
  const [shift, setShift] = useState(0);
  const place = (el: HTMLElement) => {
    const left = el.getBoundingClientRect().left;
    const width = Math.min(240, window.innerWidth - 32);
    setShift(Math.min(0, window.innerWidth - 16 - width - left));
  };
  const id = useId();
  return (
    <span
      className={cn("group/tip relative inline-flex print:hidden", className)}
      onPointerEnter={(e) => place(e.currentTarget)}
      onFocus={(e) => place(e.currentTarget)}
    >
      <button
        type="button"
        aria-describedby={id}
        aria-expanded={open}
        aria-label={text}
        onClick={(e) => {
          e.stopPropagation();
          setOpen(!open);
        }}
        onBlur={() => setOpen(false)}
        className="-m-2 inline-flex size-9 items-center justify-center rounded-full text-xs text-gray-500 hover:text-gray-700 focus-visible:outline-2 focus-visible:outline-brand-500 dark:text-gray-400 dark:hover:text-gray-200"
      >
        {label}
      </button>
      <span
        id={id}
        role="tooltip"
        style={{ left: shift }}
        className={cn(
          "absolute top-full z-20 mt-1 w-60 max-w-[calc(100vw-2rem)] rounded-lg border border-gray-200 bg-white px-3 py-2 text-xs leading-5 font-normal text-gray-700 shadow-theme-md dark:border-gray-700 dark:bg-gray-800 dark:text-gray-200",
          open
            ? "block"
            : "hidden group-hover/tip:block group-has-[:focus-visible]/tip:block",
        )}
      >
        {text}
      </span>
    </span>
  );
}
