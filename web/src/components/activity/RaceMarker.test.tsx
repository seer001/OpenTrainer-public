import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";

import type { ActivityListItem } from "../../api/client";
import { server } from "../../test/setup";
import { RaceMarker } from "./RaceMarker";

function activity(overrides: Partial<ActivityListItem> = {}): ActivityListItem {
  return {
    id: 104,
    source: "garmin",
    date: "2024-03-10",
    start_time: "2024-03-10T06:00:00+00:00",
    sport: "running",
    title: "示範活動 - 半程馬拉松",
    distance_m: 21097.5,
    duration_s: 6630.4,
    excluded: false,
    tags: [],
    equipment: [],
    ...overrides,
  } as ActivityListItem;
}

function renderMarker(item = activity()) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <RaceMarker activity={item} />
    </QueryClientProvider>,
  );
}

test("marking a race carries the activity's own result", async () => {
  const posted: unknown[] = [];
  server.use(
    http.get("/api/v1/races", () => HttpResponse.json({ items: [] })),
    http.post("/api/v1/races", async ({ request }) => {
      posted.push(await request.json());
      return HttpResponse.json({ id: 1, date: "2024-03-10", distance_m: 21097.5, duration_s: 6630.4 }, { status: 201 });
    }),
  );
  renderMarker();

  await userEvent.type(
    await screen.findByLabelText("賽事名稱"),
    "2024 示範城市馬拉松",
  );
  await userEvent.click(screen.getByRole("button", { name: "標記為比賽" }));

  await waitFor(() => expect(posted).toEqual([{
    date: "2024-03-10",
    distance_m: 21097.5,
    duration_s: 6630.4,
    name: "2024 示範城市馬拉松",
    activity_id: 104,
  }]));
});

test("an activity already marked offers to unmark rather than duplicate", async () => {
  server.use(
    http.get("/api/v1/races", () =>
      HttpResponse.json({
        items: [{ id: 9, date: "2024-03-10", distance_m: 21097.5, duration_s: 6630.4, name: "示範半馬", activity_id: 104 }],
      }),
    ),
  );
  renderMarker();

  expect(await screen.findByText("示範半馬")).toBeInTheDocument();
  expect(screen.getByText("21.10 km · 1:50:30 · 2024-03-10")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "標記為比賽" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "取消比賽標記" })).toBeInTheDocument();
});

test("an activity with no result says why it cannot be a race", async () => {
  // A race with no distance or no time calibrates nothing.
  server.use(http.get("/api/v1/races", () => HttpResponse.json({ items: [] })));
  renderMarker(activity({ distance_m: null, duration_s: 1800 }));

  expect(await screen.findByText("這筆活動無法標記為比賽")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "標記為比賽" })).not.toBeInTheDocument();
});

test("an untitled activity still gets a name from the field", async () => {
  const posted: { name?: string | null }[] = [];
  server.use(
    http.get("/api/v1/races", () => HttpResponse.json({ items: [] })),
    http.post("/api/v1/races", async ({ request }) => {
      posted.push((await request.json()) as { name?: string | null });
      return HttpResponse.json({ id: 2, date: "2024-03-10", distance_m: 5000, duration_s: 1200 }, { status: 201 });
    }),
  );
  renderMarker(activity({ title: null, distance_m: 5000, duration_s: 1200 }));

  await userEvent.click(await screen.findByRole("button", { name: "標記為比賽" }));
  // No title and nothing typed: null rather than an empty string, so the
  // backend stores "unnamed" rather than a name that is blank.
  await waitFor(() => expect(posted[0]?.name).toBeNull());
});
