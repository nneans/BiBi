import { type ClassValue, clsx } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

// the theme's own text size and shadows (index.css), so tailwind-merge resolves conflicts with them
const customTwMerge = extendTailwindMerge({
  extend: {
    classGroups: {
      "font-size": ["text-title-lg"],
      shadow: [
        "shadow-theme-xs",
        "shadow-theme-sm",
        "shadow-theme-md",
        "shadow-theme-lg",
      ],
    },
  },
});

export function cn(...inputs: ClassValue[]) {
  return customTwMerge(clsx(...inputs));
}
