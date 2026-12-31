import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { expect, test } from "vitest";

import { GLOSSARY, GLOSSARY_ARTICLES } from "../../app/glossary";
import { GlossaryPage } from "./GlossaryPage";

/** The page links terms to itself by anchor, so it needs router context. */
function renderPage(initialEntry = "/glossary") {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <GlossaryPage />
    </MemoryRouter>,
  );
}

test("every see-also link points at a term that exists", () => {
  // The links are plain anchors, so a typo would silently scroll nowhere.
  const ids = new Set(GLOSSARY.map((entry) => entry.id));
  const dangling = GLOSSARY_ARTICLES.flatMap((article) =>
    (article.seeAlso ?? []).filter((id) => !ids.has(id)).map((id) => `${article.id} → ${id}`),
  );
  expect(dangling).toEqual([]);
});

test("term ids are unique, so anchors are unambiguous", () => {
  const ids = GLOSSARY.map((entry) => entry.id);
  expect(new Set(ids).size).toBe(ids.length);
});

test("searching narrows the list and reports how many matched", async () => {
  renderPage();

  expect(screen.getByRole("heading", { level: 1, name: "詞彙表與運動科學" })).toBeInTheDocument();
  expect(screen.getByText(`${GLOSSARY.length} 個詞彙`)).toBeInTheDocument();

  await userEvent.type(screen.getByLabelText("搜尋詞彙"), "乳酸");

  // 乳酸閾值 and 乳酸閾值心率 are both legitimate matches for this substring.
  expect(screen.getAllByRole("heading", { name: /乳酸閾值/ }).length).toBeGreaterThan(1);
  expect(screen.queryByRole("heading", { name: /^步頻/ })).not.toBeInTheDocument();
});

test("search matches the English abbreviation, not only the Chinese term", async () => {
  renderPage();

  await userEvent.type(screen.getByLabelText("搜尋詞彙"), "TSB");

  expect(screen.getByRole("heading", { name: /訓練壓力平衡/ })).toBeInTheDocument();
});

test("an unmatched search explains what to do instead of going blank", async () => {
  renderPage();

  await userEvent.type(screen.getByLabelText("搜尋詞彙"), "zzzzz");

  expect(screen.getByText("沒有符合的詞彙", { selector: "h3" })).toBeInTheDocument();
  expect(screen.getByText(/換一個關鍵字/)).toBeInTheDocument();
});

test("filtering by category keeps only that group", async () => {
  renderPage();

  await userEvent.click(screen.getByRole("radio", { name: "恢復" }));

  const recoveryTerms = GLOSSARY.filter((entry) => entry.category === "recovery");
  expect(screen.getByText(`${recoveryTerms.length} 個詞彙`)).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: /^步頻/ })).not.toBeInTheDocument();
});

test("a term says how this application computes it, not only what it means", () => {
  renderPage();

  const entry = document.getElementById("trimp");
  expect(entry).not.toBeNull();
  expect(within(entry as HTMLElement).getByText(/在這裡怎麼算/)).toBeInTheDocument();
  expect(within(entry as HTMLElement).getByText(/Banister/)).toBeInTheDocument();
});

test("arriving by anchor clears an active filter so the target is on the page", async () => {
  // Metrics link here as /glossary#gct. If a previous search or category
  // filter survived, the entry would not be rendered and the link would land
  // on nothing — the exact failure the link exists to avoid.
  renderPage("/glossary#gct");

  const entry = document.getElementById("gct");
  expect(entry).not.toBeNull();
  expect(entry).toHaveClass("glossary-entry-focused");
  expect(within(entry as HTMLElement).getByRole("heading", { level: 4 })).toHaveTextContent(
    "觸地時間",
  );
});

test("an anchor for something that is not a term leaves the page alone", () => {
  renderPage("/glossary#totally-made-up");

  expect(document.querySelector(".glossary-entry-focused")).toBeNull();
  // Still a working glossary, not an error state.
  expect(screen.getByRole("heading", { level: 1, name: "詞彙表與運動科學" })).toBeInTheDocument();
});
