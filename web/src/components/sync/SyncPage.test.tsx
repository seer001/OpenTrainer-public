import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { delay, http, HttpResponse } from "msw";
import { beforeEach, expect, test } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { server } from "../../test/setup";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { SyncPage } from "./SyncPage";

const submittedAt = "2026-07-24T01:00:00Z";

function summary(status: "queued" | "running" | "success" | "partial" | "failed" | "cancelled", overrides = {}) {
  return {
    id: 7,
    job_key: "job-7",
    operation: "daily",
    submitted_by: "api",
    status,
    submitted_at: submittedAt,
    started_at: submittedAt,
    ended_at: status === "queued" || status === "running" ? null : "2026-07-24T01:05:00Z",
    cancel_requested_at: null,
    requested_from: "2026-07-20",
    requested_through: "2026-07-24",
    parameters: { limit: 50 },
    total_items: 2,
    completed_items: status === "success" ? 2 : status === "partial" ? 1 : 0,
    failed_items: status === "partial" || status === "failed" ? 1 : 0,
    error_code: status === "partial" ? "item_failures" : null,
    error_message: status === "partial" ? "1 item(s) failed" : null,
    legacy_sync_run_id: null,
    ...overrides,
  };
}

function detail(status: "queued" | "running" | "success" | "partial" | "failed" | "cancelled", overrides = {}) {
  const base = summary(status);
  return {
    ...base,
    items: [
      {
        id: 71,
        job_id: 7,
        ordinal: 0,
        domain: "wellness",
        item_key: "2026-07-23",
        status: "success",
        attempts: 1,
        ended_at: "2026-07-24T01:02:00Z",
        result: { status: "success" },
      },
      {
        id: 72,
        job_id: 7,
        ordinal: 1,
        domain: "sleep",
        item_key: "2026-07-24",
        status: status === "partial" || status === "failed" ? "failed" : status === "success" ? "success" : "pending",
        attempts: status === "queued" ? 0 : 1,
        ended_at: status === "queued" || status === "running" ? null : "2026-07-24T01:05:00Z",
        error_code: status === "partial" || status === "failed" ? "GarminTimeout" : null,
        error_message: status === "partial" || status === "failed" ? "Garmin sleep endpoint timeout" : null,
        result: status === "partial" || status === "failed" ? { status: "partial" } : null,
      },
    ],
    ...overrides,
  };
}

function health(status: "current" | "stale" | "missing" = "current") {
  return {
    status: status === "current" ? "ok" : "degraded",
    process: "ok",
    schema_version: 23,
    required_schema_version: 23,
    migration_required: false,
    analysis_status: status,
    analysis_reasons: status === "current" ? [] : ["source_data_changed"],
    latest_snapshot_date: "2026-07-23",
    requested_date: "2026-07-24",
    current_local_date: "2026-07-24",
    db_readable: true,
    frontend_build: true,
    algorithm_version: "daily-bundle:v2",
    capabilities: {},
  };
}

function renderPage() {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <SyncPage />
        </MemoryRouter>
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

beforeEach(() => {
  server.use(http.get("/api/v1/health", () => HttpResponse.json(health())));
});

test("renders successful durable history and can submit every supported operation contract", async () => {
  const user = userEvent.setup();
  const submitted: Record<string, unknown>[] = [];
  server.use(
    http.get("/api/v1/sync/jobs", () => HttpResponse.json({ items: [summary("success")] })),
    http.get("/api/v1/sync/jobs/:jobId", ({ params }) => {
      const id = Number(params.jobId);
      return HttpResponse.json(id > 7
        ? detail("queued", { id, job_key: `job-${id}`, items: [] })
        : detail("success"));
    }),
    http.post("/api/v1/sync/jobs", async ({ request }) => {
      submitted.push(await request.json() as Record<string, unknown>);
      const id = 7 + submitted.length;
      return HttpResponse.json(detail("queued", { id, job_key: `job-${id}`, items: [] }), { status: 202 });
    }),
  );
  renderPage();

  expect(await screen.findByRole("heading", { name: "資料同步" })).toBeInTheDocument();
  expect(await screen.findByText("分析資料為最新")).toBeInTheDocument();
  expect(screen.getByRole("option", { name: "每日資料" })).toBeInTheDocument();
  expect(screen.getByRole("option", { name: "活動串流與圈數" })).toBeInTheDocument();
  expect(screen.getByRole("option", { name: "訓練區間" })).toBeInTheDocument();
  expect(screen.getByRole("option", { name: "乳酸閾值" })).toBeInTheDocument();
  expect(screen.getByRole("option", { name: "RR 間期" })).toBeInTheDocument();
  expect(await screen.findByText("同步工作 #7 項目明細")).toBeInTheDocument();

  const operations = [
    ["daily", "每日資料"],
    ["streams", "活動串流與圈數"],
    ["zones", "訓練區間"],
    ["lt", "乳酸閾值"],
    ["rr", "RR 間期"],
  ] as const;
  for (const [index, [value, label]] of operations.entries()) {
    await user.selectOptions(screen.getByLabelText("資料域"), value);
    const button = screen.getByRole("button", { name: `同步${label}` });
    await user.click(button);
    await waitFor(() => expect(submitted).toHaveLength(index + 1));
    await waitFor(() => expect(button).not.toBeDisabled());
  }
  expect(await screen.findByText("工作 #12 已送出；頁面會追蹤到終態。")).toBeInTheDocument();
  expect(submitted.map((payload) => payload.operation)).toEqual(["daily", "streams", "zones", "lt", "rr"]);
  expect(submitted[0]).toMatchObject({ operation: "daily", limit: 50, sleep_seconds: 0.5 });
});

test("exposes a loading state while job history is pending", () => {
  server.use(http.get("/api/v1/sync/jobs", async () => {
    await delay(100);
    return HttpResponse.json({ items: [] });
  }));
  renderPage();
  expect(screen.getByTestId("sync-history-loading")).toBeInTheDocument();
});

test("renders an actionable empty history state", async () => {
  server.use(http.get("/api/v1/sync/jobs", () => HttpResponse.json({ items: [] })));
  renderPage();
  expect(await screen.findByText("尚無同步工作")).toBeInTheDocument();
  expect(screen.getByText("從上方選擇資料域並送出第一個持久化工作。")).toBeInTheDocument();
});

test("presents partial as caution, shows item errors, and resumes only unfinished items", async () => {
  const user = userEvent.setup();
  let resumed = false;
  server.use(
    http.get("/api/v1/health", () => HttpResponse.json(health("stale"))),
    http.get("/api/v1/sync/jobs", () => HttpResponse.json({ items: [summary("partial")] })),
    http.get("/api/v1/sync/jobs/:jobId", () => HttpResponse.json(detail(resumed ? "queued" : "partial"))),
    http.post("/api/v1/sync/jobs/:jobId/resume", () => {
      resumed = true;
      return HttpResponse.json(detail("queued"), { status: 202 });
    }),
  );
  renderPage();

  const partial = await screen.findByText("部分完成");
  expect(partial.closest(".ui-status")).toHaveClass("ui-status-caution");
  expect(screen.queryByText("成功")).not.toBeInTheDocument();
  expect((await screen.findAllByText(/Garmin sleep endpoint timeout/)).length).toBeGreaterThan(0);
  expect(screen.getByRole("button", { name: "先執行分析試跑" })).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "重試未完成項目" }));
  expect(await screen.findByText("未完成項目已重新排隊。")).toBeInTheDocument();
  expect(resumed).toBe(true);
});

test("requests running job cancellation at an item boundary", async () => {
  const user = userEvent.setup();
  let cancelled = false;
  server.use(
    http.get("/api/v1/sync/jobs", () => HttpResponse.json({ items: [summary("running")] })),
    http.get("/api/v1/sync/jobs/:jobId", () => HttpResponse.json(detail("running", {
      cancel_requested_at: cancelled ? "2026-07-24T01:03:00Z" : null,
    }))),
    http.post("/api/v1/sync/jobs/:jobId/cancel", () => {
      cancelled = true;
      return HttpResponse.json(detail("running", { cancel_requested_at: "2026-07-24T01:03:00Z" }), { status: 202 });
    }),
  );
  renderPage();

  await user.click(await screen.findByRole("button", { name: "在項目邊界取消" }));
  expect(await screen.findByText("已登記取消；會在目前項目結束後生效。")).toBeInTheDocument();
  await waitFor(() => expect(cancelled).toBe(true));
});

test("renders typed API errors without hiding the submit controls", async () => {
  server.use(http.get("/api/v1/sync/jobs", () => HttpResponse.json({
    error: {
      code: "schema_upgrade_required",
      message: "Database schema is older than this build.",
      details: {},
      request_id: "req-sync-test",
    },
  }, { status: 409 })));
  renderPage();

  expect(await screen.findByText("同步工作歷史無法載入")).toBeInTheDocument();
  expect(screen.getByText(/HTTP 409/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "同步每日資料" })).toBeInTheDocument();
});

test("shows missing analysis independently from empty job history", async () => {
  server.use(
    http.get("/api/v1/health", () => HttpResponse.json(health("missing"))),
    http.get("/api/v1/sync/jobs", () => HttpResponse.json({ items: [] })),
  );
  renderPage();
  expect(await screen.findByText("尚無同步工作")).toBeInTheDocument();
  expect(await screen.findByText("分析快照尚未建立")).toBeInTheDocument();
});

test("renders an unexpected non-JSON history failure without hiding controls", async () => {
  server.use(
    http.get(
      "/api/v1/sync/jobs",
      () => HttpResponse.text("not-json", { status: 500 }),
    ),
  );
  renderPage();
  expect(await screen.findByText("同步工作歷史無法載入")).toBeInTheDocument();
  expect(screen.getByText(/API request failed \(500\)/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "同步每日資料" })).toBeInTheDocument();
});
