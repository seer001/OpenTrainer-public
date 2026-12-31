export function formatDistance(meters: number | null | undefined): string {
  return meters == null ? "—" : `${(meters / 1000).toFixed(2)} km`;
}

/** A duration, with its seconds intact.
 *
 * Seconds are the point of most durations here: a personal best is 30:43, not
 * "about half an hour", and a lap split of 5:58 versus 6:00 is the whole reason
 * to look at laps. The hour field appears only once there is an hour to show,
 * so a 44-minute run reads `44:12` rather than `0:44` — which invites being
 * read as forty-four seconds.
 */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return "—";
  const total = Math.round(seconds);
  const s = total % 60;
  const m = Math.floor(total / 60) % 60;
  const h = Math.floor(total / 3600);
  const pad = (value: number) => String(value).padStart(2, "0");
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

export function formatPace(
  seconds: number | null | undefined,
  { suffix = false }: { suffix?: boolean } = {},
): string {
  if (seconds == null || !Number.isFinite(seconds)) return "—";
  const rounded = Math.max(0, Math.round(seconds));
  const text = `${Math.floor(rounded / 60)}:${String(rounded % 60).padStart(2, "0")}`;
  return suffix ? `${text} /km` : text;
}

function parseInstant(value: string | null | undefined): Date | null {
  if (!value) return null;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

/** An instant, in the reader's own timezone.
 *
 * The API speaks ISO 8601 in UTC. Putting that on screen unchanged asks the
 * reader to do timezone arithmetic to answer "was that this morning?", so
 * every timestamp shown to a person goes through here first.
 */
export function formatDateTime(
  value: string | null | undefined,
  { seconds = false }: { seconds?: boolean } = {},
): string {
  const at = parseInstant(value);
  if (!at) return "—";
  const pad = (n: number) => String(n).padStart(2, "0");
  const date = `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())}`;
  const time = `${pad(at.getHours())}:${pad(at.getMinutes())}`;
  return seconds ? `${date} ${time}:${pad(at.getSeconds())}` : `${date} ${time}`;
}

/** Just the clock part of an instant, for rows that already carry the date. */
export function formatTimeOfDay(value: string | null | undefined): string {
  const at = parseInstant(value);
  if (!at) return "—";
  return `${String(at.getHours()).padStart(2, "0")}:${String(at.getMinutes()).padStart(2, "0")}`;
}

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/** How long ago something happened, for freshness rather than for the record.
 *
 * Past about a week "9 天前" stops being easier to read than the date itself,
 * so it hands back to `formatDateTime`. Future instants are reported as such
 * rather than as a negative age — a scheduled sync is not overdue.
 */
export function formatRelativeTime(
  value: string | null | undefined,
  now: Date = new Date(),
): string {
  const at = parseInstant(value);
  if (!at) return "—";
  const elapsed = now.getTime() - at.getTime();
  if (elapsed < 0) return formatDateTime(value);
  if (elapsed < MINUTE) return "剛剛";
  if (elapsed < HOUR) return `${Math.floor(elapsed / MINUTE)} 分鐘前`;
  if (elapsed < DAY) return `${Math.floor(elapsed / HOUR)} 小時前`;
  if (elapsed < 7 * DAY) return `${Math.floor(elapsed / DAY)} 天前`;
  return formatDateTime(value);
}
