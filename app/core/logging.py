"""Structured logging configuration for EvalForge Orchestrator."""

import logging
import sys


def setup_logging(log_level: str = "INFO") -> logging.Logger:
    """Configure structured logger for orchestrator."""
    level = getattr(logging, log_level.upper(), logging.INFO)
    logger = logging.getLogger("evalforge-orchestrator")
    logger.setLevel(level)

    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setLevel(level)
        formatter = logging.Formatter(
            fmt="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%SZ",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)

    return logger


logger = setup_logging()

