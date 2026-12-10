"""InfraPilot HTTP server entry point."""

import argparse
import logging
import os
import signal
import threading

from .db import Database
from .http import Server
from .operations import process_jobs
from .provider import configured_provider


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))
    args = parser.parse_args()
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
    db = Database()
    db.migrate()
    provider = configured_provider()
    stop = threading.Event()
    with Server((args.host, args.port), db) as server:
        worker = threading.Thread(target=process_jobs, args=(db, stop, provider), name="investigator", daemon=True)
        worker.start()

        def terminate(*_):
            stop.set()
            threading.Thread(target=server.shutdown, daemon=True).start()

        signal.signal(signal.SIGINT, terminate)
        signal.signal(signal.SIGTERM, terminate)
        logging.info("server_ready host=%s port=%d database=%s", args.host, server.server_port,
                     "postgres" if db.postgres else "sqlite")
        try:
            server.serve_forever(poll_interval=.2)
        finally:
            stop.set()
            worker.join(timeout=9)


if __name__ == "__main__":
    main()
