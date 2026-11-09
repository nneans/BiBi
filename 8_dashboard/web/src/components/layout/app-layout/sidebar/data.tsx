import { BarChartIcon, ChatIcon, FlowIcon, UploadIcon } from "@/icons";
import { READONLY } from "@/lib/readonly";
import type { ReactNode } from "react";

export interface NavItem {
  key: string;
  icon: ReactNode;
  path: string;
}

const allItems: NavItem[] = [
  { icon: <ChatIcon className="size-6" />, key: "productReviews", path: "/" },
  {
    icon: <BarChartIcon className="size-6" />,
    key: "aspectCompare",
    path: "/aspects",
  },
  { icon: <FlowIcon className="size-6" />, key: "flow", path: "/flow" },
  {
    icon: <UploadIcon className="size-6" />,
    key: "addReviews",
    path: "/upload",
  },
];

// the published copy cannot take uploads
export const navItems = READONLY
  ? allItems.filter((i) => i.path !== "/upload")
  : allItems;
