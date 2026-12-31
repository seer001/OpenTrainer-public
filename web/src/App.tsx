import { lazy, Suspense } from "react";
import { Link, Outlet, Route, Routes } from "react-router-dom";

import { AppShell } from "./components/shell/AppShell";

const DashboardPage = lazy(() =>
  import("./components/dashboard/DashboardPage").then((module) => ({ default: module.DashboardPage })),
);
const DataBrowser = lazy(() =>
  import("./components/data-browser/DataBrowser").then((module) => ({ default: module.DataBrowser })),
);
const ActivityDetailPage = lazy(() =>
  import("./components/activity/ActivityDetailPage").then((module) => ({ default: module.ActivityDetailPage })),
);
const PerformancePage = lazy(() =>
  import("./components/performance/PerformancePage").then((module) => ({ default: module.PerformancePage })),
);
const RecoveryPage = lazy(() =>
  import("./components/recovery/RecoveryPage").then((module) => ({ default: module.RecoveryPage })),
);
const PlanningPage = lazy(() =>
  import("./components/planning/PlanningPage").then((module) => ({ default: module.PlanningPage })),
);
const EquipmentPage = lazy(() =>
  import("./components/equipment/EquipmentPage").then((module) => ({ default: module.EquipmentPage })),
);
const ReportsPage = lazy(() =>
  import("./components/reports/ReportsPage").then((module) => ({ default: module.ReportsPage })),
);
const SettingsPage = lazy(() =>
  import("./components/settings/SettingsPage").then((module) => ({ default: module.SettingsPage })),
);
const SyncPage = lazy(() =>
  import("./components/sync/SyncPage").then((module) => ({ default: module.SyncPage })),
);
const MetadataPage = lazy(() =>
  import("./components/metadata/MetadataPage").then((module) => ({ default: module.MetadataPage })),
);
const KnowledgePage = lazy(() =>
  import("./components/knowledge/KnowledgePage").then((module) => ({ default: module.KnowledgePage })),
);
const GlossaryPage = lazy(() =>
  import("./components/glossary/GlossaryPage").then((module) => ({ default: module.GlossaryPage })),
);

function LazyRouteBoundary() {
  return (
    <Suspense
      fallback={(
        <div className="page-content page-state" role="status" aria-live="polite">
          頁面載入中…
        </div>
      )}
    >
      <Outlet />
    </Suspense>
  );
}

function PlaceholderPage({ title }: { title: string }) {
  return (
    <div className="page-state">
      <p className="eyebrow">後續功能</p>
      <h1>{title}</h1>
      <p>這個頁面會在後續階段接上 API。</p>
      <Link to="/">回到首頁</Link>
    </div>
  );
}

export function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route element={<LazyRouteBoundary />}>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/activities" element={<DataBrowser />} />
          <Route path="/activities/:activityId" element={<ActivityDetailPage />} />
          <Route path="/knowledge" element={<KnowledgePage />} />
          <Route path="/performance" element={<PerformancePage />} />
          <Route path="/performance/load" element={<PerformancePage focusDomain="load" />} />
          <Route path="/performance/fitness" element={<PerformancePage focusDomain="fitness" />} />
          <Route path="/performance/running-form" element={<PerformancePage focusDomain="running-form" />} />
          <Route path="/performance/thresholds" element={<PerformancePage focusDomain="thresholds" />} />
          <Route path="/performance/cycling" element={<PerformancePage focusDomain="cycling" />} />
          <Route path="/recovery" element={<RecoveryPage />} />
          <Route path="/planning" element={<PlanningPage />} />
          <Route path="/reports" element={<ReportsPage />} />
          <Route path="/reports/weekly" element={<ReportsPage focus="weekly" />} />
          <Route path="/reports/statistics" element={<ReportsPage focus="statistics" />} />
          <Route path="/reports/group-comparison" element={<ReportsPage focus="group-comparison" />} />
          <Route path="/equipment" element={<EquipmentPage />} />
          <Route path="/metadata" element={<MetadataPage />} />
          <Route path="/sync" element={<SyncPage />} />
          <Route path="/glossary" element={<GlossaryPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          {import.meta.env.DEV && <Route path="/__dev/design-system" element={<PlaceholderPage title="設計系統" />} />}
          <Route path="*" element={<PlaceholderPage title="找不到頁面" />} />
        </Route>
      </Route>
    </Routes>
  );
}
