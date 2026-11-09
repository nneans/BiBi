// The published copy (8_dashboard/deploy): built with VITE_READONLY=1, it reads exported JSON instead of the API,
// so nothing that writes is shown: no review upload, no "불만 아님" reports, only the example reviews on 분석 과정.
export const READONLY = import.meta.env.VITE_READONLY === "1";
