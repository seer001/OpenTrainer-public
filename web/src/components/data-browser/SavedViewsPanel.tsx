import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  createSavedView,
  deleteSavedView,
  duplicateSavedView,
  getSavedViews,
  mutationErrorMessage,
  renameSavedView,
  setDefaultSavedView,
  updateSavedView,
  type ActivitySavedViewConfig,
} from "../../api/client";
import { Button } from "../ui";

type SavedViewConfig = ActivitySavedViewConfig | Record<string, unknown>;

type SavedViewAction =
  | { kind: "update"; id: number; config: SavedViewConfig }
  | { kind: "rename"; id: number; name: string }
  | { kind: "duplicate"; id: number; name: string }
  | { kind: "default"; id: number }
  | { kind: "delete"; id: number };

type SavedViewsPanelProps = {
  currentConfig: ActivitySavedViewConfig;
  onLoad: (config: SavedViewConfig) => void;
};

export function SavedViewsPanel({ currentConfig, onLoad }: SavedViewsPanelProps) {
  const queryClient = useQueryClient();
  const [newName, setNewName] = useState("");
  const [renameDraft, setRenameDraft] = useState<{ id: number; name: string } | null>(null);
  const [duplicateDraft, setDuplicateDraft] = useState<{ id: number; name: string } | null>(null);
  const [deleteConfirmation, setDeleteConfirmation] = useState<number | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const savedViews = useQuery({
    queryKey: ["saved-views", "activities"],
    queryFn: ({ signal }) => getSavedViews(signal),
    retry: false,
  });

  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["saved-views", "activities"] });
  const createMutation = useMutation({
    mutationFn: () => createSavedView({
      view_type: "activities",
      name: newName.trim(),
      config: currentConfig,
    }),
    onSuccess: () => {
      setNewName("");
      setMessage("檢視已儲存。");
      refresh();
    },
  });
  const actionMutation = useMutation<unknown, Error, SavedViewAction>({
    mutationFn: async (action) => {
      switch (action.kind) {
        case "update":
          return updateSavedView(action.id, action.config);
        case "rename":
          return renameSavedView(action.id, action.name);
        case "duplicate":
          return duplicateSavedView(action.id, action.name);
        case "default":
          return setDefaultSavedView(action.id);
        case "delete":
          return deleteSavedView(action.id);
      }
    },
    onSuccess: (_result, action) => {
      const labels: Record<SavedViewAction["kind"], string> = {
        update: "檢視已更新為目前條件。",
        rename: "檢視已重新命名。",
        duplicate: "檢視已建立副本。",
        default: "預設檢視已更新。",
        delete: "檢視已刪除。",
      };
      setRenameDraft(null);
      setDuplicateDraft(null);
      setDeleteConfirmation(null);
      setMessage(labels[action.kind]);
      refresh();
    },
  });
  const mutationError = createMutation.error ?? actionMutation.error;

  return (
    <details className="saved-view-chooser">
      <summary>已儲存檢視</summary>
      <div>
        <form
          className="saved-view-create"
          aria-label="儲存目前活動檢視"
          onSubmit={(event) => {
            event.preventDefault();
            createMutation.mutate();
          }}
        >
          <label>
            檢視名稱
            <input
              value={newName}
              onChange={(event) => {
                setNewName(event.target.value);
                createMutation.reset();
              }}
              placeholder="例如：週期長跑"
            />
          </label>
          <Button type="submit" variant="secondary" disabled={!newName.trim() || createMutation.isPending}>
            儲存目前檢視
          </Button>
        </form>
        {savedViews.isPending && <p role="status">正在載入已儲存檢視…</p>}
        {savedViews.isError && (
          <p role="alert">
            {mutationErrorMessage(savedViews.error, "無法載入已儲存檢視")}
            {" "}
            <button type="button" onClick={() => void savedViews.refetch()}>再試一次</button>
          </p>
        )}
        {savedViews.isSuccess && savedViews.data.items.filter((view) => view.view_type === "activities").length === 0 && (
          <p className="muted">尚未儲存任何活動檢視。</p>
        )}
        {savedViews.isSuccess && savedViews.data.items.filter((view) => view.view_type === "activities").map((view) => (
          <article className="saved-view-row" key={view.id}>
            <div className="saved-view-title">
              <button type="button" onClick={() => onLoad(view.config)}>載入 {view.name}</button>
              {view.is_default && <span>預設</span>}
            </div>
            <div className="saved-view-actions" aria-label={`${view.name} 操作`}>
              <Button
                type="button"
                variant="ghost"
                onClick={() => {
                  setMessage(null);
                  actionMutation.mutate({ kind: "update", id: view.id, config: currentConfig });
                }}
                disabled={actionMutation.isPending}
              >
                更新
              </Button>
              <Button type="button" variant="ghost" onClick={() => setRenameDraft({ id: view.id, name: view.name })}>
                重新命名
              </Button>
              <Button type="button" variant="ghost" onClick={() => setDuplicateDraft({ id: view.id, name: `${view.name} 副本` })}>
                建立副本
              </Button>
              {!view.is_default && (
                <Button
                  type="button"
                  variant="ghost"
                  onClick={() => actionMutation.mutate({ kind: "default", id: view.id })}
                  disabled={actionMutation.isPending}
                >
                  設為預設
                </Button>
              )}
              <Button type="button" variant="ghost" onClick={() => setDeleteConfirmation(view.id)}>
                刪除
              </Button>
            </div>
            {renameDraft?.id === view.id && (
              <form
                className="saved-view-inline-form"
                aria-label={`重新命名 ${view.name}`}
                onSubmit={(event) => {
                  event.preventDefault();
                  actionMutation.mutate({ kind: "rename", id: view.id, name: renameDraft.name.trim() });
                }}
              >
                <label>
                  新名稱
                  <input
                    autoFocus
                    required
                    value={renameDraft.name}
                    onChange={(event) => setRenameDraft({ id: view.id, name: event.target.value })}
                  />
                </label>
                <Button type="submit" disabled={!renameDraft.name.trim() || actionMutation.isPending}>儲存名稱</Button>
                <Button type="button" variant="secondary" onClick={() => setRenameDraft(null)}>取消</Button>
              </form>
            )}
            {duplicateDraft?.id === view.id && (
              <form
                className="saved-view-inline-form"
                aria-label={`建立 ${view.name} 的副本`}
                onSubmit={(event) => {
                  event.preventDefault();
                  actionMutation.mutate({ kind: "duplicate", id: view.id, name: duplicateDraft.name.trim() });
                }}
              >
                <label>
                  副本名稱
                  <input
                    autoFocus
                    required
                    value={duplicateDraft.name}
                    onChange={(event) => setDuplicateDraft({ id: view.id, name: event.target.value })}
                  />
                </label>
                <Button type="submit" disabled={!duplicateDraft.name.trim() || actionMutation.isPending}>建立副本</Button>
                <Button type="button" variant="secondary" onClick={() => setDuplicateDraft(null)}>取消</Button>
              </form>
            )}
            {deleteConfirmation === view.id && (
              <div className="saved-view-confirm" role="group" aria-label={`確認刪除 ${view.name}`}>
                <span>確定刪除這個檢視？</span>
                <Button
                  type="button"
                  onClick={() => actionMutation.mutate({ kind: "delete", id: view.id })}
                  disabled={actionMutation.isPending}
                >
                  確認刪除
                </Button>
                <Button type="button" variant="secondary" onClick={() => setDeleteConfirmation(null)}>取消</Button>
              </div>
            )}
          </article>
        ))}
        {mutationError && <p role="alert">{mutationErrorMessage(mutationError, "檢視操作失敗")}</p>}
        {message && <p role="status">{message}</p>}
      </div>
    </details>
  );
}
