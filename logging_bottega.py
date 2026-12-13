#!/usr/bin/env python3
"""Logging applicativo: coda in memoria, scrittura su stdout in un thread proprio."""

import atexit
import json
import logging
import logging.handlers
import os
from queue import SimpleQueue
import re
import sys
import time
from typing import Any

_FORMATI_VALIDI = frozenset({"text", "json"})

_PATTERN_SEGRETI_REDAZIONE = (
    (re.compile(r"(?i)([?&]key=)[^&\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(Bearer\s+)\S+"), r"\1[REDACTED]"),
    (re.compile(r"AQ\.[A-Za-z0-9_\-.]+"), "[REDACTED]"),
    (re.compile(r"AIzaSy[A-Za-z0-9_\-]+"), "[REDACTED]"),
    (re.compile(r"gsk_[A-Za-z0-9_\-]+"), "[REDACTED]"),
    (re.compile(r"sk-[A-Za-z0-9_\-]+"), "[REDACTED]"),
)


def redigi_segreti_testo(testo: str) -> str:
    """Redacts API keys, bearer tokens and query-string secrets from logs and UI error messages."""
    if not testo:
        return ""
    pulito = str(testo)
    for pattern, sostituto in _PATTERN_SEGRETI_REDAZIONE:
        pulito = pattern.sub(sostituto, pulito)
    return pulito

_CAMPI_RECORD_STANDARD = frozenset(
    logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys()
) | {"message", "asctime", "code"}


class _FiltroCodiceDefault(logging.Filter):
    """Garantisce che ogni LogRecord esponga sempre l'attributo 'code'."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "code"):
            record.code = "-"
        return True


def resolver_log_format(valore: Any = None) -> str:
    """Normalizza e mette in whitelist il formato di log ('text' o 'json') senza sollevare mai."""
    try:
        grezzo = valore
        if grezzo is None:
            grezzo = os.getenv("BOTTEGA_LOG_FORMAT") or "text"
        normalizzato = str(grezzo).strip().lower()
        if normalizzato in _FORMATI_VALIDI:
            return normalizzato
    except (TypeError, ValueError, AttributeError, OSError):
        return "text"
    return "text"


class FormatterJSON(logging.Formatter):
    """Emette un oggetto JSON per riga con 7 chiavi fisse in UTC e promuove gli extra a primo livello."""

    def format(self, record: logging.LogRecord) -> str:
        self.converter = time.gmtime
        base: dict[str, Any] = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%SZ"),
            "level": record.levelname,
            "code": getattr(record, "code", "-"),
            "logger": record.name,
            "process": record.process,
            "thread": record.thread,
            "msg": redigi_segreti_testo(record.getMessage()),
        }
        for chiave, valore in record.__dict__.items():
            if chiave not in _CAMPI_RECORD_STANDARD and not chiave.startswith("_"):
                valore_pulito = redigi_segreti_testo(valore) if isinstance(valore, str) else valore
                base.setdefault(chiave, valore_pulito)
        if record.exc_info:
            base["exc"] = redigi_segreti_testo(self.formatException(record.exc_info))
        elif record.exc_text:
            base["exc"] = redigi_segreti_testo(record.exc_text)
        return json.dumps(base, ensure_ascii=False, default=str)


class FormatterText(logging.Formatter):
    """Text log formatter that applies secret redaction to every rendered line."""

    def format(self, record: logging.LogRecord) -> str:
        return redigi_segreti_testo(super().format(record))


def _ferma_listener_sicuro(listener: logging.handlers.QueueListener | None) -> None:
    """Arresta il QueueListener in modo idempotente solo se il thread e' ancora attivo.
    Cattura e traccia eventuali errori di terminazione thread senza bloccare lo shutdown."""
    if listener is not None and getattr(listener, "_thread", None) is not None:
        try:
            listener.stop()
        except (OSError, RuntimeError, ValueError) as err_stop:
            sys.stderr.write(f"LOG_LISTENER_STOP_WARN: {err_stop}\n")


def configura_logger(nome: str = "bottega") -> logging.Logger:
    """Il logger applicativo non scrive: mette in coda."""
    logger = logging.getLogger(nome)
    if (
        len(logger.handlers) == 1
        and isinstance(logger.handlers[0], logging.handlers.QueueHandler)
    ):
        return logger

    listener_precedente = getattr(logger, "_queue_listener", None)
    _ferma_listener_sicuro(listener_precedente)

    logger.handlers.clear()
    logger.setLevel(logging.INFO)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.addFilter(_FiltroCodiceDefault())

    formato = resolver_log_format()
    if formato == "json":
        fmt_json = FormatterJSON()
        fmt_json.converter = time.gmtime
        stream_handler.setFormatter(fmt_json)
    else:
        fmt_text = FormatterText(
            "%(asctime)sZ [%(levelname)s] [%(code)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
        fmt_text.converter = time.gmtime
        stream_handler.setFormatter(fmt_text)

    coda: SimpleQueue[logging.LogRecord] = SimpleQueue()
    queue_handler = logging.handlers.QueueHandler(coda)
    queue_handler.addFilter(_FiltroCodiceDefault())

    listener = logging.handlers.QueueListener(
        coda, stream_handler, respect_handler_level=True
    )
    listener.start()
    atexit.register(_ferma_listener_sicuro, listener)
    setattr(logger, "_queue_listener", listener)

    logger.addHandler(queue_handler)
    logger.propagate = False
    return logger


setup_logging = configura_logger
log = configura_logger()


def log_exception(messaggio: str, code: str = "GEN_ERR_001", *args: Any) -> None:
    """Registra un errore redatto con stack trace completo e codice evento come secondo argomento posizionale."""
    args_redatti = tuple(redigi_segreti_testo(str(a)) for a in args)
    if args_redatti:
        try:
            testo_finale = redigi_segreti_testo(messaggio % args_redatti)
        except TypeError:
            coda_args = " | ".join(args_redatti)
            testo_finale = redigi_segreti_testo(f"{messaggio}: {coda_args}")
        log.error("%s", testo_finale, exc_info=True, extra={"code": code})
    else:
        log.error("%s", redigi_segreti_testo(str(messaggio)), exc_info=True, extra={"code": code})
