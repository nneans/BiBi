import { useTranslations } from "@/i18n";

export default function UserDropdown() {
  const t = useTranslations("userDropdown");

  return (
    <div className="hidden items-center sm:flex">
      <span className="text-sm font-medium text-gray-800 dark:text-white/90">
        {t("name")}
      </span>
      <span className="ms-1.5 text-sm text-gray-500 dark:text-gray-400">
        {t("role")}
      </span>
    </div>
  );
}
