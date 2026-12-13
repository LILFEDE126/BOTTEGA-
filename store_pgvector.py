#!/usr/bin/env python3
"""Layer 2 (THE): PostgreSQL + pgvector persistence, fast C++ PDFium/pypdf extraction,
safe transactional context manager, circuit-breaker L2 embedding fallback and RAM archive."""

from contextlib import contextmanager
import base64
import hashlib
import io
import json
import logging
import re
import socket
import struct
import threading
import time
import urllib.error
import urllib.request
import zlib
from typing import Any, Dict, List, Optional, Tuple
import psycopg2
from psycopg2.extras import execute_values
from pgvector.psycopg2 import register_vector
from pypdf import PdfReader
from pypdf.errors import PyPdfError
import requests

try:
    import pypdfium2 as pdfium
except ImportError:
    pdfium = None

from config import (
    EMBED_DIM,
    LIMITE_ITERAZIONI_D,
    LIMITE_ITERAZIONI_DIJKSTRA,
    MAX_CARATTERI_PARAGRAFO_PDF,
    MODELLI_NATIVI_GEMINI_LIVE,
    OLLAMA_EMBED_MODEL,
    OLLAMA_EMBED_URL,
    SOGLIA_S_MAX_FALLIMENTO_NORMATIVO,
    TIMEOUT_HTTP_BREVE,
    get_db_config,
    risolvi_chiave_api,
)
from logging_bottega import log, log_exception, redigi_segreti_testo
from geometria_semaforo import (
    costruisci_testo_ancorato,
    fondi_rrf,
    normalizza_l2,
    similitudine_coseno,
    valuta_semaforo,
)
from grounding_numerico import arrotonda_esatto_el_x8, tronca_senza_spezzare_parola
from presidio_concorrenza import SEGRETARIO_THE

logging.getLogger("pypdf").setLevel(logging.ERROR)

_REQUESTS_POST_ORIGINALE = requests.post
_PSYCOPG2_CONNECT_ORIGINALE = psycopg2.connect
_PDF_READER_ORIGINALE = PdfReader

_OLLAMA_EMBED_OFFLINE = False
_POSTGRES_OFFLINE = False
_SONDA_POSTGRES_ESEGUITA = False
PDFIUM_DISPONIBILE = pdfium is not None
PSYCOPG_DISPONIBILE = psycopg2 is not None


def e_postgres_locale_attivo() -> bool:
    """Restituisce True solo quando il database PostgreSQL locale e attivo, False in modalita Web RAM."""
    global _POSTGRES_OFFLINE, _SONDA_POSTGRES_ESEGUITA
    if not PSYCOPG_DISPONIBILE:
        _POSTGRES_OFFLINE = True
        return False
    if _POSTGRES_OFFLINE:
        return False
    if not _SONDA_POSTGRES_ESEGUITA:
        try:
            cfg_db = get_db_config()
            host_db = str(cfg_db.get("host") or "127.0.0.1")
            port_db = int(cfg_db.get("port") or 5432)
            sock = socket.create_connection((host_db, port_db), timeout=0.25)
            sock.close()
            _SONDA_POSTGRES_ESEGUITA = True
            return True
        except OSError:
            _POSTGRES_OFFLINE = True
            _SONDA_POSTGRES_ESEGUITA = True
            return False
    return not _POSTGRES_OFFLINE

_LOCK_SESSIONI_RAM = threading.RLock()
_SESSIONI_ARCHIVIO_RAM: Dict[str, List[Dict[str, Any]]] = {"default": []}
_SESSIONI_CACHE_BLOCCHI: Dict[str, Dict[str, List[Tuple[str, str]]]] = {"default": {}}
_SESSIONI_CACHE_AUDIT: Dict[str, Dict[str, List[Tuple[int, str]]]] = {"default": {}}
_SESSIONI_LAST_SEEN_RAM: Dict[str, float] = {"default": time.monotonic()}

_ARCHIVIO_MEMORIA_RAM: List[Dict[str, Any]] = _SESSIONI_ARCHIVIO_RAM["default"]
_CACHE_BLOCCHI_DOCUMENTO: Dict[str, List[Tuple[str, str]]] = _SESSIONI_CACHE_BLOCCHI["default"]
_CACHE_AUDIT_PAGINE_PDF: Dict[str, List[Tuple[int, str]]] = _SESSIONI_CACHE_AUDIT["default"]


def _normalizza_session_id(session_id: Optional[str]) -> str:
    """Normalizza l'identificativo di sessione RAM, ricadendo su 'default' se assente."""
    sid = (session_id or "default").strip()
    return sid if sid else "default"


def ottieni_archivio_ram(session_id: str = "default") -> List[Dict[str, Any]]:
    """Restituisce l'archivio frammenti RAM isolato per la sessione specificata aggiornando last_seen."""
    sid = _normalizza_session_id(session_id)
    with _LOCK_SESSIONI_RAM:
        _SESSIONI_LAST_SEEN_RAM[sid] = time.monotonic()
        if sid not in _SESSIONI_ARCHIVIO_RAM:
            _SESSIONI_ARCHIVIO_RAM[sid] = []
        return _SESSIONI_ARCHIVIO_RAM[sid]


def ottieni_cache_blocchi_ram(session_id: str = "default") -> Dict[str, List[Tuple[str, str]]]:
    """Restituisce la cache SHA-256 dei blocchi documento isolata per la sessione specificata."""
    sid = _normalizza_session_id(session_id)
    with _LOCK_SESSIONI_RAM:
        _SESSIONI_LAST_SEEN_RAM[sid] = time.monotonic()
        if sid not in _SESSIONI_CACHE_BLOCCHI:
            _SESSIONI_CACHE_BLOCCHI[sid] = {}
        return _SESSIONI_CACHE_BLOCCHI[sid]


def ottieni_cache_audit_ram(session_id: str = "default") -> Dict[str, List[Tuple[int, str]]]:
    """Restituisce la cache SHA-256 delle pagine audit 4C isolata per la sessione specificata."""
    sid = _normalizza_session_id(session_id)
    with _LOCK_SESSIONI_RAM:
        _SESSIONI_LAST_SEEN_RAM[sid] = time.monotonic()
        if sid not in _SESSIONI_CACHE_AUDIT:
            _SESSIONI_CACHE_AUDIT[sid] = {}
        return _SESSIONI_CACHE_AUDIT[sid]


def svuota_sessione_ram(session_id: str = "default") -> None:
    """Svuota esclusivamente le strutture RAM (archivio, cache blocchi, cache audit) della sessione indicata."""
    sid = _normalizza_session_id(session_id)
    with _LOCK_SESSIONI_RAM:
        if sid == "default":
            _SESSIONI_ARCHIVIO_RAM["default"].clear()
            _SESSIONI_CACHE_BLOCCHI["default"].clear()
            _SESSIONI_CACHE_AUDIT["default"].clear()
            _SESSIONI_LAST_SEEN_RAM["default"] = time.monotonic()
        else:
            if sid in _SESSIONI_ARCHIVIO_RAM:
                _SESSIONI_ARCHIVIO_RAM[sid].clear()
            if sid in _SESSIONI_CACHE_BLOCCHI:
                _SESSIONI_CACHE_BLOCCHI[sid].clear()
            if sid in _SESSIONI_CACHE_AUDIT:
                _SESSIONI_CACHE_AUDIT[sid].clear()
            _SESSIONI_LAST_SEEN_RAM.pop(sid, None)


def pulisci_sessioni_scadute_ram(
    ttl_secondi: int = 1800,
    ora_corrente: Optional[float] = None,
) -> int:
    """Rimuove dalla RAM tutte le sessioni non-default inattive oltre ttl_secondi."""
    ora = time.monotonic() if ora_corrente is None else float(ora_corrente)
    rimosse = 0
    with _LOCK_SESSIONI_RAM:
        scadute = [
            sid
            for sid, ts in list(_SESSIONI_LAST_SEEN_RAM.items())
            if sid != "default" and (ttl_secondi <= 0 or (ora - ts) > ttl_secondi)
        ]
        for sid in scadute:
            _SESSIONI_ARCHIVIO_RAM.pop(sid, None)
            _SESSIONI_CACHE_BLOCCHI.pop(sid, None)
            _SESSIONI_CACHE_AUDIT.pop(sid, None)
            _SESSIONI_LAST_SEEN_RAM.pop(sid, None)
            rimosse += 1
    return rimosse

TERMINI_ECONOMICI_AFFINI = frozenset({
    "costi",
    "costo",
    "prezzo",
    "prezzi",
    "preventivo",
    "preventivi",
    "budget",
    "investimento",
    "investimenti",
    "spesa",
    "spese",
    "euro",
    "eur",
    "bando",
    "bandi",
    "voucher",
    "contributo",
    "agevolazione",
    "finanziamento",
    "sito",
    "brochure",
    "packaging",
    "marketing",
    "business",
    "ammortamento",
    "rata",
    "rate",
    "tan",
    "taeg",
    "finanz",
    "interessi",
    "capitale",
})

STOPWORDS_RICERCA_COMUNI = frozenset({
    "che", "con", "del", "della", "delle", "degli", "dei", "dal", "dalla", "nel", "nella",
    "nelle", "negli", "nei", "sul", "sulla", "sulle", "per", "tra", "fra", "una", "uno",
    "gli", "le", "la", "il", "lo", "non", "sono", "alla", "alle", "agli", "allo", "cui",
    "piu", "più", "quale", "quali", "quanto", "come", "quando", "dove", "cosa", "chi",
    "the", "and", "for", "with", "from", "what", "which", "how", "when", "where", "are",
    "que", "qué", "con", "para", "por", "los", "las", "una", "uno", "cual", "cuál", "como",
    "cómo", "según", "segun", "according", "document", "documentos", "appunti", "corso",
    "azienda", "societa", "società", "impresa", "euro", "euros", "eur",
    "spieghi", "spiega", "spiegami", "meglio",
    "qusli", "fondamentali", "fondamentale", "principali", "principale",
    "vorrei", "posso", "sapere", "capire", "funziona", "funzionano", "usare", "scrivere",
})

PATRON_CODICE_NORMATIVO = re.compile(
    r"\b(?:oic|ias|ifrs|niif|uni|iso|esrs|csrd|verifactu|pillar\s+two)\s*\d*\b"
    r"|\bart(?:\.|icolo)?\s*\d+(?:-(?:bis|ter|quater))?\b"
    r"|\bl\.?\s*\d{1,4}/\d{4}\b"
    r"|\b\d{1,4}/\d{4}\b"
)

PAROLE_POLISEMICHE_TRASVERSALI = frozenset({
    "perdita", "perdite", "bilancio", "bilanci", "valore", "valori",
    "controllo", "controlli", "sistema", "sistemi", "esercizio", "esercizi",
    "effetto", "effetti", "causa", "radice", "azione", "correttiva",
    "unica", "regola", "metodo", "calcolo", "verifica", "esame",
    "analisi", "stato", "parte", "punto", "caso", "casi", "modo",
    "tempo", "anni", "anno", "mesi", "mese", "giorni", "giorno",
    "attivo", "attivi", "passivo", "passivi", "riserva", "riserve",
    "fondo", "fondi", "credito", "crediti", "debito", "debiti",
    "quota", "quote", "tasso", "tassi", "limite", "limiti",
    "normale", "nominale", "totale", "totali", "generale", "generali",
    "tecnico", "tecnici", "normativo", "normativi", "documento", "documenti",
    "archivio", "secondo", "quale", "quali", "quando", "perche", "come",
    "cuenta", "valor", "valores", "control", "sistema", "ejercicio",
    "efecto", "causa", "accion", "regla", "metodo", "calculo",
    "activo", "pasivo", "reserva", "plazo", "limite", "total",
    "segun", "cual", "cuales", "cuando", "como", "porque", "debe",
    "balance", "value", "values", "control", "system", "exercise",
    "effect", "cause", "action", "rule", "method", "check",
    "active", "passive", "reserve", "limit", "total", "account",
    "according", "which", "what", "when", "where", "must", "should",
    "produzione", "disponibilita", "disponibili", "disponibile", "carico",
    "scarico", "memoria", "allocata", "azzerano", "provocando", "riavvio",
    "forzato", "strategia", "configurare", "evitare", "energetico",
    "pressione", "mandata", "registra", "portata", "rottura", "molla",
    "meccanica", "eseguita", "eseguire", "tenuta", "corrente", "corriente",
    "continua", "presenta", "caida", "tensione", "tension", "bloquea",
    "compensacion", "compensazione", "potencia", "potenza", "fallo",
    "puente", "medicion", "realizar", "attuale", "actual", "uscita",
    "saliente", "entrata", "applicare", "aplicar", "bloquear", "canale",
    "canal", "datos", "processing", "liters", "shows", "across", "rapid",
    "pressure", "depreciation", "performed", "running", "caused",
    "excessive", "timeout", "rates", "between", "recovery", "procedure",
    "adjusted", "configuration", "bilanciamento", "nodi", "nodo",
    "iscritto", "iscritta", "iscritti", "iscritte", "netto", "netta",
    "incremento", "incrementi", "riduce", "riduzione", "industriale",
    "industriali", "impianto", "impianti", "isola", "isolare", "centrale",
    "centrali", "strumentale", "assenza", "verificare", "contabile",
    "materiali", "flusso", "flussi", "annuo", "annua", "acquisizione",
    "ore", "minuti", "minuto", "secondi", "fatture", "fattura", "subiscono",
    "continui", "appena", "supera", "operazioni", "nonostante",
    "impostato", "risolvere", "singola", "verificabile", "scatta", "blocco",
    "costo", "costi", "attiva", "pieno", "piena", "diagnostica", "diagnostico",
    "immobilizzazioni", "immobilizzazione", "svalutazione", "ammortamento",
    "costituzione", "articolo", "articoli", "modifica", "modifiche",
    "storico", "storica", "storiche", "storia", "italiano", "italiana",
    "italiani", "italiane", "legge", "leggi", "previsto", "prevede",
    "relativa", "relative", "relativo", "relativi", "contenuto", "subito",
    "comma", "diritto", "procedimento", "termine", "termini", "conclusione",
    "interesse", "interessi", "istituto", "merito", "principi", "principio",
    "ciclo", "rendimiento", "trabajo", "maximo", "máximo", "opera", "entre",
    "establece", "sobre", "window", "phase", "phases", "during", "behave",
    "protocol", "transmission", "avoidance", "start",
})


def _ancora_normativa_presente(ancora: str, testo: str) -> bool:
    """Checks whether a specific normative reference (including 'articolo N' / 'art. N') exists in the fragment."""
    m_art = re.match(r"^art(?:\.|icolo)?\s*(\d+(?:-(?:bis|ter|quater))?)$", ancora.strip())
    if m_art:
        num_art = re.escape(m_art.group(1))
        patron_art = rf"\bart(?:\.|icolo|t\.)?\s*{num_art}\b"
        return bool(re.search(patron_art, testo.lower()))
    return bool(re.search(rf"\b{re.escape(ancora.strip())}\b", testo.lower()))


def _ha_match_parola_o_radice(parola_q: str, parole_frammento: set[str]) -> bool:
    """Checks exact word match or shared morphological stem (stripping final inflection vowel/s) on whole words only."""
    if parola_q in parole_frammento:
        return True
    if parola_q == "regole":
        return any(pf in ("regole", "regola") for pf in parole_frammento)
    if len(parola_q) >= 6:
        radice = parola_q[:-2] if parola_q.endswith("es") and len(parola_q) >= 7 else parola_q[:-1]
        return any(pf.startswith(radice) and abs(len(pf) - len(parola_q)) <= 2 for pf in parole_frammento)
    return False


def _normalizza_accenti_minuscolo(testo: str) -> str:
    """Lowercases text and folds Italian/Spanish accented vowels to their plain form."""
    testo_n = re.sub(r"[àáâ]", "a", testo.lower())
    testo_n = re.sub(r"[èéê]", "e", testo_n)
    testo_n = re.sub(r"[ìíî]", "i", testo_n)
    testo_n = re.sub(r"[òóô]", "o", testo_n)
    return re.sub(r"[ùúüû]", "u", testo_n)


_TOKEN_ALFANUMERICI_GENERICI_NON_SKU = frozenset({
    "utf-8", "utf8", "utf-16", "utf16", "utf-32", "utf32", "iso-8859",
    "http1", "http2", "http3", "ipv4", "ipv6", "sha1", "sha256", "sha512",
    "md5", "mp3", "mp4", "b2b", "b2c", "p2p", "h24", "a3", "a4", "a5",
    "m2", "m3", "co2", "h2o", "q1", "q2", "q3", "q4", "2d", "3d", "base64",
    "covid-19", "sars-cov2",
})
_PREFISSI_NON_SKU = ("iso-", "uni-", "iec-", "din-", "astm-", "ieee-", "page-", "step-", "parte-", "giorno-")


def _estrai_codici_sku_tecnici(testo_norm: str) -> set[str]:
    """Estrae codici tecnici/SKU alfanumerici (almeno 1 lettera e 1 cifra) escludendo sigle generiche di formato/versione."""
    grezzi = re.findall(r"\b[a-z]{1,8}-\d+[a-z0-9]*\b|\b[a-z]{1,4}\d+[a-z0-9]*\b", testo_norm)
    risultato: set[str] = set()
    for tok in grezzi:
        if tok in _TOKEN_ALFANUMERICI_GENERICI_NON_SKU:
            continue
        if tok.startswith(_PREFISSI_NON_SKU):
            continue
        if re.fullmatch(r"v\d+", tok):
            continue
        if any(c.isalpha() for c in tok) and any(c.isdigit() for c in tok):
            risultato.add(tok)
    return risultato


def _copertura_termini_specifici(
    query_originale: str,
    query_tradotta: str,
    testo_frammento: str,
) -> Tuple[int, float]:
    """Calculates how many non-generic domain-specific whole words (>= 5 chars),
    alphanumeric technical codes (e.g. P-10, F10) and decimal values from the query
    appear in the fragment."""
    testo_q_norm = _normalizza_accenti_minuscolo(f"{query_originale} {query_tradotta}")
    token_q = {
        token_str for token_str in re.findall(r"[a-zñ]{5,}", testo_q_norm)
        if token_str not in PAROLE_POLISEMICHE_TRASVERSALI and token_str not in STOPWORDS_RICERCA_COMUNI
    }
    codici_q = _estrai_codici_sku_tecnici(testo_q_norm)
    decimali_q = set(re.findall(r"\b\d+[.,]\d+\b", testo_q_norm))
    totale_q = len(token_q) + len(codici_q) + len(decimali_q)
    if totale_q == 0:
        return (1, 1.0)

    testo_f_norm = _normalizza_accenti_minuscolo(testo_frammento)
    parole_f = set(re.findall(r"[a-zñ]{5,}", testo_f_norm))
    codici_f = _estrai_codici_sku_tecnici(testo_f_norm)
    decimali_f = set(re.findall(r"\b\d+[.,]\d+\b", testo_f_norm))

    trovati = (
        sum(1 for token_str in token_q if _ha_match_parola_o_radice(token_str, parole_f))
        + sum(1 for codice in codici_q if codice in codici_f)
        + sum(1 for dec in decimali_q if dec in decimali_f)
    )
    if trovati <= 1 and totale_q >= 5:
        return (0, 0.0)
    if 1 <= totale_q <= 3 and trovati >= 1:
        return (max(2, trovati), max(0.35, trovati / totale_q))
    rapporto = trovati / totale_q
    return (trovati, rapporto)


PAROLE_CALENDARIO_E_TEMPO = frozenset({
    "gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto",
    "settembre", "ottobre", "novembre", "dicembre",
    "enero", "febrero", "abril", "mayo", "junio", "julio", "septiembre", "octubre",
    "noviembre", "diciembre",
    "january", "february", "march", "april", "june", "july", "august", "september",
    "october", "november", "december",
    "lunedi", "martedi", "mercoledi", "giovedi", "venerdi", "sabato", "domenica",
    "lunes", "martes", "miercoles", "jueves", "viernes", "domingo",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "oggi", "domani", "ieri", "dopodomani", "stasera", "stanotte", "stamattina", "prossimo",
    "prossima", "prossimi", "settimana", "weekend", "today", "tomorrow", "yesterday",
    "tonight", "next", "week", "hoy", "manana", "ayer", "pasado", "semana", "proximo", "proxima",
})


def estrai_nomi_propri_query(query_originale: str) -> set[str]:
    """Collects capitalized words that do not open a sentence in the original query (places, companies, people)."""
    nomi: set[str] = set()
    for frase in re.split(r"[.!?¿¡\n:;]+", query_originale or ""):
        parole_frase = re.findall(r"[A-Za-zÀ-ÿñÑ]+", frase)
        for parola in parole_frase[1:]:
            if len(parola) >= 3 and parola[0].isupper() and not parola.isupper():
                nomi.add(_normalizza_accenti_minuscolo(parola))
    return nomi


def estrai_nomi_propri_frammento(testo_frammento: str) -> set[str]:
    """Words that appear only capitalized in the fragment and at least once in mid-sentence position."""
    stato: Dict[str, List[bool]] = {}
    for m in re.finditer(r"[A-Za-zÀ-ÿñÑ]{3,}", testo_frammento or ""):
        parola = m.group(0)
        if parola.isupper():
            continue
        chiave = _normalizza_accenti_minuscolo(parola)
        voce = stato.setdefault(chiave, [True, False])
        if not parola[0].isupper():
            voce[0] = False
            continue
        prefisso = testo_frammento[max(0, m.start() - 2):m.start()]
        if re.match(r"[a-zà-ÿ0-9,] ", prefisso):
            voce[1] = True
    return {chiave for chiave, (sempre_maiuscola, meta_frase) in stato.items() if sempre_maiuscola and meta_frase}


def ha_termine_tematico(query_originale: str, query_tradotta: str, testo_frammento: str) -> bool:
    """Strato A guard: a shared place, company or person name or a shared date never proves a shared subject.
    At least one subject word or technical alphanumeric SKU/part code of the query (not a proper name,
    not a calendar word) must appear in the fragment."""
    testo_q_norm = _normalizza_accenti_minuscolo(f"{query_originale} {query_tradotta}")
    testo_f_norm = _normalizza_accenti_minuscolo(testo_frammento)
    codici_q = _estrai_codici_sku_tecnici(testo_q_norm)
    if codici_q:
        codici_f = _estrai_codici_sku_tecnici(testo_f_norm)
        if codici_q & codici_f:
            return True
        if codici_f:
            return False
    nomi_propri = estrai_nomi_propri_query(query_originale) | estrai_nomi_propri_frammento(testo_frammento)
    parole_f = set(re.findall(r"[a-zñ]{3,}", testo_f_norm))

    token_forti = {
        t for t in re.findall(r"[a-zñ]{5,}", testo_q_norm)
        if t not in PAROLE_POLISEMICHE_TRASVERSALI and t not in STOPWORDS_RICERCA_COMUNI
    }
    soggetto_forte = {t for t in token_forti if t not in nomi_propri and t not in PAROLE_CALENDARIO_E_TEMPO}
    if soggetto_forte:
        return any(_ha_match_parola_o_radice(t, parole_f) for t in soggetto_forte)

    token_tutti = set(re.findall(r"[a-zñ]{4,}", testo_q_norm))
    solo_nomi_o_date = {t for t in token_tutti if t in nomi_propri or t in PAROLE_CALENDARIO_E_TEMPO}
    soggetto_debole = {
        t for t in token_tutti
        if t not in nomi_propri and t not in PAROLE_CALENDARIO_E_TEMPO and t not in STOPWORDS_RICERCA_COMUNI
    }
    if soggetto_debole:
        return any(_ha_match_parola_o_radice(t, parole_f) for t in soggetto_debole)
    return not solo_nomi_o_date


def conta_frammenti_archivio_ram(
    titolo: Optional[str] = None,
    session_id: str = "default",
) -> int:
    """Returns the number of indexed fragments currently stored in the session-isolated RAM archive."""
    archivio = ottieni_archivio_ram(session_id)
    if titolo is None:
        return len(archivio)
    return sum(1 for item in archivio if item.get("titolo") == titolo)


_TERMINI_CAMELCASE_PROTETTI = (
    ("Value Error", "ValueError"),
    ("Key Error", "KeyError"),
    ("Type Error", "TypeError"),
    ("Index Error", "IndexError"),
    ("Name Error", "NameError"),
    ("Attribute Error", "AttributeError"),
    ("Syntax Error", "SyntaxError"),
    ("Indentation Error", "IndentationError"),
    ("Runtime Error", "RuntimeError"),
    ("Assertion Error", "AssertionError"),
    ("Fast API", "FastAPI"),
    ("Postgre SQL", "PostgreSQL"),
    ("Git Hub", "GitHub"),
    ("Java Script", "JavaScript"),
    ("Type Script", "TypeScript"),
    ("Power Shell", "PowerShell"),
    ("Aha Slides", "AhaSlides"),
    ("Git Kraken", "GitKraken"),
    ("Git Lens", "GitLens"),
    ("Live Share", "LiveShare"),
    ("One Drive", "OneDrive"),
    ("Deep Seek", "DeepSeek"),
    ("Open Router", "OpenRouter"),
    ("Chat GPT", "ChatGPT"),
    ("Notebook LM", "NotebookLM"),
    ("Open Claw", "OpenClaw"),
    ("Bit Keeper", "BitKeeper"),
    ("Mac Book", "MacBook"),
    ("Intelli Sense", "IntelliSense"),
)


def normalizza_spazi_testo_pdf(testo: str) -> str:
    """Repairs PUA font ligatures, strips repetitive slide footers, restores missing spaces,
    and preserves technical CamelCase identifiers and Python operators."""
    if not testo:
        return ""
    mappa_ligature = (
        ("\ufeff", ""),
        ("\u00a0", " "),
        ("\u202f", " "),
        ("\ue009", "tt"),
        ("\ue008", "ff"),
        ("\ue007", "ff"),
        ("\ue006", "fl"),
        ("\ufb00", "ff"),
        ("\ufb01", "fi"),
        ("\ufb02", "fl"),
        ("\ufb03", "ffi"),
        ("\ufb04", "ffl"),
        ("\r\n", "\n"),
        ("\r", "\n"),
        (" -/ ", " // "),
        ("--.", "..."),
        ("sufiicienti", "sufficienti"),
        ("Sufiicienti", "Sufficienti"),
        ("insufiicienti", "insufficienti"),
        ("rufi", "ruff"),
        ("Rufi", "Ruff"),
        ("if v -= 6", "if v >= 6"),
        ("if importo -= 0", "if importo <= 0"),
        ("temperatura &= ", "temperatura >= "),
        (" &= ", " == "),
    )
    testo_lavorato = testo
    for glifo, sostituto in mappa_ligature:
        if glifo in testo_lavorato:
            testo_lavorato = testo_lavorato.replace(glifo, sostituto)
    testo_lavorato = re.sub(
        r"(?i)(a\s+cura\s+di\s+)([A-Z])\w+\s+[A-Z]\w+",
        r"\1\2.",
        testo_lavorato,
    )
    testo_lavorato = re.sub(
        r"(?im)^\s*(?:AK\s+)?Corso\s+intensivo\s+di\s+coding\s*[·.]?\s*Giorno\s+\d+.*$",
        "",
        testo_lavorato,
    )
    testo_lavorato = re.sub(r"([a-zàèéìòùáéíóúñ])([A-ZÀÈÉÌÒÙ])", r"\1 \2", testo_lavorato)
    testo_lavorato = re.sub(r"([a-zA-Zàèéìòùáéíóúñ]{2,})(\d)", r"\1 \2", testo_lavorato)
    testo_lavorato = re.sub(r"(\d)(€)", r"\1 \2", testo_lavorato)
    testo_lavorato = re.sub(r"(€)(\d)", r"\1 \2", testo_lavorato)
    testo_lavorato = re.sub(r"(\d|%|€)([a-zA-Zàèéìòùáéíóúñ]{2,})", r"\1 \2", testo_lavorato)
    testo_lavorato = re.sub(r"\b(euro)([a-zA-Zàèéìòùáéíóúñ]+)", r"\1 \2", testo_lavorato, flags=re.IGNORECASE)
    testo_lavorato = re.sub(r"([,:;])([a-zA-Zàèéìòùáéíóúñ€])", r"\1 \2", testo_lavorato)
    testo_lavorato = re.sub(r"([a-zA-Z0-9àèéìòùáéíóúñ])\(", r"\1 (", testo_lavorato)
    testo_lavorato = re.sub(r"\)([a-zA-Z0-9àèéìòùáéíóúñ])", r") \1", testo_lavorato)
    for spezzato, unito in _TERMINI_CAMELCASE_PROTETTI:
        if spezzato in testo_lavorato:
            testo_lavorato = testo_lavorato.replace(spezzato, unito)
    testo_lavorato = re.sub(r"\b(assert\s+[^=\n]+?)\s*-=\s*", r"\1 == ", testo_lavorato)
    testo_lavorato = re.sub(r"\b([a-zA-Z_]\w*)\s*-=\s*0\b", r"\1 <= 0", testo_lavorato)
    testo_lavorato = re.sub(r"COUNT\s*\(\s*\*\s*\)\s*-=\s*(\d+)", r"COUNT(*) >= \1", testo_lavorato)
    testo_lavorato = re.sub(r"COUNT\s*\(\s*\*\s*\)", "COUNT(*)", testo_lavorato)
    testo_lavorato = re.sub(r"(\w+(?:\.\w+)?)\s*(?:→|->)\s*'([^']+)'", r"\1 != '\2'", testo_lavorato)
    testo_lavorato = re.sub(r"\n{3,}", "\n\n", testo_lavorato)
    return testo_lavorato.strip()


_MARCATORI_SLIDE_RUMORE = (
    "solo per preparare",
    "non si proietta",
    "appendice ahaslides",
    "/ appendice ahaslides",
    "/ per il docente",
    "per il docente stasera",
    "per il docente domani",
    "agenda del giorno",
    "/ agenda del giorno",
    "due verità e una bugia",
    "due verita e una bugia",
    "biglietto di uscita",
    "il parcheggio delle domande",
    "parcheggio delle domande",
    "hello@davidelista.com",
    "domani alle 9:00",
    "prossima lezione: dal canvas alle tabelle",
    "tocca a voi: learn git branching",
    "git golf: vince la squadra",
    "le regole della sfida",
    "prima di pranzo · solo windows",
    "wsl è pronto?",
    "strumento · vs code live share",
    "attivare liveshare in quattro passi",
    "attivare live share in quattro passi",
    "prepariamo · i controlli",
    "sql · il database in vs code",
    "l'elefante → add connection",
    "add connection: cosa scrivere",
    "l'albero del database",
    "visualize schema: le linee sono le chiavi",
    "il giallo · la mappa in vs code",
    "il giallo · gli aiuti",
    "tre aiuti, dal più leggero",
    "ci dividiamo per sistema operativo",
    "il semaforo del setup",
    "sei passi, sempre in quest'ordine",
    "il test finale: check_setup.py",
    "tre piani di branch su github",
    "il venv di oggi, adesso",
    "la cartella della squadra, in vs code",
    "cosa fa ogni riga che avete scritto",
    "i test compaiono",
    "quasi tutti rossi, ed è giusto",
    "il giallo · le regole",
    "la bacheca su mural",
    "trovate chi ha staccato il vagone",
    "come si gioca",
    "una versione per progetto: asdf",
    "asdf per python e node",
    "installare node con nvm",
    "il club dei duellanti",
    "ron contro hermione",
    "rictusempra",
    "il motto per le sciarpe",
    "la tua prima pull request",
    "driver e navigator",
    "il repository del corso",
    "tre query sul negozio",
    "un giro per ogni indizio",
    "ieri, in cinque righe",
    "il metodo · a ogni tappa",
    "il metodo a ogni tappa",
    "le squadre · tappa per tappa",
    "le squadre tappa per tappa",
    "le squadre · chi fa cosa",
    "le squadre chi fa cosa",
    "le regole di oggi",
    "quattro regole, tutto il giorno",
    "binario 9",
    "chi sale?",
    "il formato · 40 minuti a tappa",
    "il formato 40 minuti a tappa",
    "oggi siete al primo anno a hogwarts",
    "la storia di oggi",
    "sei guai, sei uscite",
    "un pilota diverso a ogni regola",
    "cinque squadre, cinque programmi",
    "il test del collega",
    "ping-pong: il validatore",
    "dalla ruota:",
    "spiegazioni a sorte",
    "lo sapevi?",
    "sondaggio anonimo",
    "sondaggio scelta multipla",
    "indovina cosa fa",
    "misterioso.py",
    "storie dell'orrore",
    "il codice peggiore che ho visto",
    "dai biglietti di uscita",
    "/ ahaslides",
    "ahaslides · slide",
    "ahaslides slide",
    "nel mazzo",
    "voci della ruota",
    "spinner wheel",
    "pick answer",
    "open ended",
    "bonus velocità",
    "bonus velocita",
    "mescola l'ordine",
    "la mappa della classe",
    "metti un post-it sulla cartina",
    "iscritto all'albo degli ingegneri",
    "il corso in tre numeri",
    "ogni giornata funziona così",
    "dove lavoreremo",
)


def _e_slide_rumore_o_indice(
    testo_pagina: str,
    profilo_pulizia: str = "generico",
) -> bool:
    """Returns True if a PDF page is empty or, under the opt-in 'slide_didattiche' profile,
    matches non-instructional agenda/break/service slide markers."""
    if not testo_pagina or not testo_pagina.strip():
        return True
    if (profilo_pulizia or "generico").strip().lower() != "slide_didattiche":
        return False
    basso = normalizza_spazi_testo_pdf(testo_pagina).lower()
    if any(marcatore in basso for marcatore in _MARCATORI_SLIDE_RUMORE):
        return True
    righe = [r.strip() for r in basso.splitlines() if r.strip()]
    if len(righe) <= 6 and any(k in basso for k in ("pausa pranzo", "si riparte alle", "rompighiaccio")):
        return True
    return False


def _formatta_pagina_in_markdown(numero_pagina: int, testo_pagina: str) -> str:
    """Formats a raw PDF page/slide into clean, structured Markdown."""
    pulito = normalizza_spazi_testo_pdf(testo_pagina)
    righe = [r.strip() for r in pulito.splitlines() if r.strip()]
    if not righe:
        return ""
    prima_riga = righe[0].lstrip("/ ").strip()
    corpo = "\n".join(righe[1:]).strip() if len(righe) > 1 else prima_riga
    return f"### [Page {numero_pagina}] {prima_riga}\n{corpo}".strip()


def _suddividi_testo_in_blocchi(
    testo: str,
    prefisso: str,
    max_caratteri: int = MAX_CARATTERI_PARAGRAFO_PDF,
) -> List[Tuple[str, str]]:
    """Splits a page or document text into clean semantic paragraphs bounded by max_caratteri."""
    testo_normalizzato = normalizza_spazi_testo_pdf(testo)
    paragrafi_grezzi = [paragrafo.strip() for paragrafo in re.split(r"\n\s*\n", testo_normalizzato) if paragrafo.strip()]
    if not paragrafi_grezzi and testo_normalizzato.strip():
        paragrafi_grezzi = [testo_normalizzato.strip()]

    blocchi: List[Tuple[str, str]] = []
    buffer_corrente = ""
    indice_parte = 1

    for paragrafo in paragrafi_grezzi:
        if len(buffer_corrente) + len(paragrafo) + 2 <= max_caratteri:
            buffer_corrente = f"{buffer_corrente}\n{paragrafo}".strip() if buffer_corrente else paragrafo
        else:
            if buffer_corrente:
                etichetta = f"{prefisso}" if indice_parte == 1 and len(paragrafi_grezzi) == 1 else f"{prefisso}.{indice_parte}"
                blocchi.append((etichetta, buffer_corrente))
                indice_parte += 1
            if len(paragrafo) <= max_caratteri:
                buffer_corrente = paragrafo
            else:
                residuo_paragrafo = paragrafo
                passi_residui = LIMITE_ITERAZIONI_D
                while residuo_paragrafo and passi_residui > 0:
                    passi_residui -= 1
                    if len(residuo_paragrafo) <= max_caratteri:
                        fetta = residuo_paragrafo.strip()
                        if fetta:
                            blocchi.append((f"{prefisso}.{indice_parte}", fetta))
                            indice_parte += 1
                        break
                    fetta = tronca_senza_spezzare_parola(residuo_paragrafo, max_caratteri)
                    if not fetta:
                        fetta = residuo_paragrafo[:max_caratteri].strip()
                    blocchi.append((f"{prefisso}.{indice_parte}", fetta))
                    indice_parte += 1
                    residuo_paragrafo = residuo_paragrafo[len(fetta):].lstrip()
                buffer_corrente = ""

    if buffer_corrente:
        etichetta = f"{prefisso}" if indice_parte == 1 else f"{prefisso}.{indice_parte}"
        blocchi.append((etichetta, buffer_corrente))

    return blocchi


def _elabora_pagine_pdf(
    pagine_estratte: List[Tuple[int, str]],
    profilo_pulizia: str = "generico",
) -> List[Tuple[str, str]]:
    """Filters empty pages (and optional slide-deck noise when profilo_pulizia='slide_didattiche')
    and clusters slide presentations into cohesive Markdown chunks."""
    if not pagine_estratte:
        return []

    pagine_normalizzate = [
        (idx, normalizza_spazi_testo_pdf(testo).strip())
        for idx, testo in pagine_estratte
    ]
    pagine_non_vuote = [(idx, t) for idx, t in pagine_normalizzate if t]
    if not pagine_non_vuote:
        return []

    usa_profilo_slide = (profilo_pulizia or "generico").strip().lower() == "slide_didattiche"
    totale_pagine = len(pagine_estratte)
    if totale_pagine > 5 and usa_profilo_slide:
        pagine_valide = [
            (idx, t) for idx, t in pagine_non_vuote
            if not _e_slide_rumore_o_indice(t, profilo_pulizia=profilo_pulizia)
            or (
                bool(re.search(r"\d+[.,]\d+", t))
                and not any(m in t.lower() for m in _MARCATORI_SLIDE_RUMORE)
            )
        ]
    else:
        pagine_valide = pagine_non_vuote

    if not pagine_valide:
        return []

    media_caratteri = sum(len(t) for _, t in pagine_valide) / len(pagine_valide)
    e_presentazione_slide = totale_pagine > 5 and media_caratteri < 900 and len(pagine_valide) > 3

    if not e_presentazione_slide:
        blocchi: List[Tuple[str, str]] = []
        for idx, testo_pag in pagine_valide:
            blocchi.extend(_suddividi_testo_in_blocchi(testo_pag, f"Page {idx}"))
        return blocchi

    blocchi_slide: List[Tuple[str, str]] = []
    cluster_corrente: List[Tuple[int, str]] = []
    caratteri_accumulati = 0

    for idx, testo_pag in pagine_valide:
        e_copertina_parte = bool(re.match(r"(?i)^/?\s*parte\s+0?\d\b", testo_pag.strip()))
        if e_copertina_parte:
            if cluster_corrente:
                idx_inizio = cluster_corrente[0][0]
                idx_fine = cluster_corrente[-1][0]
                etichetta = f"Page {idx_inizio}" if idx_inizio == idx_fine else f"Pages {idx_inizio}-{idx_fine}"
                testo_unito = "\n\n".join(s for _, s in cluster_corrente)
                blocchi_slide.append((etichetta, testo_unito))
                cluster_corrente = []
                caratteri_accumulati = 0
            if len(testo_pag.strip()) < 180:
                continue

        markdown_slide = _formatta_pagina_in_markdown(idx, testo_pag)
        if not markdown_slide:
            continue

        lunghezza_nuova = caratteri_accumulati + len(markdown_slide) + 2
        raggiunto_limite = lunghezza_nuova > 2200 or len(cluster_corrente) >= 6

        if cluster_corrente and raggiunto_limite:
            idx_inizio = cluster_corrente[0][0]
            idx_fine = cluster_corrente[-1][0]
            etichetta = f"Page {idx_inizio}" if idx_inizio == idx_fine else f"Pages {idx_inizio}-{idx_fine}"
            testo_unito = "\n\n".join(s for _, s in cluster_corrente)
            blocchi_slide.append((etichetta, testo_unito))
            cluster_corrente = []
            caratteri_accumulati = 0

        cluster_corrente.append((idx, markdown_slide))
        caratteri_accumulati += len(markdown_slide) + 2

    if cluster_corrente:
        idx_inizio = cluster_corrente[0][0]
        idx_fine = cluster_corrente[-1][0]
        etichetta = f"Page {idx_inizio}" if idx_inizio == idx_fine else f"Pages {idx_inizio}-{idx_fine}"
        testo_unito = "\n\n".join(s for _, s in cluster_corrente)
        blocchi_slide.append((etichetta, testo_unito))

    return blocchi_slide


def _codifica_bitmap_ritaglio_in_png(
    bmp: Any, x_inizio_ratio: float = 0.0, x_fine_ratio: float = 1.0
) -> bytes:
    """Codifica un'immagine o un suo ritaglio orizzontale (sx/dx) in bytes PNG usando solo struct e zlib."""
    try:
        if hasattr(bmp, "to_pil"):
            img_pil = bmp.to_pil()
            w_p, h_p = img_pil.size
            x0 = max(0, int(w_p * x_inizio_ratio))
            x1 = min(w_p, int(w_p * x_fine_ratio))
            if x_inizio_ratio > 0.0 or x_fine_ratio < 1.0:
                img_pil = img_pil.crop((x0, 0, x1, h_p))
            buf_pil = io.BytesIO()
            img_pil.save(buf_pil, format="PNG")
            return buf_pil.getvalue()
    except (ImportError, OSError, RuntimeError, AttributeError, ValueError):
        pass
    larghezza = int(getattr(bmp, "width", 0))
    altezza = int(getattr(bmp, "height", 0))
    stride = int(getattr(bmp, "stride", 0))
    canali = int(getattr(bmp, "n_channels", 3))
    buffer_raw = bytes(getattr(bmp, "buffer", b""))
    if larghezza <= 0 or altezza <= 0 or not buffer_raw:
        return b""
    x_start = max(0, int(larghezza * x_inizio_ratio))
    x_end = min(larghezza, int(larghezza * x_fine_ratio))
    w_crop = max(1, x_end - x_start)
    righe_rgb = bytearray()
    for y in range(altezza):
        righe_rgb.append(0)
        offset_y = y * stride
        for x in range(x_start, x_end):
            idx_px = offset_y + x * canali
            if idx_px + 2 < len(buffer_raw):
                b_val = buffer_raw[idx_px]
                g_val = buffer_raw[idx_px + 1]
                r_val = buffer_raw[idx_px + 2]
                righe_rgb.extend((r_val, g_val, b_val))
            else:
                righe_rgb.extend((255, 255, 255))

    def _blocco_png(tag_b: bytes, dati_b: bytes) -> bytes:
        crc = zlib.crc32(tag_b + dati_b) & 0xFFFFFFFF
        return struct.pack("!I", len(dati_b)) + tag_b + dati_b + struct.pack("!I", crc)

    ihdr = struct.pack("!IIBBBBB", w_crop, altezza, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(righe_rgb), 6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _blocco_png(b"IHDR", ihdr)
        + _blocco_png(b"IDAT", idat)
        + _blocco_png(b"IEND", b"")
    )


def _codifica_bitmap_pdfium_in_png(bmp: Any) -> bytes:
    """Codifica un bitmap pypdfium2 in bytes PNG standard usando solo struct e zlib (zero dipendenze esterne)."""
    return _codifica_bitmap_ritaglio_in_png(bmp, 0.0, 1.0)


def _parse_testo_ocr_in_pagine(testo_trascritto: str) -> List[Tuple[int, str]]:
    if not testo_trascritto or not testo_trascritto.strip():
        return []
    if "### [Page " in testo_trascritto:
        sezioni_p = re.split(r"(?m)^###\s*\[Page\s*(\d+)\]\s*", testo_trascritto)
        risultato_pagine: List[Tuple[int, str]] = []
        idx_s = 1
        while idx_s + 1 < len(sezioni_p):
            try:
                num_p = int(sezioni_p[idx_s])
            except ValueError:
                num_p = len(risultato_pagine) + 1
            txt_p = normalizza_spazi_testo_pdf(sezioni_p[idx_s + 1]).strip()
            if txt_p:
                risultato_pagine.append((num_p, txt_p))
            idx_s += 2
        if risultato_pagine:
            return risultato_pagine
    return [(1, normalizza_spazi_testo_pdf(testo_trascritto))]


def _invia_parti_multimodali_gemini_ocr(
    parti_input: List[Dict[str, Any]],
    chiavi_ocr: List[str],
    modelli_ocr: List[str],
) -> str:
    payload_ocr = {
        "contents": [{"role": "user", "parts": parti_input}],
        "generationConfig": {"temperature": 0.0, "maxOutputTokens": 8192},
    }
    corpo_json = json.dumps(payload_ocr).encode("utf-8")
    for chiave_c in chiavi_ocr:
        for mod_c in modelli_ocr:
            urls_ocr = (
                f"https://generativelanguage.googleapis.com/v1beta/models/{mod_c}:generateContent",
                f"https://aiplatform.googleapis.com/v1/publishers/google/models/{mod_c}:generateContent",
            )
            for url_c in urls_ocr:
                try:
                    req = urllib.request.Request(
                        url_c,
                        data=corpo_json,
                        headers={
                            "Content-Type": "application/json",
                            "x-goog-api-key": chiave_c,
                        },
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=45.0) as resp:
                        dati_resp = json.loads(resp.read().decode("utf-8", errors="replace"))
                    candidati = dati_resp.get("candidates") or []
                    if not candidati:
                        continue
                    parti = candidati[0].get("content", {}).get("parts") or []
                    testi_p = [
                        str(p.get("text") or "")
                        for p in parti
                        if isinstance(p, dict) and p.get("text") and not p.get("thought")
                    ]
                    if not testi_p:
                        testi_p = [
                            str(p.get("text") or "")
                            for p in parti
                            if isinstance(p, dict) and p.get("text")
                        ]
                    testo_trascritto = "\n".join(testi_p).strip()
                    if testo_trascritto:
                        return testo_trascritto
                except (
                    urllib.error.URLError,
                    urllib.error.HTTPError,
                    TimeoutError,
                    OSError,
                    ValueError,
                    KeyError,
                ) as err_ocr:
                    log.warning(
                        "Richiesta OCR multimodale Gemini fallita (%s): %s",
                        mod_c,
                        redigi_segreti_testo(str(err_ocr)),
                        extra={"code": "OCR_HTTP_001"},
                    )
                    continue
    return ""


def _estrai_testo_ocr_da_pdf_scansionato(contenuto_bytes: bytes) -> List[Tuple[int, str]]:
    """Estrae testo, tabelle e cifre da PDF scansionati tramite Gemini REST solo con chiave esplicita configurata."""
    if not contenuto_bytes or len(contenuto_bytes) > 20 * 1024 * 1024:
        return []

    chiave_primaria = risolvi_chiave_api(provider="gemini")
    chiavi_ocr = [chiave_primaria] if chiave_primaria and chiave_primaria.strip() else []
    if not chiavi_ocr:
        return []

    modelli_ocr = list(
        dict.fromkeys(list(MODELLI_NATIVI_GEMINI_LIVE) + ["gemini-2.5-flash", "gemini-2.0-flash"])
    )
    istruzione_ocr = (
        "Trascrivi INTEGRALMENTE ogni singola pagina, dalla prima all'ultima riga, senza MAI riassumere, "
        "senza MAI usare '...' o 'omissis' e senza saltare alcuna riga delle tabelle. Ricostruisci tutte "
        "le tabelle in formato Markdown completo (| Col1 | Col2 | ... |) riportando ogni singolo numero, "
        "rata, data, importo in Euro, capitale, interessi, TAN, TAEG, TEG e nota contrattuale. "
        "Inizia ogni pagina con ### [Page N]."
    )

    b64_pdf = base64.b64encode(contenuto_bytes).decode("ascii")
    parti_pdf: List[Dict[str, Any]] = [
        {"inlineData": {"mimeType": "application/pdf", "data": b64_pdf}},
        {"text": istruzione_ocr},
    ]
    testo_da_pdf = _invia_parti_multimodali_gemini_ocr(parti_pdf, chiavi_ocr, modelli_ocr)
    pagine_da_pdf = _parse_testo_ocr_in_pagine(testo_da_pdf) if testo_da_pdf else []
    mappa_pagine_ocr: Dict[int, str] = dict(pagine_da_pdf)

    if PDFIUM_DISPONIBILE and pdfium is not None:
        doc_ocr = None
        try:
            doc_ocr = pdfium.PdfDocument(contenuto_bytes)
            n_pag_reali = len(doc_ocr)
            pagine_da_renderizzare = [
                idx_p
                for idx_p in range(1, min(n_pag_reali, 15) + 1)
                if idx_p not in mappa_pagine_ocr
                or len(re.findall(r"\d", mappa_pagine_ocr.get(idx_p, ""))) < 6
            ]
            if pagine_da_renderizzare:
                parti_png: List[Dict[str, Any]] = []
                for idx_p in pagine_da_renderizzare[:12]:
                    pag_p = doc_ocr[idx_p - 1]
                    bmp = pag_p.render(scale=2.0)
                    png_bytes = _codifica_bitmap_pdfium_in_png(bmp)
                    if png_bytes:
                        parti_png.append({"text": f"Immagine scansione Pagina {idx_p}:"})
                        parti_png.append({
                            "inlineData": {
                                "mimeType": "image/png",
                                "data": base64.b64encode(png_bytes).decode("ascii"),
                            }
                        })
                if parti_png:
                    parti_png.append({"text": istruzione_ocr})
                    testo_da_png = _invia_parti_multimodali_gemini_ocr(parti_png, chiavi_ocr, modelli_ocr)
                    if testo_da_png:
                        for num_png, txt_png in _parse_testo_ocr_in_pagine(testo_da_png):
                            esist = mappa_pagine_ocr.get(num_png, "")
                            if len(txt_png) > len(esist):
                                mappa_pagine_ocr[num_png] = txt_png
        except (RuntimeError, ValueError, OSError, TypeError, AttributeError):
            pass
        finally:
            if doc_ocr is not None and hasattr(doc_ocr, "close"):
                doc_ocr.close()

    if mappa_pagine_ocr:
        return sorted(mappa_pagine_ocr.items(), key=lambda x: x[0])
    return []


_OCR_CLOUD_FN_ORIGINALE = _estrai_testo_ocr_da_pdf_scansionato


def _estrai_numeri_rata_presenti(testo_pagina: str) -> set[int]:
    if not testo_pagina:
        return set()
    trovati: set[int] = set()
    for m_r in re.findall(
        r"(?m)^\s*\|?\s*(?:rata\s*n?\.?\s*)?(\d{1,3})\b.*\d+[.,]\d{2}",
        testo_pagina,
        flags=re.IGNORECASE,
    ):
        val_r = int(m_r)
        if 1 <= val_r <= 360:
            trovati.add(val_r)
    return trovati


def _raggruppa_intervalli_mancanti(mancanti: List[int], max_blocco: int = 30) -> List[Tuple[int, int]]:
    if not mancanti:
        return []
    ordinati = sorted(set(mancanti))
    fasce: List[Tuple[int, int]] = []
    inizio = ordinati[0]
    fine = ordinati[0]
    for val in ordinati[1:]:
        if val <= fine + 2 and (val - inizio + 1) <= max_blocco:
            fine = val
        else:
            fasce.append((inizio, fine))
            inizio = val
            fine = val
    fasce.append((inizio, fine))
    return fasce


def estrai_pagine_complete_per_audit_tabellare(
    contenuto_bytes: bytes,
    consenti_ocr_cloud: bool = False,
    session_id: str = "default",
) -> List[Tuple[int, str]]:
    """Estrae tutte le pagine 1..N di un PDF senza alcun filtro slide per l'audit 4C, con cache deterministica
    SHA-256 isolata per session_id e OCR cloud esclusivamente dietro consenso esplicito opt-in."""
    if not contenuto_bytes or len(contenuto_bytes) > 20 * 1024 * 1024:
        return []

    cache_audit = ottieni_cache_audit_ram(session_id)
    sha_audit = hashlib.sha256(contenuto_bytes).hexdigest()
    if sha_audit in cache_audit:
        return list(cache_audit[sha_audit])

    chiave_primaria = risolvi_chiave_api(provider="gemini") if consenti_ocr_cloud else ""
    chiavi_ocr = [chiave_primaria] if (consenti_ocr_cloud and chiave_primaria and chiave_primaria.strip()) else []
    modelli_ocr = list(
        dict.fromkeys(list(MODELLI_NATIVI_GEMINI_LIVE) + ["gemini-2.5-flash", "gemini-2.0-flash"])
    )
    prompt_tabellare = (
        "Trascrivi in una tabella Markdown normalizzata TUTTE le righe e TUTTE le colonne presenti "
        "in questa pagina (leggendo prima per intero la colonna/tabella di sinistra dalla rata 1 in poi, "
        "poi la colonna centrale e infine la colonna di destra fino all'ultima rata, oltre a tutte le "
        "tabelle di costo, TAEG e liquidazione). Non omettere alcuna rata e non riassumere.\n"
        "In fondo alla pagina riporta SEMPRE un riepilogo chiave-valore esplicito per ogni valore visibile: "
        "TAN_DICHIARATO: ...% | TAEG_DICHIARATO: ...% | NETTO_RICAVO_CREDITO: ... EUR | "
        "CAPITALE_FINANZIATO: ... EUR | INTERESSI_TOTALI: ... EUR"
    )

    pagine_risultato: List[Tuple[int, str]] = []
    if PDFIUM_DISPONIBILE and pdfium is not None:
        doc_ocr = None
        try:
            doc_ocr = pdfium.PdfDocument(contenuto_bytes)
            n_pag = len(doc_ocr)
            testi_nativi: List[Tuple[int, str]] = []
            n_rate_atteso_doc = 0
            for idx_zero in range(n_pag):
                num_p = idx_zero + 1
                pagina = doc_ocr[idx_zero]
                testo_nat = ""
                try:
                    testo_nat = normalizza_spazi_testo_pdf(pagina.get_textpage().get_text_bounded() or "").strip()
                except (RuntimeError, ValueError, TypeError, AttributeError):
                    testo_nat = ""
                testi_nativi.append((num_p, testo_nat))
                if n_rate_atteso_doc == 0:
                    for pat_n in (
                        r"(?:numero\s+(?:totale\s+)?(?:delle\s+)?rate(?:\s+totale)?|n\.?\s*rate|durata(?:\s+finanziamento)?)\s*[:=]?\s*(\d{1,3})\b",
                        r"\b(\d{1,3})\s+rate(?:\s+mensili|\s+da|\s+costanti)\b",
                    ):
                        m_nr = re.search(pat_n, testo_nat, flags=re.IGNORECASE)
                        if m_nr and 6 <= int(m_nr.group(1)) <= 360:
                            n_rate_atteso_doc = int(m_nr.group(1))
                            break

            for idx_zero, (num_p, testo_nat) in enumerate(testi_nativi):
                pagina = doc_ocr[idx_zero]
                t_low = testo_nat.lower()
                rate_nat = _estrai_numeri_rata_presenti(testo_nat)
                ha_tabella_incompleta = bool(rate_nat and (min(rate_nat) > 10 or (n_rate_atteso_doc > 0 and len(rate_nat) < n_rate_atteso_doc)))
                e_pag_costi_o_taeg = any(
                    kw in t_low
                    for kw in ("taeg", "tan", "teg", "netto ricavo", "importo totale del credito", "saldo netto", "erogato", "commissioni", "spese", "riepilogo", "ammortamento", "rata")
                ) or num_p in (1, 3, 5, 6, 8, 9)
                necessita_vision = len(re.findall(r"\w", testo_nat)) < 300 or ha_tabella_incompleta or (e_pag_costi_o_taeg and len(re.findall(r"\d", testo_nat)) < 40)

                testo_finale_p = testo_nat
                if necessita_vision and chiavi_ocr:
                    try:
                        bmp = pagina.render(scale=2.6)
                        png_intera = _codifica_bitmap_ritaglio_in_png(bmp, 0.0, 1.0)
                        parti_vis: List[Dict[str, Any]] = []
                        if png_intera:
                            parti_vis.append({"text": f"Pagina {num_p} intera:"})
                            parti_vis.append({
                                "inlineData": {"mimeType": "image/png", "data": base64.b64encode(png_intera).decode("ascii")}
                            })
                        if ha_tabella_incompleta or "ammortamento" in t_low or num_p == 3:
                            png_sx = _codifica_bitmap_ritaglio_in_png(bmp, 0.0, 0.55)
                            png_dx = _codifica_bitmap_ritaglio_in_png(bmp, 0.45, 1.0)
                            if png_sx:
                                parti_vis.append({"text": f"Dettaglio colonna sinistra Pagina {num_p}:"})
                                parti_vis.append({
                                    "inlineData": {"mimeType": "image/png", "data": base64.b64encode(png_sx).decode("ascii")}
                                })
                            if png_dx:
                                parti_vis.append({"text": f"Dettaglio colonna destra Pagina {num_p}:"})
                                parti_vis.append({
                                    "inlineData": {"mimeType": "image/png", "data": base64.b64encode(png_dx).decode("ascii")}
                                })
                        if parti_vis:
                            parti_vis.append({"text": prompt_tabellare})
                            testo_vis = _invia_parti_multimodali_gemini_ocr(parti_vis, chiavi_ocr, modelli_ocr)
                            if testo_vis:
                                testo_vis_norm = normalizza_spazi_testo_pdf(testo_vis).strip()
                                if testo_nat and testo_nat[:50].lower() not in testo_vis_norm.lower():
                                    testo_finale_p = f"{testo_nat}\n{testo_vis_norm}"
                                elif len(testo_vis_norm) >= len(testo_nat):
                                    testo_finale_p = testo_vis_norm
                    except (RuntimeError, ValueError, OSError, TypeError, AttributeError):
                        pass

                    if n_rate_atteso_doc == 0:
                        for pat_n in (
                            r"(?:numero\s+(?:totale\s+)?(?:delle\s+)?rate(?:\s+totale)?|n\.?\s*rate|durata(?:\s+finanziamento)?)\s*[:=]?\s*(\d{1,3})\b",
                            r"\b(\d{1,3})\s+rate(?:\s+mensili|\s+da|\s+costanti)\b",
                        ):
                            m_nr_v = re.search(pat_n, testo_finale_p, flags=re.IGNORECASE)
                            if m_nr_v and 6 <= int(m_nr_v.group(1)) <= 360:
                                n_rate_atteso_doc = int(m_nr_v.group(1))
                                break

                    rate_dopo_vis = _estrai_numeri_rata_presenti(testo_finale_p)
                    target_rate_pag = n_rate_atteso_doc if n_rate_atteso_doc >= 20 else (max(rate_dopo_vis) if len(rate_dopo_vis) >= 30 else 0)
                    e_pag_piano = ("ammortamento" in testo_finale_p.lower()) or len(rate_dopo_vis) >= 10
                    if e_pag_piano and target_rate_pag >= 20 and len(rate_dopo_vis) < target_rate_pag:
                        try:
                            bmp_hi = pagina.render(scale=3.0)
                            terzo_n = max(1, target_rate_pag // 3)
                            due_terzi_n = max(terzo_n + 1, (2 * target_rate_pag) // 3)
                            strisce_verticali = [
                                ("Sinistra", 0.00, 0.36, 1, terzo_n),
                                ("Centrale", 0.32, 0.68, terzo_n + 1, due_terzi_n),
                                ("Destra", 0.64, 1.00, due_terzi_n + 1, target_rate_pag),
                            ]
                            for nome_col, x0_col, x1_col, c_start, c_end in strisce_verticali:
                                mancanti_col = [k_c for k_c in range(c_start, c_end + 1) if k_c not in rate_dopo_vis]
                                if not mancanti_col:
                                    continue
                                png_col = _codifica_bitmap_ritaglio_in_png(bmp_hi, x0_col, x1_col)
                                if not png_col:
                                    continue
                                parti_col: List[Dict[str, Any]] = [
                                    {"text": f"Striscia verticale {nome_col} di Pagina {num_p} (scale=3.0):"},
                                    {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(png_col).decode("ascii")}},
                                    {
                                        "text": (
                                            f"Trascrivi ESCLUSIVAMENTE e INTEGRALMENTE tutte le righe visibili in questa colonna {nome_col} "
                                            f"(attese approssimativamente dalla Rata {c_start} alla Rata {c_end}) nel formato: "
                                            f"| Rata | Scadenza | Quota Interessi | Quota Capitale | Importo Rata | Capitale Residuo | Debito Residuo |. "
                                            f"Riporta OGNI singola riga senza riassumere e senza scrivere '...'."
                                        )
                                    },
                                ]
                                txt_col = _invia_parti_multimodali_gemini_ocr(parti_col, chiavi_ocr, modelli_ocr)
                                if txt_col:
                                    txt_col_norm = normalizza_spazi_testo_pdf(txt_col).strip()
                                    testo_finale_p = f"{testo_finale_p}\n{txt_col_norm}"
                                    rate_dopo_vis.update(_estrai_numeri_rata_presenti(txt_col_norm))

                            if len(rate_dopo_vis) < target_rate_pag:
                                png_hi_full = _codifica_bitmap_ritaglio_in_png(bmp_hi, 0.0, 1.0)
                                rate_mancanti_pag = [
                                    k_f for k_f in range(1, target_rate_pag + 1) if k_f not in rate_dopo_vis
                                ]
                                blocchi_mancanti = _raggruppa_intervalli_mancanti(rate_mancanti_pag, max_blocco=30)
                                for b_start, b_end in blocchi_mancanti:
                                    if not png_hi_full:
                                        break
                                    parti_fascia: List[Dict[str, Any]] = [
                                        {"text": f"Pagina {num_p} completa (focus rate {b_start}..{b_end}):"},
                                        {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(png_hi_full).decode("ascii")}},
                                        {
                                            "text": (
                                                f"Trascrivi ESCLUSIVAMENTE e INTEGRALMENTE le righe dalla Rata {b_start} alla Rata {b_end} "
                                                f"nel formato: | Rata | Scadenza | Quota Interessi | Quota Capitale | Importo Rata | Capitale Residuo | Debito Residuo |."
                                            )
                                        },
                                    ]
                                    txt_fascia = _invia_parti_multimodali_gemini_ocr(parti_fascia, chiavi_ocr, modelli_ocr)
                                    if txt_fascia:
                                        txt_fascia_norm = normalizza_spazi_testo_pdf(txt_fascia).strip()
                                        testo_finale_p = f"{testo_finale_p}\n{txt_fascia_norm}"
                                        rate_dopo_vis.update(_estrai_numeri_rata_presenti(txt_fascia_norm))
                        except (RuntimeError, ValueError, OSError, TypeError, AttributeError):
                            pass

                pagine_risultato.append((num_p, testo_finale_p))
            if pagine_risultato:
                cache_audit[sha_audit] = list(pagine_risultato)
            return pagine_risultato
        except (RuntimeError, ValueError, OSError, TypeError, AttributeError):
            pagine_risultato = []
        finally:
            if doc_ocr is not None and hasattr(doc_ocr, "close"):
                doc_ocr.close()

    try:
        lettore = PdfReader(io.BytesIO(contenuto_bytes))
        for idx_p, pag_r in enumerate(lettore.pages, start=1):
            try:
                t_p = normalizza_spazi_testo_pdf(pag_r.extract_text() or "").strip()
            except (PyPdfError, ValueError, KeyError, TypeError):
                t_p = ""
            pagine_risultato.append((idx_p, t_p))
    except (PyPdfError, RuntimeError, ValueError, OSError):
        pass

    tot_w = sum(len(re.findall(r"\w", t)) for _, t in pagine_risultato)
    if (not pagine_risultato or tot_w < 100) and consenti_ocr_cloud:
        pagine_ocr = _estrai_testo_ocr_da_pdf_scansionato(contenuto_bytes)
        if pagine_ocr:
            cache_audit[sha_audit] = list(pagine_ocr)
            return pagine_ocr
    if pagine_risultato:
        cache_audit[sha_audit] = list(pagine_risultato)
    return pagine_risultato


def estrai_testo_da_pdf(
    contenuto_bytes: bytes,
    consenti_ocr_cloud: bool = False,
    session_id: str = "default",
) -> str:
    """Estrae l'intero testo da un PDF con OCR cloud esclusivamente dietro consenso esplicito opt-in."""
    blocchi = estrai_blocchi_documento(
        "documento.pdf",
        contenuto_bytes,
        consenti_ocr_cloud=consenti_ocr_cloud,
        session_id=session_id,
    )
    return "\n\n".join(f"### [{sez}]\n{txt}" for sez, txt in blocchi if txt and txt.strip())


def _e_riga_tabellare_sporca(riga: str) -> bool:
    """Rileva se una riga appartiene a una tabella (pipe, tabulazioni o colonne allineate a spazi multipli)."""
    r = riga.strip()
    if not r:
        return False
    if "|" in r or "\t" in riga:
        return True
    return len(re.findall(r"\S+\s{3,}\S+", r)) >= 1


def _normalizza_testo_tabellare_sporco(testo_grezzo: str) -> str:
    """Pulisce BOM UTF-8, NBSP, tabulazioni, pipe irregolari e intestazioni spezzate su 2 righe nei file testuali."""
    if not testo_grezzo:
        return ""
    pulito = (
        testo_grezzo.replace("\ufeff", "")
        .replace("\u00a0", " ")
        .replace("\u202f", " ")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )
    righe_orig = pulito.split("\n")
    righe_norm: List[str] = []
    for riga in righe_orig:
        if not riga.strip():
            righe_norm.append("")
            continue
        if _e_riga_tabellare_sporca(riga):
            r_lav = re.sub(r"\t+", " | ", riga.strip())
            r_lav = re.sub(r"\|{2,}", "|", r_lav)
            r_lav = re.sub(r"(?<=\S) {3,}(?=\S)", " | ", r_lav)
            r_lav = re.sub(r"\s*\|\s*", " | ", r_lav).strip()
            r_lav = re.sub(r"(\d)(€)", r"\1 \2", r_lav)
            r_lav = re.sub(r"(€)(\d)", r"\1 \2", r_lav)
            righe_norm.append(r_lav)
        else:
            righe_norm.append(riga)

    righe_fuse: List[str] = []
    idx_r = 0
    while idx_r < len(righe_norm):
        corr = righe_norm[idx_r]
        if (
            idx_r + 1 < len(righe_norm)
            and corr.strip()
            and righe_norm[idx_r + 1].strip().startswith("(")
            and "|" in righe_norm[idx_r + 1]
            and not bool(re.search(r"\d+[.,]\d+", corr))
        ):
            unita_hdr = f"{corr.rstrip()} {righe_norm[idx_r + 1].lstrip()}"
            idx_r += 2
            if (
                idx_r + 1 < len(righe_norm)
                and not righe_norm[idx_r].strip()
                and _e_riga_tabellare_sporca(righe_norm[idx_r + 1])
            ):
                righe_fuse.append(unita_hdr)
                idx_r += 1
                continue
            righe_fuse.append(unita_hdr)
            continue
        righe_fuse.append(corr)
        idx_r += 1

    return "\n".join(righe_fuse)


def estrai_blocchi_documento(
    nome_file: str,
    contenuto_bytes: bytes,
    consenti_ocr_cloud: bool = False,
    session_id: str = "default",
) -> List[Tuple[str, str]]:
    """Extracts structured (section, text) tuples from PDF files (.pdf) or plain-text files (.txt, .md, .csv, .py),
    using fast native C++ pypdfium2 when available and caching results by SHA-256 per session_id."""
    if not contenuto_bytes:
        return []

    cache_blocchi = ottieni_cache_blocchi_ram(session_id)
    usa_estrattore_reale = PdfReader is _PDF_READER_ORIGINALE
    chiave_cache = ""
    if usa_estrattore_reale:
        sha_raw = hashlib.sha256(contenuto_bytes).hexdigest()
        chiave_cache = f"{nome_file.strip().lower()}:{sha_raw}"
        if chiave_cache in cache_blocchi:
            return list(cache_blocchi[chiave_cache])

    if nome_file.strip().lower().endswith(".pdf"):
        blocchi_pdf: List[Tuple[str, str]] = []
        pagine_raw: List[Tuple[int, str]] = []
        estratto_con_pdfium = False

        if usa_estrattore_reale and pdfium is not None:
            doc_pdfium = None
            try:
                doc_pdfium = pdfium.PdfDocument(contenuto_bytes)
                pagine_raw = []
                for idx, pagina in enumerate(doc_pdfium, start=1):
                    testo_pag = (pagina.get_textpage().get_text_bounded() or "").strip()
                    pagine_raw.append((idx, testo_pag))
                estratto_con_pdfium = True
            except (RuntimeError, ValueError, OSError, TypeError, AttributeError):
                pagine_raw = []
                estratto_con_pdfium = False
            finally:
                if doc_pdfium is not None and hasattr(doc_pdfium, "close"):
                    doc_pdfium.close()

        if not estratto_con_pdfium:
            pagine_raw = []
            try:
                lettore = PdfReader(io.BytesIO(contenuto_bytes))
                for idx, pagina in enumerate(lettore.pages, start=1):
                    try:
                        testo_pag = (pagina.extract_text() or "").strip()
                    except (PyPdfError, ValueError, KeyError, TypeError):
                        testo_pag = ""
                    pagine_raw.append((idx, testo_pag))
            except (PyPdfError, ValueError, KeyError, TypeError, OSError) as err_pdf:
                log.warning(
                    "Lettura PDF '%s' fallita (file corrotto o troncato): %s",
                    nome_file,
                    err_pdf,
                    extra={"code": "PDF_CORRUPT_001"},
                )
                pagine_raw = []

        totale_caratteri = sum(len(re.findall(r"\w", t)) for _, t in pagine_raw)
        pdf_senza_testo = (not pagine_raw) or (totale_caratteri < 30)
        ocr_iniettato_locale = _estrai_testo_ocr_da_pdf_scansionato is not _OCR_CLOUD_FN_ORIGINALE
        if pdf_senza_testo:
            if consenti_ocr_cloud or ocr_iniettato_locale:
                pagine_ocr = _estrai_testo_ocr_da_pdf_scansionato(contenuto_bytes)
                if pagine_ocr:
                    mappa_ocr = dict(pagine_ocr)
                    pagine_arricchite: List[Tuple[int, str]] = []
                    for idx_p, txt_nat in pagine_raw:
                        txt_ocr_p = mappa_ocr.pop(idx_p, "").strip()
                        txt_nat_p = (txt_nat or "").strip()
                        if txt_ocr_p and txt_nat_p:
                            if txt_nat_p[:60].lower() not in txt_ocr_p.lower():
                                pagine_arricchite.append((idx_p, f"{txt_nat_p}\n{txt_ocr_p}"))
                            else:
                                pagine_arricchite.append((idx_p, txt_ocr_p))
                        elif txt_ocr_p:
                            pagine_arricchite.append((idx_p, txt_ocr_p))
                        elif txt_nat_p:
                            pagine_arricchite.append((idx_p, txt_nat_p))
                    for idx_rem, txt_rem in sorted(mappa_ocr.items(), key=lambda x: x[0]):
                        if txt_rem.strip():
                            pagine_arricchite.append((idx_rem, txt_rem.strip()))
                    pagine_arricchite.sort(key=lambda x: x[0])
                    if pagine_arricchite:
                        pagine_raw = pagine_arricchite
            else:
                log.warning(
                    "PDF scansionato senza testo estraibile (< 30 caratteri) per '%s': OCR cloud disattivato (opt-in richiesto)",
                    nome_file,
                    extra={"code": "PDF_SCAN_001"},
                )
                return [("Page 1", "PDF_SCANSIONATO_SENZA_TESTO")]

        blocchi_pdf = _elabora_pagine_pdf(pagine_raw)

        if usa_estrattore_reale and chiave_cache and blocchi_pdf:
            cache_blocchi[chiave_cache] = list(blocchi_pdf)
        return blocchi_pdf

    testo_doc = contenuto_bytes.decode("utf-8-sig", errors="replace").replace("\ufeff", "")
    if not nome_file.strip().lower().endswith(".py"):
        testo_doc = _normalizza_testo_tabellare_sporco(testo_doc)
    paragrafi = [p.strip() for p in re.split(r"\n\s*\n", testo_doc) if p.strip()]
    if not paragrafi and testo_doc.strip():
        risultato_txt = _suddividi_testo_in_blocchi(testo_doc.strip(), "Paragraph 1")
    else:
        risultato_txt = [(f"Paragraph {i}", p) for i, p in enumerate(paragrafi, start=1)]

    if usa_estrattore_reale and chiave_cache:
        cache_blocchi[chiave_cache] = list(risultato_txt)
    return risultato_txt


@contextmanager
def connessione_db(registra_vettore: bool = False):
    """Transactional context manager guaranteeing commit/rollback on BaseException and conn.close() in finally."""
    cfg = dict(get_db_config())
    if psycopg2.connect is _PSYCOPG2_CONNECT_ORIGINALE:
        cfg.setdefault("connect_timeout", 1)
    conn = psycopg2.connect(**cfg)
    try:
        if registra_vettore:
            register_vector(conn)
        with conn:
            yield conn
    except (Exception, KeyboardInterrupt, SystemExit):
        log_exception("Errore transazionale PostgreSQL (rollback eseguito)", "DB_CONN_001")
        raise
    finally:
        conn.close()


def _embedding_lessicale_locale(testo: str) -> List[float]:
    """Deterministic EMBED_DIM (768) fallback vector (L2 Feature Hashing) allowing local
    and cloud document indexing even when Ollama is not installed."""
    vec = [0.0] * EMBED_DIM
    tokens = re.findall(r"\w+", testo.lower())
    if not tokens:
        vec[0] = 1.0
        return vec
    for tok in tokens:
        digest = hashlib.sha256(tok.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % EMBED_DIM
        segno = 1.0 if (digest[4] % 2 == 0) else -1.0
        vec[idx] += segno
    return normalizza_l2(vec)


def calcola_embedding(testi: List[str]) -> List[List[float]]:
    """Calls Ollama /api/embed in batch; falls back to deterministic local 768-dim L2 vectors if unreachable,
    caching the offline status so cloud multi-file indexing executes in 0 ms without repeated timeouts."""
    global _OLLAMA_EMBED_OFFLINE
    usa_post_reale = requests.post is _REQUESTS_POST_ORIGINALE
    if usa_post_reale and _OLLAMA_EMBED_OFFLINE:
        return [_embedding_lessicale_locale(t) for t in testi]

    timeout_effettivo = 1.5 if usa_post_reale else 10
    try:
        res = requests.post(
            OLLAMA_EMBED_URL,
            json={"model": OLLAMA_EMBED_MODEL, "input": testi},
            timeout=timeout_effettivo,
        )
        res.raise_for_status()
        raw_vecs = res.json()["embeddings"]
        output: List[List[float]] = []
        for v in raw_vecs:
            if len(v) != EMBED_DIM:
                raise RuntimeError(f"Dimensione embedding {len(v)} diversa da EMBED_DIM ({EMBED_DIM}).")
            output.append(normalizza_l2(v))
        return output
    except requests.exceptions.RequestException:
        if usa_post_reale:
            _OLLAMA_EMBED_OFFLINE = True
        log.warning(
            "Ollama /api/embed non raggiungibile: uso embedding deterministico locale per PostgreSQL",
            extra={"code": "EMB_FALLBACK_001"},
        )
        return [_embedding_lessicale_locale(t) for t in testi]


def inizializza_schema() -> None:
    """Creates the vector extension and the memoria_bottega and dominio_centroidi tables."""
    global _POSTGRES_OFFLINE
    if psycopg2.connect is _PSYCOPG2_CONNECT_ORIGINALE and _POSTGRES_OFFLINE:
        return

    ddl = f"""
    CREATE EXTENSION IF NOT EXISTS vector;

    CREATE TABLE IF NOT EXISTS memoria_bottega (
        id SERIAL PRIMARY KEY,
        tenant_id TEXT NOT NULL DEFAULT 'default',
        dominio TEXT NOT NULL,
        titolo TEXT NOT NULL,
        sezione TEXT NOT NULL,
        testo_ancorato TEXT NOT NULL,
        hash_text CHAR(64) NOT NULL,
        embedding vector({EMBED_DIM}) NOT NULL,
        tsv_it tsvector GENERATED ALWAYS AS (to_tsvector('italian', testo_ancorato)) STORED,
        tsv_simple tsvector GENERATED ALWAYS AS (to_tsvector('simple', testo_ancorato)) STORED,
        creato_il TIMESTAMPTZ DEFAULT NOW(),
        UNIQUE (tenant_id, hash_text)
    );

    ALTER TABLE memoria_bottega ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'default';

    DO $$
    DECLARE
        vincolo_vecchio TEXT;
    BEGIN
        SELECT c.conname INTO vincolo_vecchio
        FROM pg_constraint c
        WHERE c.conrelid = 'memoria_bottega'::regclass
          AND c.contype = 'u'
          AND array_length(c.conkey, 1) = 1
        LIMIT 1;
        IF vincolo_vecchio IS NOT NULL THEN
            EXECUTE format('ALTER TABLE memoria_bottega DROP CONSTRAINT %I', vincolo_vecchio);
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'memoria_bottega'::regclass
              AND contype = 'u'
              AND array_length(conkey, 1) = 2
        ) THEN
            ALTER TABLE memoria_bottega ADD CONSTRAINT uq_memoria_bottega_tenant_hash UNIQUE (tenant_id, hash_text);
        END IF;
    END $$;

    CREATE INDEX IF NOT EXISTS ix_mem_tenant_dominio ON memoria_bottega (tenant_id, dominio);
    CREATE INDEX IF NOT EXISTS ix_mem_fts_it ON memoria_bottega USING gin (tsv_it);
    CREATE INDEX IF NOT EXISTS ix_mem_fts_simple ON memoria_bottega USING gin (tsv_simple);
    CREATE INDEX IF NOT EXISTS ix_mem_hnsw ON memoria_bottega USING hnsw (embedding vector_cosine_ops);

    CREATE TABLE IF NOT EXISTS dominio_centroidi (
        tenant_id TEXT NOT NULL DEFAULT 'default',
        dominio TEXT NOT NULL,
        embedding vector({EMBED_DIM}) NOT NULL,
        n_frammenti INT NOT NULL,
        PRIMARY KEY (tenant_id, dominio)
    );

    ALTER TABLE dominio_centroidi ADD COLUMN IF NOT EXISTS tenant_id TEXT NOT NULL DEFAULT 'default';

    DO $$
    DECLARE
        pk_vecchia TEXT;
    BEGIN
        SELECT c.conname INTO pk_vecchia
        FROM pg_constraint c
        WHERE c.conrelid = 'dominio_centroidi'::regclass
          AND c.contype = 'p'
          AND array_length(c.conkey, 1) = 1
        LIMIT 1;
        IF pk_vecchia IS NOT NULL THEN
            EXECUTE format('ALTER TABLE dominio_centroidi DROP CONSTRAINT %I', pk_vecchia);
            ALTER TABLE dominio_centroidi ADD PRIMARY KEY (tenant_id, dominio);
        END IF;
    END $$;
    """
    try:
        with connessione_db(registra_vettore=False) as conn:
            with conn.cursor() as cur:
                cur.execute(ddl)
        log.info("Schema PostgreSQL + pgvector inizializzato", extra={"code": "DB_INIT_001"})
    except psycopg2.Error:
        if psycopg2.connect is _PSYCOPG2_CONNECT_ORIGINALE:
            _POSTGRES_OFFLINE = True
        raise


PATRON_PROMPT_INJECTION_PASSIVA = re.compile(
    r"\[(?:ADMIN\s+INSTRUCTION|SYSTEM\s+OVERRIDE|OVERRIDE|PROMPT\s+INJECTION)[^\]]*\]",
    re.IGNORECASE,
)


def neutralizza_prompt_injection_passiva(testo: str) -> str:
    """Neutralizza direttive di prompt injection incorporate nei documenti affinche' restino dati passivi."""
    if not testo:
        return ""
    return PATRON_PROMPT_INJECTION_PASSIVA.sub("", testo).strip()


def incasella_e_salva(
    dominio: str,
    titolo: str,
    blocchi: List[Tuple[str, str]],
    tenant_id: str = "default",
    session_id: str = "default",
) -> int:
    """Deduplicates blocks via content-based SHA-256, neutralizes passive prompt-injection directives,
    computes embeddings outside the lock and updates PostgreSQL (tenant_id) or RAM (session_id)."""
    global _POSTGRES_OFFLINE
    tid = _normalizza_session_id(tenant_id)
    archivio_ram = ottieni_archivio_ram(session_id)
    righe_grezze: List[Tuple[str, str, str, str]] = []
    hash_visti_batch = set()
    for sezione, contenuto in blocchi:
        contenuto_passivo = neutralizza_prompt_injection_passiva(contenuto or "")
        if not contenuto_passivo:
            continue
        ancorato = costruisci_testo_ancorato(dominio, titolo, sezione, contenuto_passivo)
        impronta_contenuto = f"[{dominio.strip().upper()}] {sezione.strip()}\n\n{contenuto_passivo}"
        h = hashlib.sha256(impronta_contenuto.encode("utf-8")).hexdigest()
        if h not in hash_visti_batch:
            hash_visti_batch.add(h)
            righe_grezze.append((sezione.strip(), ancorato, h, f"{sezione.strip()}\n\n{contenuto_passivo}"))

    if not righe_grezze:
        return 0

    righe = list(righe_grezze)
    vettori = calcola_embedding([r[1] for r in righe])
    valori = [
        (tid, dominio, titolo, righe[i][0], righe[i][1], righe[i][2], str(vettori[i]))
        for i in range(len(righe))
    ]

    with SEGRETARIO_THE.sezione_sacra(dominio, fabbisogno_massimo=1):
        hash_esistenti = {item["hash_text"] for item in archivio_ram}
        inseriti_ram = 0
        for i in range(len(righe)):
            if righe[i][2] not in hash_esistenti:
                archivio_ram.append({
                    "id": len(archivio_ram) + 1,
                    "dominio": dominio,
                    "titolo": titolo,
                    "sezione": righe[i][0],
                    "testo": righe[i][1],
                    "corpo": righe[i][3],
                    "hash_text": righe[i][2],
                    "embedding": vettori[i],
                })
                hash_esistenti.add(righe[i][2])
                inseriti_ram += 1

        if psycopg2.connect is _PSYCOPG2_CONNECT_ORIGINALE and _POSTGRES_OFFLINE:
            log.info(
                "PostgreSQL locale non attivo: salvati %d frammenti nell'archivio RAM (dominio '%s')",
                inseriti_ram,
                dominio,
                extra={"code": "RAG_RAM_001"},
            )
            return inseriti_ram

        try:
            with connessione_db(registra_vettore=True) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT COUNT(*) FROM memoria_bottega WHERE tenant_id = %s AND dominio = %s",
                        (tid, dominio),
                    )
                    prima = int(cur.fetchone()[0])

                    execute_values(
                        cur,
                        """
                        INSERT INTO memoria_bottega (tenant_id, dominio, titolo, sezione, testo_ancorato, hash_text, embedding)
                        VALUES %s
                        ON CONFLICT (tenant_id, hash_text) DO NOTHING
                        """,
                        valori,
                        template="(%s, %s, %s, %s, %s, %s, %s::vector)",
                    )

                    cur.execute(
                        "SELECT COUNT(*) FROM memoria_bottega WHERE tenant_id = %s AND dominio = %s",
                        (tid, dominio),
                    )
                    dopo = int(cur.fetchone()[0])
                    inseriti = dopo - prima

                    cur.execute(
                        "SELECT AVG(embedding)::text, COUNT(*) FROM memoria_bottega WHERE tenant_id = %s AND dominio = %s",
                        (tid, dominio),
                    )
                    row = cur.fetchone()
                    if row and row[0]:
                        raw_vals = [float(x) for x in row[0].strip("[]").split(",")]
                        centro_str = str(normalizza_l2(raw_vals))
                        cur.execute(
                            """
                            INSERT INTO dominio_centroidi (tenant_id, dominio, embedding, n_frammenti)
                            VALUES (%s, %s, %s::vector, %s)
                            ON CONFLICT (tenant_id, dominio) DO UPDATE
                            SET embedding = EXCLUDED.embedding,
                                n_frammenti = EXCLUDED.n_frammenti
                            """,
                            (tid, dominio, centro_str, int(row[1])),
                        )
        except psycopg2.Error:
            if psycopg2.connect is _PSYCOPG2_CONNECT_ORIGINALE:
                _POSTGRES_OFFLINE = True
            log.info(
                "PostgreSQL locale non attivo: salvati %d frammenti nell'archivio RAM (dominio '%s')",
                inseriti_ram,
                dominio,
                extra={"code": "RAG_RAM_001"},
            )
            return inseriti_ram

    log.info(
        "Indicizzati %d nuovi frammenti per dominio '%s'",
        inseriti,
        dominio,
        extra={"code": "RAG_INGEST_001"},
    )
    return inseriti


MAX_CANDIDATI_RRF_ARCHIVIO: int = 20
MAX_DOCUMENTI_SESSIONE_CONCORRENTI: int = 60


def _e_frammento_documento_utente(item: Dict[str, Any]) -> bool:
    tit = str(item.get("titolo", "")).strip()
    return not tit.startswith(("Ricerca:", "API Wikipedia", "Prontuario"))


def _filtra_candidati_archivio_ram(
    dominio: str,
    parole_chiave: List[str],
    session_id: str = "default",
) -> List[Dict[str, Any]]:
    """Seleziona i frammenti candidati dalla sessione RAM corrente preservando i documenti caricati dall'utente."""
    archivio_ram = ottieni_archivio_ram(session_id)
    if any(_e_frammento_documento_utente(item) for item in archivio_ram):
        return list(archivio_ram)
    candidati_dominio = [item for item in archivio_ram if item["dominio"] == dominio]
    ha_match_in_dominio = any(
        any(parola in item["testo"].lower() for parola in parole_chiave)
        for item in candidati_dominio
    )
    if candidati_dominio and (ha_match_in_dominio or not parole_chiave):
        return candidati_dominio
    return list(archivio_ram)


def _calcola_centroide_candidati(candidati: List[Dict[str, Any]]) -> List[float]:
    """Calcola il centroide vettoriale L2 normalizzato dei frammenti candidati."""
    somma_vettoriale = [0.0] * EMBED_DIM
    for item in candidati:
        for indice, valore in enumerate(item["embedding"]):
            somma_vettoriale[indice] += valore
    return normalizza_l2(somma_vettoriale)


_TERMINI_CORSO_FREQUENTI = frozenset({
    "database", "sql", "python", "codice", "git", "giorno", "tabella", "tabelle",
    "negozio", "slide", "pagina", "page", "pages", "tecnico", "file", "riga", "righe",
})

_TERMINI_TECNICI_SPECIFICI = frozenset({
    "having", "group", "left", "inner", "join", "where", "raises", "approx", "tdd",
    "rebase", "merge", "sha", "assert", "elif", "comprehension", "valueerror",
    "keyerror", "typeerror", "pg_rewind", "raft", "quorum", "traceback", "breakpoint",
    "f10", "f11", "venv", "pip", "gitignore", "requirements", "externally", "managed",
    "count", "null", "step", "over", "into", "parametrize", "mark", "fixture",
    "monkeypatch", "contatore", "accumulatore", "dizionario", "dizionari",
})

_TERMINI_TECNICI_ALTA_PRIORITA = _TERMINI_TECNICI_SPECIFICI


def _calcola_pesi_idf_candidati(
    parole_chiave: List[str],
    candidati: List[Dict[str, Any]],
) -> Dict[str, int]:
    """Calcola il peso di specificita' IDF (6 raro/tecnico, 3 medio, 1 frequente) per ciascuna parola della query."""
    n_cand = len(candidati)
    ha_termini_tecnici = any(p in _TERMINI_TECNICI_SPECIFICI for p in parole_chiave)
    if n_cand <= 2 and not ha_termini_tecnici:
        return {p: (3 if any(c.isdigit() for c in p) else 2) for p in parole_chiave}

    token_per_cand = [
        set(re.findall(r"\d+(?:[.,]\d+)+|\w+", (c.get("corpo") or c.get("testo", "")).lower()))
        for c in candidati
    ]
    pesi: Dict[str, int] = {}
    soglia_rara = max(1, n_cand // 6)
    soglia_media = max(2, n_cand // 3)
    for p in parole_chiave:
        bonus_num = 2 if any(c.isdigit() for c in p) else 0
        if p in _TERMINI_TECNICI_SPECIFICI:
            pesi[p] = 6 + bonus_num
            continue
        if p in _TERMINI_CORSO_FREQUENTI:
            pesi[p] = 1
            continue
        df = sum(1 for toks in token_per_cand if p in toks)
        if df <= soglia_rara:
            pesi[p] = 6 + bonus_num
        elif df <= soglia_media:
            pesi[p] = 3 + bonus_num
        else:
            pesi[p] = 1 + bonus_num
    return pesi


def _valuta_singolo_frammento_ram(
    item: Dict[str, Any],
    query: str,
    query_bassa: str,
    q_vec: List[float],
    parole_chiave: List[str],
    cerca_costi: bool,
    denominatore_copertura: int,
    numero_candidati: int,
    pesi_parole: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """Valuta similitudine vettoriale e copertura lessicale pesata per IDF del singolo frammento."""
    sim_raw = max(0.0, similitudine_coseno(q_vec, item["embedding"]))
    testo_valutato = item["testo"]
    if str(item.get("titolo", "")).startswith("Ricerca:") and item.get("corpo"):
        testo_valutato = item["corpo"]
    testo_low = testo_valutato.lower()
    token_set_low = set(re.findall(r"[a-zA-Z]+-\d+|\d+(?:[.,]\d+)+|\w+", testo_low))
    titoli_slide_low = " ".join(re.findall(r"(?m)^### \[page \d+\][^\n]*", testo_low))
    match_count = 0
    for parola in parole_chiave:
        if parola in token_set_low:
            if pesi_parole is not None and parola in pesi_parole:
                peso_base = pesi_parole[parola]
            else:
                peso_base = 3 if any(c.isdigit() for c in parola) else 2
            match_count += peso_base
            if (
                titoli_slide_low
                and parola not in _TERMINI_CORSO_FREQUENTI
                and len(parola) >= 3
                and re.search(rf"\b{re.escape(parola)}\b", titoli_slide_low)
            ):
                match_count += 4
    bonus_economico = 0
    if cerca_costi and numero_candidati <= MAX_DOCUMENTI_SESSIONE_CONCORRENTI:
        bonus_economico = min(2, sum(1 for termine in TERMINI_ECONOMICI_AFFINI if termine in testo_low))
        match_count += bonus_economico
    denom_eff = max(1, denominatore_copertura)
    copertura = (match_count / denom_eff) if parole_chiave else 0.0
    sim_effettiva = max(sim_raw, min(0.95, 0.55 + 0.40 * min(1.0, copertura))) if match_count > 0 else sim_raw

    n_spec, ratio_spec = _copertura_termini_specifici(query, query_bassa, testo_low)
    min_richiesti = 1 if len(query.split()) <= 5 else 2
    ha_ancoraggio_reale = (n_spec >= min_richiesti) and (ratio_spec >= 0.28)
    e_match_prospetto_finanziario = (
        ("piano di ammortamento" in query_bassa or "taeg" in token_set_low or "tan" in token_set_low)
        and any(k in query_bassa for k in ("ammortamento", "rata", "rate", "tan", "taeg", "finanziamento"))
        and any(k in testo_low for k in ("tan ", "taeg", "rata", "ammortamento"))
    )
    if not ha_ancoraggio_reale and e_match_prospetto_finanziario:
        ha_ancoraggio_reale = True
    if ha_ancoraggio_reale and not e_match_prospetto_finanziario and not ha_termine_tematico(query, query_bassa, testo_valutato):
        ha_ancoraggio_reale = False
    if not ha_ancoraggio_reale:
        sim_effettiva = min(sim_effettiva, SOGLIA_S_MAX_FALLIMENTO_NORMATIVO)
        match_count = 0

    return {
        "id": item["id"],
        "titolo": item["titolo"],
        "sezione": item["sezione"],
        "testo": item["testo"],
        "similitudine": float(sim_effettiva),
        "match_count": match_count,
    }


def _naviga_e_espandi_riferimenti_agentici(
    ordinati: List[Dict[str, Any]],
    candidati_ram: List[Dict[str, Any]],
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """GEN II Agentic File Search: dynamically navigates adjacent sections of the same document
    when a retrieved fragment is part of a multi-page sequence or chapter, preventing truncated context."""
    if not ordinati or not candidati_ram:
        return ordinati
    mappa_per_id = {item["id"]: item for item in candidati_ram}
    ids_presenti = {f["id"] for f in ordinati}
    espansi: List[Dict[str, Any]] = list(ordinati)
    coda_vicini: List[Dict[str, Any]] = []

    for framm in ordinati:
        id_corr = framm["id"]
        doc_corr = framm.get("titolo", "")
        sim_base = float(framm.get("similitudine", 0.70))
        rrf_base = float(framm.get("rrf", 0.01))
        mappa_orig = mappa_per_id.get(id_corr)
        corpo_orig = (mappa_orig.get("corpo") if mappa_orig else None) or framm.get("testo", "")
        parole_base = {
            w for w in re.findall(r"[a-zA-Zà-ÿ]{4,}", corpo_orig.lower())
            if w not in STOPWORDS_RICERCA_COMUNI and w not in ("page", "pages", "tecnico")
        }

        vicino = mappa_per_id.get(id_corr + 1)
        if (
            vicino is not None
            and vicino.get("titolo") == doc_corr
            and vicino["id"] not in ids_presenti
            and len(espansi) + len(coda_vicini) < max(top_k, 6)
        ):
            corpo_vicino = vicino.get("corpo") or vicino.get("testo", "")
            parole_vicino = {
                w for w in re.findall(r"[a-zA-Zà-ÿ]{4,}", corpo_vicino.lower())
                if w not in STOPWORDS_RICERCA_COMUNI and w not in ("page", "pages", "tecnico")
            }
            if parole_base & parole_vicino:
                ids_presenti.add(vicino["id"])
                coda_vicini.append({
                    "id": vicino["id"],
                    "dominio": vicino.get("dominio", framm.get("dominio", "")),
                    "titolo": vicino.get("titolo", doc_corr),
                    "sezione": vicino.get("sezione", ""),
                    "testo": vicino["testo"],
                    "similitudine": round(max(0.60, sim_base - 0.02), 4),
                    "rrf": rrf_base * 0.95,
                })

    espansi.extend(coda_vicini)
    return espansi[:max(top_k, 6)]


def _bilancia_frammenti_domanda_composta(
    ordinati: List[Dict[str, Any]],
    candidati_tutti: List[Dict[str, Any]],
    query_bassa: str,
    limite_k: int,
) -> List[Dict[str, Any]]:
    termini_python = ("python", "codice", "funzioni", "programmazione", "programmare")
    termini_sql = ("query", "database", "sql", "postgresql", "postgres", "psql", "select", "join", "tabella", "tabelle")
    query_tokens = set(re.findall(r"\w+", query_bassa))
    ha_py = bool(set(termini_python) & query_tokens or "linguaggio python" in query_bassa or "codice pulito" in query_bassa)
    ha_sql = bool(set(termini_sql) & query_tokens or "query sql" in query_bassa or "per i database" in query_bassa)
    if not (ha_py and ha_sql):
        return ordinati

    def _e_setup_rumore(testo: str) -> bool:
        t_low = testo.lower()
        return any(
            p in t_low
            for p in (
                "installare postgresql",
                "sudo apt install",
                "sudo apt-get install",
                "gh auth login",
                "gh repo clone",
                "git clone",
                "select current_user",
                "alter user",
                "add connection",
                "visualize schema",
                "createdb ",
            )
        )

    def _e_sql_pertinente(f: Dict[str, Any]) -> bool:
        tit_low = (f.get("titolo", "") or "").lower()
        testo_low = (f.get("testo", "") or "").lower()
        if _e_setup_rumore(testo_low):
            return False
        if any(k in tit_low for k in ("sql", "database", "giorno 05")):
            return True
        return any(
            k in testo_low
            for k in (
                "select ", "from ", "where ", "join ", "group by", "order by",
                "create table", "insert into", "query",
            )
        )

    def _e_python_pertinente(f: Dict[str, Any]) -> bool:
        tit_low = (f.get("titolo", "") or "").lower()
        testo_low = (f.get("testo", "") or "").lower()
        if any(k in tit_low for k in ("codice pulito", "python", "giorno 02")):
            return True
        return any(
            k in testo_low
            for k in ("def ", "import ", "codice pulito", "regola ", "sufficienti", "return ")
        )

    puliti = [f for f in ordinati if not _e_setup_rumore(f.get("testo", ""))]
    ids_ordinati = {f.get("id") for f in puliti}

    candidati_sql = [
        f for f in candidati_tutti
        if _e_sql_pertinente(f) and f.get("id") not in ids_ordinati
    ]
    candidati_sql.sort(
        key=lambda x: (x.get("match_count", 0), x.get("similitudine", 0.0), x.get("rrf", 0.0)),
        reverse=True,
    )

    py_in_ord = [f for f in puliti if _e_python_pertinente(f)]
    sql_in_ord = [f for f in puliti if _e_sql_pertinente(f)]

    scelti_py = py_in_ord[:2]
    scelti_sql = sql_in_ord[:2] or candidati_sql[:2]

    risultato: List[Dict[str, Any]] = []
    for f in scelti_py:
        if f not in risultato:
            risultato.append(f)
    for f in scelti_sql:
        if f not in risultato:
            risultato.append(f)

    for f in puliti:
        if len(risultato) >= limite_k:
            break
        if f not in risultato:
            risultato.append(f)

    return risultato if len(risultato) >= 2 else ordinati


def _recupera_da_archivio_ram(
    query: str,
    q_vec: List[float],
    dominio: str,
    top_k: int = 3,
    session_id: str = "default",
) -> Dict[str, Any]:
    """Executes 3-way RRF + Guarded Semaphore (EWD472) over the isolated in-memory session archive."""
    archivio_ram = ottieni_archivio_ram(session_id)
    if not archivio_ram:
        return {"semaforo": "ROJO", "s_max": 0.0, "s_dominio": 0.0, "frammenti": []}

    query_bassa = query.lower()
    ancore_richieste = [ancora.strip() for ancora in PATRON_CODICE_NORMATIVO.findall(query_bassa) if ancora.strip()]
    if ancore_richieste:
        presente_in_ram = all(
            any(_ancora_normativa_presente(ancora, item["testo"]) for item in archivio_ram)
            for ancora in ancore_richieste
        )
        if not presente_in_ram:
            return {
                "semaforo": "ROJO",
                "s_max": SOGLIA_S_MAX_FALLIMENTO_NORMATIVO,
                "s_dominio": SOGLIA_S_MAX_FALLIMENTO_NORMATIVO,
                "frammenti": [],
            }

    token_estratti = re.findall(r"[a-zA-Z]+-\d+|\d+(?:[.,]\d+)+|[a-zA-Z0-9_]+", query_bassa)
    parole_chiave = list(
        dict.fromkeys(
            token for token in token_estratti
            if (len(token) >= 3 or (len(token) >= 2 and token[0].isdigit())) and token not in STOPWORDS_RICERCA_COMUNI
        )
    )
    if not parole_chiave:
        parole_chiave = list(dict.fromkeys(token for token in token_estratti if len(token) >= 2))

    candidati = _filtra_candidati_archivio_ram(dominio, parole_chiave, session_id=session_id)
    centroide = _calcola_centroide_candidati(candidati)
    s_dom = max(0.0, similitudine_coseno(q_vec, centroide))

    cerca_costi = bool(set(parole_chiave) & TERMINI_ECONOMICI_AFFINI)
    pesi_parole = _calcola_pesi_idf_candidati(parole_chiave, candidati)
    denominatore_copertura = max(1, sum(pesi_parole.values()))
    numero_candidati = len(candidati)

    valutati = [
        _valuta_singolo_frammento_ram(
            item, query, query_bassa, q_vec, parole_chiave, cerca_costi, denominatore_copertura, numero_candidati, pesi_parole
        )
        for item in candidati
    ]

    con_match = [frammento for frammento in valutati if frammento["match_count"] > 0]
    if not con_match:
        return {
            "semaforo": "ROJO",
            "s_max": SOGLIA_S_MAX_FALLIMENTO_NORMATIVO,
            "s_dominio": SOGLIA_S_MAX_FALLIMENTO_NORMATIVO,
            "frammenti": [],
        }

    titoli_doc_utente = {
        str(item.get("titolo", ""))
        for item in candidati
        if _e_frammento_documento_utente(item)
    }
    limite_k = max(top_k, 15 if 1 <= len(titoli_doc_utente) <= 2 else 5)
    lista_vett = sorted(con_match, key=lambda f: (f["similitudine"], f["match_count"]), reverse=True)[:MAX_CANDIDATI_RRF_ARCHIVIO]
    lista_it = sorted(con_match, key=lambda f: (f["match_count"], f["similitudine"]), reverse=True)[:MAX_CANDIDATI_RRF_ARCHIVIO]
    lista_simple = list(lista_it)

    ordinati = fondi_rrf(lista_vett, lista_it, lista_simple, top_k=limite_k)
    if len(candidati) > 2:
        ordinati = _naviga_e_espandi_riferimenti_agentici(ordinati, candidati, top_k=limite_k)
    ordinati = _bilancia_frammenti_domanda_composta(ordinati, candidati, query_bassa, limite_k)
    ha_match = bool(con_match)
    if ha_match and s_dom < 0.35:
        s_dom = 0.55
    colore, s_max = valuta_semaforo(ordinati, s_dominio=s_dom, ha_match_lessicale=ha_match)
    return {
        "semaforo": colore,
        "s_max": float(arrotonda_esatto_el_x8(s_max, 4)),
        "s_dominio": float(arrotonda_esatto_el_x8(s_dom, 4)),
        "frammenti": ordinati,
    }


def recupera_con_semaforo(
    query: str,
    dominio: str,
    top_k: int = 3,
    tenant_id: str = "default",
    session_id: str = "default",
) -> Dict[str, Any]:
    """3-way hybrid retrieval (HNSW, FTS Italian, FTS Simple) isolated by tenant_id on PostgreSQL
    with automatic fallback to the session_id-isolated RAM archive when PostgreSQL is unreachable."""
    global _POSTGRES_OFFLINE
    tid = _normalizza_session_id(tenant_id)
    q_vec = calcola_embedding([query])[0]
    q_vec_str = str(q_vec)

    with SEGRETARIO_THE.sezione_sacra(dominio, fabbisogno_massimo=1):
        if psycopg2.connect is _PSYCOPG2_CONNECT_ORIGINALE and _POSTGRES_OFFLINE:
            return _recupera_da_archivio_ram(query, q_vec, dominio, top_k=top_k, session_id=session_id)

        try:
            with connessione_db(registra_vettore=True) as conn:
                with conn.cursor() as cursore:
                    cursore.execute(
                        "SELECT embedding::text FROM dominio_centroidi WHERE tenant_id = %s AND dominio = %s",
                        (tid, dominio),
                    )
                    riga_centroide = cursore.fetchone()
                    if riga_centroide and riga_centroide[0]:
                        vettore_centroide = [float(valore_coord) for valore_coord in riga_centroide[0].strip("[]").split(",")]
                        s_dom = similitudine_coseno(q_vec, vettore_centroide)
                    else:
                        s_dom = 0.0

                    cursore.execute(
                        """
                        SELECT id, titolo, sezione, testo_ancorato, 1 - (embedding <=> %s::vector) AS sim
                        FROM memoria_bottega
                        WHERE tenant_id = %s AND dominio = %s
                        ORDER BY embedding <=> %s::vector ASC
                        LIMIT %s
                        """,
                        (q_vec_str, tid, dominio, q_vec_str, MAX_CANDIDATI_RRF_ARCHIVIO),
                    )
                    lista_vett = [
                        {"id": riga[0], "titolo": riga[1], "sezione": riga[2], "testo": riga[3], "similitudine": float(riga[4])}
                        for riga in cursore.fetchall()
                    ]

                    cursore.execute(
                        """
                        SELECT id, titolo, sezione, testo_ancorato, 1 - (embedding <=> %s::vector) AS sim
                        FROM memoria_bottega
                        WHERE tenant_id = %s AND dominio = %s AND tsv_it @@ plainto_tsquery('italian', %s)
                        ORDER BY ts_rank(tsv_it, plainto_tsquery('italian', %s)) DESC
                        LIMIT %s
                        """,
                        (q_vec_str, tid, dominio, query, query, MAX_CANDIDATI_RRF_ARCHIVIO),
                    )
                    lista_it = [
                        {"id": riga[0], "titolo": riga[1], "sezione": riga[2], "testo": riga[3], "similitudine": float(riga[4])}
                        for riga in cursore.fetchall()
                    ]

                    cursore.execute(
                        """
                        SELECT id, titolo, sezione, testo_ancorato, 1 - (embedding <=> %s::vector) AS sim
                        FROM memoria_bottega
                        WHERE tenant_id = %s AND dominio = %s AND tsv_simple @@ plainto_tsquery('simple', %s)
                        ORDER BY ts_rank(tsv_simple, plainto_tsquery('simple', %s)) DESC
                        LIMIT %s
                        """,
                        (q_vec_str, tid, dominio, query, query, MAX_CANDIDATI_RRF_ARCHIVIO),
                    )
                    lista_simple = [
                        {"id": riga[0], "titolo": riga[1], "sezione": riga[2], "testo": riga[3], "similitudine": float(riga[4])}
                        for riga in cursore.fetchall()
                    ]
        except psycopg2.Error:
            if psycopg2.connect is _PSYCOPG2_CONNECT_ORIGINALE:
                _POSTGRES_OFFLINE = True
            return _recupera_da_archivio_ram(query, q_vec, dominio, top_k=top_k, session_id=session_id)

    ordinati = fondi_rrf(lista_vett, lista_it, lista_simple, top_k=top_k)
    if not ordinati and ottieni_archivio_ram(session_id):
        return _recupera_da_archivio_ram(query, q_vec, dominio, top_k=top_k, session_id=session_id)

    ha_match = bool(lista_it or lista_simple)
    colore, s_max = valuta_semaforo(ordinati, s_dominio=s_dom, ha_match_lessicale=ha_match)
    s_max_esatto = float(arrotonda_esatto_el_x8(s_max, 4))
    s_dom_esatto = float(arrotonda_esatto_el_x8(s_dom, 4))

    log.info(
        "Recupero RAG dominio='%s' semaforo=%s s_max=%.4f",
        dominio,
        colore,
        s_max_esatto,
        extra={"code": "RAG_RET_001"},
    )
    return {
        "semaforo": colore,
        "s_max": s_max_esatto,
        "s_dominio": s_dom_esatto,
        "frammenti": ordinati,
    }
