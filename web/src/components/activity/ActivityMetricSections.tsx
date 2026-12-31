import type { ActivityListItem } from "../../api/client";
import { formatDuration, formatPace, formatTimeOfDay } from "../../utils/format";
import {
  CADENCE_BANDS,
  cadenceMeterPercent,
  cadenceVerdict,
  contactBalanceVerdict,
} from "../../utils/interpret";
import { loadFocusLabel, trainingEffectLabel } from "../../utils/labels";
import { Metric } from "../ui";

type Entry = {
  label: string;
  value: string;
  detail?: string;
  /** Glossary id, when the label does not already resolve to one. */
  term?: string | null;
};

type Section = { id: string; heading: string; entries: Entry[] };

const num = (value: number | null | undefined, digits = 0, unit = ""): string | null =>
  value == null || !Number.isFinite(value)
    ? null
    : `${value.toFixed(digits)}${unit ? ` ${unit}` : ""}`;

/** Keep only the entries that actually have a value.
 *
 * Coverage varies by sport and device — a swim has no cadence, an indoor ride
 * has no temperature. Rendering "—" for each would fill the page with the
 * absence of things this activity was never going to have.
 */
function present(entries: (Entry | null)[]): Entry[] {
  return entries.filter((entry): entry is Entry => entry !== null);
}

function entry(
  label: string,
  value: string | null,
  detail?: string,
  term?: string | null,
): Entry | null {
  return value == null ? null : { label, value, detail, term };
}

/**
 * The device's own record of one activity, grouped the way it is read.
 *
 * Previously the page showed four figures — distance, time, pace, load — while
 * the database held sixty-five columns for the same activity. Running dynamics
 * in particular were computed and shown only as a ten-activity rolling mean on
 * the performance page, so an athlete could not see the cadence of the run
 * they were looking at.
 */
export function ActivityMetricSections({ activity }: { activity: ActivityListItem }) {
  const m = activity.metrics ?? {};
  const analysis = activity.analysis ?? null;

  const sections: Section[] = [
    {
      id: "effort",
      heading: "心率與訓練效果",
      entries: present([
        entry("平均心率", num(activity.avg_hr, 0, "bpm")),
        entry("最高心率", num(activity.max_hr, 0, "bpm")),
        entry("最低心率", num(m.min_hr, 0, "bpm")),
        entry("熱量", num(activity.calories, 0, "kcal"), undefined, null),
        entry(
          "有氧訓練效果",
          num(m.training_effect_aerobic, 1),
          trainingEffectLabel(m.aerobic_te_label),
          null,
        ),
        entry(
          "無氧訓練效果",
          num(m.training_effect_anaerobic, 1),
          trainingEffectLabel(m.anaerobic_te_label),
          null,
        ),
        entry("身體電量變化", num(m.body_battery_delta, 0), undefined, null),
        entry(
          "表現狀況",
          m.performance_condition_min == null || m.performance_condition_max == null
            ? num(m.performance_condition, 0)
            : `${m.performance_condition_min.toFixed(0)} / ${
                m.performance_condition_max > 0 ? "+" : m.performance_condition_max < 0 ? "" : "±"
              }${m.performance_condition_max.toFixed(0)}`,
          "手錶在活動中即時比較你的表現與近期基準。負值代表比平常吃力，正值代表狀況好。",
          null,
        ),
        entry("訓練焦點", loadFocusLabel(m.training_load_focus) ?? null, "Garmin 判定這一趟主要練到什麼", null),
        entry(
          "有氧脫鉤",
          num(analysis?.aerobic_decoupling, 1, "%"),
          "後半段心率相對配速的漂移。超過 5% 通常代表這一趟超出目前的有氧耐力。",
          null,
        ),
      ]),
    },
    {
      id: "pace-power",
      heading: "配速與功率",
      entries: present([
        entry("平均配速", activity.pace_s_per_km == null ? null : formatPace(activity.pace_s_per_km, { suffix: true }), undefined, null),
        entry(
          "坡度校正配速",
          m.grade_adjusted_pace_s_per_km == null
            ? null
            : formatPace(m.grade_adjusted_pace_s_per_km, { suffix: true }),
          "把上下坡換算成平地的等效配速。",
        ),
        entry("跑步功率", num(m.avg_running_power_w, 0, "W")),
        entry("標準化跑步功率", num(m.np_running_power_w, 0, "W"), undefined, null),
        entry("平均功率", num(m.avg_power_w, 0, "W"), undefined, null),
        entry("標準化功率", num(m.np_power_w, 0, "W"), undefined, "normalized-power"),
        entry("最高功率", num(m.max_power_w, 0, "W"), undefined, null),
        entry("總作功", num(m.total_work_kj, 0, "kJ"), undefined, null),
        entry("強度因子", num(m.intensity_factor, 2), undefined, "intensity-factor"),
        entry("TSS", num(activity.tss, 0)),
      ]),
    },
    {
      id: "form",
      heading: "跑步動態",
      entries: present([
        entry("步頻", num(m.avg_cadence_spm, 0, "spm")),
        entry("最高步頻", num(m.max_cadence_spm, 0, "spm"), undefined, "cadence"),
        entry("步幅", num(m.avg_stride_length_m, 2, "m")),
        entry("垂直振幅", num(m.avg_vertical_oscillation_cm, 1, "cm")),
        entry("垂直比", num(m.avg_vertical_ratio_pct, 1, "%")),
        entry("觸地時間", num(m.avg_ground_contact_time_ms, 0, "ms")),
        entry("觸地平衡", num(m.avg_gct_balance_pct, 1, "%")),
        entry("總步數", num(m.total_steps, 0, "步"), undefined, null),
      ]),
    },
    {
      id: "terrain",
      heading: "地形與時間",
      entries: present([
        entry("爬升", num(activity.elevation_gain_m, 0, "m"), undefined, null),
        entry("下降", num(m.total_descent_m, 0, "m"), undefined, null),
        entry(
          "移動時間",
          m.moving_duration_s == null ? null : formatDuration(m.moving_duration_s),
          activity.duration_s != null && m.moving_duration_s != null
            && Math.abs(activity.duration_s - m.moving_duration_s) >= 1
            ? `經過時間 ${formatDuration(activity.duration_s)}`
            : undefined,
          null,
        ),
        entry(
          "結束時間",
          activity.end_time ? formatTimeOfDay(activity.end_time) : null,
          undefined,
          null,
        ),
        entry("中強度分鐘", num(m.moderate_intensity_min, 0, "分"), undefined, null),
        entry("高強度分鐘", num(m.vigorous_intensity_min, 0, "分"), undefined, null),
      ]),
    },
    {
      id: "stamina",
      heading: "體力與環境",
      entries: present([
        entry(
          "潛在體力",
          m.stamina_potential_begin_pct == null || m.stamina_potential_end_pct == null
            ? null
            : `${m.stamina_potential_begin_pct.toFixed(0)}% → ${m.stamina_potential_end_pct.toFixed(0)}%`,
          "這一趟開始與結束時，還能再撐多久的估計。",
          null,
        ),
        entry(
          "最低可用體力",
          num(m.stamina_min_available_pct, 0, "%"),
          "全程最吃緊的那一刻剩下多少。",
          null,
        ),
        entry(
          "溫度",
          num(m.weather_temp_c, 0, "°C"),
          m.weather_temp_min_c != null && m.weather_temp_max_c != null
            ? `${m.weather_temp_min_c.toFixed(0)}–${m.weather_temp_max_c.toFixed(0)} °C`
            : undefined,
          null,
        ),
        entry("流汗量", num(m.sweat_loss_ml, 0, "ml"), undefined, null),
        entry(
          "Garmin 記錄的 RPE",
          m.garmin_rpe == null ? null : `${m.garmin_rpe} / 10`,
          activity.rpe != null ? `你在這裡填的是 ${activity.rpe} / 10` : "在 Garmin Connect 填寫",
          null,
        ),
        entry(
          "Garmin 記錄的感受",
          m.garmin_feel == null ? null : `${m.garmin_feel} / 5`,
          activity.feeling != null ? `你在這裡填的是 ${activity.feeling} / 5` : "在 Garmin Connect 填寫",
          null,
        ),
      ]),
    },
  ];

  const shown = sections.filter((section) => section.entries.length > 0);
  if (shown.length === 0) return null;

function TrainingEffectCockpit({
  aerobic,
  aerobicLabel,
  anaerobic,
  anaerobicLabel,
  loadFocus,
  decoupling,
}: {
  aerobic?: number | null;
  aerobicLabel?: string | null;
  anaerobic?: number | null;
  anaerobicLabel?: string | null;
  loadFocus?: string | null;
  decoupling?: number | null;
}) {
  if (aerobic == null && anaerobic == null && decoupling == null) return null;

  return (
    <div className="te-cockpit-card">
      <div className="te-cockpit-header">
        <h4>
          <span>⚡ Garmin 訓練效果與生理焦點</span>
          {loadFocus && <span className="te-gauge-badge" style={{ background: "var(--surface-raised)", border: "1px solid var(--border)", color: "var(--athletic-cyan)" }}>🎯 焦點：{loadFocus}</span>}
        </h4>
        {decoupling != null && (
          <span className={`science-insight-badge ${decoupling <= 5 ? "good" : "drift"}`}>
            🔬 Pa:HR 有氧脫鉤 {decoupling.toFixed(1)}%：{decoupling <= 5 ? "耐力良好無漂移" : "後半段心率漂移（需留意有氧耐力/水分）"}
          </span>
        )}
      </div>
      <div className="te-gauges-grid">
        {aerobic != null && (
          <div className="te-gauge-item">
            <div className="te-gauge-title">
              <span className="te-gauge-name">有氧訓練效果 (Aerobic TE)</span>
              <div className="te-gauge-val-wrap">
                <span className="te-gauge-number">TE {aerobic.toFixed(1)}</span>
                {aerobicLabel && <span className="te-gauge-badge">評定：{aerobicLabel}</span>}
              </div>
            </div>
            <div className="te-bar-track" aria-hidden="true">
              <div className="te-bar-fill" style={{ width: `${Math.min(100, Math.max(0, (aerobic / 5.0) * 100))}%` }} />
            </div>
            <div className="te-bar-ticks" aria-hidden="true">
              <span>0 恢復</span>
              <span>1 維持</span>
              <span>2 提升</span>
              <span>3 高度提升</span>
              <span>4+ 超負荷</span>
            </div>
          </div>
        )}
        {anaerobic != null && (
          <div className="te-gauge-item">
            <div className="te-gauge-title">
              <span className="te-gauge-name">無氧訓練效果 (Anaerobic TE)</span>
              <div className="te-gauge-val-wrap">
                <span className="te-gauge-number">TE {anaerobic.toFixed(1)}</span>
                {anaerobicLabel && <span className="te-gauge-badge">評定：{anaerobicLabel}</span>}
              </div>
            </div>
            <div className="te-bar-track" aria-hidden="true">
              <div
                className="te-bar-fill"
                style={{
                  width: `${Math.min(100, Math.max(0, (anaerobic / 5.0) * 100))}%`,
                  background: "linear-gradient(90deg, #93c5fd 0%, #c4b5fd 40%, #fdba74 75%, #f43f5e 100%)",
                }}
              />
            </div>
            <div className="te-bar-ticks" aria-hidden="true">
              <span>0 基礎</span>
              <span>1 輕微</span>
              <span>2 刺激</span>
              <span>3 顯著無氧</span>
              <span>4+ 極限</span>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function RunningDynamicsCockpit({
  gctBalance,
  cadence,
}: {
  gctBalance?: number | null;
  cadence?: number | null;
}) {
  if (gctBalance == null && cadence == null) return null;

  const leftPct = gctBalance != null ? gctBalance : null;
  const rightPct = leftPct != null ? +(100 - leftPct).toFixed(1) : null;
  const balance = leftPct != null ? contactBalanceVerdict(leftPct) : null;
  const rhythm = cadence != null ? cadenceVerdict(cadence) : null;

  return (
    <div className="dynamics-cockpit-grid">
      {leftPct != null && rightPct != null && balance != null && (
        <div className="dynamics-meter-card">
          <div className="dynamics-meter-title">
            <span>左右觸地平衡 (GCT Balance)</span>
            <span style={{ color: `var(--${balance.tone})` }}>{balance.label}</span>
          </div>
          <div className="gct-balance-container">
            <div className="gct-balance-header">
              <span>{leftPct.toFixed(1)}% L</span>
              <span>{rightPct.toFixed(1)}% R</span>
            </div>
            <div className="gct-balance-track" aria-hidden="true">
              <div className="gct-balance-center" />
              <div className="gct-balance-safe-zone" />
              <div className="gct-balance-indicator" style={{ left: `${Math.min(92, Math.max(8, leftPct))}%` }} />
            </div>
          </div>
        </div>
      )}
      {cadence != null && rhythm != null && (
        <div className="dynamics-meter-card">
          <div className="dynamics-meter-title">
            <span>平均步頻 (Cadence Zones)</span>
            <span style={{ color: `var(--${rhythm.tone})` }}>{rhythm.label}</span>
          </div>
          <div className="cadence-meter-container">
            <div className="cadence-meter-track" aria-hidden="true">
              {CADENCE_BANDS.map((band) => (
                <div
                  className="cadence-band-seg"
                  key={band.label}
                  style={{ width: `${100 / CADENCE_BANDS.length}%`, background: band.color }}
                  title={band.label}
                />
              ))}
              <div className="cadence-meter-pointer" style={{ left: `${cadenceMeterPercent(cadence)}%` }} />
            </div>
            <div className="cadence-meter-labels" aria-hidden="true">
              {CADENCE_BANDS.slice(1).map((band) => (
                <span key={band.from} style={{ left: `${cadenceMeterPercent(band.from)}%` }}>
                  {band.from}
                </span>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

  return (
    <>
      {shown.map((section) => (
        <section className="activity-metric-section" key={section.id}>
          <h3>{section.heading}</h3>
          {section.id === "effort" && (
            <TrainingEffectCockpit
              aerobic={m.training_effect_aerobic}
              aerobicLabel={trainingEffectLabel(m.aerobic_te_label)}
              anaerobic={m.training_effect_anaerobic}
              anaerobicLabel={trainingEffectLabel(m.anaerobic_te_label)}
              loadFocus={loadFocusLabel(m.training_load_focus)}
              decoupling={analysis?.aerobic_decoupling}
            />
          )}
          {section.id === "form" && (
            <RunningDynamicsCockpit
              gctBalance={m.avg_gct_balance_pct}
              cadence={m.avg_cadence_spm}
            />
          )}
          <div className="detail-summary">
            {section.entries.map((item) => (
              <Metric
                key={item.label}
                label={item.label}
                value={item.value}
                detail={item.detail}
                term={item.term}
              />
            ))}
          </div>
        </section>
      ))}
    </>
  );
}
