import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";

import { AthleteProfileCard } from "./AthleteProfileCard";
import { server } from "../../test/setup";

const EMPTY = {
  height_cm: null,
  birth_date: null,
  gender: null,
  max_hr: null,
  resting_hr: null,
  hr_zones: null,
  hr_zones_cycling: null,
  updated_at: null,
  effective: { max_hr: 188, gender: "male", resting_hr: 49, birth_year: null },
};

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AthleteProfileCard />
    </QueryClientProvider>,
  );
}

test("an unset field shows the value derived from the athlete's own data", async () => {
  server.use(http.get("/api/v1/settings/athlete", () => HttpResponse.json(EMPTY)));
  renderCard();

  expect(await screen.findByText(/未填時採用 188 bpm（由你的資料推導）/)).toBeInTheDocument();
  expect(screen.getByLabelText(/最大心率/)).toHaveValue(null);
});

test("clearing a field states that it is no longer stated", async () => {
  let sent: Record<string, unknown> | null = null;
  server.use(
    http.get("/api/v1/settings/athlete", () =>
      HttpResponse.json({ ...EMPTY, height_cm: 176, max_hr: 191 }),
    ),
    http.put("/api/v1/settings/athlete", async ({ request }) => {
      sent = (await request.json()) as Record<string, unknown>;
      return HttpResponse.json(EMPTY);
    }),
  );
  const user = userEvent.setup();
  renderCard();

  await user.clear(await screen.findByLabelText(/最大心率/));
  await user.click(screen.getByRole("button", { name: "儲存個人檔案" }));

  await screen.findByText("個人檔案已儲存");
  expect(sent).toMatchObject({ max_hr: null, height_cm: 176 });
});

test("the save button stays inert until something is edited", async () => {
  server.use(http.get("/api/v1/settings/athlete", () => HttpResponse.json(EMPTY)));
  renderCard();

  expect(await screen.findByRole("button", { name: "儲存個人檔案" })).toBeDisabled();
});

test("a rejected profile surfaces the server's reason", async () => {
  server.use(
    http.get("/api/v1/settings/athlete", () => HttpResponse.json(EMPTY)),
    http.put("/api/v1/settings/athlete", () =>
      HttpResponse.json(
        {
          error: {
            code: "invalid_athlete_profile",
            message: "Resting heart rate must be below maximum heart rate.",
            details: {},
            request_id: "test",
          },
        },
        { status: 400 },
      ),
    ),
  );
  const user = userEvent.setup();
  renderCard();

  await user.type(await screen.findByLabelText(/靜息心率/), "200");
  await user.click(screen.getByRole("button", { name: "儲存個人檔案" }));

  expect(await screen.findByText(/Resting heart rate must be below maximum/)).toBeInTheDocument();
});
