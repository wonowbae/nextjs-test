"""Copy/adapt these functions in your existing FastAPI app.
No assumption about your auth, websocket, or session dependencies.
"""
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement
import httpx
from sequence_agent import PostColumns, QueryParser, run_agent, Limits

async def handle_analysis(question: str, session: AsyncSession, post_model, access_scope: ColumnElement[bool], websocket_send, client: httpx.AsyncClient):
    # Example: post_model = Post; access_scope = Post.owner_id == authenticated_user.id
    # Use YOUR authorization predicates, never the LLM's/user's predicate.
    columns = PostColumns(name=post_model.name,timestamp=post_model.timestamp,data=post_model.data,timestamp_mode='timestamptz')
    parser = QueryParser(client,base_url='http://127.0.0.1:8080')
    return await run_agent(question,session,parser,columns,access_scope=access_scope,send=websocket_send,limits=Limits())
