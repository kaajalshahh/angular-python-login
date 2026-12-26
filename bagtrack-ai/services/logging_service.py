import logging
import re


class PrivateDataFilter(logging.Filter):
    """Redact passwords, tokens, and passport numbers from log records."""

    PATTERNS = [
        (re.compile(r'("password"\s*:\s*")[^"]*(")', re.IGNORECASE), r'\1***\2'),
        (re.compile(r'("passport_or_id"\s*:\s*")[^"]*(")', re.IGNORECASE), r'\1***\2'),
        (re.compile(r'(Bearer\s+)[A-Za-z0-9\-_.]+', re.IGNORECASE), r'\1***'),
        (re.compile(r'\bP\d{6,9}\b'), 'P***'),
    ]

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        for pattern, repl in self.PATTERNS:
            msg = pattern.sub(repl, msg)
        record.msg = msg
        record.args = ()
        return True


def configure_safe_logging() -> logging.Logger:
    logger = logging.getLogger("bagtrack")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        handler.addFilter(PrivateDataFilter())
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    return logger
