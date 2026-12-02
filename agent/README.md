# Sequence Analysis Agent

자연어 → Gemma/llama.cpp → JSON DSL → Pydantic → SQLAlchemy → Python 빈도 집계 → WebSocket 이벤트. 벡터 DB와 RAG 없이 실행하는 단일 질의 분석 엔진이다. Python 3.11+, Pydantic 2, SQLAlchemy 2 async, PostgreSQL 기준.

## 구조

```text
sequence_agent/
  dsl.py         # 타입, 범위·패턴 검증, llama.cpp용 schema
  prompt.py      # 도메인 규칙, 한국어 few-shot, 현재 날짜
  parser.py      # llama-server HTTP 호출 및 검증
  executor.py    # SQL 검색, 배열 패턴 매칭, 정확한 집계
  service.py     # WebSocket 이벤트, 결정론적 답변
  __main__.py    # DB 없이 LLM 파서 테스트
examples/integration.py  # 기존 FastAPI 연결 예시
tests/test_agent.py      # pytest
LLAMA_CPP.md             # 서버 및 API 사용법
```

## 설치 / 빠른 테스트

폐쇄망의 기존 Python 가상환경에 필요한 패키지가 있다면 재설치할 필요가 없다. 신규 설치 시 외부에서 사전 승인된 wheel을 가져오거나 내부 mirror를 사용한다.

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m sequence_agent --schema
python -m sequence_agent "오전 8시~10시 A와 C 사이에 자주 오는 값"
```

폐쇄망 wheel 설치 예시: `python -m pip install --no-index --find-links .\wheelhouse -r requirements.txt`. OS/Python 버전에 맞는 의존성 wheel이 모두 있어야 한다. llama-server 실행은 `LLAMA_CPP.md` 참고.

## DSL 예시: 날짜 없이 시간대만

```json
{
  "status": "ok",
  "filter": {
    "date_start": null,
    "date_end": null,
    "time_start": "08:00:00",
    "time_end": "10:00:00",
    "name_contains": []
  },
  "pattern": {"tokens": ["A", null, "C"]},
  "aggregation": {"type": "frequency", "limit": 10}
}
```

| 질문 조건 | DSL/실행 |
|---|---|
| 날짜 없음, 오전 8~10시 | 모든 날짜에서 08:00 이상 10:00 미만 |
| 날짜만 2026.1.13 | 1월 13일 전체, 시간 필터 없음 |
| 26년 1~2월, 새벽 | 2026.01.01~02.28 각 날짜의 00:00~06:00 |
| 밤 11시~새벽 2시 | 각 달력 날짜에서 23시 이후 또는 02시 이전 |
| 해군 관련 이름 | name에 '해군' 포함 (LIKE의 %/_는 이스케이프) |
| 이름 여러 개 | OR; 이름·날짜·시간 필터끼리는 AND |
| 필터 없음 | 권한 범위 내 전체 문서 (안전 한도 적용) |

날짜 시작/종료는 개별적으로 생략할 수 있다. 시간은 양쪽 경계가 필요하다. 날짜 종료일은 포함, 시간 종료는 미포함. 날짜와 자정 교차 시간 필터를 같이 지정하면 양쪽 달력 날짜 조건을 모두 만족해야 하며, 종료일 다음날 새벽을 자동 포함하지 않는다. 시간대는 Asia/Seoul. '새벽'=00~06시, '오전'=00~12시, '오후'=12~24시를 기본값으로 선택했다. 조직의 정의에 맞게 prompt 규칙 수정 가능.

## 패턴과 통계의 의미

- `["A", null, "C"]`: 연속한 3개 값에서 가운데 1개 집계.
- `["A", "B", "C", null]`: A,B,C 직후 값 집계.
- `[null, "A"]`: A 바로 앞 값 집계.
- 대소문자 구분, 정확한 문자열 일치. 중복/겹치는 매칭도 각각 카운트하며 Post 경계를 넘지 않는다.
- ratio는 반환한 상위 N개만이 아닌 모든 매칭 횟수 대비 비율. 동률은 값의 문자열 순서로 정렬한다. 여러 미지의 값, 비연속/가변 길이 사이 검색, 여러 분석의 비교는 MVP에서 제외한다.
- 문서 10만 개 또는 토큰 500만 개 초과 시 오류를 반환하며 부분 집계를 정확한 결과처럼 보여주지 않는다. `Limits`로 변경 가능. 대규모 스캔 시 Python 이벤트 루프/DB 부담을 고려해 워커 격리, DB statement_timeout, 동시 작업 제한을 추가한다.

## 기존 FastAPI + SQLAlchemy 연결

Prisma schema와 migration은 그대로 유지. 이미 있는 SQLAlchemy ORM 모델에 컬럼만 매핑한다. 신규 ORM 테이블 생성/migration은 하지 않는다. SQLAlchemy async session을 가정한다.

```python
from sequence_agent import PostColumns, QueryParser, run_agent
# 기존 코드에서 import: Post, authenticated_user, session, websocket_send, client

columns = PostColumns(
    name=Post.name,
    timestamp=Post.timestamp,
    data=Post.data,
    timestamp_mode='timestamptz',
)
parser = QueryParser(client, base_url='http://127.0.0.1:8080')
# 기존 인증/인가 규칙을 사용한다. 예시 owner_id는 실제 모델에 맞게 변경.
result = await run_agent(
    question, session, parser, columns,
    access_scope=Post.owner_id == authenticated_user.id,
    send=websocket_send,
)
```

`httpx.AsyncClient`는 앱 lifespan에서 생성/종료하고 재사용하는 것을 권장. session은 요청/작업별로 관리하며 동시 공유하지 않는다. websocket_send는 `async def send(event: dict)` 형태로 연결하고 기존 request ID/채널 라우팅을 바깥에서 추가한다. 함수는 status → query → status → result (또는 error)를 보낸다. 최종 결과의 answer는 결정론적 텍스트이고 data.items는 테이블/차트 렌더링용이다. LLM으로 요약을 재생성하고 싶다면 별도로 SSE를 읽어 기존 WebSocket에 전달하되, 수치는 data를 기준으로 표시한다. 현재 구현은 정확성과 CPU 추론 비용을 위해 추가 LLM 답변 호출을 하지 않는다.

### 모델 및 보안 설정

- `Post.data`: PostgreSQL ARRAY 또는 JSON/JSONB 등에서 Python list[str]로 반환되는 non-null 컬럼. 실제 필드명은 `PostColumns`에서 교체.
- `timestamp_mode`: `timestamptz`(시간대 인식), `local_naive`(KST 시각 자체 저장), `utc_naive`(UTC 시각을 naive로 저장) 중 실제 DB 타입/저장 규칙에 맞는 값 사용. PostgreSQL `timezone()`/`CAST AS TIME` 사용. MariaDB 이식 시 시간 변환 SQL 변경 필요.
- access_scope는 서버가 계산한 권한 조건을 필수 전달. 모델에는 DB 자격증명, SQL 실행 권한을 제공하지 않는다. 가능하면 읽기 전용 DB 사용자 사용. DB 오류/취소/웹소켓 종료는 기존 애플리케이션 예외 처리기에 맡긴다. 프론트에서 받은 사용자 ID를 검증 없이 사용하지 않는다.
- 파서가 정확한 JSON을 생성해도 의미는 틀릴 수 있다. UI에서 query 이벤트의 해석 결과를 보여주고, 중요 질의는 실행 전 확인하는 옵션을 고려한다. 원문 토큰과 내부 데이터는 조직 보안 정책에 따라 처리한다.

## 평가 및 검증 범위

`python -m pytest -q`: DSL 검증, PostgreSQL SQL 컴파일, 시간만/날짜만/결합 필터, 자정 교차, 권한 조건, 빈도/겹침/범위 한도, 모의 HTTP 응답을 검사한다. 실제 llama-server/Gemma, 운영 DB, 웹소켓 연결은 포함하지 않는다. `python -m sequence_agent "질문"`으로 실제 모델을 검증한 뒤 운영 DB의 테스트 fixture로 통합 테스트를 수행한다. 특히 날짜 계산/한국어 질문/전문 토큰 보존 정확도를 측정하고, 날짜·시간만의 조건이 정확히 반영되는지 확인한다. 네이티브 Tool Calling은 필요 없으며, 실제 실행은 Python이 담당한다.
