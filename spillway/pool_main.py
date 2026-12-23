"""Run only the elastic worker pool (no API), e.g. on a worker EC2 instance.

    python -m spillway.pool_main
"""
import logging
import signal
import threading
import time

from .backends import make_backends
from .config import Settings
from .runner import ElasticPool


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    settings = Settings()
    queue, store = make_backends(settings)
    pool = ElasticPool(queue, store, settings, on_event=lambda k, j, t: logging.info("%s %s %s", k, j or "-", t))
    pool.start()
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *a: stop.set())
    signal.signal(signal.SIGINT, lambda *a: stop.set())
    while not stop.wait(30):
        logging.info("pool %s", pool.status())
    pool.shutdown()
    time.sleep(2)


if __name__ == "__main__":
    main()
