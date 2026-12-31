import { useEffect, useMemo, useState } from "react";
import { useLocation } from "react-router-dom";

import {
  GLOSSARY,
  GLOSSARY_ARTICLES,
  GLOSSARY_CATEGORIES,
  type GlossaryCategoryId,
  type GlossaryEntry,
} from "../../app/glossary";
import { Card, EmptyState } from "../ui";

type Filter = GlossaryCategoryId | "all";

function matches(entry: GlossaryEntry, needle: string): boolean {
  if (!needle) return true;
  const haystack = [
    entry.term,
    entry.aka ?? "",
    entry.summary,
    entry.reading,
    entry.computed ?? "",
    entry.caveat ?? "",
  ]
    .join(" ")
    .toLowerCase();
  return haystack.includes(needle);
}

function EntryCard({ entry, focused }: { entry: GlossaryEntry; focused: boolean }) {
  return (
    <article
      className={focused ? "glossary-entry glossary-entry-focused" : "glossary-entry"}
      id={entry.id}
      tabIndex={focused ? -1 : undefined}
    >
      <h4>
        {entry.term}
        {entry.aka && <span className="glossary-aka">{entry.aka}</span>}
      </h4>
      <p className="glossary-summary">{entry.summary}</p>
      {entry.computed && (
        <p className="glossary-note">
          <strong>在這裡怎麼算：</strong>
          {entry.computed}
        </p>
      )}
      <p className="glossary-note">
        <strong>怎麼看：</strong>
        {entry.reading}
      </p>
      {entry.caveat && (
        <p className="glossary-note glossary-caveat">
          <strong>注意：</strong>
          {entry.caveat}
        </p>
      )}
    </article>
  );
}

/** Bring the entry named in the URL hash into view, and mark it.
 *
 * Metrics across the application link here as `/glossary#ctl`, so arriving
 * without landing on that entry would make the link pointless. Any active
 * search or category filter is cleared first: the target has to be rendered
 * before it can be scrolled to, and someone following a deep link wants the
 * definition, not their previous filter.
 */
function useGlossaryAnchor(
  setQuery: (value: string) => void,
  setFilter: (value: Filter) => void,
): string | null {
  const { hash } = useLocation();
  const target = hash.startsWith("#") ? decodeURIComponent(hash.slice(1)) : "";
  const known = GLOSSARY.some((entry) => entry.id === target)
    || GLOSSARY_ARTICLES.some((article) => article.id === target);

  useEffect(() => {
    if (!known) return;
    setQuery("");
    setFilter("all");
    // One frame, so the cleared filter has rendered the target before we look
    // for it. Without this the element is still absent and nothing scrolls.
    const raf = requestAnimationFrame(() => {
      const element = document.getElementById(target);
      if (!element) return;
      element.scrollIntoView({ behavior: "smooth", block: "start" });
      if (element instanceof HTMLElement) element.focus({ preventScroll: true });
    });
    return () => cancelAnimationFrame(raf);
    // The two setters come from useState and are stable for the component's life.
  }, [known, target, setQuery, setFilter]);

  return known ? target : null;
}

export function GlossaryPage() {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const focused = useGlossaryAnchor(setQuery, setFilter);

  const needle = query.trim().toLowerCase();
  const visible = useMemo(
    () =>
      GLOSSARY.filter(
        (entry) => (filter === "all" || entry.category === filter) && matches(entry, needle),
      ),
    [filter, needle],
  );

  const grouped = useMemo(
    () =>
      GLOSSARY_CATEGORIES.map((category) => ({
        category,
        entries: visible.filter((entry) => entry.category === category.id),
      })).filter((group) => group.entries.length > 0),
    [visible],
  );

  const termById = useMemo(
    () => new Map(GLOSSARY.map((entry) => [entry.id, entry.term])),
    [],
  );

  return (
    <div className="page-content glossary-page">
      <header className="page-heading">
        <div>
          <p className="eyebrow">參考</p>
          <h1>詞彙表與運動科學</h1>
          <p>
            這個介面用到的每一個指標，這裡都說明它量的是什麼、怎麼讀，以及這個程式實際上怎麼算。
            數字的定義各家平台並不一致，所以每一項都寫明本頁採用的作法。
          </p>
        </div>
      </header>

      <Card>
        <h2>觀念說明</h2>
        <p className="glossary-lede">
          單看定義不容易建立全貌。以下幾篇說明訓練背後的原理，讀完再看指標會更有意義。
        </p>
        <div className="glossary-articles">
          {GLOSSARY_ARTICLES.map((article) => (
            <article className="glossary-article" id={article.id} key={article.id}>
              <h3>{article.title}</h3>
              {article.paragraphs.map((paragraph, index) => (
                <p key={`${article.id}-${index}`}>{paragraph}</p>
              ))}
              {article.seeAlso && article.seeAlso.length > 0 && (
                <p className="glossary-see-also">
                  相關詞彙：
                  {article.seeAlso.map((id, index) => (
                    <span key={id}>
                      {index > 0 && "、"}
                      <a href={`#${id}`}>{termById.get(id) ?? id}</a>
                    </span>
                  ))}
                </p>
              )}
            </article>
          ))}
        </div>
      </Card>

      <Card>
        <h2>詞彙</h2>
        <div className="glossary-controls">
          <label className="glossary-search">
            <span>搜尋詞彙</span>
            <input
              type="search"
              value={query}
              placeholder="例如 TSB、乳酸閾值、垂直比"
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
          <fieldset className="glossary-filters">
            <legend>分類</legend>
            {([{ id: "all", label: "全部" }, ...GLOSSARY_CATEGORIES] as const).map((category) => (
              <label key={category.id}>
                <input
                  type="radio"
                  name="glossary-category"
                  value={category.id}
                  checked={filter === category.id}
                  onChange={() => setFilter(category.id as Filter)}
                />
                <span>{category.label}</span>
              </label>
            ))}
          </fieldset>
        </div>

        <p className="glossary-count" role="status">
          {visible.length ? `${visible.length} 個詞彙` : "沒有符合的詞彙"}
        </p>

        {grouped.length ? (
          grouped.map(({ category, entries }) => (
            <section className="glossary-group" key={category.id}>
              <h3 className="glossary-group-heading">{category.label}</h3>
              <div className="glossary-entries">
                {entries.map((entry) => (
                  <EntryCard entry={entry} focused={entry.id === focused} key={entry.id} />
                ))}
              </div>
            </section>
          ))
        ) : (
          <EmptyState title="沒有符合的詞彙">換一個關鍵字，或把分類切回「全部」。</EmptyState>
        )}
      </Card>
    </div>
  );
}
