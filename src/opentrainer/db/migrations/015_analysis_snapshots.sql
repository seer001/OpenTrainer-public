-- 015_analysis_snapshots.sql — rebuildable derived calculation provenance

CREATE TABLE activity_analysis (
    activity_id          INTEGER PRIMARY KEY REFERENCES activities(id) ON DELETE CASCADE,
    trimp                 REAL,
    trimp_method          TEXT,
    effective_vo2max      REAL,
    vo2max_method         TEXT,
    aerobic_decoupling    REAL,
    algorithm_version     TEXT NOT NULL,
    inputs_hash           TEXT NOT NULL,
    computed_at           TEXT NOT NULL
);

CREATE TABLE daily_analysis (
    date                    TEXT PRIMARY KEY,
    ctl                     REAL,
    atl                     REAL,
    tsb                     REAL,
    ctl_pct_all_time_max    REAL,
    atl_pct_all_time_max    REAL,
    ac_ratio                REAL,
    monotony                REAL,
    training_strain         REAL,
    effective_vo2max_shape  REAL,
    marathon_shape          REAL,
    recovery_score          REAL,
    recovery_band           TEXT,
    algorithm_version       TEXT NOT NULL,
    computed_at             TEXT NOT NULL
);

CREATE INDEX idx_activity_analysis_version
ON activity_analysis(algorithm_version);
