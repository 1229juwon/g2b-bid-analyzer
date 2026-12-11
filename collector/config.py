"""환경 변수 설정. 값은 .env 파일에서 읽습니다."""
import os

from dotenv import load_dotenv

load_dotenv()

# 공공데이터포털 인증키 (일반 인증키 'Decoding' 값을 넣으세요)
SERVICE_KEY = os.environ.get("G2B_SERVICE_KEY", "")
# 서비스마다 인증키가 다르면 각각 지정 (비우면 G2B_SERVICE_KEY 사용)
BID_SERVICE_KEY = os.getenv("G2B_BID_SERVICE_KEY") or SERVICE_KEY          # 입찰공고 + e발주 첨부
PRESPEC_SERVICE_KEY = os.getenv("G2B_PRESPEC_SERVICE_KEY") or SERVICE_KEY  # 사전규격

# DB
DB_DSN = os.getenv("DB_DSN", "postgresql://g2b:g2b@127.0.0.1:15432/g2b")

# 입찰공고정보서비스 (용역)
BID_BASE = os.getenv("G2B_BID_BASE", "https://apis.data.go.kr/1230000/ad/BidPublicInfoService02")
BID_OP = os.getenv("G2B_BID_OP", "getBidPblancListInfoServc02")

# 사전규격정보서비스 (용역)
PRESPEC_BASE = os.getenv("G2B_PRESPEC_BASE", "https://apis.data.go.kr/1230000/ao/HrcspSsstndrdInfoService")
PRESPEC_OP = os.getenv("G2B_PRESPEC_OP", "getPublicPrcureThngInfoServc")

# 임베딩 서버 (vLLM, bge-m3)
EMBED_URL = os.getenv("EMBED_URL", "http://127.0.0.1:18010/v1/embeddings")
EMBED_MODEL = os.getenv("EMBED_MODEL", "bge-m3")
EMBED_DIM = 1024

# 수집 주기
INTERVAL_MIN = int(os.getenv("COLLECT_INTERVAL_MIN", "60"))
LOOKBACK_HOURS = int(os.getenv("COLLECT_LOOKBACK_HOURS", "3"))
ROWS_PER_PAGE = int(os.getenv("ROWS_PER_PAGE", "100"))
REQUEST_SLEEP_SEC = float(os.getenv("REQUEST_SLEEP_SEC", "0.3"))

# LLM (vLLM, OpenAI 호환)
LLM_URL = os.getenv("LLM_URL", "http://127.0.0.1:8080/v1/chat/completions")
LLM_MODEL = os.getenv("LLM_MODEL", "Qwen3.6-35B-A3B")
LLM_THINKING = os.getenv("LLM_THINKING", "false").lower() == "true"
LLM_CONCURRENCY = int(os.getenv("LLM_CONCURRENCY", "4"))
# vLLM을 --scheduling-policy priority 로 띄운 경우에만 설정 (숫자가 클수록 뒤로 밀림). 0이면 보내지 않음
LLM_PRIORITY = int(os.getenv("LLM_PRIORITY", "0"))
LLM_GUIDED = os.getenv("LLM_GUIDED", "true").lower() == "true"   # JSON 구조화 출력 사용 여부

# 리랭커 (없으면 RERANK_URL을 비워 두세요)
RERANK_URL = os.getenv("RERANK_URL", "http://127.0.0.1:18011/rerank")
RERANK_MODEL = os.getenv("RERANK_MODEL", "bge-reranker-v2-m3")

# 회사 프로필
PROFILE_PATH = os.getenv("PROFILE_PATH", "/app/profile.yaml")
ANALYZE_IN_LOOP = os.getenv("ANALYZE_IN_LOOP", "true").lower() == "true"

# 제안요청서(첨부파일) 분석
EORDER_OP = os.getenv("G2B_EORDER_OP", "getBidPblancListInfoEorderAtchFileInfo02")
FILES_DIR = os.getenv("FILES_DIR", "/app/files")
RFP_MIN_SCORE = int(os.getenv("RFP_MIN_SCORE", "60"))       # 1차 점수 이 이상만 첨부 분석
RFP_MAX_PER_RUN = int(os.getenv("RFP_MAX_PER_RUN", "10"))
RFP_MAX_CHARS = int(os.getenv("RFP_MAX_CHARS", "60000"))     # LLM에 넣을 최대 글자 수
