import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  getAthleteProfile,
  mutationErrorMessage,
  putAthleteProfile,
  type AthleteProfilePayload,
  type AthleteProfileResponse,
} from "../../api/client";
import { Button, Card, ErrorState, Skeleton, Status } from "../ui";

type Draft = {
  height_cm: string;
  birth_date: string;
  gender: "" | "male" | "female";
  max_hr: string;
  resting_hr: string;
};

function toDraft(profile: AthleteProfileResponse | undefined): Draft {
  return {
    height_cm: profile?.height_cm != null ? String(profile.height_cm) : "",
    birth_date: profile?.birth_date ?? "",
    gender: (profile?.gender as Draft["gender"]) ?? "",
    max_hr: profile?.max_hr != null ? String(profile.max_hr) : "",
    resting_hr: profile?.resting_hr != null ? String(profile.resting_hr) : "",
  };
}

function numberOrNull(value: string): number | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : null;
}

/** Show what the analysis layer will use when the athlete stated nothing. */
function DerivedNote({ stated, effective, unit }: {
  stated: number | null | undefined;
  effective: number | null | undefined;
  unit: string;
}) {
  if (stated != null || effective == null) return null;
  return <span className="field-hint">未填時採用 {effective}{unit}（由你的資料推導）</span>;
}

export function AthleteProfileCard() {
  const queryClient = useQueryClient();
  const profile = useQuery({
    queryKey: ["settings", "athlete"],
    queryFn: ({ signal }) => getAthleteProfile(signal),
    retry: false,
  });
  const [draft, setDraft] = useState<Draft | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: putAthleteProfile,
    onSuccess: (value) => {
      queryClient.setQueryData(["settings", "athlete"], value);
      setDraft(null);
      setMessage("個人檔案已儲存");
    },
    onError: (error) => setMessage(mutationErrorMessage(error, "個人檔案儲存失敗")),
  });

  if (profile.isPending) {
    return (
      <Card>
        <h2>個人檔案</h2>
        <Skeleton height="8rem" />
      </Card>
    );
  }
  if (profile.isError) {
    return (
      <Card>
        <h2>個人檔案</h2>
        <ErrorState title="個人檔案無法載入" onRetry={() => void profile.refetch()} />
      </Card>
    );
  }

  const stored = profile.data;
  const effective = (stored.effective ?? {}) as Record<string, number | string | null>;
  const current = draft ?? toDraft(stored);

  function update(field: keyof Draft, value: string) {
    setDraft({ ...current, [field]: value } as Draft);
  }

  function submit() {
    // A PUT states the whole profile: a cleared field is how you say
    // "I no longer state this" and hand the question back to derivation.
    const payload: AthleteProfilePayload = {
      height_cm: numberOrNull(current.height_cm),
      birth_date: current.birth_date || null,
      gender: current.gender || null,
      max_hr: numberOrNull(current.max_hr),
      resting_hr: numberOrNull(current.resting_hr),
      hr_zones: stored.hr_zones ?? null,
      hr_zones_cycling: stored.hr_zones_cycling ?? null,
    };
    save.mutate(payload);
  }

  return (
    <Card>
      <h2>個人檔案</h2>
      <p className="muted">
        全部選填。留白的欄位會由你自己的活動與健康資料推導，不會以 0 代替。
        身高只用來在體重計沒有回報 BMI 時推算。
      </p>
      <div className="profile-form">
        <label>
          身高（公分）
          <input
            type="number"
            inputMode="decimal"
            min={1}
            max={300}
            step="0.1"
            value={current.height_cm}
            onChange={(event) => update("height_cm", event.target.value)}
          />
        </label>
        <label>
          出生日期
          <input
            type="date"
            value={current.birth_date}
            onChange={(event) => update("birth_date", event.target.value)}
          />
        </label>
        <label>
          生理性別
          <select
            value={current.gender}
            onChange={(event) => update("gender", event.target.value)}
          >
            <option value="">未填</option>
            <option value="male">男性</option>
            <option value="female">女性</option>
          </select>
          <span className="field-hint">決定 TRIMP 係數；未填時採用 {String(effective.gender ?? "—")}</span>
        </label>
        <label>
          最大心率
          <input
            type="number"
            inputMode="numeric"
            min={1}
            max={250}
            value={current.max_hr}
            onChange={(event) => update("max_hr", event.target.value)}
          />
          <DerivedNote
            stated={stored.max_hr}
            effective={effective.max_hr as number | null}
            unit=" bpm"
          />
        </label>
        <label>
          靜息心率
          <input
            type="number"
            inputMode="numeric"
            min={1}
            max={250}
            value={current.resting_hr}
            onChange={(event) => update("resting_hr", event.target.value)}
          />
          <DerivedNote
            stated={stored.resting_hr}
            effective={effective.resting_hr as number | null}
            unit=" bpm"
          />
        </label>
      </div>
      <div className="page-heading-actions">
        <Button onClick={submit} disabled={save.isPending || draft === null}>
          {save.isPending ? "儲存中…" : "儲存個人檔案"}
        </Button>
        {draft !== null && (
          <Button variant="ghost" onClick={() => setDraft(null)} disabled={save.isPending}>
            取消
          </Button>
        )}
      </div>
      {message && <Status kind={save.isError ? "danger" : "positive"} label={message} />}
    </Card>
  );
}
