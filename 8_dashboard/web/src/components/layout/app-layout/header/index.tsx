import ThemeToggleButton from "@/components/shared/header/theme-toggler";
import UserDropdown from "@/components/shared/header/user-dropdown";
import { Button } from "@/components/ui/button";
import { useSidebar } from "@/components/ui/sidebar";
import { useTranslations } from "@/i18n";
import { MenuTwoIcon, SearchIcon, XIcon } from "@/icons";
import { useState } from "react";
import { Link } from "react-router";
import ProductSearch from "./product-search";

export default function AppHeader() {
  const t = useTranslations("header");
  const [isSearchOpen, setSearchOpen] = useState(false); // below xl: a row under the header
  const { openMobile, toggleSidebar } = useSidebar();

  return (
    <header className="sticky top-0 z-50 flex w-full shrink-0 border-gray-200 bg-white xl:border-b dark:border-gray-800 dark:bg-gray-900">
      <div className="flex grow flex-col items-center justify-between xl:flex-row xl:px-6">
        <div className="flex w-full items-center justify-between gap-2 border-b border-gray-200 px-3 py-3 sm:gap-4 xl:justify-normal xl:border-b-0 xl:px-0 xl:py-4 dark:border-gray-800">
          <Button
            variant="outline"
            size="icon"
            className="text-gray-500 lg:size-11 dark:text-gray-400"
            onClick={toggleSidebar}
            aria-label={t("toggleSidebar")}
          >
            {openMobile ? (
              <XIcon className="size-6" />
            ) : (
              <MenuTwoIcon className="size-auto! rtl:-scale-x-100" />
            )}
          </Button>

          <Link to="/" className="xl:hidden" aria-label="비비수산 대시보드 홈">
            <img
              className="h-8 w-46 dark:hidden"
              src="/images/logo/bbsusan-logo.svg"
              alt="비비수산 대시보드"
            />
            <img
              className="hidden h-8 w-46 dark:block"
              src="/images/logo/bbsusan-logo-dark.svg"
              alt="비비수산 대시보드"
            />
          </Link>

          <div className="flex items-center gap-1 xl:hidden">
            <Button
              variant="ghost"
              size="icon"
              onClick={() => setSearchOpen(!isSearchOpen)}
              aria-label={t("openSearch")}
              aria-expanded={isSearchOpen}
              className="text-gray-700 dark:text-gray-400"
            >
              {isSearchOpen ? (
                <XIcon className="size-5" />
              ) : (
                <SearchIcon className="size-5" />
              )}
            </Button>
            <ThemeToggleButton />
          </div>

          <ProductSearch className="hidden xl:block xl:w-107.5" />
        </div>

        {isSearchOpen && (
          <div className="w-full border-b border-gray-200 px-3 py-2.5 xl:hidden dark:border-gray-800">
            <ProductSearch autoFocus onClose={() => setSearchOpen(false)} />
          </div>
        )}

        {/* below xl the theme toggle sits beside the search button above, so this row is xl only */}
        <div className="hidden w-full items-center justify-end gap-4 xl:flex">
          <div className="flex items-center gap-2 2xsm:gap-3">
            <ThemeToggleButton />
          </div>

          <UserDropdown />
        </div>
      </div>
    </header>
  );
}
