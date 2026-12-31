import { render } from "@testing-library/react";
import { expect, test } from "vitest";

import { ChartCursor, csvFileName, toCsv } from "./ChartPrimitives";

test("a value containing a comma or a quote survives the round trip", () => {
  const csv = toCsv(
    ["日期", "負荷", "備註"],
    [
      { cells: ["2026-08-25", 42, "輕鬆跑"] },
      { cells: ["2026-08-26", 51, '間歇, 5×1k "硬"'] },
    ],
  );

  const lines = csv.slice(1).trimEnd().split("\r\n");
  expect(lines[0]).toBe("日期,負荷,備註");
  expect(lines[1]).toBe("2026-08-25,42,輕鬆跑");
  // The comma is quoted, and the embedded quotes are doubled per RFC 4180.
  expect(lines[2]).toBe('2026-08-26,51,"間歇, 5×1k ""硬"""');
});

test("the file opens as UTF-8 in a spreadsheet rather than as mojibake", () => {
  // Excel reads a UTF-8 CSV as Latin-1 unless it starts with a byte-order mark,
  // and a spreadsheet is the obvious destination for this button.
  expect(toCsv(["日期"], []).codePointAt(0)).toBe(0xfeff);
});

test("a cell that is not text becomes empty rather than [object Object]", () => {
  // trimEnd would eat the very rows being asserted, so compare the whole
  // document: header, two empty rows, and the trailing terminator.
  const csv = toCsv(["值"], [{ cells: [null] }, { cells: [undefined] }]);
  expect(csv.slice(1)).toBe("值\r\n\r\n\r\n");
});

test("the visual chart cursor stays out of the accessibility tree", () => {
  const { container } = render(
    <svg><ChartCursor x={100} y={80} /></svg>,
  );

  const cursor = container.querySelector(".chart-cursor");
  expect(cursor).toHaveAttribute("aria-hidden", "true");
  expect(cursor?.querySelectorAll("line")).toHaveLength(2);
  expect(cursor?.querySelector("circle")).toBeInTheDocument();
});

test("a chart title becomes a filename a filesystem will accept", () => {
  expect(csvFileName("每日 TRIMP")).toBe("每日 TRIMP.csv");
  expect(csvFileName('配速 / 心率: "全部"')).toBe("配速 - 心率- -全部-.csv");
});
