import {
  Sidebar,
  SidebarContent,
  SidebarGroup,
  SidebarMenu,
  useSidebar,
} from "@/components/ui/sidebar";
import { useLocation } from "react-router";
import { navItems } from "./data";
import AppSidebarHeader from "./sidebar-header";
import SidebarMenuItem from "./sidebar-menu-item";

export default function AppSidebar() {
  const { open, isMobile, isHovered } = useSidebar();
  const { pathname } = useLocation();
  const showContent = open || isHovered || isMobile;

  return (
    <Sidebar>
      <AppSidebarHeader showContent={showContent} />

      <SidebarContent className="overflow-y-auto px-5 duration-300 ease-linear">
        <nav className="mb-6">
          <div className="flex flex-col gap-4">
            <SidebarGroup className="p-0">
              <SidebarMenu className="gap-1">
                {navItems.map((nav) => (
                  <SidebarMenuItem
                    key={nav.key}
                    nav={nav}
                    active={nav.path === pathname}
                    showContent={showContent}
                  />
                ))}
              </SidebarMenu>
            </SidebarGroup>
          </div>
        </nav>
      </SidebarContent>
    </Sidebar>
  );
}
