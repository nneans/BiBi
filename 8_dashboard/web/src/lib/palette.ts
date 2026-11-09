// Colours for code that cannot read Tailwind classes (ApexCharts, the complaint map canvas, the word cloud).
// Same values as the tokens in src/index.css. 6-digit hex so callers may append an alpha byte, except the
// rgba() entries marked below.
import { useTheme } from "@/contexts";

/** Korean-first stack; pass to `chart.fontFamily` and to canvas `ctx.font`. */
export const FONT_FAMILY =
  '"Pretendard Variable", Pretendard, -apple-system, BlinkMacSystemFont, system-ui, "Apple SD Gothic Neo", "Malgun Gothic", sans-serif';

export interface Palette {
  /** UI accent: deep sea teal. Not a data colour except where it means praise. */
  brand: string;
  /** chart text: values and titles */
  ink: string;
  /** chart text: axis labels, captions */
  inkMuted: string;
  /** horizontal gridlines */
  grid: string;
  /** radial-bar track, empty bar backgrounds */
  track: string;
  /** volume with no sentiment (monthly review count bars) */
  volume: string;
  /** 긍정: `fill` for marks (>= 3:1 on the card), `text` for words and numbers (>= 4.5:1) */
  praise: { fill: string; text: string };
  /** 불만: same split. Lighter than praise in both modes, so the pair differs in lightness too. */
  complaint: { fill: string; text: string };
  /** complaint map: the 3 most common aspects, in this fixed order (validated all-pairs for CVD) */
  aspects: readonly [string, string, string];
  /** complaint map: the 8 largest complaint groups, in order. Checked all-pairs under protan/deutan/tritan
   * simulation (CIEDE2000 worst pair >= 11.6) and >= 3:1 on mapBg. */
  groups: readonly string[];
  /** complaint map: background of the map, used as the halo behind group names */
  mapBg: string;
  /** complaint map: every other aspect */
  aspectOther: string;
  /** complaint map: points that are not the clicked review or its neighbours (rgba) */
  idle: string;
  /** complaint map: similarity lines of the clicked review (rgba) */
  link: string;
  /** complaint map: aspect names drawn on the canvas; apply alpha at the call site */
  mapLabel: string;
  /** word cloud text colours, one per tab (불만 / 긍정 / 전체) */
  cloud: { complaint: string; praise: string; neutral: string };
}

const LIGHT: Palette = {
  brand: "#0E716B",
  ink: "#2D2B28",
  inkMuted: "#6E6961",
  grid: "#EFEDE8",
  track: "#E4E1DA",
  volume: "#7D786F",
  praise: { fill: "#0E716B", text: "#0E716B" },
  complaint: { fill: "#E07444", text: "#B0461D" },
  aspects: ["#2B5C94", "#B8801A", "#CC6A92"],
  aspectOther: "#A7A298",
  groups: [
    "#44368E",
    "#2391ED",
    "#20814C",
    "#6B5A0A",
    "#969025",
    "#7B2F55",
    "#98568D",
    "#CC6683",
  ],
  mapBg: "#F7F6F3",
  idle: "rgba(167, 162, 152, 0.35)",
  link: "rgba(45, 43, 40, 0.55)",
  mapLabel: "#2D2B28",
  cloud: { complaint: "#B0461D", praise: "#0E716B", neutral: "#423F3A" },
};

const DARK: Palette = {
  brand: "#46A198",
  ink: "#F0EFEC",
  inkMuted: "#A7A298",
  grid: "#2D2B28",
  track: "#2D2B28",
  volume: "#A7A298",
  praise: { fill: "#2B867D", text: "#46A198" },
  complaint: { fill: "#E07444", text: "#E07444" },
  aspects: ["#3A6DB0", "#B98424", "#C9739A"],
  aspectOther: "#6E6961",
  groups: [
    "#827EDF",
    "#7CB3E0",
    "#249758",
    "#BDC587",
    "#AAA42A",
    "#D75395",
    "#DDC3D6",
    "#D98C99",
  ],
  mapBg: "#1D1C1A",
  idle: "rgba(167, 162, 152, 0.18)",
  link: "rgba(240, 239, 236, 0.7)",
  mapLabel: "#F0EFEC",
  cloud: { complaint: "#E07444", praise: "#46A198", neutral: "#D0CCC3" },
};

export function usePalette(): Palette {
  const { theme } = useTheme();
  return theme === "dark" ? DARK : LIGHT;
}
