import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import {
  getKnowledgeConflicts,
  getKnowledgeEntries,
  getKnowledgeSummary,
  getKnowledgeTopics,
  getKnowledgeVocabulary,
  type EvidenceEntry,
} from "../../api/client";
import { Card, EmptyState, ErrorState, Skeleton } from "../ui";

type TabId = "overview" | "topics" | "entries" | "conflicts";

const TABS: { id: TabId; label: string }[] = [
  { id: "overview", label: "總覽" },
  { id: "topics", label: "主題與覆蓋率" },
  { id: "entries", label: "文獻" },
  { id: "conflicts", label: "分歧" },
];

const STRENGTH_LABEL: Record<string, string> = {
  strong: "強",
  moderate: "中等",
  limited: "有限",
  emerging: "初步",
  none: "無",
};

const DESIGN_LABEL: Record<string, string> = {
  network_meta_analysis: "網絡統合分析",
  meta_analysis: "統合分析",
  systematic_review: "系統性回顧",
  scoping_review: "範疇回顧",
  rct: "隨機對照試驗",
  observational: "觀察性研究",
  narrative_review: "敘述性回顧",
};

const TOPIC_LABEL: Record<string, string> = {
  intensity_distribution: "強度分佈",
  periodization: "週期化",
  interval_prescription: "間歇處方",
  taper: "賽前減量",
  deload: "減量週",
  strength: "重量訓練",
  cross_training: "交叉訓練",
  injury: "傷病",
  injury_prevention: "傷害預防",
  return_to_sport: "回歸訓練",
  load_monitoring: "負荷監控",
  autoregulation: "自主調節",
  sex_differences: "性別差異",
  energy_availability: "能量可用性",
  sleep: "睡眠",
  nutrition: "營養",
  environment: "環境適應",
  ageing: "年齡",
  equipment: "裝備",
  recovery_modalities: "恢復手段",
  performance_modelling: "表現模型",
  endurance_determinants: "耐力決定因素",
  sport_specific: "專項",
  research_quality: "研究品質",
};

const SPORT_LABEL: Record<string, string> = {
  any: "通用",
  running: "跑步",
  trail_running: "越野跑",
  cycling: "自行車",
  swimming: "游泳",
  hiking: "健行",
  hybrid: "混合體能",
  strength: "重量訓練",
};

function label(map: Record<string, string>, key: string): string {
  return map[key] ?? key;
}

function StrengthBadge({ strength }: { strength: string }) {
  return (
    <span className={`kb-strength kb-strength-${strength}`}>
      證據等級：{label(STRENGTH_LABEL, strength)}
    </span>
  );
}

function EntryCard({ entry }: { entry: EvidenceEntry }) {
  return (
    <article className="kb-entry" id={entry.id}>
      <header className="kb-entry-head">
        <h3>{entry.citation}</h3>
        <p className="kb-entry-meta">
          <StrengthBadge strength={entry.strength} />
          <span className="kb-design">{label(DESIGN_LABEL, entry.design)}</span>
          <span className="kb-year">{entry.year}</span>
        </p>
      </header>

      <dl className="kb-fields">
        <dt>發現</dt>
        <dd>
          {entry.summary_zh || entry.claim}
          {entry.summary_zh && (
            <details className="kb-original">
              <summary>原文</summary>
              <p>{entry.claim}</p>
            </details>
          )}
        </dd>
        <dt>研究對象</dt>
        <dd>{entry.population_zh || entry.population}</dd>
        <dt className="kb-caveat-term">限制</dt>
        <dd className="kb-caveat">
          {entry.caveat_zh || entry.caveat}
          {entry.caveat_zh && (
            <details className="kb-original">
              <summary>原文</summary>
              <p>{entry.caveat}</p>
            </details>
          )}
        </dd>
        <dt>本系統的應用</dt>
        <dd>
          {entry.informs.length > 0 ? (
            <ul className="kb-informs">
              {entry.informs.map((item) => (
                <li key={item}>
                  <code>{item}</code>
                </li>
              ))}
            </ul>
          ) : (
            <span className="kb-held">僅供參考——已讀、已記錄，刻意沒有接到任何參數</span>
          )}
        </dd>
      </dl>

      <footer className="kb-entry-foot">
        <p className="kb-tags">
          {entry.topics.map((topic) => (
            <span className="kb-tag" key={topic}>
              {label(TOPIC_LABEL, topic)}
            </span>
          ))}
          {entry.sports.map((sport) => (
            <span className="kb-tag kb-tag-sport" key={sport}>
              {label(SPORT_LABEL, sport)}
            </span>
          ))}
        </p>
        <a className="kb-source" href={entry.url} target="_blank" rel="noreferrer noopener">
          原始來源 ↗
        </a>
      </footer>
    </article>
  );
}

function Overview() {
  const summary = useQuery({
    queryKey: ["knowledge", "summary"],
    queryFn: ({ signal }) => getKnowledgeSummary(signal),
    staleTime: Infinity,
  });
  if (summary.isPending) return <Skeleton height="220px" />;
  if (summary.isError || !summary.data)
    return <ErrorState title="知識庫無法載入" detail="請確認本機 API 狀態。" />;
  const data = summary.data;
  return (
    <section className="detail-grid">
      <Card>
        <h2>這是什麼</h2>
        <p>
          本頁是 OpenTrainer 訓練計畫參數的證據來源。每一條排課數字都對應到下面某一筆研究，
          而每一筆研究都附上原始連結與<strong>該研究作者自己陳述的限制</strong>。
        </p>
        <p className="kb-note">
          三條由程式強制的規則：參數不得引用不在語料庫裡的來源；每筆條目必須寫出限制；
          程式引用了的條目必須宣告自己驅動了什麼。
        </p>
      </Card>

      <Card>
        <h2>語料庫現況</h2>
        <ul className="kb-stats">
          <li>
            <strong>{data.entries}</strong> 筆研究，{data.oldest_year}–{data.newest_year}
          </li>
          <li>
            <strong>{data.applied}</strong> 筆驅動參數，<strong>{data.held}</strong> 筆僅供參考
          </li>
          <li>
            主題覆蓋 <strong>{data.topics_covered}</strong>／{data.topics_total}，其中{" "}
            <strong>{data.thin_topics.length}</strong> 個薄弱
          </li>
          <li>
            記錄在案的分歧 <strong>{data.contradictions}</strong> 組
          </li>
        </ul>
      </Card>

      <Card>
        <h2>研究設計分佈</h2>
        <ul className="kb-bars">
          {Object.entries(data.by_design)
            .filter(([, count]) => count > 0)
            .sort((a, b) => b[1] - a[1])
            .map(([design, count]) => (
              <li key={design}>
                <span>{label(DESIGN_LABEL, design)}</span>
                <span className="kb-bar">
                  <i style={{ width: `${(count / data.entries) * 100}%` }} />
                </span>
                <span className="kb-count">{count}</span>
              </li>
            ))}
        </ul>
      </Card>

      <Card>
        <h2>為什麼保留用不到的研究</h2>
        <p>
          {data.held} 筆條目刻意沒有接到任何參數。語料庫如果每一筆都剛好支持某個參數，
          那它只留下了方便的發現。
        </p>
        {data.thin_topics.length > 0 && (
          <p className="kb-note">
            <strong>薄弱主題</strong>（只有一筆，或最佳證據等級只到「有限」）：
            {data.thin_topics.map((topic) => label(TOPIC_LABEL, topic)).join("、")}
          </p>
        )}
      </Card>
    </section>
  );
}

function Topics({ onPick }: { onPick: (topic: string) => void }) {
  const topics = useQuery({
    queryKey: ["knowledge", "topics"],
    queryFn: ({ signal }) => getKnowledgeTopics(signal),
    staleTime: Infinity,
  });
  if (topics.isPending) return <Skeleton height="320px" />;
  if (topics.isError || !topics.data)
    return <ErrorState title="主題無法載入" detail="請稍後重試。" />;
  return (
    <Card>
      <h2>主題與覆蓋率</h2>
      <p className="kb-note">
        由薄到厚排序，<strong>包含一筆都沒有的主題</strong>——只列出有的東西，就看不出缺什麼。
      </p>
      <table className="kb-table">
        <caption className="sr-only">每個主題的研究筆數、最佳證據等級與應用狀況</caption>
        <thead>
          <tr>
            <th scope="col">主題</th>
            <th scope="col">研究數</th>
            <th scope="col">最佳證據</th>
            <th scope="col">已驅動參數</th>
            <th scope="col">最新</th>
          </tr>
        </thead>
        <tbody>
          {topics.data.items.map((row) => (
            <tr key={row.topic} className={row.is_thin ? "kb-thin" : undefined}>
              <th scope="row">
                <button type="button" className="kb-link" onClick={() => onPick(row.topic)}>
                  {label(TOPIC_LABEL, row.topic)}
                </button>
                {row.is_thin && <span className="kb-thin-flag">薄弱</span>}
              </th>
              <td>{row.count}</td>
              <td>{label(STRENGTH_LABEL, row.best_strength)}</td>
              <td>{row.applied}</td>
              <td>{row.newest_year || "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

function Conflicts() {
  const conflicts = useQuery({
    queryKey: ["knowledge", "conflicts"],
    queryFn: ({ signal }) => getKnowledgeConflicts(signal),
    staleTime: Infinity,
  });
  if (conflicts.isPending) return <Skeleton height="240px" />;
  if (conflicts.isError || !conflicts.data)
    return <ErrorState title="分歧清單無法載入" detail="請稍後重試。" />;
  if (conflicts.data.items.length === 0)
    return <EmptyState title="沒有記錄在案的分歧" />;
  return (
    <Card>
      <h2>記錄在案的分歧</h2>
      <p className="kb-note">
        這裡<strong>記錄</strong>研究之間的不一致，<strong>不裁決</strong>。
        以最後讀到的那篇為準，是最容易犯也最難發現的錯。
      </p>
      {conflicts.data.items.map((pair) => (
        <div className="kb-conflict" key={`${pair.first.id}-${pair.second.id}`}>
          {[pair.first, pair.second].map((side) => (
            <article key={side.id}>
              <h3>
                {side.id} <span className="kb-year">{side.year}</span>
              </h3>
              <StrengthBadge strength={side.strength} />
              <p>{side.summary_zh || side.claim}</p>
              <a href={side.url} target="_blank" rel="noreferrer noopener">
                原始來源 ↗
              </a>
            </article>
          ))}
        </div>
      ))}
    </Card>
  );
}

function Entries({
  topic,
  setTopic,
}: {
  topic: string;
  setTopic: (topic: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [strength, setStrength] = useState("");
  const [sport, setSport] = useState("");

  const vocabulary = useQuery({
    queryKey: ["knowledge", "vocabulary"],
    queryFn: ({ signal }) => getKnowledgeVocabulary(signal),
    staleTime: Infinity,
  });
  const entries = useQuery({
    queryKey: ["knowledge", "entries", { query, topic, strength, sport }],
    queryFn: ({ signal }) =>
      getKnowledgeEntries(
        {
          q: query || undefined,
          topic: topic || undefined,
          strength: strength || undefined,
          sport: sport || undefined,
        },
        signal,
      ),
    staleTime: Infinity,
  });

  const topicOptions = useMemo(() => vocabulary.data?.topics ?? [], [vocabulary.data]);

  return (
    <Card>
      <h2>文獻</h2>
      <div className="kb-filters">
        <label>
          搜尋
          <input
            type="search"
            value={query}
            placeholder="引用、發現、主題"
            onChange={(event) => setQuery(event.target.value)}
          />
        </label>
        <label>
          主題
          <select value={topic} onChange={(event) => setTopic(event.target.value)}>
            <option value="">全部</option>
            {topicOptions.map((item) => (
              <option key={item} value={item}>
                {label(TOPIC_LABEL, item)}
              </option>
            ))}
          </select>
        </label>
        <label>
          運動
          <select value={sport} onChange={(event) => setSport(event.target.value)}>
            <option value="">全部</option>
            {(vocabulary.data?.sports ?? []).map((item) => (
              <option key={item} value={item}>
                {label(SPORT_LABEL, item)}
              </option>
            ))}
          </select>
        </label>
        <label>
          證據等級
          <select value={strength} onChange={(event) => setStrength(event.target.value)}>
            <option value="">全部</option>
            {(vocabulary.data?.strengths ?? []).map((item) => (
              <option key={item} value={item}>
                {label(STRENGTH_LABEL, item)}
              </option>
            ))}
          </select>
        </label>
      </div>

      {entries.isPending && <Skeleton height="320px" />}
      {entries.isError && <ErrorState title="文獻無法載入" detail="請稍後重試。" />}
      {entries.data && (
        <>
          <p className="kb-count-line" role="status">
            {entries.data.matched} / {entries.data.total} 筆
          </p>
          {entries.data.items.length === 0 ? (
            <EmptyState title="沒有符合條件的研究">放寬篩選條件再試一次。</EmptyState>
          ) : (
            <div className="kb-entries">
              {entries.data.items.map((entry) => (
                <EntryCard entry={entry} key={entry.id} />
              ))}
            </div>
          )}
        </>
      )}
    </Card>
  );
}

export function KnowledgePage() {
  const [tab, setTab] = useState<TabId>("overview");
  const [topic, setTopic] = useState("");

  function pickTopic(next: string) {
    setTopic(next);
    setTab("entries");
  }

  return (
    <div className="page-content">
      <header className="page-heading">
        <div>
          <p className="eyebrow">知識庫</p>
          <h1>運動科學</h1>
        </div>
        <p className="page-lede">
          訓練計畫每一個數字的證據來源。附原始連結，也附每份研究自己說的限制。
        </p>
      </header>

      <nav className="detail-tabs" aria-label="運動科學分頁">
        {TABS.map((item) => (
          <button
            type="button"
            key={item.id}
            className={tab === item.id ? "active" : ""}
            aria-current={tab === item.id ? "page" : undefined}
            onClick={() => setTab(item.id)}
          >
            {item.label}
          </button>
        ))}
      </nav>

      {tab === "overview" && <Overview />}
      {tab === "topics" && <Topics onPick={pickTopic} />}
      {tab === "entries" && <Entries topic={topic} setTopic={setTopic} />}
      {tab === "conflicts" && <Conflicts />}
    </div>
  );
}
