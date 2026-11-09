import { SidebarMenuItem as UiSidebarMenuItem } from "@/components/ui/sidebar";
import { useTranslations } from "@/i18n";
import { cn } from "@/utils";
import { Link } from "react-router";
import type { NavItem } from "./data";

export default function SidebarMenuItem({
  nav,
  active,
  showContent,
}: {
  nav: NavItem;
  active: boolean;
  showContent: boolean;
}) {
  const t = useTranslations("sidebar");

  return (
    <UiSidebarMenuItem>
      <Link
        to={nav.path}
        className={cn(
          "group menu-item",
          active ? "menu-item-active" : "menu-item-inactive",
        )}
      >
        <span
          className={
            active ? "menu-item-icon-active" : "menu-item-icon-inactive"
          }
        >
          {nav.icon}
        </span>
        {showContent && <span>{t(`items.${nav.key}`)}</span>}
      </Link>
    </UiSidebarMenuItem>
  );
}
