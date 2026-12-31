import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  createActivityType,
  createTag,
  deleteActivityType,
  deleteTag,
  getActivityTypes,
  getTags,
  mutationErrorMessage,
  patchActivityType,
  patchTag,
  type ActivityTypeResponse,
  type MetadataDeleteResponse,
  type TagResponse,
} from "../../api/client";
import { sportLabel } from "../../utils/labels";
import { Button, Card, EmptyState, ErrorState, Skeleton, Status } from "../ui";

type ActivityTypeDraft = {
  name: string;
  sport: string;
  color: string;
  sortOrder: string;
};

type TagDraft = {
  name: string;
  color: string;
};

type MetadataAction =
  | { kind: "create-type"; draft: ActivityTypeDraft }
  | { kind: "update-type"; id: number; draft: ActivityTypeDraft }
  | { kind: "set-type-active"; id: number; active: boolean }
  | { kind: "dispose-type"; id: number }
  | { kind: "create-tag"; draft: TagDraft }
  | { kind: "update-tag"; id: number; draft: TagDraft }
  | { kind: "set-tag-active"; id: number; active: boolean }
  | { kind: "dispose-tag"; id: number };

type DeleteConfirmation = {
  kind: "type" | "tag";
  id: number;
  name: string;
  usageCount: number;
};

const emptyActivityTypeDraft = (): ActivityTypeDraft => ({ name: "", sport: "", color: "", sortOrder: "0" });
const emptyTagDraft = (): TagDraft => ({ name: "", color: "" });

function activityTypeDraft(item: ActivityTypeResponse): ActivityTypeDraft {
  return {
    name: item.name,
    sport: item.sport ?? "",
    color: item.color ?? "",
    sortOrder: String(item.sort_order),
  };
}

function tagDraft(item: TagResponse): TagDraft {
  return { name: item.name, color: item.color ?? "" };
}

function optionalText(value: string): string | null {
  return value.trim() || null;
}

export function MetadataPage() {
  const queryClient = useQueryClient();
  const activityTypes = useQuery({
    queryKey: ["metadata", "activity-types", "all"],
    queryFn: ({ signal }) => getActivityTypes(true, signal),
    retry: false,
  });
  const tags = useQuery({
    queryKey: ["metadata", "tags", "all"],
    queryFn: ({ signal }) => getTags(true, signal),
    retry: false,
  });
  const [newActivityType, setNewActivityType] = useState<ActivityTypeDraft>(emptyActivityTypeDraft);
  const [newTag, setNewTag] = useState<TagDraft>(emptyTagDraft);
  const [editingType, setEditingType] = useState<{ id: number; draft: ActivityTypeDraft } | null>(null);
  const [editingTag, setEditingTag] = useState<{ id: number; draft: TagDraft } | null>(null);
  const [deleteConfirmation, setDeleteConfirmation] = useState<DeleteConfirmation | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: async (action: MetadataAction): Promise<unknown> => {
      switch (action.kind) {
        case "create-type":
          return createActivityType({
            name: action.draft.name.trim(),
            sport: optionalText(action.draft.sport),
            color: optionalText(action.draft.color),
            sort_order: Number(action.draft.sortOrder),
          });
        case "update-type":
          return patchActivityType(action.id, {
            name: action.draft.name.trim(),
            sport: optionalText(action.draft.sport),
            color: optionalText(action.draft.color),
            sort_order: Number(action.draft.sortOrder),
          });
        case "set-type-active":
          return patchActivityType(action.id, { active: action.active });
        case "dispose-type":
          return deleteActivityType(action.id);
        case "create-tag":
          return createTag({ name: action.draft.name.trim(), color: optionalText(action.draft.color) });
        case "update-tag":
          return patchTag(action.id, { name: action.draft.name.trim(), color: optionalText(action.draft.color) });
        case "set-tag-active":
          return patchTag(action.id, { active: action.active });
        case "dispose-tag":
          return deleteTag(action.id);
      }
    },
    onSuccess: (result, action) => {
      if (action.kind.includes("type")) {
        void queryClient.invalidateQueries({ queryKey: ["metadata", "activity-types"] });
      } else {
        void queryClient.invalidateQueries({ queryKey: ["metadata", "tags"] });
      }
      if (action.kind === "create-type") {
        setNewActivityType(emptyActivityTypeDraft());
        setMessage("活動類型已建立。");
      } else if (action.kind === "create-tag") {
        setNewTag(emptyTagDraft());
        setMessage("標籤已建立。");
      } else if (action.kind === "update-type" || action.kind === "update-tag") {
        setEditingType(null);
        setEditingTag(null);
        setMessage("分類資料已更新。");
      } else if (action.kind === "set-type-active" || action.kind === "set-tag-active") {
        setMessage(action.active ? "分類已重新啟用。" : "分類已封存。");
      } else {
        const disposition = (result as MetadataDeleteResponse).disposition;
        setMessage(disposition === "archived" ? "此分類仍被活動引用，已安全封存。" : "未被引用的分類已刪除。");
        setDeleteConfirmation(null);
      }
    },
  });

  const hasPartialFailure = (activityTypes.isError && tags.isSuccess) || (tags.isError && activityTypes.isSuccess);

  return (
    <div className="page-content metadata-page">
      <header className="page-heading">
        <div>
          <p className="eyebrow">活動分類資料</p>
          <h1>活動分類</h1>
          <p>管理活動類型與標籤；已被活動引用的項目只會封存，不會破壞歷史資料。</p>
        </div>
      </header>
      {hasPartialFailure && <div className="metadata-partial" role="status">部分分類資料無法載入，其餘管理功能仍可使用。</div>}
      {message && <div className="toast" role="status" aria-live="polite">{message}</div>}
      {mutation.isError && <div className="metadata-mutation-error" role="alert">{mutationErrorMessage(mutation.error, "分類操作失敗")}</div>}

      <div className="metadata-grid">
        <Card className="metadata-section">
          <div className="section-heading">
            <div><h2>活動類型</h2><p className="muted">可依運動限制類型，排序值較小者優先。</p></div>
          </div>
          <form
            className="editor-form metadata-create-form"
            aria-label="建立活動類型"
            onSubmit={(event) => {
              event.preventDefault();
              mutation.mutate({ kind: "create-type", draft: newActivityType });
            }}
          >
            <label>名稱<input required maxLength={120} value={newActivityType.name} onChange={(event) => setNewActivityType({ ...newActivityType, name: event.target.value })} /></label>
            <label>適用運動<input maxLength={80} value={newActivityType.sport} onChange={(event) => setNewActivityType({ ...newActivityType, sport: event.target.value })} placeholder="留白代表不限" /></label>
            <label>顏色<input maxLength={32} value={newActivityType.color} onChange={(event) => setNewActivityType({ ...newActivityType, color: event.target.value })} placeholder="#2563eb" /></label>
            <label>排序<input type="number" min="-10000" max="10000" value={newActivityType.sortOrder} onChange={(event) => setNewActivityType({ ...newActivityType, sortOrder: event.target.value })} /></label>
            <Button type="submit" disabled={!newActivityType.name.trim() || mutation.isPending}>建立活動類型</Button>
          </form>
          {activityTypes.isPending && <div aria-busy="true"><Skeleton height="72px" /><Skeleton height="72px" /></div>}
          {activityTypes.isError && <ErrorState title="活動類型無法載入" detail="標籤管理不受影響。" onRetry={() => void activityTypes.refetch()} />}
          {activityTypes.isSuccess && activityTypes.data.items.length === 0 && <EmptyState title="尚未建立活動類型">可先建立第一個活動類型。</EmptyState>}
          {activityTypes.isSuccess && activityTypes.data.items.length > 0 && (
            <ul className="metadata-list" aria-label="活動類型清單">
              {activityTypes.data.items.map((item) => {
                const draft = editingType?.id === item.id ? editingType.draft : null;
                return (
                  <li key={item.id} className={!item.active ? "is-archived" : ""}>
                    <div className="metadata-item-summary">
                      <span className="metadata-color" style={{ background: item.color ?? "var(--border)" }} aria-hidden="true" />
                      <div>
                        <strong>{item.name}</strong>
                        <span>{item.sport ? sportLabel(item.sport) : "所有運動"} · 使用 {item.usage_count} 次 · 排序 {item.sort_order}</span>
                      </div>
                      <Status kind={item.active ? "positive" : "unknown"} label={item.active ? "使用中" : "已封存"} />
                    </div>
                    {draft ? (
                      <form
                        className="editor-form metadata-inline-editor"
                        aria-label={`編輯活動類型 ${item.name}`}
                        onSubmit={(event) => {
                          event.preventDefault();
                          mutation.mutate({ kind: "update-type", id: item.id, draft });
                        }}
                      >
                        <label>名稱<input required value={draft.name} onChange={(event) => setEditingType({ id: item.id, draft: { ...draft, name: event.target.value } })} /></label>
                        <label>適用運動<input value={draft.sport} onChange={(event) => setEditingType({ id: item.id, draft: { ...draft, sport: event.target.value } })} /></label>
                        <label>顏色<input value={draft.color} onChange={(event) => setEditingType({ id: item.id, draft: { ...draft, color: event.target.value } })} /></label>
                        <label>排序<input type="number" min="-10000" max="10000" value={draft.sortOrder} onChange={(event) => setEditingType({ id: item.id, draft: { ...draft, sortOrder: event.target.value } })} /></label>
                        <Button type="submit" disabled={mutation.isPending}>儲存</Button>
                        <Button type="button" variant="secondary" onClick={() => setEditingType(null)}>取消</Button>
                      </form>
                    ) : (
                      <div className="metadata-actions">
                        <Button type="button" variant="ghost" onClick={() => setEditingType({ id: item.id, draft: activityTypeDraft(item) })}>編輯</Button>
                        {item.active ? (
                          <Button type="button" variant="secondary" onClick={() => setDeleteConfirmation({ kind: "type", id: item.id, name: item.name, usageCount: item.usage_count })}>
                            {item.usage_count > 0 ? "封存" : "刪除"}
                          </Button>
                        ) : (
                          <>
                            <Button type="button" variant="secondary" onClick={() => mutation.mutate({ kind: "set-type-active", id: item.id, active: true })}>重新啟用</Button>
                            {item.usage_count === 0 && <Button type="button" variant="ghost" onClick={() => setDeleteConfirmation({ kind: "type", id: item.id, name: item.name, usageCount: 0 })}>刪除</Button>}
                          </>
                        )}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </Card>

        <Card className="metadata-section">
          <div className="section-heading">
            <div><h2>標籤</h2><p className="muted">用於跨運動整理訓練目的與情境。</p></div>
          </div>
          <form
            className="editor-form metadata-create-form"
            aria-label="建立標籤"
            onSubmit={(event) => {
              event.preventDefault();
              mutation.mutate({ kind: "create-tag", draft: newTag });
            }}
          >
            <label>名稱<input required maxLength={120} value={newTag.name} onChange={(event) => setNewTag({ ...newTag, name: event.target.value })} /></label>
            <label>顏色<input maxLength={32} value={newTag.color} onChange={(event) => setNewTag({ ...newTag, color: event.target.value })} placeholder="#16a34a" /></label>
            <Button type="submit" disabled={!newTag.name.trim() || mutation.isPending}>建立標籤</Button>
          </form>
          {tags.isPending && <div aria-busy="true"><Skeleton height="72px" /><Skeleton height="72px" /></div>}
          {tags.isError && <ErrorState title="標籤無法載入" detail="活動類型管理不受影響。" onRetry={() => void tags.refetch()} />}
          {tags.isSuccess && tags.data.items.length === 0 && <EmptyState title="尚未建立標籤">可先建立第一個標籤。</EmptyState>}
          {tags.isSuccess && tags.data.items.length > 0 && (
            <ul className="metadata-list" aria-label="標籤清單">
              {tags.data.items.map((item) => {
                const draft = editingTag?.id === item.id ? editingTag.draft : null;
                return (
                  <li key={item.id} className={!item.active ? "is-archived" : ""}>
                    <div className="metadata-item-summary">
                      <span className="metadata-color" style={{ background: item.color ?? "var(--border)" }} aria-hidden="true" />
                      <div><strong>{item.name}</strong><span>使用 {item.usage_count} 次</span></div>
                      <Status kind={item.active ? "positive" : "unknown"} label={item.active ? "使用中" : "已封存"} />
                    </div>
                    {draft ? (
                      <form
                        className="editor-form metadata-inline-editor"
                        aria-label={`編輯標籤 ${item.name}`}
                        onSubmit={(event) => {
                          event.preventDefault();
                          mutation.mutate({ kind: "update-tag", id: item.id, draft });
                        }}
                      >
                        <label>名稱<input required value={draft.name} onChange={(event) => setEditingTag({ id: item.id, draft: { ...draft, name: event.target.value } })} /></label>
                        <label>顏色<input value={draft.color} onChange={(event) => setEditingTag({ id: item.id, draft: { ...draft, color: event.target.value } })} /></label>
                        <Button type="submit" disabled={mutation.isPending}>儲存</Button>
                        <Button type="button" variant="secondary" onClick={() => setEditingTag(null)}>取消</Button>
                      </form>
                    ) : (
                      <div className="metadata-actions">
                        <Button type="button" variant="ghost" onClick={() => setEditingTag({ id: item.id, draft: tagDraft(item) })}>編輯</Button>
                        {item.active ? (
                          <Button type="button" variant="secondary" onClick={() => setDeleteConfirmation({ kind: "tag", id: item.id, name: item.name, usageCount: item.usage_count })}>
                            {item.usage_count > 0 ? "封存" : "刪除"}
                          </Button>
                        ) : (
                          <>
                            <Button type="button" variant="secondary" onClick={() => mutation.mutate({ kind: "set-tag-active", id: item.id, active: true })}>重新啟用</Button>
                            {item.usage_count === 0 && <Button type="button" variant="ghost" onClick={() => setDeleteConfirmation({ kind: "tag", id: item.id, name: item.name, usageCount: 0 })}>刪除</Button>}
                          </>
                        )}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </Card>
      </div>

      {deleteConfirmation && (
        <div
          className="metadata-confirm"
          role="dialog"
          aria-modal="true"
          aria-labelledby="metadata-confirm-title"
          onKeyDown={(event) => {
            if (event.key === "Escape") setDeleteConfirmation(null);
          }}
        >
          <div>
            <h2 id="metadata-confirm-title">{deleteConfirmation.usageCount > 0 ? "確認封存" : "確認刪除"}</h2>
            <p>
              {deleteConfirmation.usageCount > 0
                ? `「${deleteConfirmation.name}」仍被 ${deleteConfirmation.usageCount} 筆活動引用，將只封存並保留歷史關聯。`
                : `「${deleteConfirmation.name}」沒有活動引用，刪除後無法復原。`}
            </p>
            <div>
              <Button
                autoFocus
                type="button"
                disabled={mutation.isPending}
                onClick={() => mutation.mutate({
                  kind: deleteConfirmation.kind === "type" ? "dispose-type" : "dispose-tag",
                  id: deleteConfirmation.id,
                })}
              >
                {deleteConfirmation.usageCount > 0 ? "確認封存" : "確認刪除"}
              </Button>
              <Button type="button" variant="secondary" onClick={() => setDeleteConfirmation(null)}>取消</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
