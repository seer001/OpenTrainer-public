import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ChangeEvent } from "react";

import {
  getAnalysisPreference,
  getDisplayPreference,
  getMeta,
  getSavedViews,
  getSystemHealth,
  mutationErrorMessage,
  putAnalysisPreference,
  putDisplayPreference,
  uploadImport,
  type DisplayPreferences,
} from "../../api/client";
import { formatRelativeTime } from "../../utils/format";
import { useTheme } from "../../theme/useTheme";
import { reasonLabel } from "../../utils/labels";
import { AnalysisMaintenanceState } from "../analysis/AnalysisMaintenanceState";
import { AthleteProfileCard } from "./AthleteProfileCard";
import { BackupCard } from "./BackupCard";
import { Button, Card, EmptyState, ErrorState, Skeleton, Status } from "../ui";

const CAPABILITY_STATE_LABEL: Record<string, string> = {
  current: "正常",
  stale: "已過期",
  missing: "缺少資料",
  partial: "部分完成",
  failed: "失敗",
  not_provided: "裝置未提供",
  unavailable: "無法檢查",
};
const ARTIFACT_TYPE_LABEL: Record<string, string> = {
  wheel: "Python 安裝套件",
  source: "原始碼",
  development: "開發版本",
  unknown: "未知類型",
};

function resolveTheme(value: DisplayPreferences["theme"]): "light" | "dark" {
  if (value === "light" || value === "dark") return value;
  return window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

function freshnessTone(state: string): "positive" | "caution" | "danger" | "unknown" {
  if (state === "current") return "positive";
  if (state === "failed" || state === "unavailable") return "danger";
  if (state === "stale" || state === "partial" || state === "missing") return "caution";
  return "unknown";
}

export function SettingsPage() {
  const queryClient = useQueryClient();
  const { setTheme } = useTheme();
  const display = useQuery({
    queryKey: ["preference", "display"],
    queryFn: ({ signal }) => getDisplayPreference(signal),
    retry: false,
  });
  const analysis = useQuery({
    queryKey: ["preference", "analysis"],
    queryFn: ({ signal }) => getAnalysisPreference(signal),
    retry: false,
  });
  const views = useQuery({
    queryKey: ["saved-views"],
    queryFn: ({ signal }) => getSavedViews(signal),
    retry: false,
  });
  const meta = useQuery({
    queryKey: ["meta"],
    queryFn: ({ signal }) => getMeta(signal),
    retry: false,
  });
  const health = useQuery({
    queryKey: ["health"],
    queryFn: ({ signal }) => getSystemHealth(signal),
    retry: false,
  });
  const [factor, setFactor] = useState<number | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [importMessage, setImportMessage] = useState<string | null>(null);
  const [analysisMaintenance, setAnalysisMaintenance] = useState(false);

  const saveDisplay = useMutation({
    mutationFn: putDisplayPreference,
    onMutate: async (value) => {
      await queryClient.cancelQueries({ queryKey: ["preference", "display"] });
      const previous = queryClient.getQueryData<Awaited<ReturnType<typeof getDisplayPreference>>>([
        "preference",
        "display",
      ]);
      if (previous) {
        queryClient.setQueryData(["preference", "display"], { ...previous, value });
      }
      return { previous };
    },
    onSuccess: (value) => {
      queryClient.setQueryData(["preference", "display"], value);
      setMessage("顯示設定已儲存");
    },
    onError: (error, _value, context) => {
      if (context?.previous) {
        queryClient.setQueryData(["preference", "display"], context.previous);
      }
      setMessage(mutationErrorMessage(error, "顯示設定儲存失敗"));
    },
  });
  const analysisValue = analysis.data?.value;
  const correction = factor ?? analysisValue?.vo2max_correction_factor ?? 1;
  const saveAnalysis = useMutation({
    mutationFn: putAnalysisPreference,
    onSuccess: (value) => {
      const changed = correction !== analysisValue?.vo2max_correction_factor;
      queryClient.setQueryData(["preference", "analysis"], value);
      setMessage("分析設定已儲存");
      setAnalysisMaintenance((current) => current || changed);
    },
    onError: (error) => setMessage(mutationErrorMessage(error, "分析設定儲存失敗")),
  });
  const importMutation = useMutation({
    mutationFn: ({ format, file }: { format: "fit" | "gpx" | "tcx"; file: File }) =>
      uploadImport(format, file, file.name),
    onSuccess: (result) => {
      setImportMessage(
        result.status === "duplicate"
          ? "這個檔案已匯入過；資料未重複寫入。"
          : `匯入完成：活動 #${result.activity_id ?? "—"}`,
      );
      if (result.status !== "duplicate") setAnalysisMaintenance(true);
    },
    onError: (error) => setImportMessage(mutationErrorMessage(error, "匯入失敗")),
  });

  function handleImport(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    const suffix = file.name.toLowerCase().split(".").pop();
    if (suffix !== "fit" && suffix !== "gpx" && suffix !== "tcx") {
      setImportMessage("只接受 FIT、GPX 或 TCX；伺服器仍會驗證實際內容。");
      return;
    }
    if (file.size > 25 * 1024 * 1024) {
      setImportMessage("檔案超過 25 MiB 上限。");
      return;
    }
    setImportMessage("上傳並解析中…");
    importMutation.mutate({ format: suffix, file });
  }

  if (display.isPending || analysis.isPending || views.isPending) {
    return (
      <div className="page-content">
        <Skeleton width="220px" height="3rem" />
        <Skeleton height="180px" />
      </div>
    );
  }
  if (display.isError || analysis.isError || views.isError) {
    return (
      <div className="page-content">
        <ErrorState
          title="設定無法載入"
          detail="偏好資料會驗證後才寫入 SQLite。"
          onRetry={() => {
            void display.refetch();
            void analysis.refetch();
            void views.refetch();
          }}
        />
      </div>
    );
  }

  const displayValue = display.data.value;
  const backup = health.data?.capabilities.backup;
  const sync = health.data?.capabilities.sync;
  return (
    <div className="page-content settings-page">
      <header className="page-heading">
        <div>
          <p className="eyebrow">資料與設定</p>
          <h1>設定</h1>
          <p>本機偏好、執行版本、資料新鮮度與已儲存檢視。</p>
        </div>
      </header>
      {message && (
        <div className="toast" role="status">
          <span>{message}</span>
          <button type="button" aria-label="關閉通知" onClick={() => setMessage(null)}>×</button>
        </div>
      )}
      {analysisMaintenance && (
        <AnalysisMaintenanceState
          status="stale"
          onCurrent={() => setAnalysisMaintenance(false)}
        />
      )}
      <section className="settings-grid">
        <Card>
          <h2>顯示</h2>
          <label>
            主題
            <select
              value={displayValue.theme}
              onChange={(event) => {
                const value = event.target.value as DisplayPreferences["theme"];
                setTheme(resolveTheme(value));
                saveDisplay.mutate({ ...displayValue, theme: value });
              }}
            >
              <option value="system">跟隨系統</option>
              <option value="dark">深色</option>
              <option value="light">淺色</option>
            </select>
          </label>
          <label>
            密度
            <select
              value={displayValue.density}
              onChange={(event) =>
                saveDisplay.mutate({
                  ...displayValue,
                  density: event.target.value as DisplayPreferences["density"],
                })}
            >
              <option value="comfortable">舒適</option>
              <option value="compact">緊湊</option>
            </select>
          </label>
          <label>
            每週起始日
            <select
              value={displayValue.week_start}
              onChange={(event) =>
                saveDisplay.mutate({
                  ...displayValue,
                  week_start: event.target.value as DisplayPreferences["week_start"],
                })}
            >
              <option value="monday">週一</option>
              <option value="sunday">週日</option>
            </select>
          </label>
          <p className="muted">
            統計、報表與圖表的週界都依此計算。訓練計畫的排課週固定為週一，不受此設定影響。
          </p>
          <label className="map-consent-setting">
            <input
              type="checkbox"
              checked={displayValue.allow_osm_tiles}
              disabled={saveDisplay.isPending}
              onChange={(event) =>
                saveDisplay.mutate({
                  ...displayValue,
                  allow_osm_tiles: event.target.checked,
                })}
            />
            允許 OpenStreetMap 外部圖磚並記住
          </label>
          <p className="muted">
            啟用後，OpenStreetMap 會收到你的 IP、瀏覽器資訊、請求時間、應用程式來源及路線附近的圖磚座標。取消勾選會立即恢復只使用本機 SVG 路線。
          </p>
          <Status kind="positive" label="本機優先" detail="未同意前不建立外部圖磚請求；活動與 GPS 資料仍只由 loopback API 讀取。" />
        </Card>

        <Card>
          <h2>執行環境</h2>
          {meta.isPending && <Skeleton height="5rem" />}
          {meta.isError && (
            <Status kind="danger" label="無法讀取建置來源" detail="請執行 doctor 檢查。" />
          )}
          {meta.data && (
            <>
              <Status
                kind={meta.data.migration_required ? "danger" : "positive"}
                label={`建置 ${meta.data.build.build_id}`}
                detail={`opentrainer ${meta.data.app_version} · 資料庫結構 v${meta.data.schema_version}/${meta.data.required_schema_version}`}
              />
              <p className="muted">
                時區 {meta.data.timezone} · {ARTIFACT_TYPE_LABEL[meta.data.deployment.artifact_type] ?? meta.data.deployment.artifact_type} ·
                演算法 {meta.data.algorithm_versions.daily_bundle ?? "未知"}
              </p>
              <p className="muted">
                最近同步：{meta.data.latest_sync?.ended_at ?? "尚無紀錄"}
              </p>
            </>
          )}
          {health.isPending && <Skeleton height="3rem" />}
          {health.isError && (
            <div>
              <Status kind="danger" label="無法讀取資料新鮮度" />
              <Button variant="ghost" onClick={() => void health.refetch()}>重試</Button>
            </div>
          )}
          {sync && (
            <Status
              kind={freshnessTone(sync.state)}
              label={`同步：${CAPABILITY_STATE_LABEL[sync.state] ?? sync.state}`}
              detail={sync.last_success ? formatRelativeTime(sync.last_success) : reasonLabel(sync.reason)}
            />
          )}
          {backup && (
            <Status
              kind={freshnessTone(backup.state)}
              label={`備份：${CAPABILITY_STATE_LABEL[backup.state] ?? backup.state}`}
              detail={backup.last_success ? formatRelativeTime(backup.last_success) : reasonLabel(backup.reason)}
            />
          )}
        </Card>

        <AthleteProfileCard />
        <BackupCard />
        <Card>
          <h2>分析</h2>
          <p className="field-hint">
            有效 VO₂max 是從配速與心率反推的估計值，個體差異很大。這個係數就是拿你自己的
            比賽成績去校準它：如果「表現分析」的成績預測普遍比你實際跑得慢，把係數調高一點；
            預測普遍太樂觀，就調低。1.00 代表不做調整。
          </p>
          <label>
            VO₂max 修正係數
            <input
              type="number"
              min="0.5"
              max="1.5"
              step="0.01"
              value={correction}
              onChange={(event) => setFactor(Number(event.target.value))}
            />
          </label>
          <Button
            disabled={saveAnalysis.isPending}
            onClick={() =>
              saveAnalysis.mutate({
                ...analysis.data.value,
                vo2max_correction_factor: correction,
              })}
          >
            儲存分析設定
          </Button>
          <p className="muted">設定變更會標記分析過期，需先試跑再明確重建。調整後所有歷史的有效 VO₂max 都會一起重算。</p>
        </Card>

        <Card>
          <h2>已儲存檢視</h2>
          {views.data.items.length ? (
            <ul className="report-list">
              {views.data.items.map((view) => (
                <li key={view.id}>
                  <span>{view.name}</span>
                  <small>
                    {view.view_type === "activities" ? "活動" : "報告"}
                    {view.is_default ? " · 預設" : ""}
                  </small>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState title="尚無已儲存檢視" />
          )}
        </Card>

        <Card>
          <h2>資料可攜性</h2>
          <p className="muted">
            FIT／GPX／TCX 匯入與 CSV／GPX／TCX 匯出都保留在本機；伺服器會檢查內容，不信任副檔名。
          </p>
          <div className="portability-actions">
            <label className="file-picker">
              選擇活動檔案
              <input type="file" accept=".fit,.gpx,.tcx" onChange={handleImport} />
            </label>
            {importMessage && (
              <Status
                kind={importMessage.includes("失敗") ? "danger" : "positive"}
                label={importMessage}
              />
            )}
          </div>
          {/* `download` rather than relying on Content-Disposition alone.
              WebKit renders text/csv inline whatever the header says, so Safari
              users got a page of comma-separated text where every other browser
              gave them a file. The attribute states the intent at the link, and
              the server still supplies the filename. */}
          <div className="export-links">
            <a href="/api/v1/activities/export.csv" download>活動 CSV</a>
            <a href="/api/v1/health/export.csv" download>健康 CSV</a>
          </div>
          <Button variant="secondary" disabled>備份／還原（僅限 CLI）</Button>
          <p className="muted">憑證、資料庫結構升級與還原不會開放給瀏覽器執行。</p>
        </Card>
      </section>
    </div>
  );
}
