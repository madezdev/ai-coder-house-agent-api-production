import os
from uuid import uuid4

import pytest
from langgraph.checkpoint.redis.aio import AsyncRedisSaver
from redis.asyncio import Redis

from app.config import Settings
from app.graph import build_graph
from app.models import TaskCreate
from app.repository import RedisJobRepository


async def synthesize(state: dict) -> str:
    return f"Winner: {state['analysis']['winner']}"


@pytest.mark.anyio
async def test_redis_job_state_and_langgraph_checkpoint() -> None:
    redis_url = os.getenv("TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("TEST_REDIS_URL is not configured")

    client = Redis.from_url(redis_url, decode_responses=True)
    await client.flushdb()
    repository = RedisJobRepository(client, ttl_seconds=300)
    job_id = str(uuid4())
    request = TaskCreate(task="Compará Argentina y Chile para energía renovable.")
    await repository.create(job_id, request)

    async with AsyncRedisSaver.from_conn_string(redis_url) as checkpointer:
        await checkpointer.asetup()
        graph = build_graph(
            checkpointer,
            Settings(tracing_enabled=False),
            synthesizer=synthesize,
        )
        result = await graph.ainvoke(
            {
                "task": request.task,
                "force_approval": False,
                "messages": [],
                "contributions": [],
                "routing_history": [],
            },
            config={"configurable": {"thread_id": job_id}},
        )
        checkpoint = await checkpointer.aget_tuple({"configurable": {"thread_id": job_id}})

    stored = await repository.get(job_id)
    await client.aclose()

    assert stored is not None
    assert result["final_answer"] == "Winner: Chile"
    assert checkpoint is not None
