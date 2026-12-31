import { expect, test } from "vitest";

import {
  abilityLabel,
  bucketLabel,
  methodLabel,
  phaseLabel,
  qualityLabel,
  reasonLabel,
  reasonRemedy,
  reportMetricLabel,
  sourceLabel,
  sportGroupLabel,
  sportLabel,
  streamLabel,
  syncDomainLabel,
  workoutLabel,
  zoneTypeLabel,
} from "./labels";

test("maps known raw enums while preserving unknown source values", () => {
  expect(sportLabel(null)).toBe("未指定運動");
  expect(sportLabel("RUNNING")).toBe("跑步");
  expect(sportLabel("custom_sport")).toBe("custom_sport");
  expect(workoutLabel(undefined)).toBe("未指定課表");
  expect(workoutLabel("TEMPO")).toBe("節奏");
  expect(workoutLabel("custom_workout")).toBe("custom_workout");
  expect(phaseLabel(null)).toBe("未指定階段");
  expect(phaseLabel("BASE")).toBe("基礎期");
  expect(phaseLabel("custom_phase")).toBe("custom_phase");
  expect(abilityLabel(null)).toBe("綜合能力");
  expect(abilityLabel("VO2")).toBe("VO₂max");
  expect(abilityLabel("custom_ability")).toBe("custom_ability");
  expect(qualityLabel(null)).toBe("未知");
  expect(qualityLabel("REALISTIC")).toBe("可達成");
  expect(qualityLabel("limited")).toBe("limited");

  expect(sourceLabel(null)).toBe("來源未知");
  expect(sourceLabel("wellness")).toBe("健康概況");
  expect(sourceLabel("wellness+custom")).toBe("健康概況、custom");
  expect(sourceLabel("custom")).toBe("custom");
  expect(methodLabel(null)).toBe("方法未知");
  expect(methodLabel("garmin")).toBe("Garmin 原生估計");
  expect(methodLabel("custom")).toBe("custom");
  expect(syncDomainLabel("activities")).toBe("活動");
  expect(syncDomainLabel("custom")).toBe("custom");
  expect(zoneTypeLabel("hr")).toBe("心率區間");
  expect(zoneTypeLabel("custom")).toBe("custom");
  expect(streamLabel("power_w")).toBe("功率");
  expect(streamLabel("custom")).toBe("custom");
  expect(reportMetricLabel("distance")).toBe("距離");
  expect(reportMetricLabel("custom")).toBe("custom");
  expect(bucketLabel("week")).toBe("週");
  expect(bucketLabel("custom")).toBe("custom");
  expect(sportGroupLabel("run")).toBe("跑步");
  expect(sportGroupLabel("custom")).toBe("custom");
});

test("explains direct, component-state, and coverage failure reasons", () => {
  expect(reasonLabel(null)).toBeUndefined();
  expect(reasonLabel("no_activities")).toBe("期間內沒有活動");
  expect(reasonLabel("hrv:missing")).toBe("缺少 HRV");
  expect(reasonLabel("custom:missing")).toBe("custom：缺少資料");
  expect(reasonLabel("body_fat:stale")).toBe("體脂：資料已過期");
  expect(reasonLabel("sleep:not_provided")).toBe("睡眠：裝置未提供");
  expect(reasonLabel("activities_coverage_missing")).toBe("活動缺少涵蓋資訊");
  expect(reasonLabel("laps_coverage_incomplete")).toBe("分圈資料涵蓋不完整");
  expect(reasonLabel("custom_items_failed")).toBe("custom有失敗項目");
  expect(reasonLabel("unmapped_reason")).toBe("unmapped_reason");
});

test("turns a reason into something the reader can act on", () => {
  expect(reasonRemedy(null)).toBeUndefined();

  // Device-sourced values cannot be typed in, self-reported ones can.
  expect(reasonRemedy("hrv:missing")).toMatch(/只能由裝置提供/);
  expect(reasonRemedy("sleep:not_provided")).toMatch(/只能由裝置提供/);
  expect(reasonRemedy("weight:missing")).toMatch(/身體組成/);
  expect(reasonRemedy("body_fat:missing")).toMatch(/身體組成/);

  // Grouped by what would fix it, not by which metric asked.
  expect(reasonRemedy("source_data_changed")).toMatch(/重建/);
  expect(reasonRemedy("analysis_snapshot_stale")).toMatch(/重建/);
  expect(reasonRemedy("no_running_activities")).toMatch(/日期範圍/);
  expect(reasonRemedy("laps_coverage_incomplete")).toMatch(/部分活動缺少/);
  expect(reasonRemedy("threshold_values_not_provided")).toMatch(/沒有輸出這個欄位/);

  // Specific reasons keep their specific answer.
  expect(reasonRemedy("not_enough_components")).toMatch(/至少需要兩項/);
  expect(reasonRemedy("dfa_not_available")).toMatch(/R-R/);

  // An unmapped code gets no invented advice.
  expect(reasonRemedy("unmapped_reason")).toBeUndefined();
});
