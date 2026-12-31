import type { ReactNode } from "react";

import { CHART_PLOT, CHART_VIEWBOX, type ChartTick } from "./chartUtils";

export function ChartAxes({
  xTicks,
  yTicks,
  xLabel,
  yLabel,
}: {
  xTicks: ChartTick[];
  yTicks: ChartTick[];
  xLabel: string;
  yLabel: string;
}) {
  return (
    <g className="chart-axes" aria-hidden="true">
      {yTicks.map((tick) => (
        <g key={`y-${tick.position}-${tick.label}`}>
          <line className="chart-grid-line" x1={CHART_PLOT.left} x2={CHART_PLOT.right} y1={tick.position} y2={tick.position} />
          <text className="chart-axis-label" x={CHART_PLOT.left - 10} y={tick.position} textAnchor="end" dominantBaseline="middle">{tick.label}</text>
        </g>
      ))}
      <line className="chart-axis-line" x1={CHART_PLOT.left} x2={CHART_PLOT.left} y1={CHART_PLOT.top} y2={CHART_PLOT.bottom} />
      <line className="chart-axis-line" x1={CHART_PLOT.left} x2={CHART_PLOT.right} y1={CHART_PLOT.bottom} y2={CHART_PLOT.bottom} />
      {xTicks.map((tick) => (
        <g key={`x-${tick.position}-${tick.label}`}>
          <line className="chart-axis-tick" x1={tick.position} x2={tick.position} y1={CHART_PLOT.bottom} y2={CHART_PLOT.bottom + 6} />
          <text className="chart-axis-label" x={tick.position} y={CHART_PLOT.bottom + 20} textAnchor="middle">{tick.label}</text>
        </g>
      ))}
      <text className="chart-axis-title" x={(CHART_PLOT.left + CHART_PLOT.right) / 2} y={CHART_VIEWBOX.height - 8} textAnchor="middle">{xLabel}</text>
      <text className="chart-axis-title" transform={`translate(16 ${(CHART_PLOT.top + CHART_PLOT.bottom) / 2}) rotate(-90)`} textAnchor="middle">{yLabel}</text>
    </g>
  );
}

export function ChartCursor({
  x,
  y,
  tone = "var(--primary)",
}: {
  x: number;
  y: number;
  tone?: string;
}) {
  return (
    <g className="chart-cursor" aria-hidden="true">
      <line
        className="chart-cursor-line"
        x1={x}
        x2={x}
        y1={CHART_PLOT.top}
        y2={CHART_PLOT.bottom}
      />
      <line
        className="chart-cursor-line chart-cursor-line-horizontal"
        x1={CHART_PLOT.left}
        x2={CHART_PLOT.right}
        y1={y}
        y2={y}
      />
      <circle className="chart-cursor-point" cx={x} cy={y} r={5} fill={tone} />
    </g>
  );
}

export function ChartDetail({ title, rows }: { title: string; rows: Array<{ label: string; value: ReactNode }> }) {
  return (
    <div className="chart-detail" role="status" aria-live="polite">
      <strong>{title}</strong>
      <dl>
        {rows.map((row) => <div key={row.label}><dt>{row.label}</dt><dd>{row.value}</dd></div>)}
      </dl>
    </div>
  );
}

/** RFC 4180 quoting, so a value containing a comma survives the round trip. */
function csvCell(value: ReactNode): string {
  const text = typeof value === "string" || typeof value === "number" ? String(value) : "";
  return /[",\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

/** The chart's numbers as a CSV document.
 *
 * Built from what is already on screen, so it needs no endpoint and cannot
 * disagree with the chart above it. The BOM is for Excel, which reads UTF-8
 * CSV as mojibake without one — and a spreadsheet is where this is going.
 *
 * Exported for its own test: the alternative is stubbing Blob, object URLs and
 * anchor clicks to assert on a string this function already returns.
 */
// eslint-disable-next-line react-refresh/only-export-components
export function toCsv(columns: string[], rows: Array<{ cells: ReactNode[] }>): string {
  const lines = [columns.map(csvCell).join(","), ...rows.map((row) => row.cells.map(csvCell).join(","))];
  return `\uFEFF${lines.join("\r\n")}\r\n`;
}

/** A filename a filesystem will accept, from a chart title that may not be. */
// eslint-disable-next-line react-refresh/only-export-components
export function csvFileName(title: string): string {
  return `${title.replaceAll(/[\\/:*?"<>|]/g, "-").trim()}.csv`;
}

function downloadCsv(title: string, columns: string[], rows: Array<{ cells: ReactNode[] }>): void {
  const blob = new Blob([toCsv(columns, rows)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = csvFileName(title);
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export function ChartDataTable({
  title,
  columns,
  rows,
}: {
  title: string;
  columns: string[];
  rows: Array<{ key: string; cells: ReactNode[] }>;
}) {
  return (
    <details className="chart-data-table">
      <summary>查看數值表</summary>
      <div className="chart-data-actions">
        <button onClick={() => downloadCsv(title, columns, rows)} type="button">
          下載 CSV
        </button>
      </div>
      {/* Deliberately not a TableScroll: this sits beside a chart that is
          already the region's single keyboard entry point, and a second
          tab stop per chart is what the retirement-keyboard suite guards
          against. It is inside a collapsed <details>, so it is not a
          scrollable region a keyboard user can be stranded in. */}
      <div className="ui-table-scroll">
        <table className="ui-table">
          <caption>{title}</caption>
          <thead>
            <tr>{columns.map((column) => <th scope="col" key={column}>{column}</th>)}</tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.key}>
                {row.cells.map((cell, index) => index === 0
                  ? <th scope="row" key={`${row.key}-${columns[index]}`}>{cell}</th>
                  : <td key={`${row.key}-${columns[index]}`}>{cell}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}
