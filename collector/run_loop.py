"""주기 실행: 수집 → 임베딩을 COLLECT_INTERVAL_MIN 분마다 반복합니다."""
import logging
import time

from . import analyze, collect, config, embed, filter as bidfilter, rfp

log = logging.getLogger("loop")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log.info("시작: %d분 간격, 최근 %d시간 조회", config.INTERVAL_MIN, config.LOOKBACK_HOURS)
    while True:
        try:
            log.info("수집 결과 %s", collect.run())
        except Exception:
            log.exception("수집 중 오류")
        try:
            log.info("임베딩 결과 %s", embed.run())
        except Exception:
            log.exception("임베딩 중 오류 (임베딩 서버 상태 확인)")
        if config.ANALYZE_IN_LOOP:
            try:
                log.info("필터 통과 %s건", bidfilter.run())
                log.info("분석 결과 %s", analyze.run())
                log.info("제안요청서 분석 %s", rfp.run())
            except Exception:
                log.exception("필터/분석 중 오류 (LLM 서버, profile.yaml 확인)")
        time.sleep(config.INTERVAL_MIN * 60)


if __name__ == "__main__":
    main()
