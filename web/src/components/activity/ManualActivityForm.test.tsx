import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { expect, test, vi } from "vitest";

import { ManualActivityForm } from "./ManualActivityForm";
import { server } from "../../test/setup";

function renderForm() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ManualActivityForm onClose={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

test("blank optional fields are omitted rather than sent as zero", async () => {
  let sent: Record<string, unknown> | null = null;
  server.use(
    http.post("/api/v1/activities", async ({ request }) => {
      sent = (await request.json()) as Record<string, unknown>;
      return HttpResponse.json({ activity_id: 7, possible_duplicate_of: null }, { status: 201 });
    }),
  );
  const user = userEvent.setup();
  renderForm();

  await user.type(screen.getByLabelText("時長（分鐘）"), "45");
  await user.click(screen.getByRole("button", { name: "新增活動" }));

  await screen.findByText(/已新增活動 #7/);
  expect(sent).toMatchObject({ sport: "running", duration_s: 2700 });
  // A distance that was never recorded is absent, not zero.
  expect(sent).not.toHaveProperty("distance_m");
  expect(sent).not.toHaveProperty("avg_hr");
});

test("minutes and kilometres are converted to the units the API stores", async () => {
  let sent: Record<string, unknown> | null = null;
  server.use(
    http.post("/api/v1/activities", async ({ request }) => {
      sent = (await request.json()) as Record<string, unknown>;
      return HttpResponse.json({ activity_id: 7, possible_duplicate_of: null }, { status: 201 });
    }),
  );
  const user = userEvent.setup();
  renderForm();

  await user.type(screen.getByLabelText("時長（分鐘）"), "45");
  await user.type(screen.getByLabelText("距離（公里）"), "10.5");
  await user.click(screen.getByRole("button", { name: "新增活動" }));

  await screen.findByText(/已新增活動/);
  expect(sent).toMatchObject({ duration_s: 2700, distance_m: 10500 });
});

test("a likely duplicate is surfaced with a link, and the entry is still kept", async () => {
  server.use(
    http.post("/api/v1/activities", () =>
      HttpResponse.json({ activity_id: 8, possible_duplicate_of: 3 }, { status: 201 }),
    ),
  );
  const user = userEvent.setup();
  renderForm();

  await user.type(screen.getByLabelText("時長（分鐘）"), "60");
  await user.click(screen.getByRole("button", { name: "新增活動" }));

  expect(await screen.findByText("可能與既有活動重複")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "#3" })).toHaveAttribute("href", "/activities/3");
  expect(screen.getByText(/已新增活動 #8/)).toBeInTheDocument();
});

test("a rejected entry surfaces the server's reason", async () => {
  server.use(
    http.post("/api/v1/activities", () =>
      HttpResponse.json(
        {
          error: {
            code: "invalid_activity",
            message: "Average heart rate exceeds maximum heart rate.",
            details: {},
            request_id: "test",
          },
        },
        { status: 400 },
      ),
    ),
  );
  const user = userEvent.setup();
  renderForm();

  await user.type(screen.getByLabelText("平均心率"), "180");
  await user.type(screen.getByLabelText("最大心率"), "170");
  await user.click(screen.getByRole("button", { name: "新增活動" }));

  expect(await screen.findByText(/Average heart rate exceeds maximum/)).toBeInTheDocument();
});

test("the entry says the analysis still has to be recalculated", async () => {
  server.use(
    http.post("/api/v1/activities", () =>
      HttpResponse.json({ activity_id: 9, possible_duplicate_of: null }, { status: 201 }),
    ),
  );
  const user = userEvent.setup();
  renderForm();

  await user.click(screen.getByRole("button", { name: "新增活動" }));

  expect(await screen.findByText(/負荷與體能需重新計算後才會更新/)).toBeInTheDocument();
});
