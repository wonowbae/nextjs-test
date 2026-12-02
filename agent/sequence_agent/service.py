from collections.abc import Awaitable, Callable
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement
from .executor import PostColumns, Limits, execute_query, AnalysisLimitError
from .parser import QueryParser, ParseError

Send = Callable[[dict], Awaitable[None]]

def format_answer(result: dict) -> str:
    if not result['items']:
        return f"{result['document_count']:,}개 문서를 분석했지만 일치하는 패턴이 없습니다."
    first = result['items'][0]
    return (f"{result['document_count']:,}개 문서에서 총 {result['total_matches']:,}회 매칭되었습니다. "
            f"최다 등장 값(동률일 경우 정렬 기준 첫 값)은 {first['value']}이며 "
            f"{first['count']:,}회({first['ratio']:.1%})입니다.")

async def run_agent(question: str, session: AsyncSession, parser: QueryParser, columns: PostColumns, *, access_scope: ColumnElement[bool], send: Send, limits: Limits = Limits()) -> dict:
    await send({'type':'status','message':'질문을 분석하고 있습니다.'})
    try:
        query = await parser.parse(question)
        await send({'type':'query','data':query.model_dump(mode='json')})
        if query.status != 'ok':
            message = '검색할 패턴을 구체적으로 알려주세요.' if query.status == 'ambiguous' else '현재 지원하지 않는 분석입니다.'
            response = {'type':'error','code':query.status,'message':message}
        else:
            await send({'type':'status','message':'문서를 검색하고 집계하고 있습니다.'})
            result = await execute_query(session,columns,query,access_scope=access_scope,limits=limits)
            response = {'type':'result','data':result,'answer':format_answer(result)}
    except ParseError:
        response = {'type':'error','code':'parse_error','message':'질문을 분석하지 못했습니다. 조건을 명확히 작성해 주세요.'}
    except AnalysisLimitError:
        response = {'type':'error','code':'scope_too_large','message':'분석 범위가 너무 큽니다. 검색 조건을 좁혀 주세요.'}
    await send(response)
    return response
