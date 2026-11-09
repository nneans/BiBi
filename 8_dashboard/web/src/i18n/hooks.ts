import { useMemo } from "react";
import { useTranslation } from "react-i18next";

import type { Namespace, TranslationValues, Translator } from "./types";

export function useTranslations(namespace?: Namespace): Translator {
  const { t } = useTranslation(undefined, { keyPrefix: namespace });
  return useMemo<Translator>(
    () => (key: string, values?: TranslationValues) => t(key, values) as string,
    [t],
  );
}
