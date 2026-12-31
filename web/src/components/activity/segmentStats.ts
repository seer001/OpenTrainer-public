import type { StreamsResponse } from "../../api/client";

export type BrushRange = {
  startElapsedS: number;
  endElapsedS: number;
};

export type SegmentStats = {
  durationS: number;
  avgHr: number | null;
  maxHr: number | null;
  avgPace: number | null;
  avgPower: number | null;
  avgCadence: number | null;
  elevationGainM: number | null;
};

export function computeSegmentStats(
  streams: StreamsResponse,
  startS: number,
  endS: number,
): SegmentStats {
  const minS = Math.min(startS, endS);
  const maxS = Math.max(startS, endS);
  const durationS = Math.max(0, Math.round(maxS - minS));

  const hrPoints = (streams.series["hr"] ?? []).filter(
    (p) => p.elapsed_s >= minS && p.elapsed_s <= maxS,
  );
  const pacePoints = (streams.series["pace_s_per_km"] ?? []).filter(
    (p) => p.elapsed_s >= minS && p.elapsed_s <= maxS && p.value > 0,
  );
  const powerPoints = (streams.series["power_w"] ?? []).filter(
    (p) => p.elapsed_s >= minS && p.elapsed_s <= maxS,
  );
  const cadencePoints = (streams.series["cadence_spm"] ?? []).filter(
    (p) => p.elapsed_s >= minS && p.elapsed_s <= maxS && p.value > 0,
  );
  const altitudePoints = (streams.series["altitude_m"] ?? []).filter(
    (p) => p.elapsed_s >= minS && p.elapsed_s <= maxS,
  );

  const avgHr = hrPoints.length
    ? Math.round(hrPoints.reduce((acc, p) => acc + p.value, 0) / hrPoints.length)
    : null;
  const maxHr = hrPoints.length
    ? Math.round(Math.max(...hrPoints.map((p) => p.value)))
    : null;
  const avgPace = pacePoints.length
    ? Math.round(pacePoints.reduce((acc, p) => acc + p.value, 0) / pacePoints.length)
    : null;
  const avgPower = powerPoints.length
    ? Math.round(powerPoints.reduce((acc, p) => acc + p.value, 0) / powerPoints.length)
    : null;
  const avgCadence = cadencePoints.length
    ? Math.round(cadencePoints.reduce((acc, p) => acc + p.value, 0) / cadencePoints.length)
    : null;

  let elevationGainM: number | null = null;
  if (altitudePoints.length >= 2) {
    let gain = 0;
    for (let i = 1; i < altitudePoints.length; i += 1) {
      const diff = altitudePoints[i].value - altitudePoints[i - 1].value;
      if (diff > 0) gain += diff;
    }
    elevationGainM = Math.round(gain * 10) / 10;
  }

  return {
    durationS,
    avgHr,
    maxHr,
    avgPace,
    avgPower,
    avgCadence,
    elevationGainM,
  };
}
