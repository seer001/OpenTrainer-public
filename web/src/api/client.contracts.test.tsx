import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";

import { server } from "../test/setup";
import {
  createHealthEvent,
  createSavedView,
  getAnova,
  getDashboard,
  getPreference,
  patchHealthEvent,
  putPreference,
} from "./client";

test("sends the remaining typed dashboard, recovery, report, preference, and view contracts", async () => {
  const requests: Array<{ method: string; url: string; body?: unknown }> = [];
  server.use(
    http.get("/api/v1/dashboard", ({ request }) => {
      requests.push({ method: "GET", url: request.url });
      return HttpResponse.json({ from: "2026-07-01", to: "2026-07-25" });
    }),
    http.post("/api/v1/recovery/events", async ({ request }) => {
      requests.push({ method: "POST", url: request.url, body: await request.json() });
      return HttpResponse.json({ id: 7, event_type: "injury", title: "足踝", start_date: "2026-07-25" }, { status: 201 });
    }),
    http.patch("/api/v1/recovery/events/7", async ({ request }) => {
      requests.push({ method: "PATCH", url: request.url, body: await request.json() });
      return HttpResponse.json({ id: 7, event_type: "injury", title: "足踝", start_date: "2026-07-25", end_date: "2026-07-26" });
    }),
    http.post("/api/v1/reports/anova", async ({ request }) => {
      requests.push({ method: "POST", url: request.url, body: await request.json() });
      return HttpResponse.json({ metric: "distance", groups: [], deprecated: true });
    }),
    http.get("/api/v1/preferences/legacy", ({ request }) => {
      requests.push({ method: "GET", url: request.url });
      return HttpResponse.json({ key: "legacy", value: { enabled: true }, reasons: [] });
    }),
    http.put("/api/v1/preferences/legacy", async ({ request }) => {
      requests.push({ method: "PUT", url: request.url, body: await request.json() });
      return HttpResponse.json({ key: "legacy", value: { enabled: false }, reasons: [] });
    }),
    http.post("/api/v1/saved-views", async ({ request }) => {
      requests.push({ method: "POST", url: request.url, body: await request.json() });
      return HttpResponse.json({ id: 9, view_type: "report", name: "比較", config: { metric: "distance" }, is_default: false }, { status: 201 });
    }),
  );

  await getDashboard("2026-07-01", "2026-07-25");
  await createHealthEvent({
    event_type: "injury",
    title: "足踝",
    start_date: "2026-07-25",
    severity: 2,
  });
  await patchHealthEvent(7, { end_date: "2026-07-26" });
  await getAnova({ metric: "distance", group_by: "sport" });
  await getPreference("legacy");
  await putPreference("legacy", { enabled: false });
  await createSavedView({
    view_type: "report",
    name: "比較",
    config: { metric: "distance" },
  });

  expect(new URL(requests[0].url).searchParams).toBeInstanceOf(URLSearchParams);
  expect(new URL(requests[0].url).searchParams.get("from")).toBe("2026-07-01");
  expect(new URL(requests[0].url).searchParams.get("to")).toBe("2026-07-25");
  expect(requests.map(({ method }) => method)).toEqual(["GET", "POST", "PATCH", "POST", "GET", "PUT", "POST"]);
  expect(requests[1].body).toMatchObject({ event_type: "injury", severity: 2 });
  expect(requests[2].body).toEqual({ end_date: "2026-07-26" });
  expect(requests[3].body).toEqual({ metric: "distance", group_by: "sport" });
  expect(requests[5].body).toEqual({ enabled: false });
  expect(requests[6].body).toEqual({
    view_type: "report",
    name: "比較",
    config: { metric: "distance" },
  });
});
