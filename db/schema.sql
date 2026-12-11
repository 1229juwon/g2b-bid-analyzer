CREATE EXTENSION IF NOT EXISTS vector;

-- 입찰공고 (용역)
CREATE TABLE IF NOT EXISTS bid_notice (
    bid_ntce_no   text NOT NULL,
    bid_ntce_ord  text NOT NULL,
    title         text,
    ntce_instt    text,          -- 공고기관
    dmnd_instt    text,          -- 수요기관
    ntce_dt       timestamp,     -- 공고일시
    clse_dt       timestamp,     -- 입찰마감일시
    openg_dt      timestamp,     -- 개찰일시
    presmpt_prce  numeric,       -- 추정가격
    asign_bdgt    numeric,       -- 배정예산
    cntrct_mthd   text,          -- 계약체결방법
    detail_url    text,
    attachments   jsonb,         -- [{name, url}]
    raw           jsonb NOT NULL,
    embedding     vector(1024),
    embedded_at   timestamptz,
    first_seen    timestamptz DEFAULT now(),
    updated_at    timestamptz DEFAULT now(),
    PRIMARY KEY (bid_ntce_no, bid_ntce_ord)
);
CREATE INDEX IF NOT EXISTS bid_notice_clse_idx ON bid_notice (clse_dt);
CREATE INDEX IF NOT EXISTS bid_notice_ntce_idx ON bid_notice (ntce_dt);
CREATE INDEX IF NOT EXISTS bid_notice_emb_idx ON bid_notice USING hnsw (embedding vector_cosine_ops);

-- 사전규격 (용역)
CREATE TABLE IF NOT EXISTS pre_spec (
    bf_spec_rgst_no text PRIMARY KEY,
    title           text,
    order_instt     text,
    dmnd_instt      text,
    rcpt_dt         timestamp,   -- 접수(등록)일시
    opnin_clse_dt   timestamp,   -- 의견등록마감일시
    asign_bdgt      numeric,
    bid_ntce_nos    text,        -- 연결된 입찰공고번호
    attachments     jsonb,
    raw             jsonb NOT NULL,
    embedding       vector(1024),
    embedded_at     timestamptz,
    first_seen      timestamptz DEFAULT now(),
    updated_at      timestamptz DEFAULT now()
);
CREATE INDEX IF NOT EXISTS pre_spec_rcpt_idx ON pre_spec (rcpt_dt);
CREATE INDEX IF NOT EXISTS pre_spec_emb_idx ON pre_spec USING hnsw (embedding vector_cosine_ops);

-- 수집 이력
CREATE TABLE IF NOT EXISTS collect_log (
    id         bigserial PRIMARY KEY,
    source     text,
    win_start  timestamp,
    win_end    timestamp,
    fetched    int,
    ok         boolean,
    message    text,
    run_at     timestamptz DEFAULT now()
);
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

-- 첨부파일(제안요청서 등)과 추출 텍스트
CREATE TABLE IF NOT EXISTS bid_document (
    id            bigserial PRIMARY KEY,
    bid_ntce_no   text NOT NULL,
    bid_ntce_ord  text NOT NULL,
    source        text,            -- spec(공고 첨부) / eorder(e발주 첨부)
    doc_div       text,            -- 제안요청서, 과업지시서, 공고서 ...
    file_name     text,            -- zip 안 파일은 "압축파일명/내부파일명"
    url           text NOT NULL,
    path          text,            -- 저장 위치 (/app/files/...)
    size          bigint,
    text          text,
    text_chars    int,
    status        text,            -- ok / empty / error
    error         text,
    created_at    timestamptz DEFAULT now(),
    UNIQUE (bid_ntce_no, bid_ntce_ord, url, file_name)
);
CREATE INDEX IF NOT EXISTS bid_document_bid_idx ON bid_document (bid_ntce_no, bid_ntce_ord);

-- 제안요청서 기반 심층 분석 결과
ALTER TABLE bid_analysis ADD COLUMN IF NOT EXISTS rfp_status text;        -- done / no_docs / error
ALTER TABLE bid_analysis ADD COLUMN IF NOT EXISTS rfp_fit_score int;
ALTER TABLE bid_analysis ADD COLUMN IF NOT EXISTS rfp_result jsonb;
ALTER TABLE bid_analysis ADD COLUMN IF NOT EXISTS rfp_chars int;           -- LLM에 넣은 글자 수
ALTER TABLE bid_analysis ADD COLUMN IF NOT EXISTS rfp_truncated boolean;
ALTER TABLE bid_analysis ADD COLUMN IF NOT EXISTS rfp_error text;
ALTER TABLE bid_analysis ADD COLUMN IF NOT EXISTS rfp_analyzed_at timestamptz;
