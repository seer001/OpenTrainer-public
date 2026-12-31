import "@testing-library/jest-dom/vitest";

import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import { afterAll, afterEach, beforeAll } from "vitest";

/**
 * Endpoints that any page composition may fetch on mount, answered with an
 * "unset" shape. Without these, adding a card to a page breaks every unrelated
 * test of that page — the failure says nothing about the change that caused it.
 *
 * These are defaults, not stubs: `onUnhandledRequest: "error"` still catches
 * anything a test genuinely forgot, and `server.use` overrides any of them.
 */
const ambientHandlers = [
  http.get("/api/v1/settings/athlete", () =>
    HttpResponse.json({
      height_cm: null,
      birth_date: null,
      gender: null,
      max_hr: null,
      resting_hr: null,
      hr_zones: null,
      hr_zones_cycling: null,
      updated_at: null,
      effective: {},
    }),
  ),
  http.get("/api/v1/body/measurements", ({ request }) => {
    const url = new URL(request.url);
    return HttpResponse.json({
      from: url.searchParams.get("from") ?? "",
      to: url.searchParams.get("to") ?? "",
      items: [],
    });
  }),
  http.get("/api/v1/preferences/display", () =>
    HttpResponse.json({
      key: "display",
      value: { theme: "system", units: "metric", week_start: "monday" },
      reasons: [],
    }),
  ),
];

export const server = setupServer(...ambientHandlers);

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());
