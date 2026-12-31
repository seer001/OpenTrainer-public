import { useEffect, useState } from "react";

import { localDateKey } from "../utils/date";

function millisecondsUntilNextLocalDay(now: Date): number {
  const next = new Date(now.getTime());
  next.setHours(24, 0, 0, 50);
  return Math.max(50, next.getTime() - now.getTime());
}

export function useLocalDateKey(): string {
  const [today, setToday] = useState(() => localDateKey());

  useEffect(() => {
    const refresh = () => setToday(localDateKey());
    const timer = window.setTimeout(refresh, millisecondsUntilNextLocalDay(new Date()));
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [today]);

  return today;
}
