// Header search: the top 5 matching product names; ↑↓ move, Enter opens ?product=<id>, Esc closes.
import { Field } from "@/components/ui/field";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
} from "@/components/ui/input-group";
import { useTranslations } from "@/i18n";
import { SearchIcon } from "@/icons";
import { useProducts, type Product } from "@/lib/bibi";
import { cn } from "@/utils";
import { useId, useState } from "react";
import { useNavigate } from "react-router";

const MAX_HITS = 5;
const compact = (s: string) => s.replace(/\s+/g, "").toLowerCase();

function matches(
  products: Product[] | null | undefined,
  query: string,
): Product[] {
  const q = compact(query);
  if (!q || !products) return [];
  // names that start with the text first, then the ones that contain it
  const hits = products.filter((p) => compact(p.name).includes(q));
  return [
    ...hits.filter((p) => compact(p.name).startsWith(q)),
    ...hits.filter((p) => !compact(p.name).startsWith(q)),
  ].slice(0, MAX_HITS);
}

export default function ProductSearch({
  className,
  autoFocus,
  onClose,
}: {
  className?: string;
  /** focus the box when it appears (the phone header opens it from an icon) */
  autoFocus?: boolean;
  /** called after a product is chosen or on Esc with an empty box (the phone header then hides the box) */
  onClose?: () => void;
}) {
  const t = useTranslations("header");
  const products = useProducts();
  const navigate = useNavigate();
  const listId = useId();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const hits = matches(products, query);
  const showList = open && query.trim().length > 0;

  const choose = (p: Product) => {
    setQuery("");
    setOpen(false);
    navigate(`/?product=${p.product_id}`);
    onClose?.();
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!hits.length) return;
      setOpen(true);
      setActive((i) =>
        e.key === "ArrowDown"
          ? (i + 1) % hits.length
          : (i - 1 + hits.length) % hits.length,
      );
    } else if (e.key === "Enter") {
      e.preventDefault();
      const hit = hits[Math.min(active, hits.length - 1)];
      if (hit) choose(hit);
    } else if (e.key === "Escape") {
      if (!showList) onClose?.();
      setOpen(false);
    }
  };

  return (
    <div className={cn("relative", className)}>
      <Field className="w-full">
        <InputGroup className="border-gray-200 bg-transparent dark:border-gray-800 dark:bg-white/3">
          <InputGroupAddon>
            <SearchIcon className="size-5 text-gray-500 dark:text-gray-400" />
          </InputGroupAddon>
          <InputGroupInput
            type="text"
            role="combobox"
            aria-expanded={showList}
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={
              showList && hits.length ? `${listId}-${active}` : undefined
            }
            aria-label={t("searchPlaceholder")}
            value={query}
            placeholder={t("searchPlaceholder")}
            onChange={(e) => {
              setQuery(e.target.value);
              setActive(0);
              setOpen(true);
            }}
            onFocus={() => setOpen(true)}
            onBlur={() => setOpen(false)}
            onKeyDown={onKeyDown}
            autoFocus={autoFocus}
            className="text-gray-800 placeholder:text-gray-500 dark:text-white/90 dark:placeholder:text-white/45"
          />
        </InputGroup>
      </Field>

      {showList && (
        <ul
          id={listId}
          role="listbox"
          className="absolute inset-x-0 top-full z-50 mt-1.5 overflow-hidden rounded-xl border border-gray-200 bg-white py-1 shadow-theme-lg dark:border-gray-800 dark:bg-gray-900"
        >
          {hits.length ? (
            hits.map((p, i) => (
              <li
                key={p.product_id}
                id={`${listId}-${i}`}
                role="option"
                aria-selected={i === active}
                // mousedown, not click: the input's blur would close the list first
                onMouseDown={(e) => {
                  e.preventDefault();
                  choose(p);
                }}
                onMouseEnter={() => setActive(i)}
                className={cn(
                  "flex cursor-pointer items-center justify-between gap-3 px-4 py-2.5 text-sm",
                  i === active ? "bg-gray-100 dark:bg-white/5" : "",
                )}
              >
                <span className="min-w-0 truncate font-medium text-gray-800 dark:text-white/90">
                  {p.name}
                </span>
                <span className="shrink-0 text-xs text-gray-500 dark:text-gray-400">
                  {p.analyzed
                    ? t("hitReviews", { count: p.reviews.toLocaleString() })
                    : t("hitNotAnalysed")}
                </span>
              </li>
            ))
          ) : (
            <li className="px-4 py-2.5 text-sm text-gray-500 dark:text-gray-400">
              {t("noHits")}
            </li>
          )}
        </ul>
      )}
    </div>
  );
}
