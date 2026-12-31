import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useEffect, useRef, useState } from "react";

import {
  getHealth,
  mutationErrorMessage,
  type SyncJobItemResponse,
  type SyncJobResponse,
  type SyncJobStatus,
  type SyncJobSubmitRequest,
  type SyncJobSummaryResponse,
  type SyncOperation,
} from "../../api/client";
import { syncDomainLabel } from "../../utils/labels";
import {
  useCancelSyncJob,
  useResumeSyncJob,
  useSubmitSyncJob,
  useSyncJob,
  useSyncJobs,
} from "../../api/syncQueries";
import { AnalysisMaintenanceState } from "../analysis/AnalysisMaintenanceState";
import { Button, Card, EmptyState, ErrorState, Skeleton, Status, Table } from "../ui";
import type { TableColumn } from "../ui/Table";
import "../../styles/sync.css";

type StatusKind = "positive" | "caution" | "danger" | "unknown";

const OPERATION_LABELS: Record<SyncOperation, string> = {
  daily: "每日資料",
  streams: "活動串流與圈數",
  zones: "訓練區間",
  lt: "乳酸閾值",
  rr: "RR 間期",
};

const JOB_STATUS: Record<SyncJobStatus, { kind: StatusKind; label: string }> = {
  queued: { kind: "unknown", label: "排隊中" },
  running: { kind: "caution", label: "執行中" },
  success: { kind: "positive", label: "完成" },
  partial: { kind: "caution", label: "部分完成" },
  failed: { kind: "danger", label: "失敗" },
  cancelled: { kind: "unknown", label: "已取消" },
};

const ITEM_STATUS: Record<SyncJobItemResponse["status"], string> = {
  pending: "待處理",
  running: "執行中",
  success: "完成",
  failed: "失敗",
  skipped: "略過",
  cancelled: "已取消",
};

function formatTimestamp(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return value;
  return new Intl.DateTimeFormat("zh-TW", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

function jobProgress(job: SyncJobResponse | SyncJobSummaryResponse): {
  maximum: number;
  processed: number;
  percent: number;
} {
  const maximum = Math.max(1, job.total_items);
  const processed = Math.min(maximum, job.completed_items + job.failed_items);
  return { maximum, processed, percent: Math.round((processed / maximum) * 100) };
}

function jobRange(job: SyncJobResponse | SyncJobSummaryResponse): string {
  if (job.requested_from && job.requested_through) {
    return `${job.requested_from} → ${job.requested_through}`;
  }
  return job.requested_from ?? job.requested_through ?? "從持久化游標繼續";
}

function itemError(item: SyncJobItemResponse): string {
  if (item.error_message) return item.error_message;
  if (item.error_code) return item.error_code;
  return "未提供錯誤細節";
}

function JobStatus({ job }: { job: SyncJobResponse | SyncJobSummaryResponse }) {
  const status = JOB_STATUS[job.status];
  const progress = jobProgress(job);
  const detail = job.status === "partial"
    ? `完成 ${job.completed_items} / ${job.total_items}；失敗 ${job.failed_items}，可重試未完成項目`
    : `已處理 ${progress.processed} / ${job.total_items}；失敗 ${job.failed_items}`;
  return <Status kind={status.kind} label={status.label} detail={detail} />;
}

function JobProgress({ job }: { job: SyncJobResponse | SyncJobSummaryResponse }) {
  const progress = jobProgress(job);
  return (
    <div className="sync-progress">
      <div>
        <span>處理進度</span>
        <strong>{progress.percent}%</strong>
      </div>
      <progress
        aria-label={`工作 #${job.id} 處理進度`}
        max={progress.maximum}
        value={progress.processed}
      />
    </div>
  );
}

function JobHistory({
  items,
  selectedJobId,
  onSelect,
}: {
  items: SyncJobSummaryResponse[];
  selectedJobId: number | null;
  onSelect: (jobId: number) => void;
}) {
  return (
    <ol className="sync-history-list">
      {items.map((job) => (
        <li key={job.id}>
          <button
            type="button"
            className={job.id === selectedJobId ? "is-selected" : ""}
            aria-pressed={job.id === selectedJobId}
            aria-label={`檢視工作 #${job.id}：${OPERATION_LABELS[job.operation as SyncOperation] ?? syncDomainLabel(job.operation)}`}
            onClick={() => onSelect(job.id)}
          >
            <span className="sync-history-heading">
              <strong>#{job.id} {OPERATION_LABELS[job.operation as SyncOperation] ?? syncDomainLabel(job.operation)}</strong>
              <small>{formatTimestamp(job.submitted_at)}</small>
            </span>
            <JobStatus job={job} />
          </button>
        </li>
      ))}
    </ol>
  );
}

function JobDetail({
  job,
  onCancel,
  onResume,
  cancelPending,
  resumePending,
}: {
  job: SyncJobResponse;
  onCancel: () => void;
  onResume: () => void;
  cancelPending: boolean;
  resumePending: boolean;
}) {
  const items = job.items ?? [];
  const errors = items.filter((item) => item.status === "failed" || item.error_code || item.error_message);
  const columns: TableColumn<SyncJobItemResponse>[] = [
    { key: "item", header: "項目", render: (item) => <><strong>{syncDomainLabel(item.domain)}</strong><br /><small>{item.item_key}</small></> },
    { key: "status", header: "狀態", render: (item) => ITEM_STATUS[item.status] },
    { key: "attempts", header: "嘗試", render: (item) => item.attempts },
    { key: "ended", header: "完成時間", render: (item) => formatTimestamp(item.ended_at) },
    { key: "error", header: "錯誤", render: (item) => item.status === "failed" ? itemError(item) : "—" },
  ];
  const canCancel = job.status === "queued" || job.status === "running";
  const canResume = job.status === "partial" || job.status === "failed" || job.status === "cancelled";

  return (
    <div className="sync-job-detail">
      <header>
        <div>
          <p className="eyebrow">工作 #{job.id}</p>
          <h2>{OPERATION_LABELS[job.operation as SyncOperation] ?? syncDomainLabel(job.operation)}</h2>
          <p>{jobRange(job)} · 送出於 {formatTimestamp(job.submitted_at)}</p>
        </div>
        <div className="sync-job-actions">
          {canCancel && (
            <Button variant="secondary" onClick={onCancel} disabled={cancelPending || Boolean(job.cancel_requested_at)}>
              {job.cancel_requested_at ? "已要求取消" : cancelPending ? "要求取消中…" : "在項目邊界取消"}
            </Button>
          )}
          {canResume && (
            <Button onClick={onResume} disabled={resumePending}>
              {resumePending ? "重新排隊中…" : "重試未完成項目"}
            </Button>
          )}
        </div>
      </header>
      <JobStatus job={job} />
      <JobProgress job={job} />
      {job.error_message && <Status kind={job.status === "partial" ? "caution" : "danger"} label="工作訊息" detail={job.error_message} />}
      {errors.length > 0 && (
        <section className="sync-item-errors" aria-labelledby={`sync-errors-${job.id}`}>
          <h3 id={`sync-errors-${job.id}`}>未完成項目與錯誤</h3>
          <ul>
            {errors.map((item) => (
              <li key={item.id}>
                <strong>{syncDomainLabel(item.domain)}／{item.item_key}</strong>
                <span>{item.error_code ? `${item.error_code}：` : ""}{itemError(item)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {items.length > 0
        ? <Table caption={`同步工作 #${job.id} 項目明細`} columns={columns} rows={items} />
        : <EmptyState title="這個工作沒有項目明細">工作可能仍在建立中，頁面會自動重新整理。</EmptyState>}
    </div>
  );
}

export function SyncPage() {
  const queryClient = useQueryClient();
  const jobs = useSyncJobs();
  const [selectedJobId, setSelectedJobId] = useState<number | null>(null);
  const submit = useSubmitSyncJob();
  const effectiveSelectedJobId = selectedJobId ?? submit.data?.id ?? jobs.data?.items[0]?.id ?? null;
  const detail = useSyncJob(effectiveSelectedJobId);
  const cancel = useCancelSyncJob();
  const resume = useResumeSyncJob();
  const health = useQuery({
    queryKey: ["health"],
    queryFn: getHealth,
    retry: false,
    staleTime: 5_000,
  });
  const [operation, setOperation] = useState<SyncOperation>("daily");
  const [limit, setLimit] = useState(50);
  const [sleepSeconds, setSleepSeconds] = useState(0.5);
  const [fromDate, setFromDate] = useState("");
  const [through, setThrough] = useState("");
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const previousJobStatus = useRef<SyncJobStatus | null>(null);

  useEffect(() => {
    const nextStatus = detail.data?.status ?? null;
    const previous = previousJobStatus.current;
    previousJobStatus.current = nextStatus;
    if (
      previous
      && (previous === "queued" || previous === "running")
      && nextStatus
      && nextStatus !== "queued"
      && nextStatus !== "running"
    ) {
      void queryClient.invalidateQueries({ queryKey: ["health"] });
    }
  }, [detail.data?.status, queryClient]);

  function submitJob(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setActionMessage(null);
    const payload: SyncJobSubmitRequest = {
      operation,
      limit,
      sleep_seconds: sleepSeconds,
      ...(operation === "daily" || operation === "zones"
        ? { from_date: fromDate || null }
        : {}),
      ...(operation === "daily" ? { through: through || null } : {}),
    };
    submit.mutate(payload, {
      onSuccess: (job) => {
        setSelectedJobId(job.id);
        setActionMessage(`工作 #${job.id} 已送出；頁面會追蹤到終態。`);
      },
      onError: (error) => setActionMessage(mutationErrorMessage(error, "同步工作送出失敗")),
    });
  }

  function cancelJob() {
    if (effectiveSelectedJobId === null) return;
    setActionMessage(null);
    cancel.mutate(effectiveSelectedJobId, {
      onSuccess: () => setActionMessage("已登記取消；會在目前項目結束後生效。"),
      onError: (error) => setActionMessage(mutationErrorMessage(error, "取消要求失敗")),
    });
  }

  function resumeJob() {
    if (effectiveSelectedJobId === null) return;
    setActionMessage(null);
    resume.mutate(effectiveSelectedJobId, {
      onSuccess: () => setActionMessage("未完成項目已重新排隊。"),
      onError: (error) => setActionMessage(mutationErrorMessage(error, "重新排隊失敗")),
    });
  }

  const analysis = health.data ? {
    status: health.data.analysis_status,
    migration_required: health.data.migration_required,
    reasons: health.data.analysis_reasons,
    requested_date: health.data.requested_date,
    latest_snapshot_date: health.data.latest_snapshot_date,
    schema_version: health.data.schema_version,
    required_schema_version: health.data.required_schema_version,
  } : undefined;
  const maintenanceStatus = health.data?.analysis_status === "missing"
    ? "missing"
    : health.data?.analysis_status === "stale"
      ? "stale"
      : undefined;

  return (
    <div className="page-content sync-page">
      <header className="page-heading">
        <div>
          <p className="eyebrow">資料作業</p>
          <h1>資料同步</h1>
          <p>以持久化工作追蹤每日資料與各資料域；部分完成會保留錯誤並可續跑。</p>
        </div>
      </header>

      {actionMessage && <div className="toast" role="status" aria-live="polite">{actionMessage}</div>}

      <Card className="sync-submit-card">
        <div>
          <h2>建立同步工作</h2>
          <p className="muted">送出後即寫入 SQLite；關閉頁面不會遺失工作狀態。</p>
        </div>
        <form onSubmit={submitJob}>
          <label>
            資料域
            <select value={operation} onChange={(event) => setOperation(event.target.value as SyncOperation)}>
              {Object.entries(OPERATION_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          {(operation === "daily" || operation === "zones") && (
            <label>
              起始日期（選填）
              <input type="date" value={fromDate} onChange={(event) => setFromDate(event.target.value)} />
            </label>
          )}
          {operation === "daily" && (
            <label>
              截止日期（選填）
              <input type="date" value={through} min={fromDate || undefined} onChange={(event) => setThrough(event.target.value)} />
            </label>
          )}
          <label>
            最大項目數
            <input type="number" min="1" max="500" value={limit} onChange={(event) => setLimit(event.target.valueAsNumber || 1)} />
          </label>
          <label>
            項目間隔（秒）
            <input type="number" min="0" max="60" step="0.1" value={sleepSeconds} onChange={(event) => setSleepSeconds(event.target.valueAsNumber || 0)} />
          </label>
          <Button type="submit" disabled={submit.isPending}>
            {submit.isPending ? "送出中…" : `同步${OPERATION_LABELS[operation]}`}
          </Button>
        </form>
      </Card>

      <section className="sync-workspace" aria-label="同步工作歷史與明細">
        <Card className="sync-history-card">
          <div className="sync-section-heading">
            <div>
              <h2>工作歷史</h2>
              <p className="muted">最新 50 筆；執行中每 2 秒更新。</p>
            </div>
            <Button variant="ghost" onClick={() => jobs.refetch()} disabled={jobs.isFetching}>重新整理</Button>
          </div>
          {jobs.isPending && <div data-testid="sync-history-loading"><Skeleton height="88px" /><Skeleton height="88px" /></div>}
          {jobs.isError && (
            <ErrorState
              title="同步工作歷史無法載入"
              detail={mutationErrorMessage(jobs.error, "請確認本機 API 與資料庫結構。")}
              onRetry={() => jobs.refetch()}
            />
          )}
          {jobs.data?.items.length === 0 && (
            <EmptyState title="尚無同步工作">從上方選擇資料域並送出第一個持久化工作。</EmptyState>
          )}
          {jobs.data?.items.length
            ? <JobHistory items={jobs.data.items} selectedJobId={effectiveSelectedJobId} onSelect={setSelectedJobId} />
            : null}
        </Card>

        <Card className="sync-detail-card">
          {effectiveSelectedJobId === null && !jobs.isPending
            ? <EmptyState title="尚未選取工作">從工作歷史選擇一筆以檢視各項目進度。</EmptyState>
            : null}
          {effectiveSelectedJobId !== null && detail.isPending && <Skeleton height="280px" />}
          {effectiveSelectedJobId !== null && detail.isError && (
            <ErrorState
              title={`工作 #${effectiveSelectedJobId} 明細無法載入`}
              detail={mutationErrorMessage(detail.error, "請重新整理工作明細。")}
              onRetry={() => detail.refetch()}
            />
          )}
          {detail.data && (
            <JobDetail
              job={detail.data}
              onCancel={cancelJob}
              onResume={resumeJob}
              cancelPending={cancel.isPending}
              resumePending={resume.isPending}
            />
          )}
        </Card>
      </section>

      <section className="sync-analysis" aria-labelledby="sync-analysis-title">
        <header>
          <div>
            <p className="eyebrow">分析核心</p>
            <h2 id="sync-analysis-title">分析資料新鮮度</h2>
          </div>
          <p className="muted">若同步讓分析快照過期，必須先試跑、確認寫入，再驗證健康狀態為最新。</p>
        </header>
        {health.isPending && <Skeleton height="76px" />}
        {health.data?.analysis_status === "current" && (
          <Status kind="positive" label="分析資料為最新" detail={`最新快照 ${health.data.latest_snapshot_date ?? "—"} · ${health.data.algorithm_version}`} />
        )}
        <AnalysisMaintenanceState
          analysis={analysis}
          error={health.error}
          status={maintenanceStatus}
          onRetry={() => health.refetch()}
          onCurrent={() => health.refetch()}
        />
      </section>
    </div>
  );
}
