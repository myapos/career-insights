"""Stream provisional updates from an existing synchronous operation."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse

logger = logging.getLogger(__name__)
Publish = Callable[[str], None]


def response_stream(
    operation: Callable[[Publish], dict[str, object]],
) -> StreamingResponse:
    async def frames() -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, object]] = asyncio.Queue()
        active = True

        def enqueue(kind: str, data: object) -> None:
            if active:
                queue.put_nowait((kind, data))

        def publish(kind: str, data: object) -> None:
            if active:
                loop.call_soon_threadsafe(enqueue, kind, data)

        def perform() -> None:
            try:
                result = jsonable_encoder(
                    operation(lambda text: publish("delta", text))
                )
                publish("complete", result)
            except HTTPException as error:
                publish(
                    "error",
                    {"status": error.status_code, "message": error.detail},
                )
            except Exception:
                logger.error("assistant_response_stream_failed")
                publish(
                    "error",
                    {
                        "status": 503,
                        "message": "The response could not be completed. "
                        "Please try again.",
                    },
                )

        task = asyncio.create_task(asyncio.to_thread(perform))

        def worker_done(completed: asyncio.Task[None]) -> None:
            if not completed.cancelled() and completed.exception():
                logger.error("assistant_response_stream_worker_failed")
                enqueue(
                    "error",
                    {"status": 503, "message": "The response stream failed."},
                )

        task.add_done_callback(worker_done)
        try:
            while True:
                try:
                    kind, data = await asyncio.wait_for(queue.get(), 15)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield f"event: {kind}\ndata: {json.dumps(data)}\n\n"
                if kind in ("complete", "error"):
                    break
        finally:
            # Let the approved operation finish to preserve idempotency.
            active = False

    return StreamingResponse(
        frames(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
