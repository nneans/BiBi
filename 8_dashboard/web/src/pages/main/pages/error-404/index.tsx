import GridShape from "@/components/shared/grid-shape";
import { PageMeta } from "@/components/shared/page-meta";
import { Button } from "@/components/ui/button";
import { useTranslations } from "@/i18n";
import { Link } from "react-router";

export default function Error404Page() {
  const t = useTranslations("notFound");
  return (
    <div>
      <PageMeta
        title={`${t("error")} | 비비수산 대시보드`}
        description={t("message")}
      />
      <div className="relative z-1 flex min-h-screen flex-col items-center justify-center overflow-hidden p-6">
        <GridShape />
        <div className="mx-auto w-full max-w-60.5 text-center sm:max-w-118">
          <h1 className="text-title-md xl:text-title-2xl mb-8 font-bold text-gray-800 dark:text-white/90">
            {t("error")}
          </h1>

          <img
            src="/images/error/404.svg"
            alt="404"
            className="dark:hidden"
            width={472}
            height={152}
          />
          <img
            src="/images/error/404-dark.svg"
            alt="404"
            className="hidden dark:block"
            width={472}
            height={152}
          />

          <p className="mt-10 mb-6 text-base text-gray-700 sm:text-lg dark:text-gray-400">
            {t("message")}
          </p>

          <Button
            size="lg"
            variant="outline"
            className="h-12.5 bg-white dark:bg-white/3"
            nativeButton={false}
            render={<Link to="/" />}
          >
            {t("backHome")}
          </Button>
        </div>

        <p className="absolute inset-s-1/2 bottom-6 -translate-x-1/2 text-center text-sm text-gray-500 rtl:translate-x-1/2 dark:text-gray-400">
          &copy; {new Date().getFullYear()} 비비수산
        </p>
      </div>
    </div>
  );
}
