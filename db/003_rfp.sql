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
