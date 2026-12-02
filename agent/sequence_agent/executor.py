"""PostgreSQL adapter: read-only SELECT, scoped by trusted application code."""
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo
from sqlalchemy import select, func, or_, cast, Time
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement
from .dsl import QueryDSL, SearchFilter

KST = ZoneInfo('Asia/Seoul')

@dataclass(frozen=True)
class PostColumns:
    name: Any
    timestamp: Any
    data: Any
    timestamp_mode: Literal['timestamptz','local_naive','utc_naive'] = 'timestamptz'

    def __post_init__(self):
        if self.timestamp_mode not in ('timestamptz','local_naive','utc_naive'):
            raise ValueError('Unsupported timestamp mode')

@dataclass(frozen=True)
class Limits:
    max_documents: int = 100_000
    max_tokens: int = 5_000_000
    def __post_init__(self):
        if self.max_documents < 1 or self.max_tokens < 1:
            raise ValueError('Limits must be positive')

class AnalysisLimitError(RuntimeError):
    pass


def match_pattern(data: Sequence[str], pattern: Sequence[str | None]) -> Iterator[str]:
    if len(pattern) < 2 or pattern.count(None) != 1:
        raise ValueError('Invalid pattern')
    wildcard = pattern.index(None)
    known = [(i, v) for i,v in enumerate(pattern) if v is not None]
    for offset in range(len(data)-len(pattern)+1):
        if all(data[offset+i] == v for i,v in known):
            yield data[offset+wildcard]

class FrequencyCounter:
    def __init__(self, query: QueryDSL, limits: Limits):
        if query.status != 'ok':
            raise ValueError('Non-executable query')
        self.query, self.limits = query, limits
        self.documents = self.tokens = 0
        self.counts: Counter[str] = Counter()

    def add(self, data: list[str]):
        if not isinstance(data, list) or any(not isinstance(v,str) for v in data):
            raise ValueError('Post.data must be a non-null list[str]')
        self.documents += 1
        self.tokens += len(data)
        if self.documents > self.limits.max_documents or self.tokens > self.limits.max_tokens:
            raise AnalysisLimitError('Analysis scope too large; narrow filters')
        self.counts.update(match_pattern(data, self.query.pattern.tokens))

    def result(self) -> dict:
        total = sum(self.counts.values())
        top = sorted(self.counts.items(), key=lambda p:(-p[1],p[0]))[:self.query.aggregation.limit]
        return dict(document_count=self.documents, token_count=self.tokens, total_matches=total, unique_values=len(self.counts), items=[dict(value=v,count=n,ratio=n/total) for v,n in top])


def aggregate_frequency(documents: Iterable[list[str]], query: QueryDSL, limits: Limits = Limits()) -> dict:
    counter = FrequencyCounter(query, limits)
    for data in documents:
        counter.add(data)
    return counter.result()


def _bound(value: str, columns: PostColumns, *, next_day=False) -> datetime:
    day = date.fromisoformat(value) + timedelta(days=int(next_day))
    dt = datetime.combine(day,time.min,tzinfo=KST)
    if columns.timestamp_mode == 'local_naive':
        return dt.replace(tzinfo=None)
    if columns.timestamp_mode == 'utc_naive':
        return dt.astimezone(ZoneInfo('UTC')).replace(tzinfo=None)
    return dt


def build_search_query(columns: PostColumns, filters: SearchFilter, *, access_scope: ColumnElement[bool]):
    """access_scope must come from authenticated server code, not DSL/user input."""
    if access_scope is None:
        raise ValueError('Trusted access scope required')
    stmt = select(columns.data).where(access_scope)
    if filters.date_start is not None:
        stmt = stmt.where(columns.timestamp >= _bound(filters.date_start,columns))
    if filters.date_end is not None:
        stmt = stmt.where(columns.timestamp < _bound(filters.date_end,columns,next_day=True))
    if filters.name_contains:
        stmt = stmt.where(or_(*(columns.name.contains(v,autoescape=True) for v in filters.name_contains)))
    # Deliberately independent of date filters: date=null + time!=null works.
    if filters.time_start is not None and filters.time_end is not None:
        ts = columns.timestamp
        if columns.timestamp_mode == 'timestamptz':
            ts = func.timezone('Asia/Seoul', ts)
        elif columns.timestamp_mode == 'utc_naive':
            ts = func.timezone('Asia/Seoul',func.timezone('UTC',ts))
        clock = cast(ts,Time)
        start,end = time.fromisoformat(filters.time_start),time.fromisoformat(filters.time_end)
        clause = (clock >= start) & (clock < end) if start < end else or_(clock >= start,clock < end)
        stmt = stmt.where(clause)
    return stmt


async def execute_query(session: AsyncSession, columns: PostColumns, query: QueryDSL, *, access_scope: ColumnElement[bool], limits: Limits = Limits()) -> dict:
    counter = FrequencyCounter(query,limits)
    # One extra row detects overflow; never return truncated counts as exact.
    stmt = build_search_query(columns,query.filter,access_scope=access_scope).limit(limits.max_documents+1).execution_options(yield_per=500)
    result = await session.stream_scalars(stmt)
    try:
        async for data in result:
            counter.add(data)
    finally:
        await result.close()
    return counter.result()
