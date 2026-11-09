import { SidebarHeader } from "@/components/ui/sidebar";
import { Link } from "react-router";

interface AppSidebarHeaderProps {
  showContent: boolean;
}

export default function AppSidebarHeader({
  showContent,
}: AppSidebarHeaderProps) {
  return (
    <SidebarHeader className="px-5 py-8">
      <Link to="/" aria-label="비비수산 대시보드 홈">
        {showContent ? (
          <>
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
          </>
        ) : (
          <img
            src="/images/logo/bbsusan-icon.svg"
            alt="비비수산 대시보드"
            className="size-8"
          />
        )}
      </Link>
    </SidebarHeader>
  );
}
