"""Validated, bounded intermediate representation for the analysis engine."""
from datetime import date, time
import re
from typing import Annotated, Literal, Self
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Text = Annotated[str, Field(min_length=1, max_length=128)]

class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

class SearchFilter(Model):
    date_start: str | None
    date_end: str | None
    time_start: str | None
    time_end: str | None
    name_contains: list[Text] = Field(max_length=16)

    @field_validator('date_start', 'date_end')
    @classmethod
    def check_date(cls, value):
        if value is not None:
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
                raise ValueError('Use YYYY-MM-DD')
            parsed = date.fromisoformat(value)
            if not 1900 <= parsed.year <= 9998:
                raise ValueError('Supported years: 1900–9998')
        return value

    @field_validator('time_start', 'time_end')
    @classmethod
    def check_time(cls, value):
        if value is not None:
            if not re.fullmatch(r'\d{2}:\d{2}:\d{2}', value):
                raise ValueError('Use HH:MM:SS')
            time.fromisoformat(value)
        return value

    @field_validator('name_contains')
    @classmethod
    def check_names(cls, names):
        if any(not v.strip() for v in names):
            raise ValueError('Blank name')
        return names

    @model_validator(mode='after')
    def check_range(self) -> Self:
        if self.date_start and self.date_end and self.date_start > self.date_end:
            raise ValueError('Reversed date range')
        if (self.time_start is None) != (self.time_end is None):
            raise ValueError('Time requires both bounds')
        if self.time_start is not None and self.time_start == self.time_end:
            raise ValueError('Equal time bounds are ambiguous')
        return self

class SequencePattern(Model):
    tokens: list[Text | None] = Field(max_length=32)

    @field_validator('tokens')
    @classmethod
    def check_tokens(cls, tokens):
        if any(v is not None and not v.strip() for v in tokens):
            raise ValueError('Blank pattern token')
        return tokens

class Aggregation(Model):
    type: Literal['frequency']
    limit: int = Field(ge=1, le=100)

class QueryDSL(Model):
    status: Literal['ok', 'unsupported', 'ambiguous']
    filter: SearchFilter
    pattern: SequencePattern
    aggregation: Aggregation

    @model_validator(mode='after')
    def check_query(self) -> Self:
        if self.status == 'ok':
            if len(self.pattern.tokens) < 2 or self.pattern.tokens.count(None) != 1:
                raise ValueError('Require exactly one wildcard and at least one known token')
        elif self.pattern.tokens or any(self.filter.model_dump().values()) or self.aggregation.limit != 10:
            raise ValueError('Non-ok query must have empty filters/pattern and default limit')
        return self


def make_query(tokens: list[str | None], *, status='ok', limit=10, **filters) -> QueryDSL:
    base = dict(date_start=None, date_end=None, time_start=None, time_end=None, name_contains=[])
    base.update(filters)
    return QueryDSL.model_validate(dict(status=status, filter=base, pattern={'tokens':tokens}, aggregation={'type':'frequency','limit':limit}))


def grammar_schema() -> dict:
    """Inline local refs, remove annotations; llama.cpp implements a JSON Schema subset.
    Semantic/date/size validation still happens in Pydantic, never trust grammar alone.
    """
    raw = QueryDSL.model_json_schema()
    defs = raw.get('$defs', {})
    def visit(node):
        if isinstance(node, list):
            return [visit(v) for v in node]
        if not isinstance(node, dict):
            return node
        if '$ref' in node:
            return visit(defs[node['$ref'].split('/')[-1]])
        return {k: visit(v) for k,v in node.items() if k not in ('$defs','title','description','format')}
    return visit(raw)
