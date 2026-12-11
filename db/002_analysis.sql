-- 공고 분석 결과
CREATE TABLE IF NOT EXISTS bid_analysis (
    bid_ntce_no     text NOT NULL,
    bid_ntce_ord    text NOT NULL,
    sim_score       real,          -- 임베딩 유사도 (주력 분야 중 최댓값)
    rerank_score    real,          -- 리랭커 점수
    keyword_hit     boolean,       -- include_keywords 일치 여부
    fit_score       int,           -- LLM 적합도 (0~100)
    recommendation  text,          -- 참여 / 검토 / 제외
    result          jsonb,         -- LLM 분석 전문
    model           text,
    profile_hash    text,          -- 어떤 프로필로 분석했는지
    status          text DEFAULT 'pending',   -- pending / done / error
    error           text,
    feedback        text,          -- 사람 피드백: 적합 / 부적합 / 참여 / 수주 / 탈락
    created_at      timestamptz DEFAULT now(),
    analyzed_at     timestamptz,
    PRIMARY KEY (bid_ntce_no, bid_ntce_ord),
    FOREIGN KEY (bid_ntce_no, bid_ntce_ord) REFERENCES bid_notice ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS bid_analysis_status_idx ON bid_analysis (status);
CREATE INDEX IF NOT EXISTS bid_analysis_score_idx ON bid_analysis (fit_score DESC);
