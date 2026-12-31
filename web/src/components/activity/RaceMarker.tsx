import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  createRace,
  deleteRace,
  getRaces,
  mutationErrorMessage,
  type ActivityListItem,
} from "../../api/client";
import { formatDistance, formatDuration } from "../../utils/format";
import { Button, Card, Status } from "../ui";

/**
 * Marking an activity as a race.
 *
 * The races table, its insert and its event bookkeeping have existed since the
 * schema did, and nothing ever reached them: no endpoint, no interface, zero
 * rows. The cost shows up twice — every prognosis reads "估算基礎 · 依據已久"
 * because it has only training bests to work from, and the VO2max correction
 * factor has nothing to be calibrated against.
 */
export function RaceMarker({ activity }: { activity: ActivityListItem }) {
  const queryClient = useQueryClient();
  const races = useQuery({ queryKey: ["races"], queryFn: ({ signal }) => getRaces(signal), retry: false });
  const [name, setName] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  const existing = races.data?.items.find((race) => race.activity_id === activity.id);
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["races"] });
    // A race changes what predictions are based on and what the correction
    // factor is calibrated against, so those views are no longer current.
    void queryClient.invalidateQueries({ queryKey: ["performance"] });
  };

  const mark = useMutation({
    mutationFn: () =>
      createRace({
        date: activity.date,
        distance_m: activity.distance_m ?? 0,
        duration_s: activity.duration_s ?? 0,
        name: name.trim() || activity.title || null,
        activity_id: activity.id,
      }),
    onSuccess: () => { setFailed(false); setMessage("已標記為比賽"); refresh(); },
    onError: (error) => { setFailed(true); setMessage(mutationErrorMessage(error, "標記失敗")); },
  });

  const unmark = useMutation({
    mutationFn: (raceId: number) => deleteRace(raceId),
    onSuccess: () => { setFailed(false); setMessage("已取消比賽標記"); refresh(); },
    onError: (error) => { setFailed(true); setMessage(mutationErrorMessage(error, "取消標記失敗")); },
  });

  const usable = (activity.distance_m ?? 0) > 0 && (activity.duration_s ?? 0) > 0;

  return (
    <Card>
      <h2>比賽紀錄</h2>
      <p className="field-hint">
        標記成比賽之後，成績預測會有真正的依據，設定頁的 VO₂max 修正係數也才有東西可以校準。
        訓練中跑出的最好成績不等於比賽成績——比賽通常快上一截。
      </p>

      {existing ? (
        <>
          <Status
            kind="positive"
            label={existing.name ?? "已標記為比賽"}
            detail={`${formatDistance(existing.distance_m)} · ${formatDuration(existing.duration_s)} · ${existing.date}`}
          />
          <Button
            disabled={unmark.isPending}
            onClick={() => unmark.mutate(existing.id)}
            variant="secondary"
          >
            {unmark.isPending ? "處理中…" : "取消比賽標記"}
          </Button>
        </>
      ) : !usable ? (
        <Status
          kind="unknown"
          label="這筆活動無法標記為比賽"
          detail="需要同時有距離與時間。"
        />
      ) : (
        <>
          <label>
            <span>賽事名稱</span>
            <input
              onChange={(event) => setName(event.target.value)}
              placeholder={activity.title ?? "例如：2026 城市馬拉松"}
              spellCheck={false}
              type="text"
              value={name}
            />
          </label>
          <p className="field-hint">
            成績會直接沿用這筆活動：{formatDistance(activity.distance_m)} ·{" "}
            {formatDuration(activity.duration_s)}
          </p>
          <Button disabled={mark.isPending} onClick={() => mark.mutate()}>
            {mark.isPending ? "標記中…" : "標記為比賽"}
          </Button>
        </>
      )}

      {message && <Status kind={failed ? "danger" : "positive"} label={message} />}
    </Card>
  );
}
