import { type KeyboardEvent as ReactKeyboardEvent, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { searchActivities } from "../../api/client";
import { useDebouncedValue } from "../../hooks/useDebouncedValue";
import { NAV_ITEMS } from "../../app/navigation";
import { sportLabel } from "../../utils/labels";

export function GlobalSearch() {
  const rootRef = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  const [value, setValue] = useState("");
  const [isOpen, setIsOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const debounced = useDebouncedValue(value.trim(), 250);
  const activityQuery = useQuery({
    queryKey: ["global-search", debounced],
    queryFn: ({ signal }) => searchActivities(debounced, signal),
    enabled: debounced.length >= 2,
    retry: false,
  });
  const results = useMemo(() => {
    const pageResults = debounced.length < 1
      ? []
      : NAV_ITEMS.filter((item) => item.label.toLowerCase().includes(debounced.toLowerCase()));
    return [
      ...pageResults.map((item) => ({
        id: `global-search-page-${item.id}`,
        icon: item.icon,
        label: item.label,
        path: item.path,
      })),
      ...(activityQuery.data?.items ?? []).map((activity) => ({
        id: `global-search-activity-${activity.id}`,
        icon: "●",
        label: `${activity.title ?? sportLabel(activity.sport)} · ${activity.date}`,
        path: `/activities/${activity.id}`,
      })),
    ];
  }, [activityQuery.data?.items, debounced]);
  const activeResultIndex = activeIndex >= 0 && activeIndex < results.length ? activeIndex : -1;
  const hasResults = results.length > 0;

  function closeResults() {
    setIsOpen(false);
    setActiveIndex(-1);
  }

  function chooseResult(index: number) {
    const result = results[index];
    if (!result) return;
    navigate(result.path);
    setValue("");
    closeResults();
  }

  function handleKeyDown(event: ReactKeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") {
      if (isOpen) event.preventDefault();
      closeResults();
      return;
    }
    if (event.key === "Enter") {
      if (isOpen && activeResultIndex >= 0) {
        event.preventDefault();
        chooseResult(activeResultIndex);
      }
      return;
    }
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key) || !value.trim()) return;
    event.preventDefault();
    setIsOpen(true);
    if (!results.length) {
      setActiveIndex(-1);
      return;
    }
    setActiveIndex((current) => {
      const safeCurrent = current >= 0 && current < results.length ? current : -1;
      if (event.key === "Home") return 0;
      if (event.key === "End") return results.length - 1;
      if (event.key === "ArrowDown") return safeCurrent < results.length - 1 ? safeCurrent + 1 : 0;
      return safeCurrent > 0 ? safeCurrent - 1 : results.length - 1;
    });
  }

  useEffect(() => {
    function closeOnOutsidePointer(event: PointerEvent) {
      if (!rootRef.current?.contains(event.target as Node)) {
        setIsOpen(false);
        setActiveIndex(-1);
      }
    }
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setIsOpen(false);
        setActiveIndex(-1);
      }
    }
    document.addEventListener("pointerdown", closeOnOutsidePointer);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOnOutsidePointer);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, []);

  return (
    <div
      ref={rootRef}
      className="global-search"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) closeResults();
      }}
    >
      <label htmlFor="global-search-input">搜尋工具與活動</label>
      <input
        id="global-search-input"
        type="search"
        role="combobox"
        value={value}
        onFocus={() => setIsOpen(true)}
        onChange={(event) => { setValue(event.target.value); setIsOpen(true); setActiveIndex(-1); }}
        onKeyDown={handleKeyDown}
        placeholder="搜尋頁面、活動…"
        autoComplete="off"
        aria-autocomplete="list"
        aria-haspopup="listbox"
        aria-expanded={isOpen && Boolean(value.trim())}
        aria-controls={isOpen && value.trim() ? "global-search-results" : undefined}
        aria-activedescendant={isOpen && activeResultIndex >= 0 ? results[activeResultIndex]?.id : undefined}
      />
      {isOpen && value.trim() && (
        <div className="search-results">
          {activityQuery.isFetching && <span className="search-result-muted" role="status">搜尋中…</span>}
          {!activityQuery.isFetching && !activityQuery.isError && !hasResults && <span className="search-result-muted" role="status">找不到結果</span>}
          <div
            id="global-search-results"
            className="search-options"
            role="listbox"
            aria-label="搜尋結果"
            aria-busy={activityQuery.isFetching}
          >
            {results.map((result, index) => (
              <Link
                id={result.id}
                key={result.id}
                to={result.path}
                role="option"
                tabIndex={-1}
                aria-selected={activeResultIndex === index}
                onPointerMove={() => setActiveIndex(index)}
                onClick={() => { setValue(""); closeResults(); }}
              >
                <span aria-hidden="true">{result.icon}</span> {result.label}
              </Link>
            ))}
          </div>
          {activityQuery.isError && <span className="search-result-muted" role="status">活動搜尋暫時無法使用</span>}
        </div>
      )}
    </div>
  );
}
