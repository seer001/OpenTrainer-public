import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  createEquipmentCategory,
  createEquipmentItem,
  getEquipmentCategories,
  mutationErrorMessage,
  patchEquipment,
  patchEquipmentCategory,
  type EquipmentCategoryResponse,
  type EquipmentItemCreate,
  type EquipmentItemPatch,
  type EquipmentResponse,
} from "../../api/client";
import { sportLabel } from "../../utils/labels";
import { Button, Card, ConfirmDialog, EmptyState, ErrorState, Metric, Skeleton, Status } from "../ui";

type ItemDraft = {
  name: string;
  brand: string;
  defaultSports: string;
  maxDistanceKm: string;
  maxDurationHours: string;
  purchasedDate: string;
  notes: string;
};

type CategoryDraft = {
  name: string;
  selectionMode: "single" | "multiple";
  sports: string;
};

const emptyItemDraft = (): ItemDraft => ({
  name: "",
  brand: "",
  defaultSports: "",
  maxDistanceKm: "",
  maxDurationHours: "",
  purchasedDate: "",
  notes: "",
});

function splitSports(value: string): string[] {
  return [...new Set(value.split(",").map((sport) => sport.trim()).filter(Boolean))];
}

function distanceLabel(meters: number | null | undefined): string {
  return `${((meters ?? 0) / 1000).toFixed(1)} km`;
}

function durationLabel(seconds: number | null | undefined): string {
  const totalMinutes = Math.round((seconds ?? 0) / 60);
  if (totalMinutes < 60) return `${totalMinutes} 分鐘`;
  return `${Math.floor(totalMinutes / 60)} 小時 ${totalMinutes % 60} 分鐘`;
}

function categoryDraftFor(category: EquipmentCategoryResponse): CategoryDraft {
  return {
    name: category.name,
    selectionMode: category.selection_mode,
    sports: category.sports.join(", "),
  };
}

function itemDraftFor(item: EquipmentResponse): ItemDraft {
  return {
    name: item.name,
    brand: item.brand ?? "",
    defaultSports: (item.default_sports ?? []).join(", "),
    maxDistanceKm: item.max_distance_m ? String(item.max_distance_m / 1000) : "",
    maxDurationHours: item.max_duration_s ? String(item.max_duration_s / 3600) : "",
    purchasedDate: item.purchased_at ?? "",
    notes: item.notes ?? "",
  };
}

export function EquipmentPage() {
  const queryClient = useQueryClient();
  const equipment = useQuery({
    queryKey: ["equipment", "categories"],
    queryFn: ({ signal }) => getEquipmentCategories(signal),
    retry: false,
  });
  const [categoryName, setCategoryName] = useState("");
  const [categorySports, setCategorySports] = useState("");
  const [categoryMode, setCategoryMode] = useState<"single" | "multiple">("single");
  const [newItems, setNewItems] = useState<Record<number, ItemDraft>>({});
  const [categoryEdit, setCategoryEdit] = useState<{ id: number; draft: CategoryDraft } | null>(null);
  const [itemEdit, setItemEdit] = useState<{ id: number; draft: ItemDraft } | null>(null);
  const [retiringItem, setRetiringItem] = useState<EquipmentResponse | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["equipment", "categories"] });
  const categoryCreate = useMutation({
    mutationFn: () => createEquipmentCategory({ name: categoryName.trim(), selection_mode: categoryMode, sports: splitSports(categorySports) }),
    onSuccess: () => { setCategoryName(""); setCategorySports(""); setMessage("裝備分類已建立"); refresh(); },
    onError: (error) => setMessage(mutationErrorMessage(error, "建立分類失敗")),
  });
  const categoryUpdate = useMutation({
    mutationFn: ({ id, draft }: { id: number; draft: CategoryDraft }) => patchEquipmentCategory(id, { name: draft.name.trim(), selection_mode: draft.selectionMode, sports: splitSports(draft.sports) }),
    onSuccess: () => { setCategoryEdit(null); setMessage("裝備分類已更新"); refresh(); },
    onError: (error) => setMessage(mutationErrorMessage(error, "更新分類失敗")),
  });
  const itemCreate = useMutation({
    mutationFn: ({ categoryId, draft }: { categoryId: number; draft: ItemDraft }) => {
      const payload: EquipmentItemCreate = {
        category_id: categoryId,
        name: draft.name.trim(),
        brand: draft.brand.trim() || null,
        initial_distance_m: 0,
        max_distance_m: draft.maxDistanceKm.trim() ? Number(draft.maxDistanceKm) * 1000 : null,
        max_duration_s: draft.maxDurationHours.trim() ? Number(draft.maxDurationHours) * 3600 : null,
        purchased_at: draft.purchasedDate || null,
        notes: draft.notes.trim() || null,
        default_sports: splitSports(draft.defaultSports),
      };
      return createEquipmentItem(payload);
    },
    onSuccess: (_item, variables) => { setNewItems((current) => ({ ...current, [variables.categoryId]: emptyItemDraft() })); setMessage("裝備項目已建立"); refresh(); },
    onError: (error) => setMessage(mutationErrorMessage(error, "建立項目失敗")),
  });
  const itemUpdate = useMutation({
    mutationFn: ({ id, draft }: { id: number; draft: ItemDraft }) => {
      const payload: EquipmentItemPatch = {
        name: draft.name.trim(),
        brand: draft.brand.trim() || null,
        default_sports: splitSports(draft.defaultSports),
        max_distance_m: draft.maxDistanceKm.trim() ? Number(draft.maxDistanceKm) * 1000 : null,
        max_duration_s: draft.maxDurationHours.trim() ? Number(draft.maxDurationHours) * 3600 : null,
        purchased_at: draft.purchasedDate || null,
        notes: draft.notes.trim() || null,
      };
      return patchEquipment(id, payload);
    },
    onSuccess: () => { setItemEdit(null); setMessage("裝備項目已更新"); refresh(); },
    onError: (error) => setMessage(mutationErrorMessage(error, "更新項目失敗")),
  });
  const retire = useMutation({
    mutationFn: (id: number) => patchEquipment(id, { active: false }),
    onSuccess: () => { setRetiringItem(null); setMessage("裝備項目已停用"); refresh(); },
    onError: (error) => setMessage(mutationErrorMessage(error, "停用項目失敗")),
  });
  const reactivate = useMutation({
    mutationFn: (id: number) => patchEquipment(id, { active: true, retired_at: null }),
    onSuccess: () => { setMessage("裝備項目已重新啟用"); refresh(); },
    onError: (error) => setMessage(mutationErrorMessage(error, "重新啟用項目失敗")),
  });

  if (equipment.isPending) return <div className="page-content"><Skeleton width="220px" height="3rem" /><Skeleton height="180px" /></div>;
  if (equipment.isError) return <div className="page-content"><ErrorState title="裝備無法載入" /></div>;

  const updateNewItem = (categoryId: number, key: keyof ItemDraft, value: string) => {
    setNewItems((current) => ({ ...current, [categoryId]: { ...(current[categoryId] ?? emptyItemDraft()), [key]: value } }));
  };

  return (
    <div className="page-content equipment-page">
      <header className="page-heading"><div><p className="eyebrow">裝備</p><h1>裝備</h1><p>管理鞋款、車輛與依運動類型套用的預設。</p></div></header>
      {message && <div className="toast" role="status">{message}</div>}
      <Card>
        <div className="section-heading"><h2>建立分類</h2><span className="muted">單選分類會限制同一活動只能選一項</span></div>
        <form className="editor-form" aria-label="建立裝備分類" onSubmit={(event) => { event.preventDefault(); categoryCreate.mutate(); }}>
          <label>名稱<input required value={categoryName} onChange={(event) => setCategoryName(event.target.value)} /></label>
          <label>適用運動<input value={categorySports} onChange={(event) => setCategorySports(event.target.value)} placeholder="running, cycling" /></label>
          <label>選取模式<select value={categoryMode} onChange={(event) => setCategoryMode(event.target.value as typeof categoryMode)}><option value="single">單選</option><option value="multiple">複選</option></select></label>
          <Button type="submit" disabled={categoryCreate.isPending}>建立分類</Button>
        </form>
      </Card>
      {equipment.data.items.length ? <section className="equipment-grid">{equipment.data.items.map((category) => {
        const draft = newItems[category.id] ?? emptyItemDraft();
        const editingCategory = categoryEdit?.id === category.id ? categoryEdit.draft : null;
        return <Card key={category.id}>
          <header className="equipment-category-header"><div><h2>{category.name}</h2><span>{category.selection_mode === "single" ? "單選" : "複選"} · {category.sports.map(sportLabel).join("、") || "所有運動"}</span></div><Metric label="項目" value={category.items.length} /></header>
          {editingCategory ? <form className="editor-form" aria-label={`編輯分類 ${category.name}`} onSubmit={(event) => { event.preventDefault(); categoryUpdate.mutate({ id: category.id, draft: editingCategory }); }}>
            <label>名稱<input required value={editingCategory.name} onChange={(event) => setCategoryEdit({ id: category.id, draft: { ...editingCategory, name: event.target.value } })} /></label>
            <label>適用運動<input value={editingCategory.sports} onChange={(event) => setCategoryEdit({ id: category.id, draft: { ...editingCategory, sports: event.target.value } })} /></label>
            <label>選取模式<select value={editingCategory.selectionMode} onChange={(event) => setCategoryEdit({ id: category.id, draft: { ...editingCategory, selectionMode: event.target.value as CategoryDraft["selectionMode"] } })}><option value="single">單選</option><option value="multiple">複選</option></select></label>
            <div><Button type="submit">儲存分類</Button> <Button type="button" variant="secondary" onClick={() => setCategoryEdit(null)}>取消</Button></div>
          </form> : <Button variant="ghost" onClick={() => setCategoryEdit({ id: category.id, draft: categoryDraftFor(category) })}>編輯分類</Button>}
          {category.items.map((item) => {
            const distanceProgress = item.max_distance_m && item.max_distance_m > 0 ? Math.min(100, ((item.total_distance_m ?? 0) / item.max_distance_m) * 100) : null;
            const durationProgress = item.max_duration_s && item.max_duration_s > 0 ? Math.min(100, ((item.total_duration_s ?? 0) / item.max_duration_s) * 100) : null;
            const editingItem = itemEdit?.id === item.id ? itemEdit.draft : null;
            return <div className="equipment-row" key={item.id}>
              <div><strong>{item.name}</strong><span>{item.brand ?? "品牌未填"} · {item.purchased_at ? `購買日 ${item.purchased_at}` : "購買日未填"}</span><span>累計 {distanceLabel(item.total_distance_m)} · 活動 {distanceLabel(item.activity_distance_m)} · {durationLabel(item.total_duration_s)}</span><span>預設運動：{(item.default_sports ?? []).map(sportLabel).join("、") || "未設定"}</span>{item.notes && <span>{item.notes}</span>}</div>
              <div className="equipment-usage">
                {distanceProgress !== null && <div className="equipment-progress" title={`已使用 ${distanceProgress.toFixed(0)}% 里程`}><i style={{ width: `${distanceProgress}%` }} /></div>}
                <small>{item.max_distance_m ? `${distanceLabel(item.total_distance_m)} / ${distanceLabel(item.max_distance_m)}` : "無里程上限"}</small>
                {durationProgress !== null && <div className="equipment-progress" title={`已使用 ${durationProgress.toFixed(0)}% 時間`}><i style={{ width: `${durationProgress}%` }} /></div>}
                <small>{item.max_duration_s ? `${durationLabel(item.total_duration_s)} / ${durationLabel(item.max_duration_s)}` : "無時間上限"}</small>
              </div>
              <div className="equipment-actions"><Status kind={item.active ? "positive" : "unknown"} label={item.active ? "使用中" : "已停用"} />{item.active ? <><Button variant="ghost" onClick={() => setItemEdit({ id: item.id, draft: itemDraftFor(item) })}>編輯</Button><Button variant="secondary" onClick={() => setRetiringItem(item)}>停用</Button></> : <Button variant="secondary" onClick={() => reactivate.mutate(item.id)} disabled={reactivate.isPending}>重新啟用</Button>}</div>
              {editingItem && <form className="editor-form equipment-inline-editor" aria-label={`編輯項目 ${item.name}`} onSubmit={(event) => { event.preventDefault(); itemUpdate.mutate({ id: item.id, draft: editingItem }); }}>
                <label>名稱<input required value={editingItem.name} onChange={(event) => setItemEdit({ id: item.id, draft: { ...editingItem, name: event.target.value } })} /></label>
                <label>品牌<input value={editingItem.brand} onChange={(event) => setItemEdit({ id: item.id, draft: { ...editingItem, brand: event.target.value } })} /></label>
                <label>預設運動<input value={editingItem.defaultSports} onChange={(event) => setItemEdit({ id: item.id, draft: { ...editingItem, defaultSports: event.target.value } })} /></label>
                <label>里程上限（公里）<input type="number" min="0" step="0.1" value={editingItem.maxDistanceKm} onChange={(event) => setItemEdit({ id: item.id, draft: { ...editingItem, maxDistanceKm: event.target.value } })} /></label>
                <label>時間上限（小時）<input type="number" min="0" step="0.1" value={editingItem.maxDurationHours} onChange={(event) => setItemEdit({ id: item.id, draft: { ...editingItem, maxDurationHours: event.target.value } })} /></label>
                <label>購買日期<input type="date" value={editingItem.purchasedDate} onChange={(event) => setItemEdit({ id: item.id, draft: { ...editingItem, purchasedDate: event.target.value } })} /></label>
                <label>備註<textarea value={editingItem.notes} onChange={(event) => setItemEdit({ id: item.id, draft: { ...editingItem, notes: event.target.value } })} /></label>
                <div><Button type="submit">儲存項目</Button> <Button type="button" variant="secondary" onClick={() => setItemEdit(null)}>取消</Button></div>
              </form>}
            </div>;
          })}
          <form className="editor-form equipment-item-create" aria-label={`建立項目 ${category.name}`} onSubmit={(event) => { event.preventDefault(); itemCreate.mutate({ categoryId: category.id, draft }); }}>
            <strong>新增項目</strong>
            <label>名稱<input required value={draft.name} onChange={(event) => updateNewItem(category.id, "name", event.target.value)} /></label>
            <label>品牌<input value={draft.brand} onChange={(event) => updateNewItem(category.id, "brand", event.target.value)} /></label>
            <label>預設運動<input value={draft.defaultSports} onChange={(event) => updateNewItem(category.id, "defaultSports", event.target.value)} placeholder={category.sports.join(", ") || "running, cycling"} /></label>
            <label>里程上限（公里）<input type="number" min="0" step="0.1" value={draft.maxDistanceKm} onChange={(event) => updateNewItem(category.id, "maxDistanceKm", event.target.value)} /></label>
            <label>時間上限（小時）<input type="number" min="0" step="0.1" value={draft.maxDurationHours} onChange={(event) => updateNewItem(category.id, "maxDurationHours", event.target.value)} /></label>
            <label>購買日期<input type="date" value={draft.purchasedDate} onChange={(event) => updateNewItem(category.id, "purchasedDate", event.target.value)} /></label>
            <label>備註<textarea value={draft.notes} onChange={(event) => updateNewItem(category.id, "notes", event.target.value)} /></label>
            <Button type="submit" disabled={itemCreate.isPending}>建立項目</Button>
          </form>
        </Card>;
      })}</section> : <EmptyState title="尚未建立裝備分類" />}
      {retiringItem && <ConfirmDialog title="停用裝備？" description={`「${retiringItem.name}」會保留歷史活動關聯，但將停止作為預設器材。`} confirmLabel="確認停用" busy={retire.isPending} onConfirm={() => retire.mutate(retiringItem.id)} onCancel={() => setRetiringItem(null)} />}
    </div>
  );
}
