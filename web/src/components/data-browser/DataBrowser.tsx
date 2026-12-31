import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  flexRender,
  getCoreRowModel,
  useReactTable,
  type ColumnDef,
  type ColumnOrderState,
  type RowData,
  type VisibilityState,
} from "@tanstack/react-table";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";

import {
  getActivityFilterOptions,
  listActivities,
  type ActivityListItem,
  type ActivityQuery,
  type ActivitySavedViewConfig,
} from "../../api/client";
import { useDebouncedValue } from "../../hooks/useDebouncedValue";
import { formatDistance, formatDuration, formatPace } from "../../utils/format";
import { sportLabel } from "../../utils/labels";
import { Button, EmptyState, ErrorState, Skeleton } from "../ui";
import { CalendarSummary } from "./CalendarSummary";
import { TrainingLog } from "./TrainingLog";
import { PeriodNavigator, usePeriodRange, type PeriodRange } from "./PeriodNavigator";
import { SavedViewsPanel } from "./SavedViewsPanel";
import { ManualActivityForm } from "../activity/ManualActivityForm";

declare module "@tanstack/react-table" {
  // TanStack's module augmentation requires these generic parameters.
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  interface ColumnMeta<TData extends RowData, TValue> {
    label?: string;
  }
}

const PAGE_SIZE_OPTIONS = [25, 50, 100];

function IntensityBar({ load }: { load: number | null | undefined }) {
  const normalized = Math.max(0, Math.min(100, Number(load ?? 0)));
  return (
    <span className="intensity-bar" title={load == null ? "訓練負荷未知" : `訓練負荷 ${Math.round(load)}`}>
      <span style={{ width: `${normalized}%` }} />
      <span className="sr-only">{load == null ? "訓練負荷未知" : `訓練負荷 ${Math.round(load)}`}</span>
    </span>
  );
}

const columns: ColumnDef<ActivityListItem>[] = [
  { id: "date", accessorKey: "date", header: "日期", meta: { label: "日期" } },
  {
    id: "activity",
    header: "活動",
    meta: { label: "活動" },
    cell: ({ row }) => <span><strong>{row.original.title ?? sportLabel(row.original.sport)}</strong><small>{sportLabel(row.original.sport)}</small></span>,
  },
  { id: "distance", header: "距離", meta: { label: "距離" }, cell: ({ row }) => formatDistance(row.original.distance_m) },
  { id: "duration", header: "時間", meta: { label: "時間" }, cell: ({ row }) => formatDuration(row.original.duration_s) },
  { id: "pace", header: "配速／速度", meta: { label: "配速／速度" }, cell: ({ row }) => formatPace(row.original.pace_s_per_km, { suffix: true }) },
  { id: "load", header: "負荷值", meta: { label: "負荷值" }, cell: ({ row }) => row.original.load == null ? "—" : Math.round(row.original.load) },
  { id: "intensity", header: "訓練負荷", meta: { label: "訓練負荷" }, cell: ({ row }) => <IntensityBar load={row.original.load} /> },
];

const SAVED_SORTS = ["date_desc", "date_asc", "distance_desc", "distance_asc", "load_desc", "load_asc"] as const;

function splitParamValue(value: string): string[] {
  return value.split(",").map((item) => item.trim()).filter(Boolean);
}

function readParamList(params: URLSearchParams, pluralKey: string, singularKey: string): string[] {
  const plural = params.getAll(pluralKey).flatMap(splitParamValue);
  if (plural.length) return plural;
  return params.get(singularKey)?.trim() ? splitParamValue(params.get(singularKey) ?? "") : [];
}

function readNumberParam(params: URLSearchParams, key: string): number | undefined {
  const raw = params.get(key);
  if (!raw || !Number.isFinite(Number(raw))) return undefined;
  return Number(raw);
}

function readConfigList(value: unknown): string[] {
  if (Array.isArray(value)) return value.map(String).flatMap(splitParamValue);
  return typeof value === "string" ? splitParamValue(value) : [];
}

function configString(value: unknown): string | undefined {
  return value === null || value === undefined ? undefined : String(value);
}

function mergeSelectedOptions(options: string[], selected: string[]): string[] {
  return [...new Set([...options, ...selected])];
}

// This mapper is also imported by the DTO unit test; it has no runtime state.
// eslint-disable-next-line react-refresh/only-export-components
export function mapSavedViewConfig(
  searchParams: URLSearchParams,
  range: PeriodRange,
  density: "comfortable" | "compact",
  columnVisibility: VisibilityState,
  columnOrder: ColumnOrderState,
): ActivitySavedViewConfig {
  const sortValue = searchParams.get("sort");
  const pageSizeValue = Number(searchParams.get("page_size"));
  const pageSize = PAGE_SIZE_OPTIONS.includes(pageSizeValue) ? pageSizeValue : PAGE_SIZE_OPTIONS[0];
  const config: ActivitySavedViewConfig = {
    schema_version: 1,
    period: range.period,
    anchor: range.anchor,
    from: range.from,
    to: range.to,
    search: searchParams.get("search") ?? "",
    sports: readParamList(searchParams, "sports", "sport"),
    activity_types: readParamList(searchParams, "activity_types", "activity_type"),
    tags: readParamList(searchParams, "tags", "tag"),
    equipment: readParamList(searchParams, "equipment", "equipment"),
    include_excluded: searchParams.get("include_excluded") === "true",
    sort: SAVED_SORTS.includes(sortValue as (typeof SAVED_SORTS)[number]) ? sortValue as (typeof SAVED_SORTS)[number] : "date_desc",
    page_size: pageSize,
    column_visibility: Object.fromEntries(columns.map((column) => [String(column.id), columnVisibility[String(column.id)] !== false])),
    column_order: [...columnOrder],
    density,
  };
  for (const key of ["distance_min_m", "distance_max_m", "load_min", "load_max"] as const) {
    const value = readNumberParam(searchParams, key);
    if (value !== undefined) config[key] = value;
  }
  return config;
}

function parsePage(value: string | null): number {
  const page = Number(value);
  return Number.isInteger(page) && page > 0 ? page : 1;
}

function parsePageSize(value: string | null): number {
  const pageSize = Number(value);
  return PAGE_SIZE_OPTIONS.includes(pageSize) ? pageSize : PAGE_SIZE_OPTIONS[0];
}

function LoadingTable() {
  return (
    <div className="data-table-shell" aria-busy="true">
      <table className="data-table"><thead><tr>{columns.map((column) => <th key={column.id}>{String(column.meta?.label ?? column.id)}</th>)}</tr></thead>
        <tbody>{Array.from({ length: 6 }, (_, row) => <tr key={row}>{columns.map((column) => <td key={column.id}><Skeleton width={column.id === "activity" ? "180px" : "72px"} /></td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

export function DataBrowser() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [searchInput, setSearchInput] = useState(searchParams.get("search") ?? "");
  const [density, setDensity] = useState<"comfortable" | "compact">("comfortable");
  const [addingManual, setAddingManual] = useState(false);
  const debouncedSearch = useDebouncedValue(searchInput.trim(), 250);
  const { range } = usePeriodRange();
  const page = parsePage(searchParams.get("page"));
  const pageSize = parsePageSize(searchParams.get("page_size"));
  const sort = (searchParams.get("sort") as ActivityQuery["sort"]) ?? "date_desc";
  const sports = readParamList(searchParams, "sports", "sport");
  const activityTypes = readParamList(searchParams, "activity_types", "activity_type");
  const tags = readParamList(searchParams, "tags", "tag");
  const equipmentValues = readParamList(searchParams, "equipment", "equipment");
  const distanceMin = searchParams.get("distance_min_m") ?? "";
  const loadMin = searchParams.get("load_min") ?? "";
  const includeExcluded = searchParams.get("include_excluded") === "true";
  const urlSearch = searchParams.get("search") ?? "";

  useEffect(() => {
    if (debouncedSearch === urlSearch) return;
    const next = new URLSearchParams(searchParams);
    if (debouncedSearch) next.set("search", debouncedSearch);
    else next.delete("search");
    next.set("page", "1");
    setSearchParams(next, { replace: true });
  }, [debouncedSearch, searchParams, setSearchParams, urlSearch]);

  const queryParams = useMemo<ActivityQuery>(() => ({
    page,
    page_size: pageSize,
    from: range.from,
    to: range.to,
    sort: ["date_desc", "date_asc", "distance_desc", "distance_asc", "load_desc", "load_asc"].includes(sort) ? sort : "date_desc",
    ...(sports.length ? { sports } : {}),
    ...(activityTypes.length ? { activity_types: activityTypes } : {}),
    ...(tags.length ? { tags } : {}),
    ...(equipmentValues.length ? { equipment: equipmentValues } : {}),
    ...(distanceMin && Number.isFinite(Number(distanceMin)) ? { distance_min_m: Number(distanceMin) } : {}),
    ...(loadMin && Number.isFinite(Number(loadMin)) ? { load_min: Number(loadMin) } : {}),
    ...(includeExcluded ? { include_excluded: true } : {}),
    ...(urlSearch ? { search: urlSearch } : {}),
  }), [page, pageSize, sort, sports, activityTypes, tags, equipmentValues, distanceMin, loadMin, includeExcluded, urlSearch, range.from, range.to]);
  const query = useQuery({
    queryKey: ["activities", queryParams],
    queryFn: ({ signal }) => listActivities(queryParams, signal),
    placeholderData: keepPreviousData,
    retry: false,
  });
  const filterOptions = useQuery({
    queryKey: ["activities", "filter-options"],
    queryFn: ({ signal }) => getActivityFilterOptions(signal),
    staleTime: 5 * 60_000,
    retry: false,
  });
  const [columnVisibility, setColumnVisibility] = useState<VisibilityState>({ intensity: true });
  // Two ways of reading the same period, not two tables stacked on one page:
  // the log answers "how was that week arranged" and the list answers "find
  // me the ones that match". Showing both meant scrolling past a month of
  // days to reach a filtered result.
  //
  // The list is the default because it is what this page is — the filters,
  // saved views and column chooser all serve it, and they would be invisible
  // behind a log that does not use them.
  const [view, setView] = useState<"log" | "list">("list");
  const [columnOrder, setColumnOrder] = useState<ColumnOrderState>(columns.map((column) => String(column.id)));
  const table = useReactTable({
    data: query.data?.items ?? [],
    columns,
    state: { columnVisibility, columnOrder },
    onColumnVisibilityChange: setColumnVisibility,
    onColumnOrderChange: setColumnOrder,
    getCoreRowModel: getCoreRowModel(),
  });
  const total = query.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  function updateQuery(values: Record<string, string | undefined>) {
    const next = new URLSearchParams(searchParams);
    for (const [key, value] of Object.entries(values)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setSearchParams(next);
  }

  function updateListQuery(pluralKey: string, singularKey: string, values: string[]) {
    const next = new URLSearchParams(searchParams);
    next.delete(pluralKey);
    if (singularKey !== pluralKey) next.delete(singularKey);
    for (const value of values) next.append(pluralKey, value);
    next.set("page", "1");
    setSearchParams(next);
  }

  function loadSavedView(config: ActivitySavedViewConfig | Record<string, unknown>) {
    const saved = config as Record<string, unknown>;
    const next = new URLSearchParams();
    const setScalar = (key: string, value: unknown, fallbackKey?: string) => {
      const stringValue = configString(value);
      if (stringValue === undefined || stringValue === "") {
        next.delete(key);
        if (fallbackKey) next.delete(fallbackKey);
      } else {
        next.set(key, stringValue);
      }
    };
    const setList = (pluralKey: string, singularKey: string, value: unknown) => {
      next.delete(pluralKey);
      next.delete(singularKey);
      for (const item of readConfigList(value)) next.append(pluralKey, item);
    };
    setScalar("period", saved.period);
    setScalar("anchor", saved.anchor);
    setScalar("from", saved.from ?? saved.from_date);
    setScalar("to", saved.to ?? saved.to_date);
    setScalar("search", saved.search);
    setScalar("sort", saved.sort);
    setScalar("page_size", saved.page_size);
    setScalar("distance_min_m", saved.distance_min_m);
    setScalar("distance_max_m", saved.distance_max_m);
    setScalar("load_min", saved.load_min);
    setScalar("load_max", saved.load_max);
    setScalar("include_excluded", saved.include_excluded);
    setList("sports", "sport", saved.sports ?? saved.sport);
    setList("activity_types", "activity_type", saved.activity_types ?? saved.activity_type);
    setList("tags", "tag", saved.tags ?? saved.tag);
    setList("equipment", "equipment", saved.equipment);
    next.set("page", "1");
    const visibility = saved.column_visibility;
    if (visibility && typeof visibility === "object" && !Array.isArray(visibility)) {
      setColumnVisibility(Object.fromEntries(Object.entries(visibility).filter(([, value]) => typeof value === "boolean")));
    }
    if (Array.isArray(saved.column_order)) setColumnOrder(saved.column_order.map(String));
    if (saved.density === "comfortable" || saved.density === "compact") setDensity(saved.density);
    setSearchInput(typeof saved.search === "string" ? saved.search : "");
    setSearchParams(next);
  }

  function moveColumn(columnId: string, direction: -1 | 1) {
    setColumnOrder((current) => {
      const index = current.indexOf(columnId);
      const target = index + direction;
      if (index < 0 || target < 0 || target >= current.length) return current;
      const next = [...current];
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
  }

  return (
    <div className={`page-content data-browser-page density-${density}`}>
      <header className="page-heading">
        <div><p className="eyebrow">活動瀏覽器</p><h1>活動</h1><p>搜尋、篩選並開啟你的訓練紀錄。</p></div>
        <div className="page-heading-actions"><Button onClick={() => setAddingManual((value) => !value)}>{addingManual ? "取消新增" : "手動新增活動"}</Button><Button variant="secondary" onClick={() => { window.location.href = "/api/v1/activities/export.csv"; }}>匯出 CSV</Button><Button variant="secondary" onClick={() => setDensity((value) => value === "comfortable" ? "compact" : "comfortable")}>密度：{density === "comfortable" ? "舒適" : "緊湊"}</Button></div>
      </header>
      {addingManual && <ManualActivityForm onClose={() => setAddingManual(false)} />}
      <PeriodNavigator />
      <div className="view-switch" role="group" aria-label="檢視方式">
        {/* aria-pressed rather than colour alone: which view is active has to
            reach a screen reader too, and "primary vs ghost" does not. */}
        <Button aria-pressed={view === "log"} onClick={() => setView("log")} variant={view === "log" ? "primary" : "ghost"}>訓練日誌</Button>
        <Button aria-pressed={view === "list"} onClick={() => setView("list")} variant={view === "list" ? "primary" : "ghost"}>篩選清單</Button>
      </div>
      {view === "log" && <><CalendarSummary range={range} /><TrainingLog range={range} /></>}
      {view === "list" && <>
      {filterOptions.isError && (
        <div className="filter-options-warning" role="alert">
          <span>部分篩選資料無法載入；活動列表仍可使用，現有 URL 條件已保留。</span>
          <Button type="button" variant="secondary" onClick={() => void filterOptions.refetch()}>重新載入篩選</Button>
        </div>
      )}
      <section className="data-toolbar" aria-label="活動篩選">
        <label>搜尋<input type="search" value={searchInput} onChange={(event) => setSearchInput(event.target.value)} placeholder="標題、運動…" /></label>
        <label>
          運動
          <select
            multiple
            aria-label="運動"
            aria-describedby="sports-filter-help"
            value={sports}
            onChange={(event) => updateListQuery("sports", "sport", Array.from(event.currentTarget.selectedOptions, (option) => option.value))}
          >
            {mergeSelectedOptions(filterOptions.data?.sports ?? [], sports).map((option) => <option key={option} value={option}>{sportLabel(option)}</option>)}
          </select>
          <small id="sports-filter-help">可複選</small>
        </label>
        <label>
          活動類型
          <select
            multiple
            aria-label="活動類型"
            value={activityTypes}
            onChange={(event) => updateListQuery("activity_types", "activity_type", Array.from(event.currentTarget.selectedOptions, (option) => option.value))}
          >
            {mergeSelectedOptions(filterOptions.data?.activity_types.map((option) => option.name) ?? [], activityTypes).map((option) => <option key={option} value={option}>{option}</option>)}
          </select>
          <small>可複選</small>
        </label>
        <label>
          標籤
          <select
            multiple
            aria-label="標籤"
            value={tags}
            onChange={(event) => updateListQuery("tags", "tag", Array.from(event.currentTarget.selectedOptions, (option) => option.value))}
          >
            {mergeSelectedOptions(filterOptions.data?.tags.map((option) => option.name) ?? [], tags).map((option) => <option key={option} value={option}>{option}</option>)}
          </select>
          <small>可複選</small>
        </label>
        <label>
          裝備
          <select
            multiple
            aria-label="裝備"
            value={equipmentValues}
            onChange={(event) => updateListQuery("equipment", "equipment", Array.from(event.currentTarget.selectedOptions, (option) => option.value))}
          >
            {mergeSelectedOptions(filterOptions.data?.equipment.map((option) => option.name) ?? [], equipmentValues).map((option) => <option key={option} value={option}>{option}</option>)}
          </select>
          <small>可複選</small>
        </label>
        <label>最小距離 km<input type="number" min="0" step="0.1" value={distanceMin ? String(Number(distanceMin) / 1000) : ""} onChange={(event) => updateQuery({ distance_min_m: event.target.value ? String(Number(event.target.value) * 1000) : undefined, page: "1" })} /></label>
        <label>最小訓練負荷<input type="number" min="0" step="1" value={loadMin} onChange={(event) => updateQuery({ load_min: event.target.value || undefined, page: "1" })} /></label>
        <label><input type="checkbox" checked={includeExcluded} onChange={(event) => updateQuery({ include_excluded: event.target.checked ? "true" : undefined, page: "1" })} /> 包含排除活動</label>
        <label>排序<select value={sort} onChange={(event) => updateQuery({ sort: event.target.value, page: "1" })}><option value="date_desc">最新</option><option value="date_asc">最舊</option><option value="distance_desc">距離（高至低）</option><option value="distance_asc">距離（低至高）</option><option value="load_desc">訓練負荷（高至低）</option><option value="load_asc">訓練負荷（低至高）</option></select></label>
        <label>每頁<select value={pageSize} onChange={(event) => updateQuery({ page_size: event.target.value, page: "1" })}>{PAGE_SIZE_OPTIONS.map((option) => <option key={option} value={option}>{option}</option>)}</select></label>
        <details className="column-chooser"><summary>欄位</summary><div>{table.getAllLeafColumns().map((column, index) => { const label = String(column.columnDef.meta && "label" in column.columnDef.meta ? column.columnDef.meta.label : column.id); return <div className="column-chooser-row" key={column.id}><label><input type="checkbox" checked={column.getIsVisible()} onChange={column.getToggleVisibilityHandler()} /> {label}</label><span><button type="button" aria-label={`上移欄位 ${label}`} disabled={index === 0} onClick={() => moveColumn(column.id, -1)}>↑</button><button type="button" aria-label={`下移欄位 ${label}`} disabled={index === table.getAllLeafColumns().length - 1} onClick={() => moveColumn(column.id, 1)}>↓</button></span></div>; })}</div></details>
        <SavedViewsPanel
          currentConfig={mapSavedViewConfig(searchParams, range, density, columnVisibility, columnOrder)}
          onLoad={loadSavedView}
        />
      </section>
      {query.isPending && <LoadingTable />}
      {query.isError && <ErrorState detail="活動 API 暫時無法使用。" onRetry={() => void query.refetch()} />}
      {query.isSuccess && query.data.items.length === 0 && <EmptyState title="沒有符合條件的活動">請調整日期、運動或搜尋條件。</EmptyState>}
      {query.isSuccess && query.data.items.length > 0 && (
        <>
          <div className="data-table-shell" aria-live="polite"><table className="data-table"><caption>活動列表，共 {total} 筆</caption><thead>{table.getHeaderGroups().map((headerGroup) => <tr key={headerGroup.id}>{headerGroup.headers.map((header) => <th key={header.id}>{header.isPlaceholder ? null : flexRender(header.column.columnDef.header, header.getContext())}</th>)}</tr>)}</thead><tbody>{table.getRowModel().rows.map((row) => <tr key={row.id} tabIndex={0} onClick={() => navigate(`/activities/${row.original.id}`)} onKeyDown={(event) => { if (event.key === "Enter") navigate(`/activities/${row.original.id}`); }}>{row.getVisibleCells().map((cell) => <td key={cell.id}>{flexRender(cell.column.columnDef.cell, cell.getContext())}</td>)}</tr>)}</tbody></table></div>
          <footer className="pagination"><span>第 {page} / {totalPages} 頁 · {total} 筆</span><div><Button variant="secondary" disabled={page <= 1} onClick={() => updateQuery({ page: String(page - 1) })}>上一頁</Button><Button variant="secondary" disabled={page >= totalPages} onClick={() => updateQuery({ page: String(page + 1) })}>下一頁</Button></div></footer>
        </>
      )}
      </>}
    </div>
  );
}
