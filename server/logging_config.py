import logging
try:
    import structlog
except ModuleNotFoundError:  # lets tests run before dependencies are installed
    structlog = None
from server.privacy.log_filter import install_log_redaction
from server.privacy.sanitizer import redact_mapping


def configure_logging():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    install_log_redaction()
    if structlog is None:
        return
    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.add_log_level,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
    )


def safe_log(logger, event: str, **kwargs):
    logger.info(event, **redact_mapping(kwargs, enabled=False))
