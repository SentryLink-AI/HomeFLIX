"""Run the server: ``python -m homeflix [--config config.yaml]``."""
from __future__ import annotations

import argparse

import uvicorn

from .config import load_config
from .main import create_app, setup_logging


def main() -> None:
    parser = argparse.ArgumentParser(description="HomeFlix media server")
    parser.add_argument("--config", default=None, help="path to config.yaml (default: ./config.yaml or $HOMEFLIX_CONFIG)")
    args = parser.parse_args()
    setup_logging()
    cfg = load_config(args.config)
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port, log_level="info", access_log=False)


if __name__ == "__main__":
    main()
