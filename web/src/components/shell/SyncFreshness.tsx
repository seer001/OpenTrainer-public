import { useSyncFreshness } from "../../api/queries";
import { formatRelativeTime } from "../../utils/format";
import { syncDomainLabel } from "../../utils/labels";
import { Skeleton, Status } from "../ui";

type StatusKind = "positive" | "caution" | "danger" | "unknown";

function endedAt(value: string | null | undefined): string {
  return value ? formatRelativeTime(value) : "尚無結束時間";
}

function staleCoverage(data: ReturnType<typeof useSyncFreshness>["data"]): string | null {
  const coverage = data?.coverage;
  if (!coverage) return null;
  for (const [name, point] of Object.entries(coverage)) {
    if (point.age_days != null && point.age_days > 1) return `${syncDomainLabel(name)}：${point.age_days} 天前`;
  }
  return null;
}

function presentation(data: NonNullable<ReturnType<typeof useSyncFreshness>["data"]>): {
  kind: StatusKind;
  label: string;
  detail: string;
} {
  if (data.job_active) return { kind: "caution", label: "同步進行中", detail: "資料仍可讀取；完成後會自動更新" };
  const latest = data.last;
  if (!latest) return { kind: "unknown", label: "尚無同步紀錄", detail: "尚未執行每日同步" };
  const error = latest.error?.trim();
  if (latest.status === "failure" || latest.status === "blocked") {
    return { kind: "danger", label: latest.status === "blocked" ? "同步被阻擋" : "同步失敗", detail: error || endedAt(latest.ended_at) };
  }
  if (latest.status === "partial" || (data.partial_errors?.length ?? 0) > 0) {
    return { kind: "caution", label: "同步部分完成", detail: error || endedAt(latest.ended_at) };
  }
  const stale = latest.status === "stale" ? "同步狀態標記為已過期" : staleCoverage(data);
  if (stale) return { kind: "caution", label: "資料可能過期", detail: stale };
  if (latest.status === "success") return { kind: "positive", label: "資料已同步", detail: endedAt(latest.ended_at) };
  return { kind: "unknown", label: "同步狀態未知", detail: error || `未識別狀態 · ${endedAt(latest.ended_at)}` };
}

export function SyncFreshness() {
  const sync = useSyncFreshness();
  if (sync.isPending) return <Skeleton width="140px" height="2rem" />;
  if (sync.isError) return <Status kind="unknown" label="同步狀態未知" detail="需要檢查 API" />;
  const state = presentation(sync.data);
  return <Status {...state} />;
}
