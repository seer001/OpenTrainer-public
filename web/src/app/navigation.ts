export const NAV_ITEMS = [
  { id: "dashboard", label: "儀表板", path: "/", icon: "⌂", group: "overview" },
  { id: "activities", label: "活動", path: "/activities", icon: "▤", group: "training" },
  { id: "performance", label: "表現分析", path: "/performance", icon: "↗", group: "training" },
  { id: "recovery", label: "恢復", path: "/recovery", icon: "♡", group: "health" },
  { id: "planning", label: "訓練計畫", path: "/planning", icon: "◫", group: "training" },
  { id: "knowledge", label: "運動科學", path: "/knowledge", icon: "✦", group: "analysis" },
  { id: "reports", label: "報告", path: "/reports", icon: "▥", group: "analysis" },
  { id: "glossary", label: "詞彙表", path: "/glossary", icon: "?", group: "analysis" },
  { id: "equipment", label: "裝備", path: "/equipment", icon: "◎", group: "data" },
  { id: "metadata", label: "活動分類", path: "/metadata", icon: "◇", group: "data" },
  { id: "sync", label: "資料同步", path: "/sync", icon: "↻", group: "data" },
  { id: "settings", label: "設定", path: "/settings", icon: "⚙", group: "data" },
] as const;

export type NavigationId = (typeof NAV_ITEMS)[number]["id"];
export type NavigationItem = (typeof NAV_ITEMS)[number];

export const NAV_GROUPS = [
  { id: "overview", label: "概覽" },
  { id: "training", label: "訓練" },
  { id: "health", label: "健康" },
  { id: "analysis", label: "分析" },
  { id: "data", label: "資料" },
] as const;
