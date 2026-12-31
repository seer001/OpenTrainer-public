import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { BrowserRouter } from "react-router-dom";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import { DataBrowser, mapSavedViewConfig } from "./DataBrowser";
import { calculatePeriodRange } from "./PeriodNavigator";
import { server } from "../../test/setup";
import { ThemeProvider } from "../../theme/ThemeProvider";

const activity = { id: 1, date: "2026-07-12", start_time: "2026-07-12T07:00:00Z", sport: "running", title: "Morning Run", distance_m: 10000, duration_s: 3000, pace_s_per_km: 300, load: 82, excluded: false, tags: [], equipment: [] };
const filterOptions = {
  sports: ["running", "cycling", "rowing"],
  activity_types: [{ id: 1, name: "tempo", sport: "running", color: null, active: true, sort_order: 0, usage_count: 2, created_at: "now" }],
  tags: [{ id: 1, name: "quality", color: null, active: true, usage_count: 2, created_at: "now" }],
  equipment: [{ id: 1, name: "daily trainer", category: "shoes", brand: null }],
};

function renderBrowser(withEmptySavedViews = true, path = "/activities", withFilterOptions = true) {
  window.history.pushState({}, "", path);
  if (withEmptySavedViews) server.use(http.get(/\/api\/v1\/saved-views/, () => HttpResponse.json({ items: [] })));
  if (withFilterOptions) server.use(http.get("/api/v1/activities/filter-options", () => HttpResponse.json(filterOptions)));
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<ThemeProvider><QueryClientProvider client={queryClient}><BrowserRouter><DataBrowser /></BrowserRouter></QueryClientProvider></ThemeProvider>, { wrapper: ({ children }) => <>{children}</> });
}

test("uses server paging, filter, sort, search, and opens rows with keyboard", async () => {
  const user = userEvent.setup();
  const requests: URL[] = [];
  server.use(http.get(/\/api\/v1\/activities\/calendar/, () => HttpResponse.json({ from: "2026-07-06", to: "2026-07-12", days: [] })), http.get(/\/api\/v1\/activities(?:\?|$)/, ({ request }) => { const url = new URL(request.url); requests.push(url); return HttpResponse.json({ items: [activity], page: Number(url.searchParams.get("page") ?? 1), page_size: Number(url.searchParams.get("page_size") ?? 25), total: 51 }); }));
  renderBrowser();
  expect(await screen.findByText("Morning Run")).toBeInTheDocument();
  await user.selectOptions(screen.getByLabelText("運動"), ["running", "rowing"]);
  await user.selectOptions(screen.getByLabelText("排序"), "load_desc");
  await user.type(screen.getByPlaceholderText("標題、運動…"), "tempo");
  await waitFor(() => expect(requests.some((url) => url.searchParams.get("search") === "tempo" && url.searchParams.getAll("sports").join(",") === "running,rowing" && url.searchParams.get("sort") === "load_desc")).toBe(true));
  expect(screen.getByRole("option", { name: "划船" })).toBeInTheDocument();
  screen.getByText("Morning Run").closest("tr")?.focus();
  await user.keyboard("{Enter}");
  expect(window.location.pathname).toBe("/activities/1");
});

test("supports the empty state without changing table layout", async () => {
  server.use(http.get(/\/api\/v1\/activities\/calendar/, () => HttpResponse.json({ from: "2026-07-06", to: "2026-07-12", days: [] })), http.get(/\/api\/v1\/activities(?:\?|$)/, () => HttpResponse.json({ items: [], page: 1, page_size: 25, total: 0 })));
  renderBrowser();
  expect(await screen.findByText("沒有符合條件的活動")).toBeInTheDocument();
});

test("exposes list loading and an unexpected non-JSON failure", async () => {
  server.use(
    http.get(/\/api\/v1\/activities\/calendar/, () => HttpResponse.json({
      from: "2026-07-06",
      to: "2026-07-12",
      days: [],
    })),
    http.get(/\/api\/v1\/activities(?:\?|$)/, async () => {
      await new Promise(() => undefined);
      return HttpResponse.json({});
    }),
  );
  const pending = renderBrowser();
  expect(pending.container.querySelector(".ui-skeleton")).toBeInTheDocument();
  pending.unmount();

  server.resetHandlers();
  server.use(
    http.get(/\/api\/v1\/activities\/calendar/, () => HttpResponse.json({
      from: "2026-07-06",
      to: "2026-07-12",
      days: [],
    })),
    http.get(/\/api\/v1\/activities(?:\?|$)/, () => (
      HttpResponse.text("not-json", { status: 500 })
    )),
  );
  renderBrowser();
  expect(await screen.findByRole("alert")).toHaveTextContent("活動 API 暫時無法使用");
});

test("shows an explicit API error state", async () => {
  server.use(http.get(/\/api\/v1\/activities\/calendar/, () => HttpResponse.json({ from: "2026-07-06", to: "2026-07-12", days: [] })), http.get(/\/api\/v1\/activities(?:\?|$)/, () => HttpResponse.json({ error: { code: "server_error" } }, { status: 500 })));
  renderBrowser();
  expect(await screen.findByRole("alert")).toHaveTextContent("活動 API 暫時無法使用");
});

test("keeps repeated multi-value filters in the URL and request round-trip", async () => {
  const requests: URL[] = [];
  server.use(
    http.get(/\/api\/v1\/activities\/calendar/, () => HttpResponse.json({ from: "2026-07-06", to: "2026-07-12", days: [] })),
    http.get(/\/api\/v1\/activities(?:\?|$)/, ({ request }) => {
      requests.push(new URL(request.url));
      return HttpResponse.json({ items: [], page: 1, page_size: 25, total: 0 });
    }),
  );
  renderBrowser(true, "/activities?sports=running&sports=rowing&tags=quality&tags=race");

  await waitFor(() => expect(requests.some((url) => (
    url.searchParams.getAll("sports").join(",") === "running,rowing"
    && url.searchParams.getAll("tags").join(",") === "quality,race"
  ))).toBe(true));
  expect((screen.getByLabelText("運動") as HTMLSelectElement).selectedOptions).toHaveLength(2);
  expect((screen.getByLabelText("標籤") as HTMLSelectElement).selectedOptions).toHaveLength(2);
});

test("degrades only filter options when their API fails", async () => {
  server.use(
    http.get("/api/v1/activities/filter-options", () => HttpResponse.json({ error: { code: "metadata_unavailable", message: "metadata unavailable" } }, { status: 503 })),
    http.get(/\/api\/v1\/activities\/calendar/, () => HttpResponse.json({ from: "2026-07-06", to: "2026-07-12", days: [] })),
    http.get(/\/api\/v1\/activities(?:\?|$)/, () => HttpResponse.json({ items: [activity], page: 1, page_size: 25, total: 1 })),
  );
  renderBrowser(true, "/activities", false);

  expect(await screen.findByText("Morning Run")).toBeInTheDocument();
  expect(await screen.findByRole("alert")).toHaveTextContent("部分篩選資料無法載入");
});

test("maps URL state to the typed saved-view DTO without persisting the page", () => {
  const params = new URLSearchParams(
    "period=custom&anchor=2026-07-12&from=2026-07-01&to=2026-07-12&page=9&page_size=100&sports=running&activity_types=tempo&tags=quality&tags=race-specific&distance_min_m=5000&include_excluded=true",
  );
  const range = calculatePeriodRange("custom", "2026-07-12", "2026-07-01", "2026-07-12");
  const config = mapSavedViewConfig(params, range, "compact", { load: false }, ["date", "load"]);

  expect(config).toMatchObject({
    period: "custom",
    anchor: "2026-07-12",
    from: "2026-07-01",
    to: "2026-07-12",
    sports: ["running"],
    activity_types: ["tempo"],
    tags: ["quality", "race-specific"],
    distance_min_m: 5000,
    include_excluded: true,
    density: "compact",
  });
  expect(config).not.toHaveProperty("page");
});

test("round-trips saved view arrays, numbers, booleans, and layout", async () => {
  const user = userEvent.setup();
  const savedConfig = {
    schema_version: 1,
    period: "custom",
    anchor: "2026-07-12",
    from: "2026-07-01",
    to: "2026-07-12",
    search: "tempo",
    sports: ["running"],
    activity_types: ["tempo"],
    tags: ["quality", "race-specific"],
    equipment: ["daily trainer"],
    distance_min_m: 5000,
    include_excluded: true,
    sort: "load_desc",
    page_size: 100,
    column_visibility: { date: true, load: false },
    column_order: ["date", "load"],
    density: "compact",
  };
  server.use(
    http.get(/\/api\/v1\/saved-views/, () => HttpResponse.json({ items: [{ id: 1, view_type: "activities", name: "Tempo view", config: savedConfig, schema_version: 1, is_default: false, created_at: "now", updated_at: "now" }] })),
    http.get(/\/api\/v1\/activities\/calendar/, () => HttpResponse.json({ from: "2026-07-01", to: "2026-07-12", days: [] })),
    http.get(/\/api\/v1\/activities(?:\?|$)/, () => HttpResponse.json({ items: [], page: 1, page_size: 100, total: 0 })),
  );
  renderBrowser(false);

  await user.click(screen.getByText("已儲存檢視"));
  await user.click(await screen.findByRole("button", { name: "載入 Tempo view" }));
  await waitFor(() => {
    const params = new URLSearchParams(window.location.search);
    expect(params.getAll("sports")).toEqual(["running"]);
    expect(params.getAll("activity_types")).toEqual(["tempo"]);
    expect(params.getAll("tags")).toEqual(["quality", "race-specific"]);
    expect(params.get("distance_min_m")).toBe("5000");
    expect(params.get("include_excluded")).toBe("true");
    expect(params.get("page_size")).toBe("100");
    expect(params.get("page")).toBe("1");
  });
});

test("renames, updates, duplicates, defaults, and deletes a saved view", async () => {
  const user = userEvent.setup();
  const calls: string[] = [];
  const view = {
    id: 1,
    view_type: "activities",
    name: "Tempo view",
    config: {
      schema_version: 1,
      period: "week",
      search: "",
      include_excluded: false,
      sort: "date_desc",
      page_size: 25,
      column_visibility: {},
      column_order: [],
      density: "comfortable",
    },
    schema_version: 1,
    is_default: false,
    created_at: "now",
    updated_at: "now",
  };
  server.use(
    http.get("/api/v1/saved-views", () => HttpResponse.json({ items: [view] })),
    http.put("/api/v1/saved-views/1", () => { calls.push("update"); return HttpResponse.json(view); }),
    http.patch("/api/v1/saved-views/1/rename", () => { calls.push("rename"); return HttpResponse.json({ ...view, name: "快速課表" }); }),
    http.post("/api/v1/saved-views/1/duplicate", () => { calls.push("duplicate"); return HttpResponse.json({ ...view, id: 2, name: "Tempo view 副本" }); }),
    http.post("/api/v1/saved-views/1/default", () => { calls.push("default"); return HttpResponse.json({ ...view, is_default: true }); }),
    http.delete("/api/v1/saved-views/1", () => { calls.push("delete"); return HttpResponse.json({ deleted: true, id: 1 }); }),
    http.get(/\/api\/v1\/activities\/calendar/, () => HttpResponse.json({ from: "2026-07-06", to: "2026-07-12", days: [] })),
    http.get(/\/api\/v1\/activities(?:\?|$)/, () => HttpResponse.json({ items: [], page: 1, page_size: 25, total: 0 })),
  );
  renderBrowser(false);
  await user.click(screen.getByText("已儲存檢視"));
  const row = (await screen.findByRole("button", { name: "載入 Tempo view" })).closest("article");
  expect(row).not.toBeNull();
  const controls = within(row!);

  await user.click(controls.getByRole("button", { name: "更新" }));
  await waitFor(() => expect(calls).toContain("update"));
  await user.click(controls.getByRole("button", { name: "重新命名" }));
  const rename = controls.getByRole("textbox", { name: "新名稱" });
  await user.clear(rename);
  await user.type(rename, "快速課表");
  await user.click(controls.getByRole("button", { name: "儲存名稱" }));
  await waitFor(() => expect(calls).toContain("rename"));
  await user.click(controls.getByRole("button", { name: "建立副本" }));
  await user.click(within(controls.getByRole("form", { name: "建立 Tempo view 的副本" })).getByRole("button", { name: "建立副本" }));
  await waitFor(() => expect(calls).toContain("duplicate"));
  await user.click(controls.getByRole("button", { name: "設為預設" }));
  await waitFor(() => expect(calls).toContain("default"));
  await user.click(controls.getByRole("button", { name: "刪除" }));
  await user.click(controls.getByRole("button", { name: "確認刪除" }));
  await waitFor(() => expect(calls).toEqual(expect.arrayContaining(["update", "rename", "duplicate", "default", "delete"])));
});

test("shows the typed saved-view mutation error", async () => {
  const user = userEvent.setup();
  const view = {
    id: 1,
    view_type: "activities",
    name: "Tempo view",
    config: { schema_version: 1, period: "week", search: "", include_excluded: false, sort: "date_desc", page_size: 25, column_visibility: {}, column_order: [], density: "comfortable" },
    schema_version: 1,
    is_default: false,
    created_at: "now",
    updated_at: "now",
  };
  server.use(
    http.get("/api/v1/saved-views", () => HttpResponse.json({ items: [view] })),
    http.put("/api/v1/saved-views/1", () => HttpResponse.json({ error: { code: "invalid_view", message: "檢視內容無效", details: {}, request_id: "req-1" } }, { status: 422 })),
    http.get(/\/api\/v1\/activities\/calendar/, () => HttpResponse.json({ from: "2026-07-06", to: "2026-07-12", days: [] })),
    http.get(/\/api\/v1\/activities(?:\?|$)/, () => HttpResponse.json({ items: [], page: 1, page_size: 25, total: 0 })),
  );
  renderBrowser(false);
  await user.click(screen.getByText("已儲存檢視"));
  await user.click(await screen.findByRole("button", { name: "更新" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("HTTP 422");
  expect(screen.getByRole("alert")).toHaveTextContent("檢視內容無效");
});

test("the log and the list are alternatives, not two tables on one page", async () => {
  // The log answers "how was that week arranged" and the list answers "which
  // ones match". Stacking them meant scrolling past a month of days to reach
  // a filtered result — and the same activity appeared in two tables.
  const user = userEvent.setup();
  server.use(
    http.get(/\/api\/v1\/activities\/calendar/, () =>
      HttpResponse.json({
        from: "2026-07-06",
        to: "2026-07-12",
        days: [
          {
            date: "2026-07-12",
            summary: { activity_count: 0, distance_m: 0, duration_s: 0, load: 0 },
            activities: [],
            planned_workouts: [],
          },
        ],
      }),
    ),
    http.get(/\/api\/v1\/activities(?:\?|$)/, () =>
      HttpResponse.json({ items: [activity], page: 1, page_size: 25, total: 1 }),
    ),
  );
  renderBrowser();

  expect(await screen.findByText("Morning Run")).toBeInTheDocument();
  expect(document.querySelector(".training-log")).toBeNull();

  await user.click(screen.getByRole("button", { name: "訓練日誌" }));
  expect(await screen.findByText("訓練日誌 · 含休息日與每週小計")).toBeInTheDocument();
  expect(screen.queryByText("Morning Run")).not.toBeInTheDocument();
});
