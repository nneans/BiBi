import type ko from "@/messages/ko.json";

type Messages = typeof ko;

/** Every dot-path in the messages that points to an object (= a valid namespace). */
type NamespacePaths<T, P extends string = ""> = {
  [K in keyof T & string]: T[K] extends Record<string, unknown>
    ? `${P}${K}` | NamespacePaths<T[K], `${P}${K}.`>
    : never;
}[keyof T & string];

export type Namespace = NamespacePaths<Messages>;
export type TranslationValues = Record<string, string | number | Date>;
export type Translator = (key: string, values?: TranslationValues) => string;
