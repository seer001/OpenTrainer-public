import type { ActivityIntensityResponse } from "../../api/client";
import { formatDuration } from "../../utils/format";

const METRIC_LABELS: Record<string, string> = {
  hr: "心率",
  pace: "配速",
  running_power: "跑步功率",
  cycling_power: "單車功率",
  cadence: "步頻狀態",
};

function percentage(value: number | null | undefined): string {
  return value == null ? "—" : `${Math.round(value * 100)}%`;
}

function basisText(metric: ActivityIntensityResponse["metrics"][number]): string {
  if (metric.state === "stale_basis") {
    return metric.basis
      ? `基準已過期：${metric.basis.method} · ${metric.basis.source_date}`
      : "基準已過期";
  }
  if (metric.state !== "available") return metric.missing_reason ?? "沒有可靠基準";
  if (!metric.basis) return "canonical cadence state bands";
  return `${metric.basis.method} · ${metric.basis.source_date}`;
}

export function ActivityIntensitySummary({
  intensity,
}: {
  intensity: ActivityIntensityResponse;
}) {
  const runWalk = intensity.run_walk;
  return (
    <section className="intensity-summary" aria-labelledby="intensity-summary-title">
      <div className="intensity-heading">
        <div>
          <h3 id="intensity-summary-title">完整串流強度分析</h3>
          <p>
            由 {intensity.timeline.source_point_count.toLocaleString()} 個完整來源點計算；圖表降採樣不會改變時間比例。
          </p>
        </div>
        <span className="intensity-version">{intensity.algorithm_version}</span>
      </div>

      {runWalk.state === "available" ? (
        <div className="run-walk-summary" aria-label="跑走比例">
          <div>
            <span>跑步</span>
            <strong>{percentage(runWalk.running_ratio)}</strong>
            <small>{formatDuration(runWalk.running_s)}</small>
          </div>
          <div>
            <span>走路</span>
            <strong>{percentage(runWalk.walking_ratio)}</strong>
            <small>{formatDuration(runWalk.walking_s)}</small>
          </div>
          <div>
            <span>分類覆蓋</span>
            <strong>{percentage(runWalk.classified_coverage)}</strong>
            <small>{runWalk.quality === "partial" ? "分類依據不足，不顯示比例" : "完整串流分母"}</small>
          </div>
          <p>
            分母 {formatDuration(runWalk.denominator_s)}；停止 {formatDuration(runWalk.stopped_s)}、
            未知 {formatDuration(runWalk.unknown_s)}、缺口 {formatDuration(runWalk.gap_s)} 均未混入跑走比例。
          </p>
        </div>
      ) : (
        <p className="intensity-unsupported">這項運動不支援跑走比例；不以零值代替不適用。</p>
      )}

      <div className="intensity-metric-grid">
        {intensity.metrics.map((metric) => (
          <article
            className={`intensity-metric intensity-state-${metric.state}`}
            key={metric.key}
          >
            <header>
              <h4>{METRIC_LABELS[metric.key] ?? metric.key}</h4>
              <span>{metric.state === "available" ? "可用" : metric.state === "stale_basis" ? "基準過期" : metric.state === "unsupported" ? "不適用" : "缺少資料"}</span>
            </header>
            <p>{basisText(metric)}</p>
            {metric.zones.length > 0 && (
              <>
                <div className="intensity-stacked-bar-container" aria-hidden="true">
                  <div className="intensity-stacked-bar">
                    {metric.time_in_zone.map((zone) => {
                      const pct = zone.ratio != null ? Math.max(0, Math.min(100, zone.ratio * 100)) : 0;
                      if (pct <= 0) return null;
                      const def = metric.zones.find((item) => item.key === zone.zone_key);
                      const zName = def?.label ?? zone.zone_key.toUpperCase();
                      return (
                        <div
                          key={`slice-${zone.zone_key}`}
                          className={`intensity-stacked-slice intensity-zone-${zone.zone_key}`}
                          style={{ width: `${pct}%` }}
                          title={`${zName} · ${formatDuration(zone.duration_s)} (${percentage(zone.ratio)})`}
                        >
                          {pct >= 10 ? zName : ""}
                        </div>
                      );
                    })}
                  </div>
                </div>
                <ul className="intensity-zone-list" aria-label={`${METRIC_LABELS[metric.key]}區間時間`}>
                  {metric.time_in_zone.map((zone) => {
                    const definition = metric.zones.find((item) => item.key === zone.zone_key);
                    return (
                      <li key={zone.zone_key}>
                        <i className={`intensity-zone-swatch intensity-zone-${zone.zone_key}`} aria-hidden="true" />
                        <span>{definition?.label ?? zone.zone_key.toUpperCase()}</span>
                        <strong>{formatDuration(zone.duration_s)}</strong>
                        <small>{percentage(zone.ratio)}</small>
                      </li>
                    );
                  })}
                </ul>
              </>
            )}
            <small>
              資料覆蓋 {percentage(metric.data_coverage)} · 未分類 {formatDuration(metric.unclassified_duration_s)}
            </small>
          </article>
        ))}
      </div>
      {intensity.warnings.length > 0 && (
        <p className="intensity-warnings">資料註記：{intensity.warnings.join("、")}</p>
      )}
    </section>
  );
}
