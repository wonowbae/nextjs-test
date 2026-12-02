from datetime import datetime, date
from zoneinfo import ZoneInfo
import httpx
from pydantic import ValidationError
from .dsl import QueryDSL, grammar_schema
from .prompt import build_prompt

class ParseError(RuntimeError):
    pass

class QueryParser:
    def __init__(self, client: httpx.AsyncClient, *, base_url='http://127.0.0.1:8080', model=None, timeout=60.0, api_key=None):
        self.client = client
        self.url = base_url.rstrip('/') + '/v1/chat/completions'
        self.model = model
        self.timeout = timeout
        self.headers = {'Authorization': f'Bearer {api_key}'} if api_key else {}
        self.schema = grammar_schema()

    async def parse(self, question: str, *, today: date | None = None) -> QueryDSL:
        if not question.strip() or len(question) > 2000:
            raise ParseError('Question must contain 1–2000 characters')
        today = today or datetime.now(ZoneInfo('Asia/Seoul')).date()
        payload = dict(messages=[{'role':'user','content':build_prompt(question,today)}], temperature=0, max_tokens=768, stream=False, response_format={'type':'json_object','schema':self.schema})
        if self.model:
            payload['model'] = self.model
        try:
            response = await self.client.post(self.url, json=payload, headers=self.headers, timeout=self.timeout)
            response.raise_for_status()
            choice = response.json()['choices'][0]
            if choice.get('finish_reason') != 'stop':
                raise ParseError('LLM did not finish DSL generation')
            return QueryDSL.model_validate_json(choice['message']['content'])
        except (httpx.HTTPError, ValidationError, ValueError, KeyError, IndexError, TypeError) as exc:
            raise ParseError('LLM request or DSL validation failed') from exc
