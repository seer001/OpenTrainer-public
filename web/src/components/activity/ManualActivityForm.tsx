import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import {
  createManualActivity,
  mutationErrorMessage,
  type ManualActivityPayload,
} from "../../api/client";
import { useLocalDateKey } from "../../hooks/useLocalDateKey";
import { Button, Card, Status } from "../ui";

type Draft = {
  date: string;
  time: string;
  sport: string;
  duration_min: string;
  distance_km: string;
  elevation_gain_m: string;
  avg_hr: string;
  max_hr: string;
  calories: string;
  rpe: string;
  feeling: string;
};

const SPORTS = [
  { value: "running", label: "跑步" },
  { value: "cycling", label: "自行車" },
  { value: "swimming", label: "游泳" },
  { value: "hiking", label: "健行" },
  { value: "walking", label: "走路" },
  { value: "strength", label: "肌力訓練" },
  { value: "rowing", label: "划船" },
  { value: "other", label: "其他" },
];

function emptyDraft(today: string): Draft {
  return {
    date: today,
    time: "07:00",
    sport: "running",
    duration_min: "",
    distance_km: "",
    elevation_gain_m: "",
    avg_hr: "",
    max_hr: "",
    calories: "",
    rpe: "",
    feeling: "",
  };
}

function numberOrUndefined(value: string): number | undefined {
  const trimmed = value.trim();
  if (!trimmed) return undefined;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : undefined;
}

export function ManualActivityForm({ onClose }: { onClose: () => void }) {
  const today = useLocalDateKey();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Draft>(() => emptyDraft(today));
  const [message, setMessage] = useState<string | null>(null);
  const [duplicateOf, setDuplicateOf] = useState<number | null>(null);

  const create = useMutation({
    mutationFn: createManualActivity,
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: ["activities"] });
      setDraft(emptyDraft(today));
      setDuplicateOf(result.possible_duplicate_of ?? null);
      setMessage(`已新增活動 #${result.activity_id}。負荷與體能需重新計算後才會更新。`);
    },
    onError: (error) => {
      setDuplicateOf(null);
      setMessage(mutationErrorMessage(error, "新增活動失敗"));
    },
  });

  function set(field: keyof Draft, value: string) {
    setDraft({ ...draft, [field]: value });
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    const duration = numberOrUndefined(draft.duration_min);
    const distance = numberOrUndefined(draft.distance_km);
    // Blank stays missing: an unrecorded distance is not a distance of zero.
    const payload: ManualActivityPayload = {
      start_time: `${draft.date}T${draft.time}:00`,
      sport: draft.sport,
    };
    if (duration !== undefined) payload.duration_s = duration * 60;
    if (distance !== undefined) payload.distance_m = distance * 1000;
    const optional = ["elevation_gain_m", "avg_hr", "max_hr", "calories", "rpe", "feeling"] as const;
    for (const key of optional) {
      const value = numberOrUndefined(draft[key]);
      if (value !== undefined) payload[key] = value;
    }
    create.mutate(payload);
  }

  return (
    <Card className="manual-activity">
      <div className="section-heading">
        <h2>手動新增活動</h2>
        <Button variant="ghost" onClick={onClose}>關閉</Button>
      </div>
      <p className="muted">
        給沒有被裝置記錄到的訓練。只有日期、時間與運動類型是必填；留白的欄位
        保持未記錄，不會以 0 計入分析。
      </p>
      <form className="profile-form" onSubmit={submit}>
        <label>日期<input type="date" aria-label="日期" max={today} required value={draft.date} onChange={(e) => set("date", e.target.value)} /></label>
        <label>開始時間<input type="time" aria-label="開始時間" required value={draft.time} onChange={(e) => set("time", e.target.value)} /></label>
        <label>
          運動類型
          <select aria-label="運動類型" value={draft.sport} onChange={(e) => set("sport", e.target.value)}>
            {SPORTS.map((sport) => <option key={sport.value} value={sport.value}>{sport.label}</option>)}
          </select>
        </label>
        <label>時長（分鐘）<input type="number" inputMode="decimal" min={0} step="1" aria-label="時長（分鐘）" value={draft.duration_min} onChange={(e) => set("duration_min", e.target.value)} /></label>
        <label>距離（公里）<input type="number" inputMode="decimal" min={0} step="0.01" aria-label="距離（公里）" value={draft.distance_km} onChange={(e) => set("distance_km", e.target.value)} /></label>
        <label>爬升（公尺）<input type="number" inputMode="numeric" min={0} aria-label="爬升（公尺）" value={draft.elevation_gain_m} onChange={(e) => set("elevation_gain_m", e.target.value)} /></label>
        <label>平均心率<input type="number" inputMode="numeric" min={0} max={250} aria-label="平均心率" value={draft.avg_hr} onChange={(e) => set("avg_hr", e.target.value)} /></label>
        <label>最大心率<input type="number" inputMode="numeric" min={0} max={250} aria-label="最大心率" value={draft.max_hr} onChange={(e) => set("max_hr", e.target.value)} /></label>
        <label>熱量（kcal）<input type="number" inputMode="numeric" min={0} aria-label="熱量（kcal）" value={draft.calories} onChange={(e) => set("calories", e.target.value)} /></label>
        <label>自覺強度 RPE 1–10<input type="number" inputMode="numeric" min={1} max={10} aria-label="自覺強度 RPE 1–10" value={draft.rpe} onChange={(e) => set("rpe", e.target.value)} /></label>
        <label>感受 1–5<input type="number" inputMode="numeric" min={1} max={5} aria-label="感受 1–5" value={draft.feeling} onChange={(e) => set("feeling", e.target.value)} /></label>
        <div className="page-heading-actions">
          <Button type="submit" disabled={create.isPending}>
            {create.isPending ? "新增中…" : "新增活動"}
          </Button>
        </div>
      </form>
      {message && <Status kind={create.isError ? "danger" : "positive"} label={message} />}
      {duplicateOf !== null && (
        <Status
          kind="caution"
          label="可能與既有活動重複"
          detail={
            <>
              活動 <Link to={`/activities/${duplicateOf}`}>#{duplicateOf}</Link> 的時間與時長非常接近。
              兩筆都已保留，請自行確認是否要排除其中一筆。
            </>
          }
        />
      )}
    </Card>
  );
}
