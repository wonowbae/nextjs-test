# llama.cpp 사용법 — Windows 폐쇄망

## 1. 서버 시작

`llama.cpp`는 모델 추론 엔진이고, `llama-server.exe`는 HTTP 서버 실행 파일이다. 이미 확보한 빌드 및 사내 반입 승인된 **Gemma 2 2B IT의 GGUF** 파일을 사용한다. 이 ZIP에는 실행 바이너리나 모델 가중치를 포함하지 않는다. 아래 모델 파일명은 예시이며 실제 경로로 바꾼다.

```powershell
.\llama-server.exe --version
.\llama-server.exe --help
.\llama-server.exe -m .\models\gemma-2-2b-it-Q8_0.gguf --host 127.0.0.1 --port 8080 -c 4096 -t 8 -ngl 0
```

- `-m`: GGUF 모델, `-c`: context 크기, `-t`: CPU 스레드, `-ngl 0`: CPU 추론.
- 64GB RAM이면 2B Q8 모델의 메모리 요구량은 충분히 감당 가능하지만 속도는 CPU/메모리 대역폭에 좌우된다.
- 서버가 다른 컴퓨터에 있으면 사내 정책에 맞게 바인딩/방화벽/API 인증을 설정한다. 가능한 로컬 또는 제한된 네트워크만 허용.
- 기존 사내 서버가 있다면 추가로 띄울 필요 없이 해당 서버 주소를 `QueryParser`에 지정한다. 단, 빌드가 JSON Schema를 지원하는지 확인.

브라우저 `http://127.0.0.1:8080`에서 내장 채팅 UI를 이용할 수 있다(빌드 설정에 따라 다름).

```powershell
Invoke-RestMethod http://127.0.0.1:8080/health
Invoke-RestMethod http://127.0.0.1:8080/v1/models
```

## 2. 일반 채팅과 구조화 출력

같은 서버에서 요청별로 출력 형식을 지정할 수 있다. Gemma 2 IT는 기본 채팅 템플릿에 system role이 없으므로 지시와 질문을 하나의 user 메시지에 넣는 방식이 안전하다.

```python
import httpx

url = 'http://127.0.0.1:8080/v1/chat/completions'
with httpx.Client(timeout=60) as client:
    res = client.post(url, json={
        'messages': [{'role': 'user', 'content': '안녕하세요'}],
        'temperature': 0,
        'max_tokens': 100,
    })
    res.raise_for_status()
    print(res.json()['choices'][0]['message']['content'])
```

Schema를 설정하면 문법에 맞는 생성 토큰을 제한한다. 이 예제는 schema 지원 확인용이다.

```python
import httpx
schema = {
    'type': 'object',
    'properties': {'answer': {'type': 'string'}},
    'required': ['answer'],
    'additionalProperties': False,
}
r = httpx.post('http://127.0.0.1:8080/v1/chat/completions', json={
    'messages': [{'role': 'user', 'content': '인사말을 answer 키에 담은 JSON만 반환하세요.'}],
    'temperature': 0,
    'max_tokens': 128,
    'response_format': {'type': 'json_object', 'schema': schema},
}, timeout=60)
r.raise_for_status()
print(r.json()['choices'][0]['message']['content'])
```

프로젝트에서는 Pydantic에서 생성한 schema를 사용하며, 서버가 해석하는 JSON Schema는 일부 기능에 한정되므로 Pydantic에서 재검증한다. 모델은 JSON 형식이 맞아도 잘못된 날짜/토큰을 생성할 수 있다. 구버전에서 400 오류가 나거나 제약이 무시된다면 해당 버전의 서버 문서 확인 후 승인된 빌드로 업데이트하거나 GBNF grammar를 사용한다. 임의로 제약을 제거해 운영하지 않는다.

## 3. DSL parser 직접 실행

ZIP을 풀고 그 루트에서:

```powershell
python -m sequence_agent "오전 8시~10시 A와 C 사이에 뭐가 자주 와?"
python -m sequence_agent "26년 1월부터 2월까지 해군 이름 문서에서 A,B,C 다음 값 상위 5개"
python -m sequence_agent --schema
```

다른 서버면 `--url http://서버주소:8080` 지정. DSL은 완성된 JSON을 검증해야 하므로 `stream: false`로 호출한다. 질문 길이/실제 context 크기가 맞는지 확인하고 `finish_reason=length`이면 불완전 JSON을 실행하지 않는다.

## 4. 자연어 Streaming (선택)

일반 자연어 답변이 필요하면 `stream: true`를 지정한다. llama-server는 SSE 형식으로 보내므로 기존 FastAPI WebSocket에 연결할 때 HTTP chunk를 그대로 토큰으로 간주하지 말고 SSE data 이벤트를 파싱한다. 아래 함수는 일반 텍스트 응답용이며 DSL 실행에는 사용하지 않는다.

```python
import json

async def stream_text(client, base_url, messages, send):
    async with client.stream('POST', base_url.rstrip('/') + '/v1/chat/completions',
                             json={'messages': messages, 'stream': True, 'max_tokens': 256},
                             timeout=60) as r:
        r.raise_for_status()
        async for line in r.aiter_lines():
            if not line.startswith('data:'):
                continue
            data = line[5:].strip()
            if data == '[DONE]':
                break
            choices = json.loads(data).get('choices', [])
            if choices:
                text = choices[0].get('delta', {}).get('content')
                if text:
                    await send({'type': 'token', 'text': text})
```

실제 서비스에서는 취소, 중간 오류, 응답 종료 이벤트를 기존 시스템에서 처리한다. 결과 수치는 LLM에 의존하지 않고 구조화된 집계 결과를 렌더링하는 편이 안전하다.

## 5. 속도 측정 / 참고

```powershell
.\llama-bench.exe -m .\models\gemma-2-2b-it-Q8_0.gguf -ngl 0
```

내장 GPU에 맞는 Vulkan 등의 지원 빌드가 있다면 GPU 오프로딩과 비교 가능. CPU가 병목일 때 모델 양자화(Q4/Q8), 스레드 수, 컨텍스트 길이, 동시 요청의 실제 정확도/지연을 비교한다.

공식 문서(외부망에서 확인 후 필요한 자료를 승인 절차에 따라 반입):
- https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- https://github.com/ggml-org/llama.cpp/blob/master/grammars/README.md
