const SPORT_LABELS: Record<string, string> = {
  running: "跑步",
  road_run: "公路跑步",
  road_running: "公路跑步",
  trail: "越野跑",
  trail_running: "越野跑",
  treadmill_running: "跑步機",
  indoor_running: "室內跑步",
  cycling: "自行車",
  road_biking: "公路自行車",
  mountain_biking: "登山自行車",
  gravel_cycling: "礫石自行車",
  indoor_cycling: "室內自行車",
  virtual_ride: "虛擬騎乘",
  swimming: "游泳",
  lap_swimming: "泳池游泳",
  open_water_swimming: "開放水域游泳",
  walking: "步行",
  hiking: "健行",
  strength_training: "肌力訓練",
  cardio_training: "有氧訓練",
  yoga: "瑜珈",
  rowing: "划船",
  indoor_rowing: "室內划船",
  elliptical: "橢圓機",
  stair_climbing: "爬樓梯",
  skiing: "滑雪",
  snowboarding: "單板滑雪",
  multisport: "複合運動",
  // Garmin 以底線分隔送出這些代碼，資料裡確實出現過。
  multi_sport: "複合運動",
  track_running: "田徑場跑步",
  breathwork: "呼吸練習",
  basketball: "籃球",
  indoor_cardio: "室內有氧",
  assistance: "輔助訓練",
  triathlon: "鐵人三項",
  other: "其他運動",
};

const WORKOUT_LABELS: Record<string, string> = {
  rest: "休息",
  recovery: "恢復",
  easy: "輕鬆",
  endurance: "耐力",
  aerobic: "有氧",
  long: "長距離",
  marathon_pace: "馬拉松配速",
  tempo: "節奏",
  cruise: "巡航間歇",
  threshold: "閾值",
  sweetspot: "甜蜜點",
  intervals: "間歇",
  interval: "間歇",
  vo2: "VO₂max",
  vo2max: "VO₂max",
  reps: "短間歇",
  speed: "速度",
  hills: "坡度",
  hill: "坡度",
  climb: "爬坡",
  race: "比賽",
  strength: "肌力",
  cross_training: "交叉訓練",
  brick: "轉換訓練",
  ftp: "FTP",
  criterium: "繞圈賽",
  time_trial: "計時賽",
};

const PHASE_LABELS: Record<string, string> = {
  base: "基礎期",
  build: "建構期",
  peak: "巔峰期",
  taper: "減量期",
  race: "比賽期",
  recovery: "恢復期",
  transition: "轉換期",
  accumulation: "累積期",
  transmutation: "轉化期",
  realization: "實現期",
};

const ABILITY_LABELS: Record<string, string> = {
  endurance: "耐力",
  aerobic: "有氧",
  tempo: "節奏",
  threshold: "閾值",
  speed: "速度",
  vo2: "VO₂max",
  vo2max: "VO₂max",
  climbing: "爬坡",
  climb: "爬坡",
  strength: "肌力",
};

const QUALITY_LABELS: Record<string, string> = {
  good: "良好",
  high: "高",
  medium: "中",
  low: "低",
  insufficient: "資料不足",
  // PredictionQuality.level — "stale" and "extrapolated" had no entry here and
  // reached the reader as raw English beside a prediction.
  stale: "依據已久",
  extrapolated: "外推",
  ok: "正常",
  unknown: "未知",
  current: "最新",
  partial: "部分",
  missing: "缺少資料",
  balanced: "平衡",
  productive: "有效",
  maintaining: "維持中",
  detraining: "訓練量不足",
  overreaching: "負荷過高",
  peaking: "巔峰狀態",
  legacy: "舊版資料",
  realistic: "可達成",
  ambitious: "具挑戰性",
  stretch: "高挑戰",
  unrealistic: "不切實際",
};

const REASON_LABELS: Record<string, string> = {
  source_data_changed: "來源資料已變更",
  adaptation_absorb_fatigue: "已調降今日強度與量以吸收疲勞；影響往後遞減，大週期不變",
  adaptation_cap_intensity: "限制今日強度上限；訓練量僅小幅調整，階段不變",
  adaptation_allow_progression: "進度超前且狀態新鮮，在階段上限內容許小幅進展",
  adaptation_recovery_week: "本週降為恢復週：質量課移除、長課縮減；下週恢復原計畫",
  adaptation_no_recovery_data: "缺少當前恢復資料，不進行推測性調整",
  adaptation_on_track: "進度正常，後續課表不變",
  change_on_track: "進度正常",
  change_above_intensity_ceiling: "超過今日可承受的強度上限，改為輕鬆課",
  change_trim_volume: "縮減單次課表量",
  change_recovery_week: "恢復週安排",
  change_modest_progression: "超前且狀態新鮮，小幅進展",
  // Retained so plans adjusted by the previous engine still read correctly.
  change_protect_recovery: "準備度偏低、疲勞偏高，優先保護恢復",
  change_trim_long_run: "疲勞期間縮減長跑量",
  change_sleep_debt_downgrade: "睡眠債，VO₂max 課降為節奏跑",
  change_sleep_debt_cut_volume: "睡眠債，縮減單次課表量",
  change_rebalance_no_cramming: "落後但不補課，重新配置",
  adaptation_cap_for_sleep_debt: "因睡眠債限制強度；訓練量維持，階段不變",
  adaptation_rebalance_no_cramming: "重新配置，不補回落掉的量；關鍵課表保留",
  // Adaptation drivers and week-verdict signals.
  // Routine (no goal race): why a cycle is not adding volume, and what the
  // scheduler could not fit.
  growth_blocked_ctl_ramp: "體能爬升已達每週 1.5% 上限，這個循環先不加量",
  growth_blocked_form_below_floor: "疲勞已低於容許下限，這個循環先不加量",
  growth_blocked_recovery_week: "判定需要恢復週，暫停加量",
  growth_blocked_injury: "傷病限制期間不加量",
  growth_blocked_time_ceiling: "已達可訓練時間上限；接下來靠強度配置而不是更多時數進步",
  anchor_from_baseline: "完整訓練週不足，週量基準暫用推得的數值",
  anchor_from_return: "最近幾週幾乎沒有訓練，以長期基準的一半重新開始",
  profile_is_a_seed: "尚無足夠訓練紀錄，作息採用預設值",
  volume_at_time_ceiling: "週量已達可訓練時間上限",
  no_sessions_scheduled: "這段期間沒有排出任何課表",
  no_comparable_actual: "尚未配對到可比較的活動",
  budget_unfilled: "可訓練日放不下這麼多時間，本週未排滿",
  no_trainable_time: "沒有可訓練的時間",
  quality_time_unplaced: "質量課時間放不進任何一天",
  distribution_off_z1: "低強度有氧比例偏離目標",
  distribution_off_z2: "高強度有氧比例偏離目標",
  distribution_off_z3: "無氧比例偏離目標",
  session_capped_to_recent_longest: "單次時長已依近 30 天最長課設上限",
  readiness_below_baseline: "恢復指標低於個人基準",
  hrv_trending_down: "HRV 七日趨勢下降",
  form_below_floor: "體能狀態低於容許下限",
  sleep_debt: "睡眠負債累積",
  running_ahead_and_recovered: "進度超前且已恢復",
  no_current_recovery_data: "沒有當前的恢復資料",
  efficiency_declining: "同強度下的效率正在下降",
  adherence_collapsed_while_suppressed: "恢復偏低期間執行率大幅下滑",
  algorithm_version_changed: "演算法版本已變更",
  daily_snapshot_missing: "缺少每日分析快照",
  analysis_snapshot_missing: "缺少分析快照",
  analysis_snapshot_stale: "分析快照已過期",
  no_activities: "期間內沒有活動",
  no_activities_in_window: "選定期間沒有活動",
  no_run_bests: "沒有足夠的跑步最佳成績",
  no_heart_rate_activities: "沒有可計算的心率活動",
  resting_hr_coverage_incomplete: "靜息心率資料涵蓋不完整",
  no_running_activities: "期間內沒有跑步活動",
  pace_or_heart_rate_inputs_incomplete: "配速或心率輸入資料不完整",
  running_dynamics_not_provided: "活動未提供跑步動態資料",
  running_dynamics_coverage_incomplete: "跑步動態資料涵蓋不完整",
  no_threshold_estimates: "沒有閾值估計",
  threshold_values_not_provided: "未提供閾值數值",
  threshold_coverage_incomplete: "閾值資料涵蓋不完整",
  no_garmin_running_estimates: "沒有 Garmin 跑步閾值估計",
  running_lthr_not_provided: "未提供跑步 LTHR",
  running_lthr_coverage_incomplete: "跑步 LTHR 資料涵蓋不完整",
  running_lt_pace_not_provided: "未提供跑步 LT 配速",
  running_lt_pace_coverage_incomplete: "跑步 LT 配速資料涵蓋不完整",
  running_lt_power_not_provided: "未提供跑步 LT 功率",
  running_lt_power_coverage_incomplete: "跑步 LT 功率資料涵蓋不完整",
  dfa_not_available: "沒有 DFA 資料",
  dfa_quality_not_usable: "DFA 資料品質不足",
  dfa_quality_coverage_incomplete: "DFA 資料品質涵蓋不完整",
  no_cycling_activities: "期間內沒有自行車活動",
  cycling_tss_coverage_incomplete: "自行車 TSS 資料涵蓋不完整",
  cycling_tss_not_provided: "未提供自行車 TSS",
  cycling_zones_not_provided: "未提供自行車訓練區間",
  cycling_zone_coverage_incomplete: "自行車訓練區間資料涵蓋不完整",
  cycling_ftp_not_available: "沒有可用的自行車 FTP",
  cycling_ftp_coverage_incomplete: "自行車 FTP 資料涵蓋不完整",
  cycling_duration_not_provided: "未提供自行車活動時間",
  cycling_duration_coverage_incomplete: "自行車活動時間資料涵蓋不完整",
  heart_rate_or_resting_hr_coverage_incomplete: "活動心率或靜息心率資料涵蓋不完整",
  activity_coverage_incomplete: "活動資料涵蓋不完整",
  insufficient_current_data: "目前資料不足",
  insufficient_current_recovery_data: "目前恢復資料不足",
  current_ftp_missing: "缺少目前 FTP",
  current_ftp_or_weight_missing: "缺少目前 FTP 或體重",
  cycling_distance_history_missing: "缺少自行車距離歷史",
  current_vdot_missing: "缺少目前 VDOT",
  rest_workout: "休息日不配對活動",
  no_same_sport_candidate: "沒有相同運動的候選活動",
  low_confidence: "候選活動信心不足",
  not_enough_components: "有效生理指標不足",
  "rhr:missing": "缺少靜息心率",
  "hrv:missing": "缺少 HRV",
  "sleep:missing": "缺少睡眠資料",
  "sleep_debt:missing": "缺少睡眠負債資料",
  "weight:missing": "缺少體重資料",
  "body_fat:missing": "缺少體脂資料",
  not_requested: "尚未要求計算",
  no_data: "沒有可用資料",
  metric_values_incomplete: "指標數值不完整",
  insufficient_buckets_for_trend: "時間分組不足以計算趨勢",
  insufficient_elapsed_time_for_trend: "涵蓋時間不足以計算趨勢",
  no_eligible_activities: "沒有符合條件的活動",
  expired_window: "資料期間已過期",
  stale_window: "資料期間已過期",
  no_stream_windows: "沒有可分析的活動串流區段",
  run_analysis_rebuild_before_reading_performance: "請先重建分析再讀取表現資料",
  shape_proxy_is_context_only_without_calibrated_race_model: "尚無校準的比賽模型，狀態估計僅供參考",
  schema_upgrade_required: "需要升級資料庫結構",
  unresolved_invalidations: "仍有尚未處理的分析失效項目",
  backup_output_not_configured: "尚未設定備份輸出位置",
  backup_manifest_missing: "找不到備份清單",
  backup_older_than_9_days: "最近備份已超過 9 天",
  successful_sync_missing: "找不到成功的同步紀錄",
  database_unreadable: "資料庫無法讀取",
  activities_missing: "缺少活動資料",
  sleep_not_recorded: "尚未記錄睡眠資料",
  hrv_not_recorded: "尚未記錄 HRV",
  device_not_provided: "裝置未提供",
  stale: "資料已過期",
  missing: "缺少資料",
  Achievable: "可達成",
  achievable: "可達成",
  descriptive_statistics_only: "僅提供描述統計，不進行顯著性推論",
};

const SOURCE_LABELS: Record<string, string> = {
  "Garmin activity summary": "Garmin 活動摘要",
  "Garmin lactate threshold": "Garmin 乳酸閾值",
  "Recorded R-R intervals": "已記錄的 R-R 間期",
  "Cycling threshold estimates": "自行車閾值估計",
  "Garmin activity zones": "Garmin 活動區間",
  daily_analysis: "每日分析",
  wellness: "健康概況",
  hrv_nightly: "夜間 HRV",
  weight_log: "體重紀錄",
  activities: "活動",
  activity_records: "活動紀錄",
  lt_estimates: "乳酸閾值估計",
  rr_intervals: "RR 間期",
};

const METHOD_LABELS: Record<string, string> = {
  last_10_valid_observations_arithmetic_mean: "最近 10 筆有效觀測的算術平均",
  garmin: "Garmin 原生估計",
  dfa_a1: "DFA α1",
  hr_deflection: "心率偏折",
  friel_tt: "Friel 計時賽估計",
  friel_tt_rolling_max: "Friel 計時賽 42 日移動最大值",
  weekly_tss_and_mean_if: "每週 TSS 與平均 IF",
  weekly_hr_zone_hours: "每週心率區間時數",
  weekly_volume_with_4_week_mean: "每週訓練量與四週平均",
  none: "無",
  riegel: "Riegel 換算",
  cameron: "Cameron 模型",
  vdot: "Daniels VDOT",
};

// The API labels prediction targets in distance notation except for the two
// named races, which arrive as "Half Marathon" and "Marathon" — English in an
// otherwise zh-TW interface. target_key is the stable identifier, so translate
// from that rather than matching on the English string.
const RACE_TARGET_LABELS: Record<string, string> = {
  HM: "半程馬拉松",
  M: "全程馬拉松",
};

/** Race distances as the analysis core keys them.
 *
 * The core carries an English `label` alongside each key because it is a
 * domain identifier shared by every consumer. The interface translates from
 * the key rather than the label, so "Half Marathon" never reaches the screen.
 */
const DISTANCE_KEY_LABELS: Record<string, string> = {
  "1k": "1 公里",
  "3k": "3 公里",
  "5k": "5 公里",
  "10k": "10 公里",
  "15k": "15 公里",
  "20k": "20 公里",
  HM: "半程馬拉松",
  M: "全程馬拉松",
  "50k": "50 公里",
  "100k": "100 公里",
};

export function distanceKeyLabel(key: string, fallback: string): string {
  return DISTANCE_KEY_LABELS[key] ?? fallback;
}

const SYNC_DOMAIN_LABELS: Record<string, string> = {
  daily: "每日資料",
  activities: "活動",
  activity: "活動",
  streams: "活動串流",
  laps: "分圈",
  zones: "訓練區間",
  wellness: "健康概況",
  sleep: "睡眠",
  hrv: "HRV",
  training_status: "訓練狀態",
  intraday_hr: "日內心率",
  intraday_stress: "日內壓力",
  intraday_spo2: "日內血氧",
  lactate_threshold: "乳酸閾值",
  lt: "乳酸閾值",
  personal_records: "個人紀錄",
  pr: "個人紀錄",
  badges: "徽章",
  rr: "RR 間期",
  snapshot: "分析快照",
  analysis: "分析重建",
};

export function sportLabel(value: string | null | undefined): string {
  if (!value) return "未指定運動";
  return SPORT_LABELS[value.toLowerCase()] ?? value;
}

export function workoutLabel(value: string | null | undefined): string {
  if (!value) return "未指定課表";
  return WORKOUT_LABELS[value.toLowerCase()] ?? value;
}

export function phaseLabel(value: string | null | undefined): string {
  if (!value) return "未指定階段";
  return PHASE_LABELS[value.toLowerCase()] ?? value;
}

export function abilityLabel(value: string | null | undefined): string {
  if (!value) return "綜合能力";
  return ABILITY_LABELS[value.toLowerCase()] ?? value;
}

export function qualityLabel(value: string | null | undefined): string {
  if (!value) return "未知";
  return QUALITY_LABELS[value.toLowerCase()] ?? value;
}

export function reasonLabel(value: string | null | undefined): string | undefined {
  if (!value) return undefined;
  const direct = REASON_LABELS[value];
  if (direct) return direct;
  const componentState = /^([^:]+):(missing|stale|not_provided)$/.exec(value);
  if (componentState) {
    const component = ({
      rhr: "靜息心率",
      hrv: "HRV",
      sleep: "睡眠",
      sleep_debt: "睡眠負債",
      weight: "體重",
      body_fat: "體脂",
    } as Record<string, string>)[componentState[1]] ?? componentState[1];
    const state = ({
      missing: "缺少資料",
      stale: "資料已過期",
      not_provided: "裝置未提供",
    } as Record<string, string>)[componentState[2]];
    return `${component}：${state}`;
  }
  const coverageReason = /^(.+)_(coverage_missing|coverage_incomplete|items_failed)$/.exec(value);
  if (coverageReason) {
    const domain = syncDomainLabel(coverageReason[1]);
    const detail = ({
      coverage_missing: "缺少涵蓋資訊",
      coverage_incomplete: "資料涵蓋不完整",
      items_failed: "有失敗項目",
    } as Record<string, string>)[coverageReason[2]];
    return `${domain}${detail}`;
  }
  return value;
}

// A reason code says what is missing. It does not say where that data comes
// from, and "有效生理指標不足" leaves someone staring at an empty panel with no
// idea whether they are waiting on a sync, a wider date range, or a device that
// simply never records the field. These are grouped rather than written out
// per code: what someone can actually do about a missing value depends on where
// the value would have come from, and there are only a handful of those.
const DEVICE_ONLY_REMEDY =
  "這項資料只能由裝置提供。請確認手錶整夜配戴、當天的健康資料已上傳，再到「同步」頁執行一次同步。";
const SELF_REPORTED_REMEDY =
  "這項資料可以自己填。到「恢復」頁的身體組成新增一筆紀錄即可。";
const REBUILD_REMEDY = "分析快照落後於來源資料。執行一次分析重建就會補上。";
const WIDEN_WINDOW_REMEDY =
  "選定的期間內沒有符合條件的活動。把日期範圍拉長，或先同步較新的活動。";
const PARTIAL_COVERAGE_REMEDY =
  "期間內有活動，但部分活動缺少這個欄位，通常是當次沒有記錄到（例如沒有配戴心率帶或感測器）。計算會排除缺漏的活動，而不是用 0 代替。";
const DEVICE_NEVER_PROVIDED_REMEDY =
  "你的裝置沒有輸出這個欄位，因此無法計算。這不是設定問題，換用有支援的裝置才會有資料。";

const REASON_REMEDIES: Record<string, string> = {
  not_enough_components:
    "恢復分數至少需要兩項當日生理指標（靜息心率、HRV、睡眠等）。缺少的項目不會以 0 代入，因此分數會維持未知。",
  no_run_bests:
    "成績預測需要近期的跑步最佳成績作為基準。累積幾次有配速記錄的跑步之後就會出現。",
  current_vdot_missing: "缺少目前的 VDOT，需要先有可用的跑步最佳成績才能推算。",
  current_ftp_missing:
    "缺少目前的自行車 FTP。可以在設定頁的個人檔案填入，或累積足夠的功率計資料讓系統推估。",
  current_ftp_or_weight_missing:
    "功率體重比需要 FTP 與體重兩者。FTP 可在設定頁填寫，體重可在恢復頁的身體組成新增。",
  dfa_not_available:
    "DFA-α1 需要逐拍 R-R 間期，而多數裝置的活動檔案不會輸出這項資料。",
  dfa_quality_not_usable:
    "有 R-R 資料，但雜訊過高而不足以估計閾值。這通常需要心率帶而非光學心率。",
  schema_upgrade_required: "資料庫結構落後於這個版本，請先執行 `opentrainer db upgrade`。",
  shape_proxy_is_context_only_without_calibrated_race_model:
    "尚未有校準過的比賽模型，所以這個數值只能當作趨勢參考，不是預測成績。",
  not_requested: "這項計算需要先設定量化目標才會執行。",
};

/** What someone can actually do about a reason code, when there is anything. */
export function reasonRemedy(value: string | null | undefined): string | undefined {
  if (!value) return undefined;
  const direct = REASON_REMEDIES[value];
  if (direct) return direct;

  const componentState = /^([^:]+):(missing|stale|not_provided)$/.exec(value);
  if (componentState) {
    return ["weight", "body_fat"].includes(componentState[1])
      ? SELF_REPORTED_REMEDY
      : DEVICE_ONLY_REMEDY;
  }
  if (/^(source_data_changed|algorithm_version_changed)$/.test(value)) return REBUILD_REMEDY;
  if (/snapshot_(missing|stale)$/.test(value)) return REBUILD_REMEDY;
  if (value.startsWith("run_analysis_rebuild")) return REBUILD_REMEDY;
  if (/(^no_activities|_activities$|^no_eligible_activities$|window$)/.test(value)) {
    return WIDEN_WINDOW_REMEDY;
  }
  if (value.endsWith("coverage_incomplete")) return PARTIAL_COVERAGE_REMEDY;
  if (value.endsWith("not_provided")) return DEVICE_NEVER_PROVIDED_REMEDY;
  if (value.endsWith("_missing") || value.startsWith("insufficient_")) return DEVICE_ONLY_REMEDY;
  return undefined;
}

export function sourceLabel(value: string | null | undefined): string {
  if (!value) return "來源未知";
  if (value.includes("+")) {
    return value.split("+").map((item) => SOURCE_LABELS[item] ?? item).join("、");
  }
  return SOURCE_LABELS[value] ?? value;
}

export function methodLabel(value: string | null | undefined): string {
  if (!value) return "方法未知";
  return METHOD_LABELS[value] ?? value;
}

/** A prediction target's name, falling back to whatever the API called it. */
export function raceTargetLabel(
  targetKey: string | null | undefined,
  fallback: string,
): string {
  if (!targetKey) return fallback;
  return RACE_TARGET_LABELS[targetKey] ?? fallback;
}

export function syncDomainLabel(value: string): string {
  return SYNC_DOMAIN_LABELS[value] ?? value;
}

export function zoneTypeLabel(value: string): string {
  return ({ hr: "心率區間", power: "功率區間", pace: "配速區間" } as Record<string, string>)[value] ?? value;
}

export function streamLabel(value: string): string {
  return ({
    hr: "心率",
    pace_s_per_km: "配速",
    power_w: "功率",
    cadence_spm: "步頻／踏頻",
    altitude_m: "高度",
    temperature_c: "溫度",
  } as Record<string, string>)[value] ?? value;
}

export function reportMetricLabel(value: string): string {
  return ({
    distance: "距離",
    duration: "時間",
    time: "時間",
    load: "訓練負荷",
    trimp: "TRIMP",
    pace: "配速",
    speed: "速度",
    hr: "心率",
    power: "功率",
    elevation_gain: "爬升",
  } as Record<string, string>)[value] ?? value;
}

export function bucketLabel(value: string): string {
  return ({ day: "日", week: "週", month: "月", year: "年" } as Record<string, string>)[value] ?? value;
}

export function sportGroupLabel(value: string): string {
  return ({
    run: "跑步",
    running: "跑步",
    // The analysis core's own group vocabulary — `cycle` and `hike`, not the
    // sport slugs. Without these the reports page printed the raw keys beside
    // Chinese ones from `sportLabel`.
    cycle: "自行車",
    hike: "健行",
    trail: "越野跑",
    // Temperature bands, from the same descriptive-comparison endpoint.
    cold: "5°C 以下",
    cool: "5–12°C",
    mild: "12–18°C",
    warm: "18–24°C",
    hot: "24–30°C",
    very_hot: "30°C 以上",
    bike: "自行車",
    cycling: "自行車",
    swim: "游泳",
    swimming: "游泳",
    strength: "肌力訓練",
    other: "其他",
    all: "全部",
  } as Record<string, string>)[value] ?? sportLabel(value);
}

/** The glossary entry a metric label refers to.
 *
 * `Metric` consults this when a call site does not name a term explicitly, so
 * every "CTL" in the application links to the same definition without each of
 * the several dozen call sites having to remember. An explicit `term` prop
 * still wins, for the places where a label is ambiguous.
 *
 * Keys are matched case-insensitively after trimming, because the same metric
 * is written "A:C" in one panel and "a:c" in another.
 */
const GLOSSARY_TERM_BY_LABEL: Record<string, string> = {
  "ctl": "ctl",
  "慢性訓練負荷": "ctl",
  "atl": "atl",
  "急性訓練負荷": "atl",
  "tsb": "tsb",
  "訓練壓力平衡": "tsb",
  "a:c": "acwr",
  "急慢性負荷比": "acwr",
  "trimp": "trimp",
  "訓練負荷": "trimp",
  "輕鬆 trimp": "trimp",
  "單調性": "monotony",
  "訓練單調度": "monotony",
  "訓練壓力": "strain",
  "有效 vo₂max": "effective-vo2max",
  "vo₂max": "vo2max",
  "vo2max": "vo2max",
  "單車 vo₂max": "vo2max",
  "vdot": "vdot",
  "馬拉松狀態": "marathon-shape",
  "基礎耐力": "basic-endurance",
  "跑步 lthr": "lthr",
  "單車 lthr": "lthr",
  "lthr": "lthr",
  "lt 配速": "lactate-threshold",
  "lt 跑步功率": "lactate-threshold",
  "dfa hrvt1": "dfa-a1",
  "dfa hrvt2": "dfa-a1",
  "步頻": "cadence",
  "步幅": "stride-length",
  "垂直振幅": "vertical-oscillation",
  "垂直比": "vertical-ratio",
  "觸地時間": "gct",
  "觸地平衡": "gct-balance",
  "跑步功率": "running-power",
  "今日分數": "recovery-score",
  "恢復分數": "recovery-score",
  "hrv": "hrv",
  "靜息心率": "resting-hr",
  "睡眠債": "sleep-debt",
  "ftp": "ftp",
  "tss": "tss",
  "每週 tss": "tss",
  "平均 if": "intensity-factor",
  "if": "intensity-factor",
};

export function glossaryTermForLabel(label: string): string | undefined {
  return GLOSSARY_TERM_BY_LABEL[label.trim().toLowerCase()];
}

/** Garmin's training-effect verdicts, which arrive as enum names.
 *
 * The API sends `IMPROVING_AEROBIC_BASE_8` — a verdict, a focus, and an id
 * Garmin uses internally. The keys below are the values observed so
 * far. The trailing id is stripped before lookup so
 * a renumbering on Garmin's side does not blank the label, and an unrecognised
 * key falls back to its own readable stem rather than to nothing.
 */
const TRAINING_EFFECT_LABELS: Record<string, string> = {
  NO_AEROBIC_BENEFIT: "無有氧效益",
  MINOR_AEROBIC_BENEFIT: "輕微有氧效益",
  RECOVERY: "恢復",
  MAINTAINING_AEROBIC_BASE: "維持有氧基礎",
  IMPROVING_AEROBIC_BASE: "提升有氧基礎",
  MAINTAINING_AEROBIC_FITNESS: "維持有氧能力",
  IMPROVING_AEROBIC_FITNESS: "提升有氧能力",
  IMPROVING_AEROBIC_ENDURANCE: "提升有氧耐力",
  HIGHLY_IMPROVING_AEROBIC_ENDURANCE: "大幅提升有氧耐力",
  MAINTAINING_TEMPO: "維持節奏能力",
  IMPACTING_TEMPO: "刺激節奏能力",
  HIGHLY_IMPACTING_TEMPO: "強烈刺激節奏能力",
  OVERREACHING_TEMPO: "節奏訓練過量",
  IMPROVING_LACTATE_THRESHOLD: "提升乳酸閾值",
  HIGHLY_IMPROVING_LACTATE_THRESHOLD: "大幅提升乳酸閾值",
  MAINTAINING_VO2_MAX: "維持最大攝氧量",
  IMPROVING_VO2_MAX: "提升最大攝氧量",
  HIGHLY_IMPROVING_VO2_MAX: "大幅提升最大攝氧量",
  OVERREACHING: "訓練過量",
  NO_ANAEROBIC_BENEFIT: "無無氧效益",
  MINOR_ANAEROBIC_BENEFIT: "輕微無氧效益",
  MAINTAINING_ANAEROBIC_BASE: "維持無氧基礎",
  IMPROVING_ANAEROBIC_BASE: "提升無氧基礎",
  MAINTAINING_ANAEROBIC_POWER: "維持無氧功率",
  IMPROVING_ANAEROBIC_CAPACITY_AND_POWER: "提升無氧容量與功率",
  IMPROVING_ANAEROBIC_CAPACITY_AND_SPEED: "提升無氧容量與速度",
  MAINTAINING_FAST_FORCE_PRODUCTION: "維持快速發力",
  MAINTAINING_ECONOMY_AND_ANAEROBIC_BASE: "維持跑步經濟性與無氧基礎",
  IMPROVING_ECONOMY_AND_ANAEROBIC_BASE: "提升跑步經濟性與無氧基礎",
};

export function trainingEffectLabel(value: string | null | undefined): string | undefined {
  if (!value) return undefined;
  const stem = value.replace(/_\d+$/, "");
  return TRAINING_EFFECT_LABELS[stem] ?? stem.replaceAll("_", " ").toLowerCase();
}

/** What Garmin says the session trained, from `training_load_focus`. */
const LOAD_FOCUS_LABELS: Record<string, string> = {
  AEROBIC_BASE: "有氧基礎",
  RECOVERY: "恢復",
  TEMPO: "節奏",
  LACTATE_THRESHOLD: "乳酸閾值",
  VO2MAX: "最大攝氧量",
  SPEED: "速度",
  ANAEROBIC_CAPACITY: "無氧容量",
  UNKNOWN: "未分類",
};

export function loadFocusLabel(value: string | null | undefined): string | undefined {
  if (!value) return undefined;
  return LOAD_FOCUS_LABELS[value] ?? value.replaceAll("_", " ").toLowerCase();
}
