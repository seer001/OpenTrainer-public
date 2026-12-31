import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { delay, http, HttpResponse } from "msw";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { server } from "../../test/setup";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { SettingsPage } from "./SettingsPage";



const displayPreference = {
  key: "display",
  value: { schema_version: 1, theme: "dark", density: "comfortable", units: "metric", week_start: "monday", allow_osm_tiles: false },
  reasons: [],
};
const analysisPreference = {
  key: "analysis",
  value: {
    schema_version: 1,
    vo2max_correction_factor: 1,
    marathon_mileage_weeks: 26,
    marathon_long_run_weeks: 10,
    marathon_mileage_weight: 2 / 3,
  },
  reasons: [],
};

function baseHandlers() {
  return [
    http.get("/api/v1/preferences/display", () => HttpResponse.json(displayPreference)),
    http.get("/api/v1/preferences/analysis", () => HttpResponse.json(analysisPreference)),
    http.get("/api/v1/saved-views", () => HttpResponse.json({
      items: [
        { id: 1, name: "晨跑", view_type: "activities", config: {}, is_default: true },
        { id: 2, name: "週報", view_type: "report", config: {}, is_default: false },
      ],
    })),
    http.get("/api/v1/meta", () => HttpResponse.json({
      app_version: "0.2.0",
      schema_version: 24,
      required_schema_version: 24,
      migration_required: false,
      timezone: "Asia/Taipei",
      latest_sync: { ended_at: "2026-07-25T10:00:00Z" },
      algorithm_versions: {},
      build: { build_id: "build-test" },
      deployment: { artifact_type: "custom" },
    })),
    http.get("/api/v1/health", () => HttpResponse.json({
      capabilities: {
        sync: { state: "partial", last_success: null, reason: "pending_items" },
        backup: { state: "failed", last_success: null, reason: "checksum_mismatch" },
      },
    })),
  ];
}

function renderSettings() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <SettingsPage />
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

test("updates typed display and analysis preferences and dismisses notices", async () => {
  const user = userEvent.setup();
  const displayWrites: unknown[] = [];
  const analysisWrites: unknown[] = [];
  const matchMedia = vi.fn().mockReturnValue({ matches: true });
  Object.defineProperty(window, "matchMedia", { configurable: true, value: matchMedia });
  server.use(
    ...baseHandlers(),
    http.put("/api/v1/preferences/display", async ({ request }) => {
      const value = await request.json();
      displayWrites.push(value);
      return HttpResponse.json({ ...displayPreference, value });
    }),
    http.put("/api/v1/preferences/analysis", async ({ request }) => {
      const value = await request.json();
      analysisWrites.push(value);
      return HttpResponse.json({ ...analysisPreference, value });
    }),
  );
  renderSettings();

  expect(await screen.findByRole("heading", { name: "設定" })).toBeInTheDocument();
  expect(screen.getByText("晨跑")).toBeInTheDocument();
  expect(screen.getByText("活動 · 預設")).toBeInTheDocument();
  expect(screen.getByText("報告")).toBeInTheDocument();
  expect(screen.getByText(/custom/)).toBeInTheDocument();
  expect(screen.getByText(/演算法 未知/)).toBeInTheDocument();
  expect(screen.getByText(/同步：部分完成/)).toBeInTheDocument();
  expect(screen.getByText(/備份：失敗/)).toBeInTheDocument();

  await user.selectOptions(screen.getByLabelText("主題"), "system");
  await waitFor(() => expect(displayWrites.at(-1)).toMatchObject({ theme: "system" }));
  expect(document.documentElement.dataset.theme).toBe("light");
  await user.selectOptions(screen.getByLabelText("主題"), "dark");
  await waitFor(() => expect(displayWrites.at(-1)).toMatchObject({ theme: "dark" }));
  await user.selectOptions(screen.getByLabelText("密度"), "compact");
  await waitFor(() => expect(displayWrites.at(-1)).toMatchObject({ density: "compact" }));
  const osmConsent = screen.getByLabelText("允許 OpenStreetMap 外部圖磚並記住");
  expect(osmConsent).not.toBeChecked();
  await user.click(osmConsent);
  await waitFor(() => expect(displayWrites.at(-1)).toMatchObject({ allow_osm_tiles: true }));
  expect(screen.getByText(/圖磚座標/)).toBeInTheDocument();

  const correction = screen.getByRole("spinbutton", { name: "VO₂max 修正係數" });
  await user.clear(correction);
  await user.type(correction, "1.08");
  await user.click(screen.getByRole("button", { name: "儲存分析設定" }));
  await waitFor(() => expect(analysisWrites.at(-1)).toMatchObject({ vo2max_correction_factor: 1.08 }));
  expect(screen.getByText("分析快照已過期")).toBeInTheDocument();

  const notice = screen.getByText("分析設定已儲存").closest("[role='status']");
  expect(notice).not.toBeNull();
  await user.click(within(notice as HTMLElement).getByRole("button", { name: "關閉通知" }));
  expect(screen.queryByText("分析設定已儲存")).not.toBeInTheDocument();
});

test("validates imports and handles duplicate, successful, and typed-error responses", async () => {
  const uploaded: string[] = [];
  server.use(
    ...baseHandlers(),
    http.post(/\/api\/v1\/import\/(fit|gpx|tcx)/, ({ request }) => {
      const name = new URL(request.url).searchParams.get("filename") ?? "";
      uploaded.push(name);
      if (name === "duplicate.fit") return HttpResponse.json({ status: "duplicate", activity_id: null });
      if (name === "bad.gpx") {
        return HttpResponse.json({
          error: { code: "invalid_import", message: "內容格式錯誤", details: {}, request_id: "req-import" },
        }, { status: 422 });
      }
      return HttpResponse.json({ status: "imported", activity_id: 42 });
    }),
  );
  renderSettings();
  await screen.findByRole("heading", { name: "設定" });
  const input = screen.getByLabelText("選擇活動檔案") as HTMLInputElement;

  fireEvent.change(input, { target: { files: [] } });
  fireEvent.change(input, {
    target: { files: [new File(["not xml"], "notes.txt", { type: "text/plain" })] },
  });
  expect(screen.getByText(/只接受 FIT、GPX 或 TCX/)).toBeInTheDocument();

  const oversized = new File(["x"], "oversized.fit", { type: "application/octet-stream" });
  Object.defineProperty(oversized, "size", { configurable: true, value: 26 * 1024 * 1024 });
  fireEvent.change(input, { target: { files: [oversized] } });
  expect(screen.getByText("檔案超過 25 MiB 上限。")).toBeInTheDocument();

  fireEvent.change(input, {
    target: { files: [new File(["fit"], "duplicate.fit", { type: "application/octet-stream" })] },
  });
  expect(await screen.findByText(/資料未重複寫入/)).toBeInTheDocument();
  fireEvent.change(input, {
    target: { files: [new File(["<gpx/>"], "route.gpx", { type: "application/gpx+xml" })] },
  });
  expect(await screen.findByText("匯入完成：活動 #42")).toBeInTheDocument();
  expect(screen.getByText("分析快照已過期")).toBeInTheDocument();
  fireEvent.change(input, {
    target: { files: [new File(["bad"], "bad.gpx", { type: "application/gpx+xml" })] },
  });
  expect(await screen.findByText(/內容格式錯誤/)).toBeInTheDocument();
  expect(uploaded).toEqual(["duplicate.fit", "route.gpx", "bad.gpx"]);
});

test("keeps preference failures, runtime failures, and freshness failures actionable", async () => {
  const user = userEvent.setup();
  let preferenceAttempts = 0;
  let healthAttempts = 0;
  server.use(
    http.get("/api/v1/preferences/display", () => {
      preferenceAttempts += 1;
      return preferenceAttempts === 1
        ? HttpResponse.json({ error: { code: "display_failed", message: "display failed" } }, { status: 503 })
        : HttpResponse.json(displayPreference);
    }),
    http.get("/api/v1/preferences/analysis", () => HttpResponse.json(analysisPreference)),
    http.get("/api/v1/saved-views", () => HttpResponse.json({ items: [] })),
    http.get("/api/v1/meta", () => HttpResponse.json({ error: { code: "meta_failed", message: "meta failed" } }, { status: 500 })),
    http.get("/api/v1/health", () => {
      healthAttempts += 1;
      return healthAttempts === 1
        ? HttpResponse.json({ error: { code: "health_failed", message: "health failed" } }, { status: 500 })
        : HttpResponse.json({ capabilities: {} });
    }),
  );
  renderSettings();
  expect(await screen.findByText("設定無法載入")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "再試一次" }));
  expect(await screen.findByRole("heading", { name: "設定" })).toBeInTheDocument();
  expect(screen.getByText("尚無已儲存檢視")).toBeInTheDocument();
  expect(screen.getByText("無法讀取建置來源")).toBeInTheDocument();
  expect(screen.getByText("無法讀取資料新鮮度")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "重試" }));
  await waitFor(() => expect(healthAttempts).toBeGreaterThan(1));
});

test("shows the preference loading state while required resources are pending", () => {
  server.use(
    http.get("/api/v1/preferences/display", async () => {
      await delay("infinite");
      return HttpResponse.json(displayPreference);
    }),
    http.get("/api/v1/preferences/analysis", () => HttpResponse.json(analysisPreference)),
    http.get("/api/v1/saved-views", () => HttpResponse.json({ items: [] })),
    http.get("/api/v1/meta", async () => {
      await delay("infinite");
      return HttpResponse.json({});
    }),
    http.get("/api/v1/health", async () => {
      await delay("infinite");
      return HttpResponse.json({});
    }),
  );
  const { container } = renderSettings();
  expect(container.querySelectorAll(".ui-skeleton")).toHaveLength(2);
});
