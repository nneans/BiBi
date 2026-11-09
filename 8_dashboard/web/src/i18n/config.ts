import ko from "@/messages/ko.json";
import i18n from "i18next";
import ICU from "i18next-icu";
import { initReactI18next } from "react-i18next";

i18n
  .use(ICU)
  .use(initReactI18next)
  .init({
    lng: "ko",
    resources: { ko: { translation: ko } },
    keySeparator: ".",
    nsSeparator: false, // keys/values may contain ":"
    returnNull: false,
    returnObjects: false,
    interpolation: { escapeValue: false }, // React already escapes
    react: { useSuspense: true },
  });

export default i18n;
