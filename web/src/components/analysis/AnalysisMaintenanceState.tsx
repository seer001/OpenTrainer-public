import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  ApiError,
  getHealth,
  rebuildAnalysis,
  type AnalysisFreshnessResponse,
  type AnalysisRebuildResponse,
} from "../../api/client";
import { useLocalDateKey } from "../../hooks/useLocalDateKey";
import { reasonLabel } from "../../utils/labels";
import { Button, Card, ErrorState, Status } from "../ui";

type AnalysisIssue = "migration" | "missing" | "stale" | "network" | "server" | "unknown" | "current";

type Props = {
  analysis?: Partial<AnalysisFreshnessResponse>;
  error?: unknown;
  status?: "missing" | "stale";
  onRetry?: () => void;
  onCurrent?: () => void;
};

function apiCode(error: unknown): string | null {
  if (!(error instanceof ApiError) || !error.detail || typeof error.detail !== "object") return null;
  const envelope = (error.detail as Record<string, unknown>).error;
  if (!envelope || typeof envelope !== "object") return null;
  const code = (envelope as Record<string, unknown>).code;
  return typeof code === "string" ? code : null;
}

function classify(analysis: Props["analysis"], error: unknown, forced: Props["status"]): AnalysisIssue {
  const code = apiCode(error);
  if (analysis?.migration_required || analysis?.status === "migration_required" || code === "schema_upgrade_required") return "migration";
  if (forced === "missing" || analysis?.status === "missing" || analysis?.reasons?.includes("daily_snapshot_missing") || code === "analysis_snapshot_missing") return "missing";
  if (forced === "stale" || analysis?.status === "stale" || code === "analysis_snapshot_stale") return "stale";
  if (error instanceof ApiError && error.status >= 500) return "server";
  if (error instanceof TypeError) return "network";
  if (error) return "unknown";
  return "current";
}

function reportSummary(report: AnalysisRebuildResponse): string {
  return `${report.activity_count} 筆活動、${report.daily_count} 筆每日資料；` +
    `活動：變更 ${report.changed_activity_count}／新增 ${report.new_activity_count}／移除 ${report.removed_activity_count}；` +
    `每日資料：變更 ${report.changed_daily_count}／新增 ${report.new_daily_count}／移除 ${report.removed_daily_count}`;
}

export function AnalysisMaintenanceState({ analysis, error, status, onRetry, onCurrent }: Props) {
  const issue = classify(analysis, error, status);
  const today = useLocalDateKey();
  const queryClient = useQueryClient();
  const [dryReport, setDryReport] = useState<AnalysisRebuildResponse | null>(null);
  const [success, setSuccess] = useState(false);

  const dryRun = useMutation({
    mutationFn: () => rebuildAnalysis(true, today),
    onSuccess: (report) => {
      setDryReport(report);
      setSuccess(false);
    },
  });
  const publish = useMutation({
    mutationFn: async () => {
      const report = await rebuildAnalysis(false, today);
      await Promise.all(
        ["health", "dashboard", "performance", "recovery", "activities", "activity", "sync"].map(
          (root) => queryClient.invalidateQueries({ queryKey: [root] }),
        ),
      );
      const health = await queryClient.fetchQuery({
        queryKey: ["health"],
        queryFn: getHealth,
        staleTime: 0,
      });
      if (health.migration_required || health.analysis_status !== "current") {
        throw new Error(`重建完成，但健康狀態仍為 ${health.analysis_status}`);
      }
      return report;
    },
    onSuccess: () => {
      setSuccess(true);
      setDryReport(null);
      onCurrent?.();
    },
  });

  if (issue === "current" && !success) return null;
  if (issue === "network") {
    return <ErrorState title="無法連線到本機 API" detail="這是網路或程序狀態，不會以分析重建掩蓋。" onRetry={onRetry} />;
  }
  if (issue === "server" || issue === "unknown") {
    return <ErrorState title="API 暫時無法完成請求" detail="請先檢查伺服器錯誤；目前不會提供重建寫入。" onRetry={onRetry} />;
  }
  if (issue === "migration") {
    return (
      <Card className="analysis-maintenance" role="alert">
        <Status kind="danger" label="資料庫結構需要升級" detail={`目前 v${analysis?.schema_version ?? "?"}；需要 v${analysis?.required_schema_version ?? "?"}。分析重建不能取代資料庫遷移。`} />
        <code>opentrainer --config &lt;config.toml&gt; db upgrade --dry-run</code>
      </Card>
    );
  }

  const label = issue === "missing" ? "分析快照尚未建立" : "分析快照已過期";
  const detail = issue === "missing"
    ? "原始活動仍可讀取；衍生面板會維持維護狀態，直到重建驗證完成。"
    : `原因：${analysis?.reasons?.map((reason) => reasonLabel(reason) ?? reason).join("、") || "來源資料或計算版本已變更"}`;
  const mutationError = dryRun.error ?? publish.error;
  return (
    <Card className="analysis-maintenance" role="alert">
      {success ? (
        <Status kind="positive" label="分析已重建並驗證為最新" detail={`驗證日期 ${today}`} />
      ) : (
        <Status kind="caution" label={label} detail={detail} />
      )}
      {!success && !dryReport && (
        <Button onClick={() => dryRun.mutate()} disabled={dryRun.isPending}>
          {dryRun.isPending ? "試跑中…" : "先執行分析試跑"}
        </Button>
      )}
      {dryReport && !success && (
        <div className="analysis-dry-run-report">
          <strong>試跑差異</strong>
          <p>{reportSummary(dryReport)}</p>
          {dryReport.warnings?.length ? <p>警告：{dryReport.warnings.map((warning) => reasonLabel(warning) ?? warning).join("；")}</p> : null}
          <Button onClick={() => publish.mutate()} disabled={publish.isPending}>
            {publish.isPending ? "重建中…" : "確認寫入分析快照"}
          </Button>
          <Button variant="ghost" onClick={() => setDryReport(null)} disabled={publish.isPending}>取消</Button>
        </div>
      )}
      {mutationError && <Status kind="danger" label="分析維護失敗" detail={mutationError instanceof Error ? mutationError.message : "未知錯誤"} />}
    </Card>
  );
}
