from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import time
from src.api.routes import router
from src.db.indexes import create_indexes
from src.db.mongo import connect_mongo, close_mongo


@asynccontextmanager
async def lifespan(app: FastAPI):
    """앱 수명 주기: MongoDB 연결/해제 (Task 7 리소스 관리)."""
    await connect_mongo()
    await create_indexes()
    yield
    await close_mongo()


app = FastAPI(title="Support Ticket Analysis System", lifespan=lifespan)


@app.middleware("http")
async def timeout_middleware(request: Request, call_next):
    if request.url.path.endswith("/stats"):
        start_time = time.time()
        response = await call_next(request)
        process_time = time.time() - start_time
        if process_time > 2.0:
            return JSONResponse(
                status_code=504,
                content={"detail": "Performance Limit Exceeded: Aggregation took too long (> 2s)"}
            )
        return response
    return await call_next(request)


app.include_router(router)
