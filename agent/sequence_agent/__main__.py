import argparse
import asyncio
import json
import httpx
from .dsl import grammar_schema
from .parser import QueryParser

async def main():
    ap = argparse.ArgumentParser(description='Test the DSL parser without connecting to the database.')
    ap.add_argument('question', nargs='?')
    ap.add_argument('--url', default='http://127.0.0.1:8080')
    ap.add_argument('--schema', action='store_true')
    args = ap.parse_args()
    if args.schema:
        print(json.dumps(grammar_schema(),ensure_ascii=False,indent=2))
        return
    if not args.question:
        ap.error('question or --schema required')
    async with httpx.AsyncClient() as client:
        query = await QueryParser(client,base_url=args.url).parse(args.question)
        print(query.model_dump_json(indent=2))

if __name__ == '__main__':
    asyncio.run(main())
