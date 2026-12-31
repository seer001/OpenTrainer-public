import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { expect, test } from "vitest";

import { server } from "../../test/setup";
import { TrainingLog } from "./TrainingLog";

function renderLog() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <TrainingLog range={{ from: "2024-08-05", to: "2024-08-11", period: "week", anchor: "2024-08-11" }} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

type LoggedActivity = {
  id: number;
  sport: string;
  title: string | null;
  activity_type: string | null;
  distance_m: number;
  duration_s: number;
  load: number;
  avg_hr: number;
  pace_s_per_km: number;
};

function day(date: string, activities: LoggedActivity[] = [], planned = 0) {
  const distance = activities.reduce((n, a) => n + a.distance_m, 0);
  const duration = activities.reduce((n, a) => n + a.duration_s, 0);
  const load = activities.reduce((n, a) => n + a.load, 0);
  return {
    date,
    summary: { activity_count: activities.length, distance_m: distance, duration_s: duration, load },
    activities,
    planned_workouts: Array.from({ length: planned }, (_, i) => ({ id: i })),
  };
}

const RUN: LoggedActivity = {
  id: 7,
  sport: "running",
  title: null,
  activity_type: null,
  distance_m: 8000,
  duration_s: 3000,
  load: 90,
  avg_hr: 150,
  pace_s_per_km: 375,
};

const WEEK = {
  from: "2024-08-05",
  to: "2024-08-11",
  days: [
    day("2024-08-05", [], 1),
    day("2024-08-06", [RUN]),
    day("2024-08-07", []),
    day("2024-08-08", [{ ...RUN, id: 8, distance_m: 4000, duration_s: 1560, load: 40, avg_hr: 140 }]),
    day("2024-08-09", []),
    day("2024-08-10", []),
    day("2024-08-11", [{ ...RUN, id: 9, distance_m: 8000, duration_s: 2800, load: 110, avg_hr: 145 }]),
  ],
};

function install() {
  server.use(http.get(/\/api\/v1\/activities\/calendar/, () => HttpResponse.json(WEEK)));
}

test("rest days are printed, because a week's shape is what the log shows", async () => {
  install();
  renderLog();

  await screen.findByText("訓練日誌 · 含休息日與每週小計");
  // Four of the seven days had no training. A log that omitted them could not
  // answer how the week was arranged.
  expect(screen.getAllByText(/^休息/)).toHaveLength(4);
  expect(screen.getByText("休息（計畫內）")).toBeInTheDocument();
});

test("each week closes with its own subtotal", async () => {
  install();
  renderLog();

  const subtotal = (await screen.findByText("W32")).closest("tr");
  expect(subtotal).not.toBeNull();
  const cells = within(subtotal as HTMLElement);
  expect(cells.getByText("3 次訓練")).toBeInTheDocument();
  expect(cells.getByText("20.00 km")).toBeInTheDocument();
  expect(cells.getByText("2:02:40")).toBeInTheDocument();
  expect(cells.getByText("240")).toBeInTheDocument();
});

test("a week's pace comes from its totals, not an average of averages", async () => {
  // The three sessions ran at 6:15, 6:30 and 5:50 per km. Averaging those
  // gives 6:12; dividing the week's total time by its total distance gives
  // 6:08, which is the pace actually run — the short session counts less.
  install();
  renderLog();

  const subtotal = (await screen.findByText("W32")).closest("tr");
  expect(within(subtotal as HTMLElement).getByText("6:08 /km")).toBeInTheDocument();
});

test("an untitled run is not labelled twice", async () => {
  // With no title and no activity type, both lines fall back to the sport.
  install();
  renderLog();

  const link = (await screen.findAllByRole("link"))[0];
  expect(link).toHaveTextContent(/^跑步$/);
  expect(link).toHaveAttribute("href", "/activities/7");
});

test("a note can be written on any day, not only today", async () => {
  // PUT /recovery/notes/{date} has existed since the table did, reachable only
  // from a form on the recovery page that always writes today. Nothing linked
  // to any other day, and daily_notes has stayed empty ever since.
  const written: { date: string; body: unknown }[] = [];
  server.use(
    http.get(/\/api\/v1\/activities\/calendar/, () => HttpResponse.json(WEEK)),
    http.put(/\/api\/v1\/recovery\/notes\/(.+)$/, async ({ request }) => {
      const date = new URL(request.url).pathname.split("/").pop() ?? "";
      written.push({ date, body: await request.json() });
      return HttpResponse.json({ date, note: "腿還是很沉", updated_at: "2024-08-07T00:00:00+08:00" });
    }),
  );
  renderLog();

  await screen.findByText("訓練日誌 · 含休息日與每週小計");
  await userEvent.click(screen.getByRole("button", { name: "為 2024-08-07 新增筆記" }));
  await userEvent.type(screen.getByLabelText("2024-08-07 的筆記"), "腿還是很沉");
  await userEvent.click(screen.getByRole("button", { name: "儲存" }));

  await waitFor(() => expect(written).toEqual([
    { date: "2024-08-07", body: { note: "腿還是很沉" } },
  ]));
});

test("a day that already has a note shows it in the row", async () => {
  const withNote = {
    ...WEEK,
    days: WEEK.days.map((day) =>
      day.date === "2024-08-07" ? { ...day, note: { note: "睡不好" } } : day,
    ),
  };
  server.use(http.get(/\/api\/v1\/activities\/calendar/, () => HttpResponse.json(withNote)));
  renderLog();

  expect(await screen.findByRole("button", { name: "睡不好" })).toBeInTheDocument();
});
