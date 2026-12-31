import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import type { AnalysisFreshnessResponse } from "../../api/client";
import { server } from "../../test/setup";
import { AnalysisMaintenanceState } from "./AnalysisMaintenanceState";

const stale: AnalysisFreshnessResponse = {
  status: "stale",
  reasons: ["source_data_changed"],
  latest_snapshot_date: "2026-07-12",
  requested_date: "2026-07-13",
  schema_version: 18,
  required_schema_version: 18,
  migration_required: false,
};

function report(dryRun: boolean) {
  return {
    schema_version: 18,
    algorithm_version: "daily-bundle:v2",
    dry_run: dryRun,
    skipped: false,
    activity_count: 807,
    daily_count: 1139,
    method_counts: {},
    changed_activity_count: 3,
    new_activity_count: 0,
    removed_activity_count: 0,
    changed_daily_count: 2,
    new_daily_count: 1,
    removed_daily_count: 0,
    duration_s: 1.5,
    warnings: [],
    from_date: null,
    freshness: {
      status: dryRun ? "stale" : "current",
      reasons: dryRun ? ["source_data_changed"] : [],
      latest_snapshot_date: "2026-07-13",
      requested_date: "2026-07-13",
    },
  };
}

function renderState(analysis: AnalysisFreshnessResponse) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={client}><AnalysisMaintenanceState analysis={analysis} /></QueryClientProvider>);
}

test("requires a reviewed dry-run before production rebuild and verifies health", async () => {
  const user = userEvent.setup();
  const modes: string[] = [];
  server.use(
    http.post("/api/v1/analysis/rebuild", ({ request }) => {
      const dryRun = new URL(request.url).searchParams.get("dry_run") === "true";
      modes.push(dryRun ? "dry" : "write");
      return HttpResponse.json(report(dryRun));
    }),
    http.get("/api/v1/health", () => HttpResponse.json({
      status: "ok",
      process: "ok",
      schema_version: 18,
      required_schema_version: 18,
      migration_required: false,
      analysis_status: "current",
      analysis_reasons: [],
      latest_snapshot_date: "2026-07-13",
      requested_date: "2026-07-13",
      current_local_date: "2026-07-13",
      db_readable: true,
      frontend_build: true,
      algorithm_version: "daily-bundle:v2",
    })),
  );
  renderState(stale);

  expect(screen.queryByRole("button", { name: "確認寫入分析快照" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "先執行分析試跑" }));
  expect(await screen.findByText(/807 筆活動/)).toBeInTheDocument();
  expect(modes).toEqual(["dry"]);

  await user.click(screen.getByRole("button", { name: "確認寫入分析快照" }));

  expect(await screen.findByText("分析已重建並驗證為最新")).toBeInTheDocument();
  expect(modes).toEqual(["dry", "write"]);
});

test("schema migration state never offers analysis rebuild", () => {
  renderState({
    ...stale,
    status: "migration_required",
    migration_required: true,
    schema_version: 15,
  });

  expect(screen.getByText("資料庫結構需要升級")).toBeInTheDocument();
  expect(screen.getByText(/db upgrade --dry-run/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /試跑/ })).not.toBeInTheDocument();
});
