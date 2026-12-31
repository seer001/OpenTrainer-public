import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";

import { server } from "../../test/setup";
import { IntradayCard } from "./IntradayCard";

/** The value shown on the metric card with this label.
 *
 * Scoped rather than searched page-wide: the chart's expandable data table
 * renders the same numbers, so a bare text query matches several nodes.
 */
function metric(label: string): string {
  const card = screen
    .getAllByRole("article")
    .find((node) => node.querySelector(".ui-label")?.textContent?.trim() === label);
  if (!card) throw new Error(`no metric labelled ${label}`);
  return card.querySelector(".ui-metric-value")?.textContent?.trim() ?? "";
}

function renderCard() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <IntradayCard today="2026-08-27" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const DAY = {
  date: "2026-08-26",
  series: {
    // 2026-08-25T16:00Z is 2026-08-26 00:00 in Asia/Taipei.
    hr: {
      unit: "bpm",
      points: [
        { timestamp: "2026-08-25T16:00:00+00:00", value: 48 },
        { timestamp: "2026-08-25T16:30:00+00:00", value: 42 },
        { timestamp: "2026-08-26T03:00:00+00:00", value: 99 },
      ],
    },
    stress: { unit: "", points: [{ timestamp: "2026-08-25T16:00:00+00:00", value: 12 }] },
    spo2: { unit: "%", points: [] },
  },
};

test("shows a day of samples with its own range", async () => {
  server.use(http.get("/api/v1/wellness/intraday", () => HttpResponse.json(DAY)));
  renderCard();

  await screen.findByText("心率最低");
  expect(metric("心率最低")).toBe("42 bpm");
  expect(metric("心率最高")).toBe("99 bpm");
  expect(metric("心率平均")).toBe("63 bpm"); // mean of 48, 42, 99
  expect(metric("取樣點")).toBe("3");
});

test("asks for the newest day with samples rather than assuming today", async () => {
  // The daily sync runs at 05:30, so between midnight and then "today" is
  // empty — defaulting to it would show an empty chart for a reason that has
  // nothing to do with the athlete.
  const asked: (string | null)[] = [];
  server.use(
    http.get("/api/v1/wellness/intraday", ({ request }) => {
      asked.push(new URL(request.url).searchParams.get("date"));
      return HttpResponse.json(DAY);
    }),
  );
  renderCard();

  await screen.findByText("心率最低");
  expect(asked).toEqual([null]);
  // And the picker then shows whichever day came back.
  expect(screen.getByLabelText("日期")).toHaveValue("2026-08-26");
});

test("a series with no samples is left out, not drawn empty", async () => {
  server.use(http.get("/api/v1/wellness/intraday", () => HttpResponse.json(DAY)));
  renderCard();

  await screen.findByText("心率最低");
  expect(screen.getByText("壓力最低")).toBeInTheDocument();
  expect(screen.queryByText("血氧最低")).not.toBeInTheDocument();
});

test("a day the watch was not worn says so instead of rendering nothing", async () => {
  server.use(
    http.get("/api/v1/wellness/intraday", () =>
      HttpResponse.json({
        date: "2026-08-26",
        series: {
          hr: { unit: "bpm", points: [] },
          stress: { unit: "", points: [] },
          spo2: { unit: "%", points: [] },
        },
      }),
    ),
  );
  renderCard();

  expect(await screen.findByText("這一天沒有全天取樣")).toBeInTheDocument();
});
