"""
FastAPI app.

    uvicorn api.app:app                         # live Hyperliquid feed, every coin in ANALYTIX_COINS
    ANALYTIX_MODE=replay uvicorn api.app:app    # replay data/sampleSession.jsonl

If frontend/dist exists (npm run build), the dashboard is served at /, the edge terminal at /terminal and the Analyzer
at /analyzer.
"""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from api.naija import router as naija_router
from api.public import CacheHeaders, PublicGate
from api.routes import router as rest_router
from api.runtime import Runtime
from api.stream import router as ws_router
from config import ALERTS_FILE, FRONTEND_DIST, MODE, REPLAY_FILE, REPLAY_LOOP, REPLAY_SPEED

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def create_app(mode: str = MODE, replay_file: Path = REPLAY_FILE, speed: float = REPLAY_SPEED,
               loop: bool = REPLAY_LOOP, serve_frontend: bool = True, alerts_file: Path = ALERTS_FILE) -> FastAPI:
    runtime = Runtime(mode, replay_file=replay_file, speed=speed, loop=loop, alerts_file=alerts_file)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await runtime.start()
        yield
        await runtime.stop()

    app = FastAPI(title="Analytix", description="Why did this price move?", lifespan=lifespan)
    app.state.runtime = runtime
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"], allow_headers=["*"])
    app.add_middleware(GZipMiddleware, minimum_size=1024)         # JSON replies shrink ~8x: a slow tunnel matters
    app.add_middleware(CacheHeaders)                              # built files kept a year; pages always checked
    app.add_middleware(PublicGate)                                # outermost: the public link sees the bets page only
    app.include_router(rest_router)
    app.include_router(ws_router)
    app.include_router(naija_router)
    if serve_frontend and FRONTEND_DIST.exists():
        @app.get("/terminal", include_in_schema=False)
        async def terminal():
            """The edge terminal: the same build, which picks the page from the address."""
            return FileResponse(FRONTEND_DIST / "index.html")

        @app.get("/bets", include_in_schema=False)
        async def bets_page():
            """The bets suite: the same build."""
            return FileResponse(FRONTEND_DIST / "index.html")

        @app.get("/nba", include_in_schema=False)
        async def nba_page():
            """The NBA bets page: the same build."""
            return FileResponse(FRONTEND_DIST / "index.html")

        @app.get("/analyzer", include_in_schema=False)
        async def analyzer_page():
            """The Analyzer: the same build again."""
            return FileResponse(FRONTEND_DIST / "index.html")

        @app.get("/sentiment", include_in_schema=False)
        async def sentiment_page():
            """Sentiment Check: the same build."""
            return FileResponse(FRONTEND_DIST / "index.html")

        @app.get("/naija", include_in_schema=False)
        async def naija_page():
            """Naija, where Nigeria's money moves: the same build."""
            return FileResponse(FRONTEND_DIST / "index.html")

        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
    return app


app = create_app()
