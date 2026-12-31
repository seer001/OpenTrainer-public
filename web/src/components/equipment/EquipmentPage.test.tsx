import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { delay, http, HttpResponse } from "msw";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import { server } from "../../test/setup";
import { EquipmentPage } from "./EquipmentPage";

const activeItem = {
  id: 9,
  category_id: 1,
  category: "跑鞋",
  name: "Daily Trainer",
  brand: "Local",
  active: true,
  initial_distance_m: 10_000,
  activity_distance_m: 150_000,
  total_distance_m: 160_000,
  activity_duration_s: 7_200,
  total_duration_s: 10_800,
  max_distance_m: 100_000,
  max_duration_s: 7_200,
  purchased_at: "2026-06-01",
  retired_at: null,
  notes: "藍色",
  default_sports: ["running"],
};
const retiredItem = {
  id: 10,
  category_id: 1,
  category: "跑鞋",
  name: "Old Pair",
  brand: null,
  active: false,
  initial_distance_m: 0,
  activity_distance_m: null,
  total_distance_m: null,
  activity_duration_s: null,
  total_duration_s: null,
  max_distance_m: null,
  max_duration_s: null,
  purchased_at: null,
  retired_at: "2026-07-01",
  notes: null,
  default_sports: [],
};
const category = {
  id: 1,
  name: "跑鞋",
  selection_mode: "multiple",
  sports: [],
  items: [activeItem, retiredItem],
};

function renderEquipment() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <EquipmentPage />
    </QueryClientProvider>,
  );
}

test("creates and edits categories and items with the complete lifecycle payload", async () => {
  const user = userEvent.setup();
  const categoryCreates: unknown[] = [];
  const categoryPatches: unknown[] = [];
  const itemCreates: unknown[] = [];
  const itemPatches: Array<{ id: string; body: unknown }> = [];
  server.use(
    http.get("/api/v1/equipment/categories", () => HttpResponse.json({ items: [category] })),
    http.post("/api/v1/equipment/categories", async ({ request }) => {
      categoryCreates.push(await request.json());
      return HttpResponse.json(category, { status: 201 });
    }),
    http.patch("/api/v1/equipment/categories/1", async ({ request }) => {
      categoryPatches.push(await request.json());
      return HttpResponse.json(category);
    }),
    http.post("/api/v1/equipment/items", async ({ request }) => {
      itemCreates.push(await request.json());
      return HttpResponse.json(activeItem, { status: 201 });
    }),
    http.patch(/\/api\/v1\/equipment\/items\/(\d+)/, async ({ params, request }) => {
      const body = await request.json();
      itemPatches.push({ id: String(params[0]), body });
      return HttpResponse.json({ ...(String(params[0]) === "10" ? retiredItem : activeItem), ...(body as object) });
    }),
  );
  renderEquipment();
  expect(await screen.findByText("Daily Trainer")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "跑鞋" }).parentElement).toHaveTextContent("複選 · 所有運動");
  expect(screen.getByTitle("已使用 100% 里程")).toBeInTheDocument();
  expect(screen.getByTitle("已使用 100% 時間")).toBeInTheDocument();
  expect(screen.getByText("無里程上限")).toBeInTheDocument();
  expect(screen.getByText("無時間上限")).toBeInTheDocument();
  expect(screen.getByText(/品牌未填 · 購買日未填/)).toBeInTheDocument();

  const createCategory = screen.getByRole("form", { name: "建立裝備分類" });
  await user.type(within(createCategory).getByRole("textbox", { name: "名稱" }), "單車");
  await user.type(within(createCategory).getByRole("textbox", { name: "適用運動" }), "cycling, cycling, running");
  await user.selectOptions(within(createCategory).getByRole("combobox", { name: "選取模式" }), "multiple");
  await user.click(within(createCategory).getByRole("button", { name: "建立分類" }));
  await waitFor(() => expect(categoryCreates).toEqual([{
    name: "單車",
    selection_mode: "multiple",
    sports: ["cycling", "running"],
  }]));
  expect(await screen.findByText("裝備分類已建立")).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "編輯分類" }));
  let categoryEditor = screen.getByRole("form", { name: "編輯分類 跑鞋" });
  await user.clear(within(categoryEditor).getByRole("textbox", { name: "名稱" }));
  await user.type(within(categoryEditor).getByRole("textbox", { name: "名稱" }), "公路跑鞋");
  await user.type(within(categoryEditor).getByRole("textbox", { name: "適用運動" }), "running");
  await user.selectOptions(within(categoryEditor).getByRole("combobox", { name: "選取模式" }), "single");
  await user.click(within(categoryEditor).getByRole("button", { name: "儲存分類" }));
  await waitFor(() => expect(categoryPatches.at(-1)).toEqual({
    name: "公路跑鞋",
    selection_mode: "single",
    sports: ["running"],
  }));

  await user.click(screen.getByRole("button", { name: "編輯分類" }));
  categoryEditor = screen.getByRole("form", { name: "編輯分類 跑鞋" });
  await user.click(within(categoryEditor).getByRole("button", { name: "取消" }));
  expect(screen.queryByRole("form", { name: "編輯分類 跑鞋" })).not.toBeInTheDocument();

  const itemCreate = screen.getByRole("form", { name: "建立項目 跑鞋" });
  await user.type(within(itemCreate).getByRole("textbox", { name: "名稱" }), "Race Shoe");
  await user.type(within(itemCreate).getByRole("textbox", { name: "品牌" }), "Fast");
  await user.type(within(itemCreate).getByRole("textbox", { name: "預設運動" }), "running, trail");
  await user.type(within(itemCreate).getByRole("spinbutton", { name: "里程上限（公里）" }), "500");
  await user.type(within(itemCreate).getByRole("spinbutton", { name: "時間上限（小時）" }), "60");
  await user.type(within(itemCreate).getByLabelText("購買日期"), "2026-07-20");
  await user.type(within(itemCreate).getByRole("textbox", { name: "備註" }), "比賽用");
  await user.click(within(itemCreate).getByRole("button", { name: "建立項目" }));
  await waitFor(() => expect(itemCreates.at(-1)).toEqual({
    category_id: 1,
    name: "Race Shoe",
    brand: "Fast",
    initial_distance_m: 0,
    max_distance_m: 500_000,
    max_duration_s: 216_000,
    purchased_at: "2026-07-20",
    notes: "比賽用",
    default_sports: ["running", "trail"],
  }));

  const activeRow = screen.getByText("Daily Trainer").closest(".equipment-row") as HTMLElement;
  expect(activeRow).not.toBeNull();
  await user.click(within(activeRow).getByRole("button", { name: "編輯" }));
  let itemEditor = within(activeRow).getByRole("form", { name: "編輯項目 Daily Trainer" });
  await user.clear(within(itemEditor).getByRole("textbox", { name: "名稱" }));
  await user.type(within(itemEditor).getByRole("textbox", { name: "名稱" }), "Daily 2");
  await user.clear(within(itemEditor).getByRole("textbox", { name: "品牌" }));
  await user.clear(within(itemEditor).getByRole("textbox", { name: "預設運動" }));
  await user.type(within(itemEditor).getByRole("textbox", { name: "預設運動" }), "trail");
  await user.clear(within(itemEditor).getByRole("spinbutton", { name: "里程上限（公里）" }));
  await user.clear(within(itemEditor).getByRole("spinbutton", { name: "時間上限（小時）" }));
  await user.clear(within(itemEditor).getByLabelText("購買日期"));
  await user.clear(within(itemEditor).getByRole("textbox", { name: "備註" }));
  await user.click(within(itemEditor).getByRole("button", { name: "儲存項目" }));
  await waitFor(() => expect(itemPatches.at(-1)).toEqual({
    id: "9",
    body: {
      name: "Daily 2",
      brand: null,
      default_sports: ["trail"],
      max_distance_m: null,
      max_duration_s: null,
      purchased_at: null,
      notes: null,
    },
  }));

  await user.click(within(activeRow).getByRole("button", { name: "編輯" }));
  itemEditor = within(activeRow).getByRole("form", { name: "編輯項目 Daily Trainer" });
  await user.click(within(itemEditor).getByRole("button", { name: "取消" }));
  expect(within(activeRow).queryByRole("form")).not.toBeInTheDocument();

  await user.click(within(activeRow).getByRole("button", { name: "停用" }));
  await user.click(screen.getByRole("button", { name: "取消" }));
  expect(screen.queryByRole("dialog", { name: "停用裝備？" })).not.toBeInTheDocument();
  await user.click(within(activeRow).getByRole("button", { name: "停用" }));
  await user.click(screen.getByRole("button", { name: "確認停用" }));
  await waitFor(() => expect(itemPatches.at(-1)).toEqual({ id: "9", body: { active: false } }));

  const retiredRow = screen.getByText("Old Pair").closest(".equipment-row") as HTMLElement;
  await user.click(within(retiredRow).getByRole("button", { name: "重新啟用" }));
  await waitFor(() => expect(itemPatches.at(-1)).toEqual({
    id: "10",
    body: { active: true, retired_at: null },
  }));
});

test("renders loading, empty, fetch error, and typed mutation error states", async () => {
  server.use(http.get("/api/v1/equipment/categories", async () => {
    await delay("infinite");
    return HttpResponse.json({ items: [] });
  }));
  const pending = renderEquipment();
  expect(pending.container.querySelectorAll(".ui-skeleton")).toHaveLength(2);
  pending.unmount();

  server.resetHandlers();
  server.use(http.get("/api/v1/equipment/categories", () => HttpResponse.json({ items: [] })));
  const empty = renderEquipment();
  expect(await screen.findByText("尚未建立裝備分類")).toBeInTheDocument();
  empty.unmount();

  server.resetHandlers();
  server.use(http.get("/api/v1/equipment/categories", () => HttpResponse.json({
    error: { code: "equipment_failed", message: "equipment unavailable" },
  }, { status: 503 })));
  const failed = renderEquipment();
  expect(await screen.findByText("裝備無法載入")).toBeInTheDocument();
  failed.unmount();

  const user = userEvent.setup();
  server.resetHandlers();
  server.use(
    http.get("/api/v1/equipment/categories", () => HttpResponse.json({ items: [category] })),
    http.post("/api/v1/equipment/categories", () => HttpResponse.json({
      error: { code: "category_conflict", message: "分類名稱重複", details: {}, request_id: "req-equipment" },
    }, { status: 409 })),
  );
  renderEquipment();
  const form = await screen.findByRole("form", { name: "建立裝備分類" });
  await user.type(within(form).getByRole("textbox", { name: "名稱" }), "跑鞋");
  await user.click(within(form).getByRole("button", { name: "建立分類" }));
  expect(await screen.findByText(/分類名稱重複/)).toBeInTheDocument();
});
