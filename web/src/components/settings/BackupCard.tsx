import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  downloadBackupArchive,
  getBackupSettings,
  mutationErrorMessage,
  putBackupSettings,
  type BackupSettingsResponse,
} from "../../api/client";
import { Button, Card, ErrorState, Skeleton, Status } from "../ui";

const SOURCE_LABEL: Record<BackupSettingsResponse["effective_source"], string> = {
  environment: "環境變數 OPENTRAINER_BACKUP_DIR",
  settings: "這個頁面",
  config_file: "config.toml",
  default: "預設位置",
};

export function BackupCard() {
  const queryClient = useQueryClient();
  const settings = useQuery({
    queryKey: ["settings", "backup"],
    queryFn: ({ signal }) => getBackupSettings(signal),
    retry: false,
  });
  const [directory, setDirectory] = useState<string | null>(null);
  const [keep, setKeep] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  const save = useMutation({
    mutationFn: putBackupSettings,
    onSuccess: (value) => {
      queryClient.setQueryData(["settings", "backup"], value);
      setDirectory(null);
      setKeep(null);
      setFailed(false);
      setMessage("備份設定已儲存");
    },
    onError: (error) => {
      setFailed(true);
      setMessage(mutationErrorMessage(error, "備份設定儲存失敗"));
    },
  });

  const exportArchive = useMutation({
    mutationFn: downloadBackupArchive,
    onSuccess: (name) => {
      setFailed(false);
      setMessage(`已匯出 ${name}`);
    },
    onError: (error) => {
      setFailed(true);
      setMessage(mutationErrorMessage(error, "匯出失敗"));
    },
  });

  if (settings.isPending) {
    return (
      <Card>
        <h2>備份</h2>
        <Skeleton height="8rem" />
      </Card>
    );
  }
  if (settings.isError) {
    return (
      <Card>
        <h2>備份</h2>
        <ErrorState title="備份設定無法載入" onRetry={() => void settings.refetch()} />
      </Card>
    );
  }

  const stored = settings.data;
  const currentDirectory = directory ?? stored.directory ?? "";
  const currentKeep = keep ?? String(stored.keep);
  const overridden = stored.effective_source !== "settings" && stored.directory != null;

  return (
    <Card>
      <h2>備份</h2>
      <p className="field-hint">
        一組備份包含資料庫、原始檔案封存與 manifest 三個檔案。留空則使用預設位置。
        路徑不能放在資料目錄裡面，否則下一次備份會把前一次整個包進去。
      </p>

      <label>
        <span>備份資料夾</span>
        <input
          type="text"
          value={currentDirectory}
          placeholder={stored.effective_directory}
          spellCheck={false}
          onChange={(event) => setDirectory(event.target.value)}
        />
      </label>

      <label>
        <span>保留份數</span>
        <input
          type="number"
          min={1}
          max={60}
          value={currentKeep}
          onChange={(event) => setKeep(event.target.value)}
        />
      </label>

      <Status
        kind={stored.effective_directory_exists ? "positive" : "caution"}
        label={`目前生效：${stored.effective_directory}`}
        detail={
          stored.effective_directory_exists
            ? `來源：${SOURCE_LABEL[stored.effective_source]}`
            : `來源：${SOURCE_LABEL[stored.effective_source]}。這個資料夾還不存在，第一次備份時才會建立。`
        }
      />
      {overridden && (
        // Saying nothing here would leave someone convinced their setting is
        // broken, when something with higher precedence is simply winning.
        <Status
          kind="caution"
          label="這個頁面的設定目前沒有生效"
          detail={`${SOURCE_LABEL[stored.effective_source]} 的優先順序較高。排程備份使用安裝時指定的路徑。`}
        />
      )}

      <div className="backup-actions">
        <Button
          onClick={() =>
            save.mutate({
              directory: currentDirectory.trim() ? currentDirectory.trim() : null,
              keep: Number(currentKeep) || stored.keep,
            })
          }
          disabled={save.isPending}
        >
          {save.isPending ? "儲存中…" : "儲存備份設定"}
        </Button>
        <Button
          variant="secondary"
          onClick={() => exportArchive.mutate()}
          disabled={exportArchive.isPending}
        >
          {exportArchive.isPending ? "匯出中…" : "匯出成單一檔案"}
        </Button>
      </div>
      <p className="field-hint">
        匯出會即時建立一份新的備份並下載成一個 .tar.gz，適合存到外接硬碟或雲端。
        解壓後就是 `db restore` 可以直接讀的三個檔案。
      </p>

      {message && (
        <Status kind={failed ? "danger" : "positive"} label={message} />
      )}
    </Card>
  );
}
