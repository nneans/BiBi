interface BreadcrumbProps {
  pageTitle: string;
}

export function PageBreadcrumb({ pageTitle }: BreadcrumbProps) {
  return (
    <div className="mb-6">
      <h2 className="text-title-lg font-semibold tracking-tight text-gray-800 dark:text-white/90">
        {pageTitle}
      </h2>
    </div>
  );
}
