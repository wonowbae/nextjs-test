import asyncio
from datetime import date, datetime, time
import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import Table, Column, MetaData, String, DateTime, Integer
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import ARRAY
from sequence_agent.dsl import make_query, grammar_schema, QueryDSL
from sequence_agent.prompt import build_prompt, EXAMPLES
from sequence_agent.executor import PostColumns, build_search_query, aggregate_frequency, Limits, AnalysisLimitError
from sequence_agent.parser import QueryParser, ParseError

post = Table('post',MetaData(),Column('name',String),Column('timestamp',DateTime(timezone=True)),Column('data',ARRAY(String)),Column('owner',Integer))
cols = PostColumns(post.c.name,post.c.timestamp,post.c.data)
def compile_query(q, columns=cols):
    return build_search_query(columns,q.filter,access_scope=post.c.owner==7).compile(dialect=postgresql.dialect())

def test_time_only():
    q = make_query(['A',None,'C'],time_start='08:00:00',time_end='10:00:00')
    c = compile_query(q)
    assert q.filter.date_start is q.filter.date_end is None
    assert 'CAST(timezone(' in str(c) and 'post.owner' in str(c)
    assert not any(isinstance(v,datetime) for v in c.params.values())
    assert time(8) in c.params.values() and time(10) in c.params.values()

def test_date_only():
    c = compile_query(make_query(['A',None],date_start='2026-01-13',date_end='2026-01-13'))
    assert 'CAST' not in str(c)
    values = [v for v in c.params.values() if isinstance(v,datetime)]
    assert [v.day for v in values] == [13,14]
    assert all(v.utcoffset().total_seconds()==32400 for v in values)

def test_combined_and_escaped_name():
    c = compile_query(make_query(['A',None],date_start='2026-01-01',time_start='23:00:00',time_end='02:00:00',name_contains=['해군%_','공군']))
    assert ' OR ' in str(c) and 'ESCAPE' in str(c)
    assert '해군/%/_' in c.params.values()
    assert any(isinstance(v,datetime) for v in c.params.values())

def test_naive_utc():
    c = compile_query(make_query(['A',None],date_start='2026-01-01',time_start='08:00:00',time_end='10:00:00'),PostColumns(post.c.name,post.c.timestamp,post.c.data,'utc_naive'))
    assert 'timezone' in str(c)
    assert datetime(2025,12,31,15) in c.params.values()

def test_no_filters():
    c=compile_query(make_query(['A',None]))
    assert 'post.owner' in str(c) and 'post.timestamp' not in str(c) and 'post.name' not in str(c)

def test_pattern_counts():
    q=make_query(['A',None,'C'],limit=1)
    result=aggregate_frequency([['A','B','C','A','B','C','A','D','C'],['A'],['B','C']],q)
    assert result['total_matches']==3 and result['document_count']==3
    assert result['items']==[{'value':'B','count':2,'ratio':2/3}]

def test_after_before_overlap_and_empty():
    assert aggregate_frequency([['A','B','C','D']],make_query(['A','B','C',None]))['items'][0]['value']=='D'
    assert aggregate_frequency([['B','A']],make_query([None,'A']))['items'][0]['value']=='B'
    assert aggregate_frequency([['A','A','A']],make_query(['A',None]))['total_matches']==2
    assert aggregate_frequency([],make_query(['A',None]))['items']==[]

@pytest.mark.parametrize('tokens,filters', [(['A','C'],{}),([None],{}),(['A',None,None],{}),(['A',None],{'date_start':'2026-02-30'}),(['A',None],{'time_start':'08:00:00'}),(['A',None],{'time_start':'24:00:00','time_end':'01:00:00'}),(['A',None],{'date_start':'2026-02-01','date_end':'2026-01-01'})])
def test_invalid(tokens,filters):
    with pytest.raises(ValidationError): make_query(tokens,**filters)

def test_limits():
    with pytest.raises(AnalysisLimitError): aggregate_frequency([['A','B'],['A','B']],make_query(['A',None]),Limits(max_documents=1))
    with pytest.raises(AnalysisLimitError): aggregate_frequency([['A','B']],make_query(['A',None]),Limits(max_tokens=1))

def test_prompt_schema():
    p=build_prompt('오전 8시 A 뒤',date(2026,12,2))
    assert '2026-12-02' in p and 'Missing dates MUST both be null' in p
    assert any(q.filter.date_start is None and q.filter.time_start is not None for _,q in EXAMPLES)
    assert '$defs' not in grammar_schema()
    assert QueryDSL.model_validate_json(EXAMPLES[1][1].model_dump_json())==EXAMPLES[1][1]

def test_parser_mock():
    async def run():
        def handler(req):
            import json
            body=json.loads(req.content)
            assert body['response_format']['type']=='json_object' and body['stream'] is False
            q=make_query(['A',None],time_start='08:00:00',time_end='10:00:00')
            return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':q.model_dump_json()}}]})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            q=await QueryParser(c).parse('오전 8~10시 A 뒤')
            assert q.filter.date_start is None and q.filter.time_start=='08:00:00'
    asyncio.run(run())

def test_parser_rejects_truncated():
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req:httpx.Response(200,json={'choices':[{'finish_reason':'length','message':{'content':'{}'}}]}))) as c:
            with pytest.raises(ParseError): await QueryParser(c).parse('A 뒤')
    asyncio.run(run())
