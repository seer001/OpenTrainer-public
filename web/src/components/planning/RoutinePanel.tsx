import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  adoptRoutineSession,
  getPlanningRoutine,
  getRoutineHistory,
  mutationErrorMessage,
  type RoutineMenuResponse,
} from "../../api/client";
import { reasonLabel, sportLabel, workoutLabel } from "../../utils/labels";
import { Button, Card, EmptyState, ErrorState, Metric, Skeleton, Status } from "../ui";

const SPORT_SHARE_LABEL: Record<string, string> = {
  running: "跑步",
  trail_running: "越野跑",
  cycling: "自行車",
};

const ZONE_LABEL: Record<string, string> = {
  z1: "低強度有氧",
  z2: "高強度有氧",
  z3: "無氧",
};

const ANCHOR_SOURCE_DETAIL: Record<string, string> = {
  realized: "最近 4 個完整週的實際訓練中位數",
  // A restart, not a measurement — saying "median" here would be a lie about a
  // month with almost no training in it.
  returning: "最近幾週幾乎沒練，以長期基準的一半重新開始",
  baseline: "訓練紀錄不足，暫用推得的週基準",
};

function percent(value: number | null | undefined): string {
  return value == null ? "—" : `${Math.round(value * 100)}%`;
}

function minutes(seconds: number | null | undefined): string {
  return seconds == null ? "—" : `${Math.round(seconds / 60)} 分`;
}

/** The cycle position in words: "第 2 個增量週（共 3 週）" or "減量週". */
function cycleLabel(progression: RoutineMenuResponse["progression"]): string {
  if (progression.week_kind === "deload") return "減量週";
  const step = progression.progression_step ?? 0;
  return `第 ${step + 1} 個增量週（3 增 1 減）`;
}

function DistributionBar({ menu }: { menu: RoutineMenuResponse }) {
  return (
    <ul className="routine-distribution">
      {(["z1", "z2", "z3"] as const).map((zone) => (
        <li key={zone}>
          <span>{ZONE_LABEL[zone]}</span>
          <strong>{percent(menu.distribution[zone])}</strong>
          <small>目標 {percent(menu.distribution_target[zone])}</small>
        </li>
      ))}
    </ul>
  );
}

export function RoutinePanel() {
  const queryClient = useQueryClient();
  const routine = useQuery({
    queryKey: ["planning", "routine"],
    queryFn: ({ signal }) => getPlanningRoutine(undefined, 14, undefined, signal),
    retry: false,
  });
  const history = useQuery({
    queryKey: ["planning", "routine", "history"],
    queryFn: ({ signal }) => getRoutineHistory(undefined, 20, signal),
    retry: false,
  });
  const adopt = useMutation({
    mutationFn: (date: string) => adoptRoutineSession(date),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["planning", "routine"] });
    },
  });

  if (routine.isPending) return <Skeleton height="14rem" />;
  if (routine.isError) {
    return <ErrorState title="日常課表無法載入" detail="請稍後重試。" />;
  }

  const menu = routine.data;
  const { progression } = menu;
  // Defaulted server-side, but the generated contract marks them optional.
  const blocked = progression.growth_blocked ?? [];
  const weekBudget = menu.weeks[0]?.budget_min ?? progression.anchor_min;
  const warnings = menu.warnings ?? [];
  // A seed profile and a measured one produce the same-looking table, so the
  // difference has to be said out loud rather than left to the numbers.
  const seeded = progression.profile_source === "default";

  return (
    <>
      <section className="routine-summary">
        <Metric
          label="主項運動"
          value={SPORT_SHARE_LABEL[menu.sport] ?? sportLabel(menu.sport)}
          detail={
            menu.sport_source === "requested"
              ? "由你指定"
              : `近 ${menu.sport_window_weeks} 週佔訓練時間 ${percent(menu.sport_shares[menu.sport])}`
          }
          term={null}
        />
        <Metric
          label="本週型態"
          value={cycleLabel(progression)}
          detail={
            progression.week_kind === "deload"
              ? "質量課移除、長課縮減，量降到 85%"
              : `本週預算 ${Math.round(weekBudget)} 分`
          }
          term={null}
        />
        <Metric
          label="週量基準"
          value={`${Math.round(progression.anchor_min)} 分`}
          detail={ANCHOR_SOURCE_DETAIL[progression.anchor_source]}
          term={null}
        />
        <Metric
          label="可訓練時間上限"
          value={`${Math.round(progression.ceiling_weekly_min)} 分`}
          detail={`每週最多 +${Math.round((progression.growth_cap - 1) * 100)}%`}
          term={null}
        />
      </section>

      <DistributionBar menu={menu} />

      {blocked.length > 0 && (
        <Status
          kind="caution"
          label="這個循環暫時不加量"
          detail={blocked.map((code) => reasonLabel(code) ?? code).join("；")}
        />
      )}
      {seeded && (
        <Status
          kind="unknown"
          label="還沒有足夠的訓練紀錄"
          detail="這份課表用的是預設作息，先累積幾週訓練後會改用你自己的。"
        />
      )}
      {menu.adaptation.state === "missing" && (
        <Status
          kind="unknown"
          label="今日恢復資料不足"
          detail="課表照常產生，但沒有依今天的狀態做強度調整。"
        />
      )}
      {warnings
        .filter((code) => code !== "profile_is_a_seed" && code !== "anchor_from_baseline")
        .map((code) => (
          <p className="muted" key={code}>
            {reasonLabel(code) ?? code}
          </p>
        ))}

      {menu.items.length === 0 ? (
        <EmptyState title="未來 14 天沒有可安排的課表">
          目前推得的可訓練時間是 0，請先同步訓練紀錄。
        </EmptyState>
      ) : (
        <div aria-label="未來 14 天日常課表" className="planning-menu-table routine-menu-table" role="region" tabIndex={0}>
          {menu.items.map((item) => (
            <div key={item.date}>
              <time>{item.date}</time>
              <strong>{workoutLabel(item.workout_type)}</strong>
              <span>{minutes(item.target_duration_s)}</span>
              <span>負荷 {item.target_load == null ? "—" : Math.round(item.target_load)}</span>
              {item.adopted ? (
                <span className="routine-adopted">已採用</span>
              ) : (
                <Button
                  variant="secondary"
                  disabled={adopt.isPending || item.workout_type === "rest"}
                  onClick={() => adopt.mutate(item.date)}
                >
                  採用
                </Button>
              )}
            </div>
          ))}
        </div>
      )}
      {adopt.isError && (
        <Status kind="danger" label="採用失敗" detail={mutationErrorMessage(adopt.error, "請稍後重試。")} />
      )}

      <section className="routine-history">
        <h3>已採用的單次課表</h3>
        {history.isPending && <Skeleton height="4rem" />}
        {history.isError && <Status kind="unknown" label="採用紀錄無法載入" />}
        {history.data && history.data.items.length === 0 && (
          <EmptyState title="還沒有採用過任何一次課表">
            按下「採用」後，當天的活動會跟這份處方比對，算出那一次的完成率。
          </EmptyState>
        )}
        {history.data && history.data.items.length > 0 && (
          <ul className="planning-adherence-list">
            {history.data.items.map((item) => (
              <li key={item.routine_workout_id}>
                <span>
                  {item.date} · {workoutLabel(item.workout_type)}
                </span>
                <span>
                  {item.state === "current"
                    ? `完成率 ${percent(item.completion)}`
                    : "尚未配對活動"}
                </span>
                <small>
                  {item.match_confirmed
                    ? "已確認配對"
                    : item.match_confidence != null
                      ? `自動配對建議 ${percent(item.match_confidence)}`
                      : "—"}
                </small>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}

export function RoutineCard() {
  return (
    <Card>
      <header className="planning-section-heading">
        <div>
          <p className="eyebrow">沒有使用中的計畫</p>
          <h2>日常課表 · 未來 14 天</h2>
        </div>
        <span className="muted">每天依體能與恢復狀態重算</span>
      </header>
      <RoutinePanel />
    </Card>
  );
}
