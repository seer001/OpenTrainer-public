import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, test } from "vitest";

import { server } from "../../test/setup";
import { KnowledgePage } from "./KnowledgePage";

const APPLIED = {
  id: "taper_2023_meta",
  citation: "Effects of tapering on performance in endurance athletes. PLOS ONE. 2023;18(5).",
  url: "https://doi.org/10.1371/journal.pone.0282838",
  design: "meta_analysis",
  strength: "strong",
  year: 2023,
  claim: "Training volume falls 41-60% while intensity and frequency hold.",
  population: "耐力運動員。",
  caveat: "Pooled across events of very different duration.",
  summary_zh: "訓練量減少 41-60%，強度與頻率不變。",
  caveat_zh: "跨賽事長度合併，馬拉松與 5 公里未必共用同一個最佳長度。",
  topics: ["taper"],
  sports: ["any"],
  informs: ["philosophy.TaperPolicy"],
  contradicts: [],
  drives_a_parameter: true,
};

const HELD = {
  id: "pinero_2024_cold_water",
  citation: "Throwing cold water on muscle growth. European Journal of Sport Science. 2024;24(2).",
  url: "https://doi.org/10.1002/ejsc.12074",
  design: "meta_analysis",
  strength: "moderate",
  year: 2024,
  claim: "Post-exercise cold water immersion attenuated hypertrophy.",
  population: "阻力訓練成人。",
  caveat: "Included studies were fair to poor quality.",
  summary_zh: "賽後冷水浸泡削弱肌肥大適應，但不影響耐力適應。",
  caveat_zh: "納入研究品質偏低。",
  topics: ["recovery_modalities"],
  sports: ["strength"],
  informs: [],
  contradicts: [],
  drives_a_parameter: false,
};

function handlers(entries = [APPLIED, HELD]) {
  return [
    http.get("/api/v1/knowledge/summary", () =>
      HttpResponse.json({
        entries: 42,
        applied: 29,
        held: 13,
        topics_covered: 24,
        topics_total: 24,
        thin_topics: ["taper", "deload"],
        contradictions: 4,
        oldest_year: 2008,
        newest_year: 2026,
        by_design: { meta_analysis: 13, narrative_review: 10, rct: 3, scoping_review: 0 },
        by_strength: { strong: 7, moderate: 24, limited: 9, emerging: 2 },
      }),
    ),
    http.get("/api/v1/knowledge/vocabulary", () =>
      HttpResponse.json({
        topics: ["taper", "recovery_modalities", "injury"],
        sports: ["any", "running", "strength"],
        designs: ["meta_analysis", "rct"],
        strengths: ["strong", "moderate", "limited", "emerging"],
      }),
    ),
    http.get("/api/v1/knowledge/topics", () =>
      HttpResponse.json({
        items: [
          {
            topic: "taper",
            count: 1,
            best_strength: "strong",
            applied: 1,
            newest_year: 2023,
            is_thin: true,
          },
          {
            topic: "injury",
            count: 7,
            best_strength: "strong",
            applied: 6,
            newest_year: 2025,
            is_thin: false,
          },
        ],
      }),
    ),
    http.get("/api/v1/knowledge/conflicts", () =>
      HttpResponse.json({ items: [{ first: APPLIED, second: HELD }] }),
    ),
    http.get("/api/v1/knowledge/entries", ({ request }) => {
      const topic = new URL(request.url).searchParams.get("topic");
      const items = topic ? entries.filter((entry) => entry.topics.includes(topic)) : entries;
      return HttpResponse.json({ items, total: entries.length, matched: items.length });
    }),
  ];
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/knowledge"]}>
        <KnowledgePage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  server.use(...handlers());
});

test("opens on the overview and reports the corpus size", async () => {
  renderPage();
  expect(screen.getByRole("heading", { level: 1, name: "運動科學" })).toBeInTheDocument();
  expect(await screen.findByText("42")).toBeInTheDocument();
});

test("the overview explains why unused findings are kept", async () => {
  renderPage();
  expect(await screen.findByText(/只留下了方便的發現/)).toBeInTheDocument();
});

test("every study links to its original source", async () => {
  renderPage();
  await userEvent.click(screen.getByRole("button", { name: "文獻" }));

  const links = await screen.findAllByRole("link", { name: /原始來源/ });
  expect(links).toHaveLength(2);
  for (const link of links) {
    expect(link).toHaveAttribute("href", expect.stringMatching(/^https:\/\//));
    // Opening a paper must not be able to script the app that linked it.
    expect(link).toHaveAttribute("rel", expect.stringContaining("noopener"));
  }
});

test("a study shows its finding, population and the authors' own caveat", async () => {
  renderPage();
  await userEvent.click(screen.getByRole("button", { name: "文獻" }));

  const entry = await screen.findByText(/Effects of tapering/);
  const card = entry.closest("article");
  expect(card).not.toBeNull();
  const scoped = within(card as HTMLElement);
  expect(scoped.getByText("發現")).toBeInTheDocument();
  expect(scoped.getByText("限制")).toBeInTheDocument();
  expect(scoped.getByText(/跨賽事長度合併/)).toBeInTheDocument();
});

test("the finding reads in the interface language, with the original one click away", async () => {
  // A page written in Chinese that hands the reader an English abstract has not
  // delivered what it promised.
  renderPage();
  await userEvent.click(screen.getByRole("button", { name: "文獻" }));

  expect(await screen.findByText("訓練量減少 41-60%，強度與頻率不變。")).toBeInTheDocument();
  expect(screen.getByText("跨賽事長度合併，馬拉松與 5 公里未必共用同一個最佳長度。")).toBeInTheDocument();

  const originals = screen.getAllByText("原文");
  expect(originals.length).toBeGreaterThan(0);
  await userEvent.click(originals[0]);
  expect(
    screen.getByText("Training volume falls 41-60% while intensity and frequency hold."),
  ).toBeInTheDocument();
});

test("a study that drives nothing says so instead of showing an empty field", async () => {
  renderPage();
  await userEvent.click(screen.getByRole("button", { name: "文獻" }));
  expect(await screen.findByText(/刻意沒有接到任何參數/)).toBeInTheDocument();
});

test("the evidence grade is spelled out, not only coloured", async () => {
  // A badge that differs only by hue is unreadable to a large share of readers.
  renderPage();
  await userEvent.click(screen.getByRole("button", { name: "文獻" }));
  expect(await screen.findByText("證據等級：強")).toBeInTheDocument();
});

test("the coverage table flags thin topics and includes their counts", async () => {
  renderPage();
  await userEvent.click(screen.getByRole("button", { name: "主題與覆蓋率" }));

  const row = (await screen.findByRole("button", { name: "賽前減量" })).closest("tr");
  expect(within(row as HTMLElement).getByText("薄弱")).toBeInTheDocument();
});

test("picking a topic from the coverage table filters the study list", async () => {
  renderPage();
  await userEvent.click(screen.getByRole("button", { name: "主題與覆蓋率" }));
  await userEvent.click(await screen.findByRole("button", { name: "賽前減量" }));

  expect(await screen.findByText("1 / 2 筆")).toBeInTheDocument();
  expect(screen.queryByText(/Throwing cold water/)).not.toBeInTheDocument();
});

test("conflicts are presented as two sides, not as a verdict", async () => {
  renderPage();
  await userEvent.click(screen.getByRole("button", { name: "分歧" }));

  expect(await screen.findByText(/記錄.*不裁決|不裁決/)).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: /taper_2023_meta/ })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: /pinero_2024_cold_water/ })).toBeInTheDocument();
});

test("an empty result set offers a way forward rather than a blank panel", async () => {
  server.use(
    http.get("/api/v1/knowledge/entries", () =>
      HttpResponse.json({ items: [], total: 42, matched: 0 }),
    ),
  );
  renderPage();
  await userEvent.click(screen.getByRole("button", { name: "文獻" }));
  expect(await screen.findByText("沒有符合條件的研究")).toBeInTheDocument();
});

test("a failing corpus request shows an error instead of an empty page", async () => {
  server.use(
    http.get("/api/v1/knowledge/summary", () => HttpResponse.json({}, { status: 500 })),
  );
  renderPage();
  expect(await screen.findByText("知識庫無法載入")).toBeInTheDocument();
});
