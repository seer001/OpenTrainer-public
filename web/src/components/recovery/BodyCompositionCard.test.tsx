import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";

import { BodyCompositionCard } from "./BodyCompositionCard";
import { server } from "../../test/setup";

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <BodyCompositionCard />
    </QueryClientProvider>,
  );
}

const EMPTY = { from: "2026-02-26", to: "2026-08-25", items: [] };

test("a scale-only entry sends weight and omits what was not measured", async () => {
  let sent: Record<string, unknown> | null = null;
  server.use(
    http.get("/api/v1/body/measurements", () => HttpResponse.json(EMPTY)),
    http.put("/api/v1/body/measurements/:date", async ({ request }) => {
      sent = (await request.json()) as Record<string, unknown>;
      return HttpResponse.json({
        date: "2026-08-25", weight_kg: 68.4, body_fat_pct: null,
        muscle_mass_kg: null, body_water_pct: null, bmi: null,
        source: "manual", note: null,
      });
    }),
  );
  const user = userEvent.setup();
  renderCard();

  await user.type(await screen.findByLabelText("體重（kg）"), "68.4");
  await user.click(screen.getByRole("button", { name: "儲存量測" }));

  await screen.findByText(/已儲存 2026-08-25/);
  expect(sent).toEqual({ weight_kg: 68.4 });
});

test("weight is required and the reason is stated rather than silently ignored", async () => {
  server.use(http.get("/api/v1/body/measurements", () => HttpResponse.json(EMPTY)));
  const user = userEvent.setup();
  renderCard();

  await user.click(await screen.findByRole("button", { name: "儲存量測" }));

  expect(await screen.findByText("請至少輸入體重")).toBeInTheDocument();
});

test("a BMI derived from height is announced as derived", async () => {
  server.use(
    http.get("/api/v1/body/measurements", () => HttpResponse.json(EMPTY)),
    http.put("/api/v1/body/measurements/:date", () =>
      HttpResponse.json({
        date: "2026-08-25", weight_kg: 68.4, body_fat_pct: null,
        muscle_mass_kg: null, body_water_pct: null, bmi: 22.08,
        source: "manual", note: null,
      }),
    ),
  );
  const user = userEvent.setup();
  renderCard();

  await user.type(await screen.findByLabelText("體重（kg）"), "68.4");
  await user.click(screen.getByRole("button", { name: "儲存量測" }));

  expect(await screen.findByText(/BMI 22.08 由身高推算/)).toBeInTheDocument();
});

test("unmeasured columns render as a gap, never as zero", async () => {
  server.use(
    http.get("/api/v1/body/measurements", () =>
      HttpResponse.json({
        ...EMPTY,
        items: [{
          date: "2026-08-25", weight_kg: 68.4, body_fat_pct: null,
          muscle_mass_kg: null, body_water_pct: null, bmi: null,
          source: "manual", note: null,
        }],
      }),
    ),
  );
  renderCard();

  const row = (await screen.findByText("2026-08-25")).closest("tr");
  expect(row).not.toBeNull();
  const cells = within(row as HTMLElement).getAllByRole("cell");
  expect(cells[1]).toHaveTextContent("68.4");
  expect(cells[2]).toHaveTextContent("—");
  expect(cells[3]).toHaveTextContent("—");
});

test("a recorded day can be deleted", async () => {
  let deleted: string | null = null;
  server.use(
    http.get("/api/v1/body/measurements", () =>
      HttpResponse.json({
        ...EMPTY,
        items: [{
          date: "2026-08-25", weight_kg: 68.4, body_fat_pct: 13.2,
          muscle_mass_kg: null, body_water_pct: null, bmi: null,
          source: "manual", note: null,
        }],
      }),
    ),
    http.delete("/api/v1/body/measurements/:date", ({ params }) => {
      deleted = String(params.date);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  const user = userEvent.setup();
  renderCard();

  await user.click(await screen.findByRole("button", { name: "刪除 2026-08-25 的紀錄" }));

  await screen.findByText("紀錄已刪除");
  expect(deleted).toBe("2026-08-25");
});
