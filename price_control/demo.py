"""One-click setup for the deterministic synthetic dataset."""

from fastapi import APIRouter, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from scripts.generate_data import generate_sources

from . import service
from .inputs import InputError
from .schemas import BatchResult

router = APIRouter(tags=["Демо"])


@router.post("/api/v1/demo", response_model=BatchResult, status_code=201)
async def create_demo(request: Request, response: Response):
    """Create or replay the canonical synthetic upload for this timezone."""
    database = request.app.state.database
    timezone = request.app.state.timezone
    sources = await run_in_threadpool(generate_sources)
    key = await run_in_threadpool(service.fingerprint, sources, timezone, None, 120)

    async with database.sessions() as session:
        replay = await service.existing_batch(session, key)
        if replay is not None:
            response.status_code = 200
            response.headers["Location"] = f"/api/v1/batches/{replay.id}"
            return replay
        await session.rollback()
        try:
            dataset, result = await run_in_threadpool(
                service.calculate, sources, timezone, None, 120
            )
        except (InputError, ValueError, OverflowError) as error:
            raise HTTPException(422, str(error)) from error

        batch, created = await service.save_batch(
            session,
            key=key,
            dataset=dataset,
            result=result,
            timezone=timezone,
            print_delay_minutes=120,
        )
    if not created:
        response.status_code = 200
    response.headers["Location"] = f"/api/v1/batches/{batch.id}"
    return batch
