import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { delay, http, HttpResponse } from "msw";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import { MetadataPage } from "./MetadataPage";
import { server } from "../../test/setup";

const activeType = {
  id: 1,
  name: "節奏跑",
  sport: "running",
  color: "#2563eb",
  active: true,
  sort_order: 10,
  usage_count: 7,
  created_at: "2026-07-01T00:00:00Z",
};
const archivedTag = {
  id: 2,
  name: "比賽",
  color: "#16a34a",
  active: false,
  usage_count: 4,
  created_at: "2026-07-01T00:00:00Z",
};

function renderMetadata() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <MetadataPage />
    </QueryClientProvider>,
  );
}

test("renders independent typed metadata lists and safe archive/reactivate actions", async () => {
  const user = userEvent.setup();
  const calls: string[] = [];
  server.use(
    http.get("/api/v1/activity-types", () => HttpResponse.json({ items: [activeType] })),
    http.get("/api/v1/tags", () => HttpResponse.json({ items: [archivedTag] })),
    http.delete("/api/v1/activity-types/1", () => {
      calls.push("archive-type");
      return HttpResponse.json({ id: 1, disposition: "archived", active: false, usage_count: 7 });
    }),
    http.patch("/api/v1/tags/2", () => {
      calls.push("reactivate-tag");
      return HttpResponse.json({ ...archivedTag, active: true });
    }),
  );
  renderMetadata();

  const typeItem = (await screen.findByText("節奏跑")).closest("li");
  expect(typeItem).not.toBeNull();
  await user.click(within(typeItem!).getByRole("button", { name: "封存" }));
  const dialog = screen.getByRole("dialog", { name: "確認封存" });
  expect(dialog).toHaveTextContent("仍被 7 筆活動引用");
  await user.click(within(dialog).getByRole("button", { name: "確認封存" }));
  await waitFor(() => expect(calls).toContain("archive-type"));
  expect(await screen.findByText("此分類仍被活動引用，已安全封存。")).toBeInTheDocument();

  const tagItem = screen.getByText("比賽").closest("li");
  expect(tagItem).not.toBeNull();
  await user.click(within(tagItem!).getByRole("button", { name: "重新啟用" }));
  await waitFor(() => expect(calls).toContain("reactivate-tag"));
});

test("supports empty metadata collections", async () => {
  server.use(
    http.get("/api/v1/activity-types", () => HttpResponse.json({ items: [] })),
    http.get("/api/v1/tags", () => HttpResponse.json({ items: [] })),
  );
  renderMetadata();
  expect(await screen.findByText("尚未建立活動類型")).toBeInTheDocument();
  expect(screen.getByText("尚未建立標籤")).toBeInTheDocument();
});

test("keeps the successful section available during a partial API failure", async () => {
  server.use(
    http.get("/api/v1/activity-types", () => HttpResponse.json({ error: { code: "type_failure", message: "type failure" } }, { status: 503 })),
    http.get("/api/v1/tags", () => HttpResponse.json({ items: [archivedTag] })),
  );
  renderMetadata();
  expect(await screen.findByText("部分分類資料無法載入，其餘管理功能仍可使用。")).toBeInTheDocument();
  expect(screen.getByText("比賽")).toBeInTheDocument();
  expect(screen.getByText("活動類型無法載入")).toBeInTheDocument();
});

test("shows loading skeletons for both independently loaded resources", () => {
  server.use(
    http.get("/api/v1/activity-types", async () => {
      await delay("infinite");
      return HttpResponse.json({ items: [] });
    }),
    http.get("/api/v1/tags", async () => {
      await delay("infinite");
      return HttpResponse.json({ items: [] });
    }),
  );
  const { container } = renderMetadata();
  expect(container.querySelectorAll("[aria-busy='true']")).toHaveLength(2);
});

test("surfaces typed mutation errors without hiding loaded data", async () => {
  const user = userEvent.setup();
  server.use(
    http.get("/api/v1/activity-types", () => HttpResponse.json({ items: [activeType] })),
    http.get("/api/v1/tags", () => HttpResponse.json({ items: [] })),
    http.post("/api/v1/tags", () => HttpResponse.json({
      error: {
        code: "tag_conflict",
        message: "標籤名稱已存在",
        details: { field: "name" },
        request_id: "req-meta-1",
      },
    }, { status: 409 })),
  );
  renderMetadata();
  await screen.findByText("節奏跑");
  const form = screen.getByRole("form", { name: "建立標籤" });
  await user.type(within(form).getByRole("textbox", { name: "名稱" }), "比賽");
  await user.click(within(form).getByRole("button", { name: "建立標籤" }));
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("HTTP 409");
  expect(alert).toHaveTextContent("標籤名稱已存在");
  expect(screen.getByText("節奏跑")).toBeInTheDocument();
});

test("edits metadata using labelled keyboard-accessible forms", async () => {
  const user = userEvent.setup();
  let updatedName = "";
  server.use(
    http.get("/api/v1/activity-types", () => HttpResponse.json({ items: [activeType] })),
    http.get("/api/v1/tags", () => HttpResponse.json({ items: [] })),
    http.patch("/api/v1/activity-types/1", async ({ request }) => {
      const body = await request.json() as { name: string };
      updatedName = body.name;
      return HttpResponse.json({ ...activeType, name: body.name });
    }),
  );
  renderMetadata();
  const item = (await screen.findByText("節奏跑")).closest("li");
  await user.click(within(item!).getByRole("button", { name: "編輯" }));
  const form = within(item!).getByRole("form", { name: "編輯活動類型 節奏跑" });
  const name = within(form).getByRole("textbox", { name: "名稱" });
  await user.clear(name);
  await user.type(name, "乳酸閾值跑");
  await user.tab();
  await user.click(within(form).getByRole("button", { name: "儲存" }));
  await waitFor(() => expect(updatedName).toBe("乳酸閾值跑"));
});

test("covers complete create, update, reactivate, and unreferenced delete workflows", async () => {
  const user = userEvent.setup();
  const archivedType = {
    ...activeType,
    id: 3,
    name: "舊類型",
    sport: null,
    color: null,
    active: false,
    sort_order: 0,
    usage_count: 0,
  };
  const activeTag = {
    ...archivedTag,
    id: 5,
    name: "重點",
    active: true,
    usage_count: 0,
  };
  const unusedArchivedTag = {
    ...archivedTag,
    id: 6,
    name: "舊標籤",
    color: null,
    active: false,
    usage_count: 0,
  };
  const calls: Array<{ method: string; path: string; body?: unknown }> = [];
  server.use(
    http.get("/api/v1/activity-types", () => HttpResponse.json({ items: [activeType, archivedType] })),
    http.get("/api/v1/tags", () => HttpResponse.json({ items: [activeTag, unusedArchivedTag] })),
    http.post("/api/v1/activity-types", async ({ request }) => {
      calls.push({ method: "POST", path: "type", body: await request.json() });
      return HttpResponse.json({ ...activeType, id: 7, name: "恢復跑" }, { status: 201 });
    }),
    http.post("/api/v1/tags", async ({ request }) => {
      calls.push({ method: "POST", path: "tag", body: await request.json() });
      return HttpResponse.json({ ...activeTag, id: 8, name: "雨天" }, { status: 201 });
    }),
    http.patch(/\/api\/v1\/activity-types\/(\d+)/, async ({ params, request }) => {
      const body = await request.json();
      calls.push({ method: "PATCH", path: `type/${String(params[0])}`, body });
      return HttpResponse.json({ ...(String(params[0]) === "3" ? archivedType : activeType), ...(body as object) });
    }),
    http.patch(/\/api\/v1\/tags\/(\d+)/, async ({ params, request }) => {
      const body = await request.json();
      calls.push({ method: "PATCH", path: `tag/${String(params[0])}`, body });
      return HttpResponse.json({ ...(String(params[0]) === "6" ? unusedArchivedTag : activeTag), ...(body as object) });
    }),
    http.delete(/\/api\/v1\/activity-types\/(\d+)/, ({ params }) => {
      calls.push({ method: "DELETE", path: `type/${String(params[0])}` });
      return HttpResponse.json({ id: Number(params[0]), disposition: "deleted", active: false, usage_count: 0 });
    }),
    http.delete(/\/api\/v1\/tags\/(\d+)/, ({ params }) => {
      calls.push({ method: "DELETE", path: `tag/${String(params[0])}` });
      return HttpResponse.json({ id: Number(params[0]), disposition: "deleted", active: false, usage_count: 0 });
    }),
  );
  renderMetadata();
  await screen.findByText("節奏跑");

  const createType = screen.getByRole("form", { name: "建立活動類型" });
  await user.type(within(createType).getByRole("textbox", { name: "名稱" }), "  恢復跑  ");
  await user.type(within(createType).getByRole("textbox", { name: "適用運動" }), " running ");
  await user.type(within(createType).getByRole("textbox", { name: "顏色" }), " #abcdef ");
  await user.clear(within(createType).getByRole("spinbutton", { name: "排序" }));
  await user.type(within(createType).getByRole("spinbutton", { name: "排序" }), "20");
  await user.click(within(createType).getByRole("button", { name: "建立活動類型" }));
  await waitFor(() => expect(calls).toContainEqual({
    method: "POST",
    path: "type",
    body: { name: "恢復跑", sport: "running", color: "#abcdef", sort_order: 20 },
  }));
  expect(screen.getByText("活動類型已建立。")).toBeInTheDocument();

  const createTag = screen.getByRole("form", { name: "建立標籤" });
  await user.type(within(createTag).getByRole("textbox", { name: "名稱" }), " 雨天 ");
  await user.type(within(createTag).getByRole("textbox", { name: "顏色" }), " ");
  await user.click(within(createTag).getByRole("button", { name: "建立標籤" }));
  await waitFor(() => expect(calls).toContainEqual({
    method: "POST",
    path: "tag",
    body: { name: "雨天", color: null },
  }));

  const typeRow = screen.getByText("節奏跑").closest("li") as HTMLElement;
  await user.click(within(typeRow).getByRole("button", { name: "編輯" }));
  const typeEditor = within(typeRow).getByRole("form", { name: "編輯活動類型 節奏跑" });
  await user.clear(within(typeEditor).getByRole("textbox", { name: "適用運動" }));
  await user.clear(within(typeEditor).getByRole("textbox", { name: "顏色" }));
  await user.clear(within(typeEditor).getByRole("spinbutton", { name: "排序" }));
  await user.type(within(typeEditor).getByRole("spinbutton", { name: "排序" }), "-5");
  await user.click(within(typeEditor).getByRole("button", { name: "儲存" }));
  await waitFor(() => expect(calls).toContainEqual({
    method: "PATCH",
    path: "type/1",
    body: { name: "節奏跑", sport: null, color: null, sort_order: -5 },
  }));

  const tagRow = screen.getByText("重點").closest("li") as HTMLElement;
  await user.click(within(tagRow).getByRole("button", { name: "編輯" }));
  let tagEditor = within(tagRow).getByRole("form", { name: "編輯標籤 重點" });
  await user.clear(within(tagEditor).getByRole("textbox", { name: "名稱" }));
  await user.type(within(tagEditor).getByRole("textbox", { name: "名稱" }), "品質");
  await user.clear(within(tagEditor).getByRole("textbox", { name: "顏色" }));
  await user.click(within(tagEditor).getByRole("button", { name: "儲存" }));
  await waitFor(() => expect(calls).toContainEqual({
    method: "PATCH",
    path: "tag/5",
    body: { name: "品質", color: null },
  }));

  await user.click(within(tagRow).getByRole("button", { name: "編輯" }));
  tagEditor = within(tagRow).getByRole("form", { name: "編輯標籤 重點" });
  await user.click(within(tagEditor).getByRole("button", { name: "取消" }));
  expect(within(tagRow).queryByRole("form")).not.toBeInTheDocument();

  const archivedTypeRow = screen.getByText("舊類型").closest("li") as HTMLElement;
  await user.click(within(archivedTypeRow).getByRole("button", { name: "重新啟用" }));
  await waitFor(() => expect(calls).toContainEqual({
    method: "PATCH",
    path: "type/3",
    body: { active: true },
  }));
  const archivedTagRow = screen.getByText("舊標籤").closest("li") as HTMLElement;
  await user.click(within(archivedTagRow).getByRole("button", { name: "重新啟用" }));
  await waitFor(() => expect(calls).toContainEqual({
    method: "PATCH",
    path: "tag/6",
    body: { active: true },
  }));

  await user.click(within(archivedTypeRow).getByRole("button", { name: "刪除" }));
  await user.click(screen.getByRole("button", { name: "取消" }));
  await user.click(within(archivedTypeRow).getByRole("button", { name: "刪除" }));
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await user.click(within(archivedTypeRow).getByRole("button", { name: "刪除" }));
  await user.click(screen.getByRole("button", { name: "確認刪除" }));
  await waitFor(() => expect(calls).toContainEqual({ method: "DELETE", path: "type/3" }));
  expect(await screen.findByText("未被引用的分類已刪除。")).toBeInTheDocument();

  await user.click(within(archivedTagRow).getByRole("button", { name: "刪除" }));
  await user.click(screen.getByRole("button", { name: "確認刪除" }));
  await waitFor(() => expect(calls).toContainEqual({ method: "DELETE", path: "tag/6" }));
});

test("retries an independently failed tag collection without hiding activity types", async () => {
  const user = userEvent.setup();
  let attempts = 0;
  server.use(
    http.get("/api/v1/activity-types", () => HttpResponse.json({ items: [activeType] })),
    http.get("/api/v1/tags", () => {
      attempts += 1;
      return attempts === 1
        ? HttpResponse.json({ error: { code: "tag_failure", message: "tag failure" } }, { status: 503 })
        : HttpResponse.json({ items: [archivedTag] });
    }),
  );
  renderMetadata();
  expect(await screen.findByText("標籤無法載入")).toBeInTheDocument();
  expect(screen.getByText("節奏跑")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "再試一次" }));
  expect(await screen.findByText("比賽")).toBeInTheDocument();
  expect(attempts).toBeGreaterThan(1);
});
