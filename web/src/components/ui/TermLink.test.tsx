import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, test } from "vitest";

import { GLOSSARY, GLOSSARY_TERMS } from "../../app/glossary";
import { glossaryTermForLabel } from "../../utils/labels";
import { Metric } from "./Metric";
import { TermLink } from "./TermLink";

function renderIn(node: React.ReactNode) {
  return render(<MemoryRouter>{node}</MemoryRouter>);
}

test("a term links to its own anchor on the glossary page", () => {
  renderIn(<TermLink term="ctl" label="CTL" />);

  const link = screen.getByRole("link", { name: "CTL 的說明" });
  expect(link).toHaveAttribute("href", "/glossary#ctl");
});

test("an unknown term renders nothing rather than a link to an empty anchor", () => {
  // A dead "?" is worse than no "?": it promises an explanation and delivers
  // the top of a long page.
  const { container } = renderIn(<TermLink term="not-a-real-term" />);
  expect(container).toBeEmptyDOMElement();
});

test("a metric picks up the glossary link from its own label", () => {
  renderIn(<Metric label="CTL" value="49.2" />);

  expect(screen.getByRole("link", { name: "CTL 的說明" })).toHaveAttribute(
    "href",
    "/glossary#ctl",
  );
});

test("a metric can refuse the link when its label collides with a term", () => {
  renderIn(<Metric label="CTL" value="49.2" term={null} />);
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});

test("a metric without a matching term is left alone", () => {
  renderIn(<Metric label="活動" value="23" />);
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});

test("every label in the lookup points at a glossary entry that exists", () => {
  // The lookup is a second copy of the term ids. Left unchecked it drifts:
  // renaming an entry id would leave a dead "?" on every metric using it,
  // and nothing else in the build would notice.
  const ids = new Set(GLOSSARY.map((entry) => entry.id));
  const labels = [
    "CTL", "ATL", "TSB", "A:C", "TRIMP", "訓練負荷", "單調性", "訓練壓力",
    "有效 VO₂max", "VDOT", "馬拉松狀態", "基礎耐力", "跑步 LTHR", "LT 配速",
    "步頻", "步幅", "垂直振幅", "垂直比", "觸地時間", "觸地平衡", "跑步功率",
    "今日分數", "HRV", "靜息心率", "睡眠債", "FTP", "TSS", "平均 IF",
  ];
  const dangling = labels
    .map((label) => [label, glossaryTermForLabel(label)] as const)
    .filter(([, term]) => term === undefined || !ids.has(term));

  expect(dangling).toEqual([]);
});

test("the term map and the glossary agree on which ids exist", () => {
  expect([...GLOSSARY_TERMS.keys()].sort()).toEqual(
    GLOSSARY.map((entry) => entry.id).sort(),
  );
});
