"""FastAPI application factory and lifecycle (DB init, scans, mDNS)."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import __version__, db
from .config import Config, load_config
from .mdns import Advertiser
from .routers import admin, library, media, playback, progress
from .scanner import Scanner

log = logging.getLogger("homeflix")


def setup_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx logs full request URLs at INFO; keep credentials out of logs.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


async def _periodic_scans(scanner: Scanner, minutes: int) -> None:
    while True:
        await asyncio.sleep(minutes * 60)
        scanner.start()


def create_app(cfg: Config | None = None, *, background: bool = True) -> FastAPI:
    """Build the app. ``background=False`` disables startup scan, periodic scans and mDNS (tests)."""
    cfg = cfg or load_config()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.init_db(cfg.db_path)
        for d in (cfg.image_dir, cfg.subtitle_cache_dir, cfg.transcode_dir):
            d.mkdir(parents=True, exist_ok=True)
        scanner = Scanner(cfg)
        app.state.cfg, app.state.scanner = cfg, scanner
        tasks: list[asyncio.Task] = []
        adv: Advertiser | None = None
        if background:
            if cfg.scan.on_startup:
                scanner.start()
            if cfg.scan.interval_minutes > 0:
                tasks.append(asyncio.create_task(_periodic_scans(scanner, cfg.scan.interval_minutes)))
            if cfg.mdns:
                try:
                    adv = Advertiser(cfg.server_name, cfg.port)
                    await asyncio.to_thread(adv.start)
                except Exception as e:  # mDNS is a convenience; never block startup
                    log.warning("mDNS advertising failed: %s", e)
                    adv = None
        log.info("HomeFlix %s ready on port %d; media roots: %s", __version__, cfg.port,
                 [str(r.path) for r in cfg.media_roots])
        try:
            yield
        finally:
            for t in tasks:
                t.cancel()
            if adv:
                await asyncio.to_thread(adv.stop)

    app = FastAPI(title="HomeFlix", version=__version__, lifespan=lifespan)
    for r in (library.router, playback.router, media.router, progress.router, admin.router):
        app.include_router(r)
    return app
