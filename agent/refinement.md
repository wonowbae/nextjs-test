① QUERY_SCHEMA 수정
```
QUERY_SCHEMA = {
    "type": "object",
    "properties": {
        "operation": {
            "type": "string",
            "enum": list(OPERATIONS)
        },
        "sequence": {
            "type": "array",
            "items": {"type": "string"},
            "maxItems": 20
        },
        "date_start": {
            "type": "string",
            "pattern": r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
        },
        "date_end": {
            "type": "string",
            "pattern": r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
        },
        "time_start": {
            "type": "string",
            "pattern": r"^[0-9]{2}:[0-9]{2}$"
        },
        "time_end": {
            "type": "string",
            "pattern": r"^[0-9]{2}:[0-9]{2}$"
        },
        "name_contains": {
            "type": "string",
            "minLength": 1
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 100
        },
        "clarification": {
            "type": "string",
            "minLength": 1
        }
    },
    "required": ["operation", "sequence"],
    "additionalProperties": False
}
```


② QueryDSL.parse 수정
기존 parse() 함수의 맨 앞에 있는 필드 검사 부분을 다음으로 교체하면 돼. 이후의 validation 코드는 그대로 유지하고.
```
@classmethod
def parse(cls, raw: object) -> QueryDSL:
    if not isinstance(raw, dict):
        raise InvalidDSL("DSL must be an object")

    required = set(QUERY_SCHEMA["required"])
    allowed = set(QUERY_SCHEMA["properties"])

    if not required.issubset(raw):
        raise InvalidDSL("Missing required fields")

    if not set(raw).issubset(allowed):
        raise InvalidDSL("Unknown fields")

    raw = {
        "date_start": None,
        "date_end": None,
        "time_start": None,
        "time_end": None,
        "name_contains": None,
        "limit": 10,
        "clarification": None,
        **raw
    }

    # 이하 기존 validation 코드 유지
    op = raw["operation"]
    ...
```


③ Few-shot example 수정
지금 EXAMPLES에서도 모든 필드에 null을 채워 모델에 전달하고 있어. 이것도 함께 바꿔야 해.
```
def example(op: str, seq: list[str], **kwargs) -> dict:
    return {
        "operation": op,
        "sequence": seq,
        **kwargs
    }
```


④ SYSTEM_PROMPT 수정
기존의 모든 필드를 출력하라는 규칙을 제거하고 다음으로 교체해.
- operation과 sequence는 반드시 출력한다.
- 사용자가 명시한 필터만 출력한다.
- 언급하지 않은 필드는 출력하지 않는다.
- null, None 및 이를 나타내는 문자열을 생성하지 않는다.
- limit은 사용자가 개수를 지정했을 때 또는
  하나의 최빈값을 요청했을 때만 출력한다.
- clarification은 operation이 clarify일 때만 출력한다.


clarify에 관한 기존 설명에서도 나머지 필터를 null로 출력하라는 부분을 제거해야 해.
