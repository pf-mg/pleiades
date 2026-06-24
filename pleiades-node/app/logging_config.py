import logging
try:
    import structlog
except ModuleNotFoundError:
    structlog = None


def configure_logging():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if structlog is None:
        return
    structlog.configure(processors=[structlog.processors.TimeStamper(fmt="iso", utc=True), structlog.processors.add_log_level, structlog.processors.JSONRenderer()])
