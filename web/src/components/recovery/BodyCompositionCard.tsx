import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  deleteBodyMeasurement,
  getBodyMeasurements,
  mutationErrorMessage,
  putBodyMeasurement,
  type BodyMeasurementPayload,
} from "../../api/client";
import { useLocalDateKey } from "../../hooks/useLocalDateKey";
import { localDateDaysAgo } from "../../utils/date";
import { Button, Card, EmptyState, ErrorState, Skeleton, Status, Table } from "../ui";

type Draft = {
  date: string;
  weight_kg: string;
  body_fat_pct: string;
  muscle_mass_kg: string;
  body_water_pct: string;
  bmi: string;
};

const FIELDS: ReadonlyArray<{ key: keyof Omit<Draft, "date">; label: string; unit: string }> = [
  { key: "weight_kg", label: "體重", unit: "kg" },
  { key: "body_fat_pct", label: "體脂率", unit: "%" },
  { key: "muscle_mass_kg", label: "肌肉量", unit: "kg" },
  { key: "body_water_pct", label: "體水分", unit: "%" },
  { key: "bmi", label: "BMI", unit: "" },
];

function emptyDraft(today: string): Draft {
  return {
    date: today,
    weight_kg: "",
    body_fat_pct: "",
    muscle_mass_kg: "",
    body_water_pct: "",
    bmi: "",
  };
}

function numberOrUndefined(value: string): number | undefined {
  const trimmed = value.trim();
  if (!trimmed) return undefined;
  const parsed = Number(trimmed);
  return Number.isFinite(parsed) ? parsed : undefined;
}

export function BodyCompositionCard() {
  const today = useLocalDateKey();
  const from = localDateDaysAgo(180);
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Draft>(() => emptyDraft(today));
  const [message, setMessage] = useState<string | null>(null);

  const measurements = useQuery({
    queryKey: ["body-measurements", from, today],
    queryFn: ({ signal }) => getBodyMeasurements(from, today, signal),
    retry: false,
  });

  function invalidate() {
    void queryClient.invalidateQueries({ queryKey: ["body-measurements"] });
  }

  const save = useMutation({
    mutationFn: ({ date, payload }: { date: string; payload: BodyMeasurementPayload }) =>
      putBodyMeasurement(date, payload),
    onSuccess: (saved) => {
      invalidate();
      setDraft(emptyDraft(today));
      setMessage(
        saved.bmi != null && !draft.bmi.trim()
          ? `已儲存 ${saved.date}；BMI ${saved.bmi} 由身高推算`
          : `已儲存 ${saved.date}`,
      );
    },
    onError: (error) => setMessage(mutationErrorMessage(error, "身體組成儲存失敗")),
  });

  const remove = useMutation({
    mutationFn: deleteBodyMeasurement,
    onSuccess: () => {
      invalidate();
      setMessage("紀錄已刪除");
    },
    onError: (error) => setMessage(mutationErrorMessage(error, "刪除失敗")),
  });

  function submit() {
    const weight = numberOrUndefined(draft.weight_kg);
    if (weight === undefined) {
      setMessage("請至少輸入體重");
      return;
    }
    // Fields left blank stay missing rather than being sent as zero.
    const payload: BodyMeasurementPayload = { weight_kg: weight };
    for (const { key } of FIELDS) {
      if (key === "weight_kg") continue;
      const value = numberOrUndefined(draft[key]);
      if (value !== undefined) payload[key] = value;
    }
    save.mutate({ date: draft.date, payload });
  }

  const items = measurements.data?.items ?? [];

  return (
    <Card>
      <h2>身體組成</h2>
      <p className="muted">
        體重計或 InBody 之類的量測都可以手動輸入。只有體重是必填；沒有量到的
        欄位保持空白，不會以 0 計入。有填身高時，BMI 會自動推算。
      </p>
      <div className="profile-form">
        <label>
          日期
          <input
            type="date"
            aria-label="量測日期"
            max={today}
            value={draft.date}
            onChange={(event) => setDraft({ ...draft, date: event.target.value })}
          />
        </label>
        {FIELDS.map(({ key, label, unit }) => (
          <label key={key}>
            {label}
            {unit && `（${unit}）`}
            <input
              type="number"
              inputMode="decimal"
              step="0.1"
              min={0}
              aria-label={label}
              value={draft[key]}
              onChange={(event) => setDraft({ ...draft, [key]: event.target.value })}
            />
          </label>
        ))}
      </div>
      <Button onClick={submit} disabled={save.isPending}>
        {save.isPending ? "儲存中…" : "儲存量測"}
      </Button>
      {message && <Status kind={save.isError ? "danger" : "positive"} label={message} />}

      {measurements.isPending ? (
        <Skeleton height="6rem" />
      ) : measurements.isError ? (
        <ErrorState
          title="身體組成無法載入"
          onRetry={() => void measurements.refetch()}
        />
      ) : items.length === 0 ? (
        <EmptyState title="尚無身體組成紀錄" />
      ) : (
        <Table
          caption="近 180 天身體組成"
          columns={[
            { key: "date", header: "日期", render: (row) => row.id },
            { key: "weight_kg", header: "體重 (kg)", render: (row) => row.weight_kg.toFixed(1) },
            {
              key: "body_fat_pct",
              header: "體脂 (%)",
              // Not measured is not zero.
              render: (row) => row.body_fat_pct?.toFixed(1) ?? "—",
            },
            {
              key: "muscle_mass_kg",
              header: "肌肉 (kg)",
              render: (row) => row.muscle_mass_kg?.toFixed(1) ?? "—",
            },
            { key: "bmi", header: "BMI", render: (row) => row.bmi?.toFixed(1) ?? "—" },
            {
              key: "actions",
              header: "操作",
              render: (row) => (
                <Button
                  variant="ghost"
                  aria-label={`刪除 ${row.id} 的紀錄`}
                  onClick={() => remove.mutate(String(row.id))}
                  disabled={remove.isPending}
                >
                  刪除
                </Button>
              ),
            },
          ]}
          rows={[...items].reverse().map((item) => ({ ...item, id: item.date }))}
        />
      )}
    </Card>
  );
}
