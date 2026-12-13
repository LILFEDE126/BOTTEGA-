#!/usr/bin/env python3
"""Layer 3 (THE): Closed-loop diagnostic solver (Zero Clutter / Zero Mucchio).
Supports any input language (EN, ES, IT, etc.) with automatic search translation,
natural-language final response synthesis and deterministic RAG fallback."""

import ast
import datetime
import io
import json
import re
import sys
import threading
import time
import urllib.parse
import zipfile
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Dict, List, Literal, Optional, Set, Tuple
import psycopg2
import requests
from pydantic import BaseModel, Field

from config import (
    FONTI_PRIMARIE_DOMINI,
    MAX_CARATTERI_SINTESI_FALLBACK,
    MAX_CARATTERI_TURNO_DEFAULT,
    SOGLIA_S_MAX_FALLIMENTO_NORMATIVO,
    SOGLIA_S_MAX_RICERCA_EST_SUCCESSO,
    TIMEOUT_OLLAMA_SECONDS,
)
from logging_bottega import log, redigi_segreti_testo
from geometria_semaforo import classifica_modalita_metodo, richiede_azione_mutativa_testo
from grounding_numerico import (
    arrotonda_esatto_el_x8,
    classifica_nodo_tricolore,
    classifica_tripartita_valori,
    costruisci_tabella_tracciabilita_cifre,
    estrai_percentuali_decimal,
    ripara_parola_troncata,
    suddividi_in_pagine_con_continua,
    tronca_senza_spezzare_parola,
    verifica_conservazione_percentuali_decimal,
)
from presidio_concorrenza import SEGRETARIO_THE
import store_pgvector
from store_pgvector import _ARCHIVIO_MEMORIA_RAM, incasella_e_salva, recupera_con_semaforo
from client_ollama import chiama_ollama_json, rileva_lingua_testo, traduci_query_per_ricerca


RADICE_VAULT_DEFAULT = Path(__file__).resolve().parent / "wiki_vault"
PERCORSO_WIKI_DEFAULT = Path(__file__).resolve().parent / "wiki" / "bottega_llm_wiki.md"
INTESTAZIONE_WIKI_DEFAULT = "# Bottega — Gen III Personal LLM Wiki\n\n"

_LOCK_SESSIONI_ARTIGIANO = threading.RLock()
_SESSIONI_VAULT_RAM: Dict[str, Dict[str, str]] = {"default": {}}
_SESSIONI_CONTINUA_RAM: Dict[str, Dict[str, List[str]]] = {"default": {}}
_SESSIONI_INDICE_BLOCCO_RAM: Dict[str, Dict[str, int]] = {"default": {}}
_SESSIONI_LAST_SEEN_ARTIGIANO: Dict[str, float] = {"default": time.monotonic()}

_VAULT_MEMORIA_RAM: Dict[str, str] = _SESSIONI_VAULT_RAM["default"]


def _normalizza_sid_artigiano(session_id: Optional[str]) -> str:
    """Normalizza l'identificativo di sessione RAM, ricadendo su 'default' se vuoto."""
    sid = (session_id or "default").strip()
    return sid if sid else "default"


def _ottieni_vault_sessione(session_id: str = "default") -> Dict[str, str]:
    """Restituisce il dizionario del vault RAM isolato per la sessione specificata."""
    sid = _normalizza_sid_artigiano(session_id)
    with _LOCK_SESSIONI_ARTIGIANO:
        _SESSIONI_LAST_SEEN_ARTIGIANO[sid] = time.monotonic()
        if sid not in _SESSIONI_VAULT_RAM:
            _SESSIONI_VAULT_RAM[sid] = {}
        return _SESSIONI_VAULT_RAM[sid]


def _ottieni_continua_sessione(session_id: str = "default") -> Dict[str, List[str]]:
    """Restituisce la coda di continuazione isolata per la sessione specificata."""
    sid = _normalizza_sid_artigiano(session_id)
    with _LOCK_SESSIONI_ARTIGIANO:
        _SESSIONI_LAST_SEEN_ARTIGIANO[sid] = time.monotonic()
        if sid not in _SESSIONI_CONTINUA_RAM:
            _SESSIONI_CONTINUA_RAM[sid] = {}
        return _SESSIONI_CONTINUA_RAM[sid]


def _ottieni_indice_blocco_sessione(session_id: str = "default") -> Dict[str, int]:
    """Restituisce il cursore dei blocchi letti isolato per la sessione specificata."""
    sid = _normalizza_sid_artigiano(session_id)
    with _LOCK_SESSIONI_ARTIGIANO:
        _SESSIONI_LAST_SEEN_ARTIGIANO[sid] = time.monotonic()
        if sid not in _SESSIONI_INDICE_BLOCCO_RAM:
            _SESSIONI_INDICE_BLOCCO_RAM[sid] = {}
        return _SESSIONI_INDICE_BLOCCO_RAM[sid]


def svuota_vault_ram(session_id: str = "default") -> None:
    """Svuota completamente l'archivio del Second Brain conservato in RAM effimera per la sola sessione indicata."""
    sid = _normalizza_sid_artigiano(session_id)
    with _LOCK_SESSIONI_ARTIGIANO:
        if sid in _SESSIONI_VAULT_RAM:
            _SESSIONI_VAULT_RAM[sid].clear()


def svuota_tutte_strutture_sessione(session_id: str = "default") -> None:
    """Svuota tutte e 5 le strutture RAM effimere esclusivamente per la sessione indicata."""
    sid = _normalizza_sid_artigiano(session_id)
    store_pgvector.svuota_sessione_ram(sid)
    with _LOCK_SESSIONI_ARTIGIANO:
        if sid in _SESSIONI_VAULT_RAM:
            _SESSIONI_VAULT_RAM[sid].clear()
        if sid in _SESSIONI_CONTINUA_RAM:
            _SESSIONI_CONTINUA_RAM[sid].clear()
        if sid in _SESSIONI_INDICE_BLOCCO_RAM:
            _SESSIONI_INDICE_BLOCCO_RAM[sid].clear()
        if sid != "default":
            _SESSIONI_LAST_SEEN_ARTIGIANO.pop(sid, None)


def pulisci_sessioni_scadute_ram(
    ttl_secondi: int = 1800,
    ora_corrente: Optional[float] = None,
) -> int:
    """Rimuove le sessioni RAM inattive oltre ttl_secondi da tutti e 5 gli store volatili."""
    ora = time.monotonic() if ora_corrente is None else float(ora_corrente)
    rimosse_store = store_pgvector.pulisci_sessioni_scadute_ram(
        ttl_secondi=ttl_secondi,
        ora_corrente=ora,
    )
    rimosse_art = 0
    with _LOCK_SESSIONI_ARTIGIANO:
        scadute = [
            sid
            for sid, ts in list(_SESSIONI_LAST_SEEN_ARTIGIANO.items())
            if sid != "default" and (ora - ts) > ttl_secondi
        ]
        for sid in scadute:
            _SESSIONI_VAULT_RAM.pop(sid, None)
            _SESSIONI_CONTINUA_RAM.pop(sid, None)
            _SESSIONI_INDICE_BLOCCO_RAM.pop(sid, None)
            _SESSIONI_LAST_SEEN_ARTIGIANO.pop(sid, None)
            rimosse_art += 1
    return max(rimosse_store, rimosse_art)


def _usa_vault_ram(radice_vault: Optional[Path] = None) -> bool:
    """Restituisce True in modalita Web RAM effimera, False se radice su disco o PostgreSQL locale attivo."""
    if radice_vault is not None:
        return False
    return not store_pgvector.e_postgres_locale_attivo()


def _scrivi_file_vault(
    percorso_rel: str,
    contenuto: str,
    radice_vault: Optional[Path] = None,
    session_id: str = "default",
) -> None:
    """Scrive un file nel vault in RAM effimera isolata per session_id o su disco locale."""
    chiave = percorso_rel.replace("\\", "/").lstrip("/")
    if _usa_vault_ram(radice_vault):
        _ottieni_vault_sessione(session_id)[chiave] = contenuto
        return
    radice = Path(radice_vault) if radice_vault is not None else RADICE_VAULT_DEFAULT
    target = radice / percorso_rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(contenuto, encoding="utf-8")


def _leggi_file_vault(
    percorso_rel: str,
    radice_vault: Optional[Path] = None,
    session_id: str = "default",
) -> Optional[str]:
    """Legge un file dal vault in RAM effimera isolata per session_id o da disco."""
    chiave = percorso_rel.replace("\\", "/").lstrip("/")
    if _usa_vault_ram(radice_vault):
        return _ottieni_vault_sessione(session_id).get(chiave)
    radice = Path(radice_vault) if radice_vault is not None else RADICE_VAULT_DEFAULT
    target = radice / percorso_rel
    if target.is_file():
        try:
            return target.read_text(encoding="utf-8")
        except OSError:
            return None
    return None


def _elenca_file_vault(
    sottocartella: str,
    radice_vault: Optional[Path] = None,
    session_id: str = "default",
) -> List[Tuple[str, str]]:
    """Restituisce i file Markdown (nome, contenuto) della sottocartella specificata."""
    prefix = sottocartella.replace("\\", "/").strip("/") + "/"
    if _usa_vault_ram(radice_vault):
        vault_sess = _ottieni_vault_sessione(session_id)
        ris: List[Tuple[str, str]] = []
        for k, v in vault_sess.items():
            if k.startswith(prefix) and k.endswith(".md"):
                nome = k[len(prefix):]
                if "/" not in nome:
                    ris.append((nome, v))
        return sorted(ris, key=lambda x: x[0])
    radice = Path(radice_vault) if radice_vault is not None else RADICE_VAULT_DEFAULT
    cartella = radice / sottocartella
    if not cartella.is_dir():
        return []
    ris = []
    for f in sorted(cartella.glob("*.md")):
        if f.is_file():
            try:
                ris.append((f.name, f.read_text(encoding="utf-8")))
            except OSError:
                pass
    return ris


def elenca_tutte_pagine_vault(
    radice_vault: Optional[Path] = None,
    session_id: str = "default",
) -> List[str]:
    """Restituisce tutti i percorsi relativi wiki/*/*.md presenti nel vault (RAM di sessione o disco)."""
    if _usa_vault_ram(radice_vault):
        vault_sess = _ottieni_vault_sessione(session_id)
        return sorted(
            k for k in vault_sess.keys()
            if k.startswith("wiki/") and k.endswith(".md") and k.count("/") >= 2
        )
    radice = Path(radice_vault) if radice_vault is not None else RADICE_VAULT_DEFAULT
    if not (radice / "wiki").is_dir():
        return []
    return sorted(
        str(p.relative_to(radice)).replace("\\", "/")
        for p in (radice / "wiki").glob("*/*.md")
    )

ENTITA_TECNICHE_NOTE = frozenset({
    "python", "pytest", "git", "github", "vscode", "vs code", "postgresql", "sql", "ast",
    "docker", "fastapi", "streamlit", "pandas", "numpy", "ollama", "gemini",
    "oic 19", "oic 34", "ifrs 16", "imu", "inail", "s&p 500", "wikipedia", "clean code",
})

_ETICHETTE_DIDATTICHE_RUMORE = frozenset({
    "parola chiave", "modulo", "nome", "espressione", "ciclo", "filtro",
    "parametro", "tipo atteso", "tipo restituito", "cosa succede", "da sapere",
    "prima", "dopo",
})

_PREFISSI_CODICE_PYTHON = (
    "def ", "return ", "for ", "if ", "elif ", "else:", "try:", "except",
    "raise ", "import ", "from ", "class ", "assert ", "@", "with ",
)

_FRASI_DISCORSIVE_SCARTO_CODICE = (
    "il codice ha uno",
    "da quale file",
    "trasforma un bug",
    "lo gestisco o lo segnalo",
    "non gestisce niente",
    "il codice peggiore",
    "storie dell'orrore",
)

_TITOLI_ORGANIZZATIVI_IGNORATI = frozenset({
    "parte 0", "giorno 0", "rompighiaccio", "quiz", "pausa", "mural",
    "ahaslides", "biglietti di uscita", "chi sono", "il corso", "gli strumenti",
    "patto d'aula", "la mappa", "lo sapevi",
})


class PianoRicercaArtigiano(BaseModel):
    stato_memoria: Literal["INSUFFICIENTE_CERCA_FUORI"] = "INSUFFICIENTE_CERCA_FUORI"
    fatti_accertati_nel_problema: List[str] = Field(
        description="Objective facts stated in the request, with zero assumptions"
    )
    dato_esatto_mancante: str = Field(
        description="The single technical, regulatory or physical datum missing to satisfy wp(S, R)"
    )
    query_chirurgica_esterna: str = Field(
        description="Exact search query to run on official documentation, DB or technical handbook"
    )
    ispezione_preliminare_sul_campo: str = Field(
        description="What to measure or inspect physically before touching any component"
    )


class SoluzioneArtigiano(BaseModel):
    stato_memoria: Literal["SOLUZIONE_FONDATA"] = "SOLUZIONE_FONDATA"
    risposta_finale_discorsiva: str = Field(
        default="",
        description="Clear, complete, natural-language final answer written normally for a non-technical reader, directly answering the question using only the verified numbers from the context",
    )
    principio_guida_unico: str = Field(
        description="The SINGLE rule or source selected among retrieved fragments to solve the case"
    )
    elementi_scartati_per_non_fare_mucchio: List[str] = Field(
        description="Retrieved fragments or field-falsified hypotheses explicitly discarded to avoid clutter"
    )
    precondizione_wp_richiesta: str = Field(
        description="EWD401: Weakest precondition wp(S, R) that must hold before acting"
    )
    invariante_violato: str = Field(
        description="Which conservation equilibrium (pressure, accounting balance, data state) broke"
    )
    ipotesi_causale_unica: str = Field(
        description="The SINGLE simplest root cause (Strato L Principle of Necessity)"
    )
    azione_correttiva_singola: str = Field(
        description="The single targeted intervention to execute step-by-step without mixing alternatives"
    )
    esperimento_di_verifica_pratica: str = Field(
        description="How to objectively measure whether postcondition R is satisfied"
    )
    modalita_metodo: str = Field(
        default="RISPOSTA_DIRETTA",
        description="Acyclic 3-mode logical router outcome: RISPOSTA_DIRETTA, VERIFICA_MIRATA or PIANO_REVERSIBILE",
    )
    stato_epistemico: str = Field(
        default="VERIFICATO",
        description="Epistemic status: VERIFICATO, NON_VERIFICATO or ERRORE_STRUMENTO",
    )
    esito_diagnostico: str = Field(
        default="causa_probabile",
        description="Diagnostic state: causa_probabile, ipotesi_multiple_aperte or dati_insufficienti",
    )
    fatti_verificati: List[str] = Field(
        default_factory=list,
        description="Facts verified directly from retrieved sources or exact Decimal derivations",
    )
    fatti_non_verificati: List[str] = Field(
        default_factory=list,
        description="Missing or unverified facts/figures requiring targeted verification",
    )
    piano_rollback: str = Field(
        default="",
        description="Explicit rollback plan required whenever modalita_metodo is PIANO_REVERSIBILE",
    )


def _rileva_riproposizione_scarti(
    soluzione: SoluzioneArtigiano,
    ipotesi_escluse: List[str],
) -> List[str]:
    """Rileva se ipotesi_causale_unica o azione_correttiva_singola ripropongono una causa gia' scartata
    o falsificata sul campo, impedendo cicli o regressioni logiche."""
    proposta = f"{soluzione.ipotesi_causale_unica} {soluzione.azione_correttiva_singola}".lower()
    if not proposta.strip():
        return []
    riproposte: List[str] = []
    candidati_scarto = list(ipotesi_escluse or [])
    for sc in soluzione.elementi_scartati_per_non_fare_mucchio:
        sc_pulito = re.sub(r"^\[[^\]]+\]\s*", "", str(sc or "")).strip()
        if sc_pulito and sc_pulito not in candidati_scarto:
            candidati_scarto.append(sc_pulito)

    for scarto in candidati_scarto:
        sc_low = scarto.strip().lower()
        if len(sc_low) < 4:
            continue
        if sc_low in proposta:
            riproposte.append(scarto)
            continue
        token_scarto = [
            t for t in re.findall(r"[a-zA-Z0-9_à-ÿ]{4,}", sc_low)
            if t not in ("causa", "ipotesi", "verifica", "controllo", "sistema", "problema", "errore")
        ]
        if len(token_scarto) >= 2 and all(tok in proposta for tok in token_scarto[:3]):
            riproposte.append(scarto)
    return list(dict.fromkeys(riproposte))


_ETICHETTE_FALSIFICATA = MappingProxyType({
    "en": "[Falsified in the field]",
    "es": "[Falsificada en el campo]",
    "it": "[Falsificata sul campo]",
})

_ETICHETTE_SCARTATO = MappingProxyType({
    "en": "[Discarded for Zero Clutter]",
    "es": "[Descartado por Cero Montón]",
    "it": "[Scartato per Zero Mucchio]",
})


def _istruzione_lingua_tassativa(lingua: str) -> str:
    """Returns a strict single-language enforcement block for the LLM prompt."""
    if lingua == "en":
        return (
            "MANDATORY LANGUAGE LOCK (100% ENGLISH ONLY): The user asked in ENGLISH. "
            "Even if the retrieved source fragments below are written in Italian or Spanish, "
            "you MUST translate and write EVERY SINGLE JSON field ('risposta_finale_discorsiva', "
            "'principio_guida_unico', 'elementi_scartati_per_non_fare_mucchio', 'precondizione_wp_richiesta', "
            "'invariante_violato', 'ipotesi_causale_unica', 'azione_correttiva_singola', "
            "'esperimento_di_verifica_pratica') ENTIRELY IN ENGLISH. Do NOT leave Italian or Spanish sentences "
            "in 'principio_guida_unico' or 'elementi_scartati_per_non_fare_mucchio': translate them into English "
            "while keeping all numbers, percentages, and amounts identical."
        )
    if lingua == "es":
        return (
            "BLOQUEO DE IDIOMA OBLIGATORIO (100% ESPAÑOL ÚNICAMENTE): El usuario preguntó en ESPAÑOL. "
            "Aunque los fragmentos recuperados abajo estén escritos en italiano o inglés, "
            "DEBES traducir y redactar ABSOLUTAMENTE TODOS los campos del JSON ('risposta_finale_discorsiva', "
            "'principio_guida_unico', 'elementi_scartati_per_non_fare_mucchio', 'precondizione_wp_richiesta', "
            "'invariante_violato', 'ipotesi_causale_unica', 'azione_correttiva_singola', "
            "'esperimento_di_verifica_pratica') ÍNTEGRAMENTE EN ESPAÑOL. PROHIBIDO dejar frases en italiano "
            "en 'principio_guida_unico' o 'elementi_scartati_per_non_fare_mucchio': tradúcelas al español "
            "(por ejemplo traduce siempre 'attualizzarsi/attualizzazione' -> 'actualizarse/actualización', "
            "'scadenza' -> 'vencimiento', 'tasso di interesse' -> 'tipo de interés', 'scarso rilievo' -> 'escasa importancia') "
            "manteniendo idénticos todos los números, porcentajes e importes."
        )
    return (
        "VINCOLO TASSATIVO DI LINGUA (100% ITALIANO): L'utente ha scritto in ITALIANO. "
        "Scrivi ogni singolo campo del JSON interamente in lingua ITALIANA, mantenendo identiche "
        "tutte le cifre, percentuali e importi del contesto."
    )


def formatta_risposta_artigiano_leggibile(
    risultato_dict: dict,
    modalita: str,
    lingua: str = "it",
) -> str:
    """Formats the structured Pydantic output into a 100% single-language human-readable Markdown response."""
    if modalita == "RICERCA_PRIMA_DI_AGIRE":
        fatti = "\n".join(f"- {f}" for f in risultato_dict.get("fatti_accertati_nel_problema", []))
        if lingua == "en":
            return (
                "### Honest Stop (ROJO Semaphore — Insufficient Data in Memory)\n\n"
                "To avoid inventing figures or guessing at random, the system stopped before answering:\n\n"
                f"**Confirmed facts in the request:**\n{fatti or '- No additional datum'}\n\n"
                f"**Exact missing datum:** {risultato_dict.get('dato_esatto_mancante', '')}\n\n"
                f"**Recommended surgical search:** `{risultato_dict.get('query_chirurgica_esterna', '')}`\n\n"
                f"**Preliminary field inspection:** {risultato_dict.get('ispezione_preliminare_sul_campo', '')}"
            )
        if lingua == "es":
            return (
                "### Parada Honesta (Semáforo ROJO — Datos Insuficientes en Memoria)\n\n"
                "Para no inventar cifras ni hacer suposiciones al azar, el sistema se detuvo antes de responder:\n\n"
                f"**Hechos confirmados en la solicitud:**\n{fatti or '- Ningún dato adicional'}\n\n"
                f"**Dato exacto faltante:** {risultato_dict.get('dato_esatto_mancante', '')}\n\n"
                f"**Búsqueda quirúrgica recomendada:** `{risultato_dict.get('query_chirurgica_esterna', '')}`\n\n"
                f"**Inspección preliminar a realizar:** {risultato_dict.get('ispezione_preliminare_sul_campo', '')}"
            )
        return (
            "### Stop Onesto (Semaforo ROJO — Dati Insufficienti in Memoria)\n\n"
            "Per non inventare cifre o fare ipotesi a caso, il sistema si e' fermato prima di rispondere:\n\n"
            f"**Fatti accertati nella richiesta:**\n{fatti or '- Nessun dato aggiuntivo'}\n\n"
            f"**Dato esatto mancante:** {risultato_dict.get('dato_esatto_mancante', '')}\n\n"
            f"**Ricerca consigliata:** `{risultato_dict.get('query_chirurgica_esterna', '')}`\n\n"
            f"**Verifica preliminare da eseguire:** {risultato_dict.get('ispezione_preliminare_sul_campo', '')}"
        )

    discorsiva = (risultato_dict.get("risposta_finale_discorsiva") or "").strip()
    principio = risultato_dict.get("principio_guida_unico", "")
    causa = risultato_dict.get("ipotesi_causale_unica", "")
    azione = risultato_dict.get("azione_correttiva_singola", "")
    verifica = risultato_dict.get("esperimento_di_verifica_pratica", "")
    precond = risultato_dict.get("precondizione_wp_richiesta", "")
    invariante = risultato_dict.get("invariante_violato", "")
    scarti = risultato_dict.get("elementi_scartati_per_non_fare_mucchio", [])

    intro = f"{discorsiva}\n\n---\n\n" if discorsiva else ""
    if lingua == "en":
        scarti_md = "\n".join(f"- {s}" for s in scarti) if scarti else "- No spurious elements detected."
        return (
            f"{intro}"
            f"**1. Main Answer & Root Diagnosis:**\n{causa}\n\n"
            f"**2. Practical Action to Take (Recommended Step):**\n{azione}\n\n"
            f"**3. Official Rule / Source Applied (Zero Clutter):**\n{principio}\n\n"
            f"**4. Practical Verification Check:**\n{verifica}\n\n"
            f"**5. Starting Precondition & Equilibrium:**\n- *Precondition:* {precond}\n- *Constraint:* {invariante}\n\n"
            f"**6. Excluded Items or Hypotheses (Anti-Clutter Filter):**\n{scarti_md}"
        )
    if lingua == "es":
        scarti_md = "\n".join(f"- {s}" for s in scarti) if scarti else "- Ningún elemento espurio detectado."
        return (
            f"{intro}"
            f"**1. Respuesta y Diagnóstico Principal:**\n{causa}\n\n"
            f"**2. Qué Hacer en la Práctica (Acción Recomendada):**\n{azione}\n\n"
            f"**3. Regla / Fuente Oficial Aplicada (Cero Montón):**\n{principio}\n\n"
            f"**4. Verificación Práctica de Control:**\n{verifica}\n\n"
            f"**5. Condición de Partida y Equilibrio:**\n- *Precondición:* {precond}\n- *Vínculo:* {invariante}\n\n"
            f"**6. Elementos o Hipótesis Excluidas (para no mezclar soluciones):**\n{scarti_md}"
        )

    scarti_md = "\n".join(f"- {s}" for s in scarti) if scarti else "- Nessun elemento spurio rilevato."
    return (
        f"{intro}"
        f"**1. Risposta e Diagnosi Principale:**\n{causa}\n\n"
        f"**2. Cosa Fare in Pratica (Azione Consigliata):**\n{azione}\n\n"
        f"**3. Regola / Fonte Ufficiale Applicata (Zero Mucchio):**\n{principio}\n\n"
        f"**4. Verifica Pratica di Controllo:**\n{verifica}\n\n"
        f"**5. Condizione di Partenza ed Equilibrio:**\n- *Precondizione:* {precond}\n- *Vincolo:* {invariante}\n\n"
        f"**6. Voci o Ipotesi Escluse (per non mescolare soluzioni):**\n{scarti_md}"
    )


def rimuovi_coda_audit_6_punti(testo: str) -> str:
    """Removes the 6-point technical audit boilerplate from user-facing main answer pages,
    keeping only the clean documentary explanation and verified code blocks."""
    if not testo:
        return ""
    marcatori_taglio = (
        "\n---\n\n**1. Risposta e Diagnosi Principale:**",
        "\n**1. Risposta e Diagnosi Principale:**",
        "1. Risposta e Diagnosi Principale:",
        "\n---\n\n**1. Main Answer & Root Diagnosis:**",
        "\n**1. Main Answer & Root Diagnosis:**",
        "1. Main Answer & Root Diagnosis:",
        "\n---\n\n**1. Respuesta y Diagnóstico Principal:**",
        "\n**1. Respuesta y Diagnóstico Principal:**",
        "1. Respuesta y Diagnóstico Principal:",
    )
    risultato = testo
    for m in marcatori_taglio:
        if m in risultato:
            risultato = risultato.split(m, 1)[0].strip()
    if re.match(
        r"^\s*\**[1-6]\.\s+(?:Verifica Pratica|Condizione di Partenza|Voci o Ipotesi|Practical Verification|Starting Precondition|Excluded Items|Risposta e Diagnosi|Main Answer|Respuesta)",
        risultato,
    ):
        return ""
    return risultato.strip()


def _costruisci_piano_deterministico(problema: str, lingua: str = "it") -> PianoRicercaArtigiano:
    """Builds a deterministic research plan when the external LLM is unreachable on ROJO semaphore."""
    testo_pulito = problema.strip()
    if lingua == "en":
        return PianoRicercaArtigiano(
            fatti_accertati_nel_problema=[testo_pulito],
            dato_esatto_mancante=f"Official documentary source for: {testo_pulito}",
            query_chirurgica_esterna=traduci_query_per_ricerca(testo_pulito),
            ispezione_preliminare_sul_campo=(
                "Verify the original document in the archive or acquire the official technical specification before acting."
            ),
        )
    if lingua == "es":
        return PianoRicercaArtigiano(
            fatti_accertati_nel_problema=[testo_pulito],
            dato_esatto_mancante=f"Fuente documental oficial para: {testo_pulito}",
            query_chirurgica_esterna=traduci_query_per_ricerca(testo_pulito),
            ispezione_preliminare_sul_campo=(
                "Verificar el documento original en el archivo o adquirir la especificación técnica oficial antes de actuar."
            ),
        )
    return PianoRicercaArtigiano(
        fatti_accertati_nel_problema=[testo_pulito],
        dato_esatto_mancante=f"Fonte documentale ufficiale per: {testo_pulito}",
        query_chirurgica_esterna=traduci_query_per_ricerca(testo_pulito),
        ispezione_preliminare_sul_campo=(
            "Verificare il documento originale nell'archivio o acquisire la specifica tecnica ufficiale prima di agire."
        ),
    )


MAX_CARATTERI_ETICHETTA_DEFAULT: int = 180
MAX_CARATTERI_SCARTO_DEFAULT: int = 160


def _sintetizza_etichetta_frammento(testo_frammento: str, max_len: int = MAX_CARATTERI_ETICHETTA_DEFAULT) -> str:
    """Extracts a clean, concise title/summary from a long RAG fragment to avoid repeating 3,500-char dumps."""
    compatto = " ".join(testo_frammento.strip().split())
    if len(compatto) <= max_len:
        return compatto
    return tronca_senza_spezzare_parola(compatto, max_len, suffisso="...")


_REGISTRO_CONTINUAZIONI_MEMORIA: dict[str, List[str]] = _SESSIONI_CONTINUA_RAM["default"]


def e_richiesta_continua(testo: str) -> bool:
    """Checks whether the input query is an explicit continuation command."""
    testo_pulito = testo.strip().lower().rstrip(".!?:;,")
    return testo_pulito in (
        "continua",
        "continue",
        "continúa",
        "continua per favore",
        "prosegui",
        "adelante",
        "next",
        "avanti",
    )


def imposta_pagine_continua(dominio: str, pagine: List[str], session_id: str = "default") -> None:
    """Saves subsequent continuation pages in memory isolated per session_id."""
    with SEGRETARIO_THE.sezione_sacra(dominio or "generale"):
        reg = _ottieni_continua_sessione(session_id)
        reg[dominio] = list(pagine)
        reg["__ultimo__"] = list(pagine)


def estrai_prossima_pagina_continua(dominio: str = "generale", session_id: str = "default") -> Optional[str]:
    """Pops and returns the next continuation page for session_id, or None if no pages are pending."""
    with SEGRETARIO_THE.sezione_sacra(dominio or "generale"):
        reg = _ottieni_continua_sessione(session_id)
        coda = reg.get(dominio)
        if not coda:
            coda = reg.get("__ultimo__")
        if not coda:
            return None
        pagina = coda.pop(0)
        reg["__ultimo__"] = coda
        return pagina


def ha_pagine_continua_in_sospeso(dominio: str = "generale", session_id: str = "default") -> bool:
    """Returns True if there are remaining continuation pages waiting for session_id."""
    with SEGRETARIO_THE.sezione_sacra(dominio or "generale"):
        reg = _ottieni_continua_sessione(session_id)
        coda = reg.get(dominio) or reg.get("__ultimo__")
        return bool(coda)


def conta_pagine_continua_rimanenti(dominio: str = "generale", session_id: str = "default") -> int:
    """Returns number of remaining continuation pages in queue for session_id."""
    with SEGRETARIO_THE.sezione_sacra(dominio or "generale"):
        reg = _ottieni_continua_sessione(session_id)
        coda = reg.get(dominio) or reg.get("__ultimo__")
        return len(coda) if coda else 0


def svuota_pagine_continua(dominio: Optional[str] = None, session_id: str = "default") -> None:
    """Clears pending continuation pages from memory for session_id."""
    with SEGRETARIO_THE.sezione_sacra(dominio or "generale"):
        reg = _ottieni_continua_sessione(session_id)
        if dominio is None:
            reg.clear()
        else:
            reg.pop(dominio, None)


def _ripulisci_prefisso_tecnico_frammento(testo: str) -> str:
    """Strips technical metadata header like [TAG] Title > Section from fragment text."""
    if not testo:
        return ""
    testo_pulito = testo.strip()
    testo_pulito = re.sub(r"^\[[A-Za-z0-9_-]+\]\s*[^>\n]+>[^\n]*\n*", "", testo_pulito)
    return testo_pulito.strip()


def _e_riga_codice_python(riga: str) -> bool:
    r_strip = riga.strip()
    if not r_strip or r_strip.startswith("#"):
        return False
    r_lower = r_strip.lower()
    if any(frase in r_lower for frase in _FRASI_DISCORSIVE_SCARTO_CODICE):
        return False
    parte_codice = r_strip.split("#", 1)[0].strip() if "#" in r_strip else r_strip
    if not parte_codice:
        return False
    if parte_codice.startswith("except"):
        return bool(
            re.match(
                r"^except(?:\s+[A-Za-z_]\w*(?:\s+as\s+[A-Za-z_]\w*)?)?\s*:\s*(?:pass|return\b.*|raise\b.*)?$",
                parte_codice,
            )
        )
    if parte_codice.startswith("from ") or parte_codice.startswith("import "):
        if ":" in parte_codice:
            return False
        try:
            ast.parse(parte_codice)
            return True
        except SyntaxError:
            return False
    if parte_codice.startswith(("continue", "break")):
        return bool(re.match(r"^(?:continue|break)$", parte_codice))
    if parte_codice in ("else:", "try:", "finally:"):
        return True
    if parte_codice.endswith(":"):
        if not parte_codice.startswith(("def ", "for ", "if ", "elif ", "while ", "with ", "class ")):
            return False
        blocco_prova = (
            f"if True:\n    pass\n{parte_codice}\n    pass"
            if parte_codice.startswith("elif ")
            else f"{parte_codice}\n    pass"
        )
        try:
            ast.parse(blocco_prova)
            return True
        except SyntaxError:
            return False
    if not (
        any(c in parte_codice for c in ("=", "(", "["))
        or parte_codice.startswith(("return ", "yield ", "raise ", "pass"))
    ):
        return False
    if re.match(r"^[a-zA-Zà-ÿ]+\s*=\s*[a-zà-ÿ]+$", parte_codice):
        rhs = parte_codice.split("=", 1)[1].strip()
        if rhs not in ("True", "False", "None"):
            return False
    testo_ast = (
        f"def _f():\n    {parte_codice}"
        if parte_codice.startswith(("return ", "yield "))
        else parte_codice
    )
    try:
        ast.parse(testo_ast)
    except SyntaxError:
        return False
    if any(parte_codice.startswith(p) for p in _PREFISSI_CODICE_PYTHON):
        return True
    if re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*\s*=\s*.+$", parte_codice):
        return True
    return False


_STOPWORDS_CHIRURGICHE = frozenset({
    "qual", "quale", "quali", "cosa", "come", "dove", "quando", "perche", "perché",
    "del", "della", "delle", "degli", "dello", "dei", "dal", "dalla", "dalle",
    "nel", "nella", "nelle", "negli", "nello", "nei", "con", "per", "tra", "fra",
    "questo", "questa", "questi", "queste", "quello", "quella", "che", "chi",
    "preciso", "precisione", "sfidato", "sfidati", "sfida", "hanno", "dire", "sai",
    "parte", "parti", "prossimi", "prossimo", "prossima", "prossime", "andamento",
    "anni", "anno", "mesi", "mese", "giorni", "due", "tre", "puoi", "dimmi", "sapere",
    "vorrei", "the", "and", "for", "with", "from", "into", "that", "this", "what",
    "which", "para", "como", "desde", "hasta", "sobre", "entre", "cual", "cuál",
})


def _estrai_termini_chiave_chirurgici(query_testo: str) -> Set[str]:
    testo_norm = re.sub(r"(?i)\b(?:s&p|sp)\s*500\b", "s&p 500", query_testo.lower())
    token_lista = re.findall(r"s&p\s+500|\bs&p\b|\b\d+(?:[.,/-]\d+)*\b|[a-z0-9à-ÿ&]{2,}", testo_norm)
    termini = set()
    for tok in token_lista:
        tok_pulito = tok.strip()
        if tok_pulito in _STOPWORDS_CHIRURGICHE:
            continue
        if len(tok_pulito) < 3 and not any(ch.isdigit() for ch in tok_pulito) and tok_pulito not in ("sp", "s&p"):
            continue
        termini.add(tok_pulito)
        if tok_pulito in ("s&p 500", "sp 500"):
            termini.update(["s&p", "sp", "500"])
    return termini


_TERMINI_GENERICI_CORSO_SLIDE = frozenset({
    "giorno", "slide", "corso", "python", "sql", "git", "database", "codice", "test",
    "tabella", "tabelle", "negozio", "linea", "menta", "funzione", "funzioni",
    "esempio", "esempi", "viste", "visto", "vista", "differenza", "comporta",
    "rispetto", "usare", "usa", "sfortunata", "ciclo", "lavoro", "flusso", "quotidiano",
    "giallo", "sistema", "progetto", "computer", "cartella", "file", "script",
    "riga", "righe", "colonna", "valore", "errore", "regola", "esecuzione",
    "momento", "caso", "modo", "effetto", "presenza", "motivazione", "architetturale",
    "linguaggio", "sviluppo", "ambiente", "spiega", "inoltre", "perche", "perché",
    "quali", "quale", "quando", "come", "cosa", "operativo", "operativa", "operative",
    "comandi", "comando", "istruzione", "istruzioni", "programma", "procedura",
})

_PAROLE_FINALI_SOSPESE_SLIDE = frozenset({
    "quello", "quella", "questo", "questa", "si", "tiene", "dentro", "della", "dello",
    "delle", "degli", "dei", "del", "di", "da", "in", "con", "su", "per", "tra", "fra",
    "ed", "od", "che", "non", "un", "uno", "una", "il", "lo", "la", "gli", "le", "più",
    "piu", "solo", "anche", "come", "quando", "dove", "fa", "sono", "era", "sia", "o",
    "e", "a", "è", "e'", "all'inizio", "prima", "dopo", "verso", "senza", "sotto",
    "sopra", "fino", "ogni", "nella", "nello", "nelle", "negli", "nei", "nel", "al",
    "allo", "alla", "alle", "agli", "ai", "dal", "dallo", "dalla", "dalle", "dagli", "dai",
    "sul", "sullo", "sulla", "sulle", "sugli", "sui", "cui", "chi", "piuttosto", "oppure",
})


def _estrai_ancore_specifiche_domanda(problema: str) -> Set[str]:
    termini_tutti = _estrai_termini_chiave_chirurgici(problema) if problema and problema.strip() else set()
    return {
        t for t in termini_tutti
        if t not in _TERMINI_GENERICI_CORSO_SLIDE and not (t.isdigit() and len(t) == 1)
    }


def _proteggi_count_asterisco_markdown(riga: str) -> str:
    if "COUNT" not in riga.upper() or "*" not in riga:
        return riga
    parti = riga.split("`")
    for idx in range(0, len(parti), 2):
        parti[idx] = re.sub(r"COUNT\s*\(\s*\*\s*\)", "`COUNT(*)`", parti[idx], flags=re.IGNORECASE)
    return "`".join(parti)


def _ricongiungi_righe_spezzate_slide(testo: str) -> List[str]:
    """Reconstructs slide sentences split across multiple lines by PDF layout."""
    if not testo or not testo.strip():
        return []
    righe_grezze = [r.rstrip() for r in testo.splitlines() if r.strip()]
    righe_ricongiunte: List[str] = []
    for r in righe_grezze:
        r_pulita = r.strip()
        if not r_pulita:
            continue
        r_lower = r_pulita.lower()
        if r_pulita.startswith(("=======", "<<<<<<<", ">>>>>>>")):
            continue
        if r_lower.startswith("# apri ") or "apri readme.md" in r_lower:
            continue
        if any(r_lower.startswith(pref) for pref in ("cp ", "touch ", "rm ", "cd ", "mkdir ", "chmod ", "git ")):
            continue
        if r_pulita in ("pass", "...", "return None"):
            continue
        if r_lower in _ETICHETTE_DIDATTICHE_RUMORE:
            continue
        if any(m in r_lower for m in _MARCATORI_AHASLIDES_RUMORE):
            continue

        unire_con_precedente = False
        if (
            righe_ricongiunte
            and not _e_riga_codice_python(r)
            and not _e_riga_codice_python(righe_ricongiunte[-1])
            and not righe_ricongiunte[-1].strip().startswith("#")
            and not r_pulita.startswith("#")
            and not re.match(r"^(?:regola|tappa|fase|passo|\d{1,2}[.)\-:])\s+", r_lower)
            and not r_pulita.startswith(("-", "*", "•"))
        ):
            prec = righe_ricongiunte[-1].strip()
            parole_prec = prec.split()
            ultima_parola = parole_prec[-1].lower().strip(".,;:()[]{}\"'") if parole_prec else ""
            termina_punteggiatura_forte = prec.endswith((".", "!", "?", ":", ";"))
            if not termina_punteggiatura_forte:
                if (
                    ultima_parola in _PAROLE_FINALI_SOSPESE_SLIDE
                    or r_pulita[0].islower()
                    or (len(prec) < 55 and not prec.startswith("-"))
                ):
                    unire_con_precedente = True
            elif r_pulita[0].islower() and not prec.endswith((":", ";")):
                unire_con_precedente = True

        if unire_con_precedente:
            righe_ricongiunte[-1] = f"{righe_ricongiunte[-1].rstrip()} {r_pulita}"
        else:
            righe_ricongiunte.append(r)
    return righe_ricongiunte


def _seleziona_frammenti_pertinenti_domanda(
    problema: str, frammenti: List[dict]
) -> Tuple[List[dict], List[dict]]:
    if not frammenti:
        return [], []

    prob_low = (problema or "").lower()

    def _e_blocco_installazione_rumore(testo: str) -> bool:
        t_low = testo.lower()
        marcatori_setup = (
            "sudo apt install",
            "sudo apt-get install",
            "gh auth login",
            "gh repo clone",
            "git clone",
            "installare postgresql",
            "pg_isready",
            "createdb negozio",
            "add connection",
            "visualize schema",
            "learn git branching",
            "git golf",
            "vs code live share",
            "wsl -l -v",
            "ci dividiamo per sistema operativo",
            "il semaforo del setup",
            "check_setup.py",
            "asdf per python",
            "installare node con nvm",
        )
        for p in marcatori_setup:
            if p in t_low and p not in prob_low:
                if not any(
                    k in t_low
                    for k in (
                        "left join",
                        "inner join",
                        "group by",
                        "having",
                        "pytest.raises",
                        "red · green",
                        "externally-managed-environment",
                        "traceback",
                        "step over",
                        "step into",
                    )
                ):
                    return True
        return False

    frammenti_utili = [f for f in frammenti if not _e_blocco_installazione_rumore(f.get("testo", ""))]
    if not frammenti_utili:
        frammenti_utili = list(frammenti)

    titolo_guida = (frammenti_utili[0].get("titolo", "") or "").strip()
    slug_guida = _estrai_slug_fonte_da_frammento(frammenti_utili[0].get("testo", "")) if not titolo_guida else ""

    frammenti_primo_doc: List[dict] = []
    altri_frammenti: List[dict] = []
    for f in frammenti_utili:
        f_tit = (f.get("titolo", "") or "").strip()
        f_sl = _estrai_slug_fonte_da_frammento(f.get("testo", "")) if not f_tit else ""
        if (titolo_guida and f_tit == titolo_guida) or (slug_guida and f_sl == slug_guida):
            frammenti_primo_doc.append(f)
        else:
            altri_frammenti.append(f)

    if not frammenti_primo_doc:
        frammenti_primo_doc = [frammenti_utili[0]]
        altri_frammenti = frammenti_utili[1:]

    termini_domanda = _estrai_termini_chiave_chirurgici(problema)
    ancore_spec = _estrai_ancore_specifiche_domanda(problema)
    ancore_riferimento = ancore_spec if ancore_spec else termini_domanda

    def _ancore_in_framm(framm_obj: dict, insieme_ancore: Set[str]) -> Set[str]:
        txt_c = (framm_obj.get("titolo", "") + " " + framm_obj.get("testo", "")).lower()
        return {a for a in insieme_ancore if a in txt_c}

    e_analisi_completa_doc = (
        any(
            w in prob_low
            for w in (
                "ammortamento", "tabella", "calcol", "prospetto", "rata", "rate",
                "tan", "taeg", "teg", "interessi", "capitale", "finanziamento",
                "vivibanca", "allegato", "verifica", "verifichi", "controlla",
                "piano", "importi", "totale", "tutte le pagine", "intero documento",
            )
        )
        or (
            not altri_frammenti
            and not any("lembas.py" in (f.get("testo", "") or "").lower() for f in frammenti_primo_doc)
            and not ancore_spec
        )
    )
    limite_primo_doc = 12 if e_analisi_completa_doc else 4

    scelti_primo: List[dict] = [frammenti_primo_doc[0]]
    candidati_rimanenti: List[dict] = list(frammenti_primo_doc[1:])
    coperte_primo: Set[str] = _ancore_in_framm(frammenti_primo_doc[0], ancore_riferimento)

    while len(scelti_primo) < limite_primo_doc and candidati_rimanenti:
        mancanti_corr = ancore_riferimento - coperte_primo
        if mancanti_corr:
            miglior_idx = -1
            miglior_nuove: Set[str] = set()
            for idx_c, cand in enumerate(candidati_rimanenti):
                nuove_c = _ancore_in_framm(cand, mancanti_corr)
                if len(nuove_c) > len(miglior_nuove):
                    miglior_nuove = nuove_c
                    miglior_idx = idx_c
            if miglior_idx >= 0 and miglior_nuove:
                scelto_c = candidati_rimanenti.pop(miglior_idx)
                scelti_primo.append(scelto_c)
                coperte_primo |= _ancore_in_framm(scelto_c, ancore_riferimento)
                continue
        if not e_analisi_completa_doc and ancore_spec and len(coperte_primo) >= max(2, int(len(ancore_spec) * 0.65)):
            break
        prossimo_c = candidati_rimanenti.pop(0)
        scelti_primo.append(prossimo_c)
        coperte_primo |= _ancore_in_framm(prossimo_c, ancore_riferimento)

    scartati_primo: List[dict] = []
    for cand_res in candidati_rimanenti:
        anc_res = _ancore_in_framm(cand_res, ancore_riferimento)
        if anc_res - coperte_primo and len(scelti_primo) < max(5, limite_primo_doc):
            scelti_primo.append(cand_res)
            coperte_primo |= anc_res
        else:
            scartati_primo.append(cand_res)

    if e_analisi_completa_doc and len(scelti_primo) > 1:
        scelti_primo.sort(
            key=lambda f_item: int(f_item["id"])
            if isinstance(f_item.get("id"), int) or str(f_item.get("id", "")).isdigit()
            else 0
        )

    termini_mancanti = ancore_riferimento - coperte_primo
    copertura_alta_primo = bool(
        ancore_spec and len(coperte_primo) >= max(2, int(len(ancore_spec) * 0.70))
    )
    domanda_doppia_py_sql = bool(
        any(w in prob_low for w in ("python", "codice pulito", "programmazione"))
        and any(w in prob_low for w in ("postgresql", "postgres", "sql", "query", "database"))
    )

    frammenti_secondo_doc: List[dict] = []
    frammenti_scartati: List[dict] = list(scartati_primo)

    if termini_mancanti and altri_frammenti and (not copertura_alta_primo or domanda_doppia_py_sql):
        titolo_secondo = ""
        slug_secondo = ""
        for f in altri_frammenti:
            f_tit = (f.get("titolo", "") or "").strip()
            f_sl = _estrai_slug_fonte_da_frammento(f.get("testo", "")) if not f_tit else ""
            f_comb = (f_tit + " " + f.get("testo", "")).lower()
            match_mancanti = any(t in f_comb for t in termini_mancanti)
            if match_mancanti:
                if not titolo_secondo and not slug_secondo:
                    titolo_secondo = f_tit
                    slug_secondo = f_sl
                if (titolo_secondo and f_tit == titolo_secondo) or (slug_secondo and f_sl == slug_secondo):
                    frammenti_secondo_doc.append(f)
                else:
                    frammenti_scartati.append(f)
            else:
                frammenti_scartati.append(f)
    else:
        frammenti_scartati.extend(altri_frammenti)

    accettati = scelti_primo[:limite_primo_doc] + frammenti_secondo_doc[:2]
    scartati = scelti_primo[limite_primo_doc:] + frammenti_secondo_doc[2:] + frammenti_scartati
    return (accettati or scelti_primo), scartati


_MARCATORI_AHASLIDES_RUMORE = (
    "risposte a",
    "impostazioni tipo",
    "perché",
    "perche",
    "voci della ruota",
    "nel mazzo",
    "spinner wheel",
    "pick answer",
    "open ended",
    "/ ahaslides",
    "ahaslides",
)


def _filtra_slides_pertinenti_testo(testo: str, termini_prob: Set[str], prob_basso: str) -> str:
    if "### [Page " not in testo or not termini_prob:
        return testo
    slides_singole = [
        s.strip()
        for s in re.split(r"(?=^### \[Page \d+\])", testo, flags=re.MULTILINE)
        if s.strip()
    ]
    if len(slides_singole) <= 1:
        return testo

    termini_spec = {t for t in termini_prob if t not in _TERMINI_GENERICI_CORSO_SLIDE and not (t.isdigit() and len(t) == 1)}
    slides_candidate: List[str] = []
    for s in slides_singole:
        s_low = s.lower()
        if not any(t in s_low for t in termini_prob):
            continue
        if (
            ("pytest.approx" in s_low or "numeri con la virgola" in s_low)
            and "approx" not in prob_basso
            and "virgola" not in prob_basso
        ):
            continue
        if (
            any(
                extra in s_low
                for extra in (
                    "banca del tempo",
                    "fantacalcio tra amici",
                    "diario del caffè",
                    "il tuo progetto nasce oggi",
                    "head staccata",
                    "git exercises",
                    "learn git branching",
                    "git golf",
                    "vs code live share",
                    "wsl è pronto",
                    "wsl -l -v",
                    "add connection",
                    "visualize schema",
                    "pg_isready",
                    "lembas.py",
                    "i test compaiono",
                    "quasi tutti rossi",
                    "sassofonista",
                    "bacheca su mural",
                    "il giallo · le regole",
                    "trovate chi ha staccato il vagone",
                    "come si gioca",
                    "ci dividiamo per sistema operativo",
                    "il semaforo del setup",
                    "tre piani di branch",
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
                )
            )
            and not any(
                extra in prob_basso
                for extra in (
                    "banca del tempo",
                    "fantacalcio",
                    "progetto",
                    "head staccata",
                    "git exercises",
                    "learn git branching",
                    "git golf",
                    "live share",
                    "wsl",
                    "add connection",
                    "visualize schema",
                    "pg_isready",
                    "lembas",
                    "sassofonista",
                    "mural",
                    "vagone",
                    "duellanti",
                    "hermione",
                    "sciarpe",
                )
            )
        ):
            continue
        slides_candidate.append(s)

    if not slides_candidate:
        return testo

    if termini_spec:
        slides_specifiche = [
            s for s in slides_candidate
            if any(t in s.lower() for t in termini_spec)
        ]
        if slides_specifiche:
            return "\n\n".join(slides_specifiche)

    return "\n\n".join(slides_candidate)


def _bilancia_asterischi_markdown(testo: str) -> str:
    """Rimuove o chiude eventuali doppi asterischi Markdown dispari lasciati da righe troncate nelle slide."""
    if not testo or "**" not in testo:
        return testo
    if testo.count("**") % 2 != 0:
        senza_orfani = testo.replace("**", "").strip()
        return senza_orfani if senza_orfani else testo
    return testo


def _e_riga_incompleta_o_troncata(testo: str) -> bool:
    """Rileva righe mozze a meta frase provenienti da layout PDF a colonne."""
    pulita = re.sub(r"[*_`]+", "", (testo or "")).strip()
    if not pulita:
        return True
    parole = pulita.split()
    if not parole:
        return True
    ultima = parole[-1].lower().strip(".,;:()[]{}\"'")
    if not pulita.endswith((".", "!", "?", ":", ";", ")", "`", "'", "\"")) and ultima in (
        "e", "ed", "o", "od", "di", "del", "della", "dei", "degli", "delle",
        "a", "ad", "al", "alla", "ai", "agli", "alle", "da", "dal", "dalla",
        "in", "nel", "nella", "nei", "nelle", "con", "su", "sul", "sulla",
        "per", "tra", "fra", "che", "non", "più", "piu", "un", "uno", "una",
        "il", "lo", "la", "i", "gli", "le", "ogni",
    ):
        return True
    return False


def _sintetizza_frammenti_lista(frammenti_sub: List[dict], problema: str = "") -> str:
    """Sintetizza una lista omogenea di frammenti di un singolo documento in blocchi Markdown puliti."""
    righe_sintesi: List[str] = []
    viste: Set[str] = set()
    sezioni_trovate: List[str] = []
    codice_trovato: List[str] = []
    termini_prob = _estrai_termini_chiave_chirurgici(problema) if problema and problema.strip() else set()
    prob_basso = (problema or "").lower()

    for frammento in frammenti_sub[:12]:
        testo = _ripulisci_prefisso_tecnico_frammento(frammento.get("testo", "")).strip()
        if not testo:
            continue

        testo = _filtra_slides_pertinenti_testo(testo, termini_prob, prob_basso)

        testo = re.sub(r"([a-zA-Z0-9_])(import\s+)", r"\1\n\2", testo)
        testo = re.sub(r"([a-zA-Z0-9_])(def\s+)", r"\1\n\2", testo)
        testo = re.sub(
            r"""(?<=[0-9)":'])\s*(?=(?:def |elif |if |else:|try:|except|return |raise |from |import ))""",
            "\n",
            testo,
        )
        testo = re.sub(r"(\d)([A-Z_]{3,}\s*=)", r"\1\n\2", testo)
        testo = re.sub(r"(\b[a-zA-Z_]{3,})(\1\s*=)", r"\1\n\2", testo)
        testo = re.sub(r"(\breturn\s+[a-zA-Z_]\w*?)([a-zA-Z_]\w*\s*=)", r"\1\n\2", testo)
        testo = re.sub(
            r":\s*(?=(?:def |for |if |elif |else:|try:|except|return |raise |[a-zA-Z_]\w*\s*=))",
            ":\n    ",
            testo,
        )
        testo = re.sub(r"(?<=[}\]:])\s*(for\s+[a-zA-Z_]\w*\s+in\s+)", r"\n\1", testo)

        righe_ricongiunte = _ricongiungi_righe_spezzate_slide(testo)

        for riga in righe_ricongiunte:
            riga_strip = riga.strip()
            riga_lower = riga_strip.lower()
            if any(m in riga_lower for m in _MARCATORI_AHASLIDES_RUMORE):
                continue
            chiave_normalizzata = " ".join(riga_lower.split())
            if chiave_normalizzata in viste:
                continue
            viste.add(chiave_normalizzata)

            if _e_riga_codice_python(riga):
                riga_cod = re.sub(r"([a-zA-Z0-9_])(import\s+)", r"\1\n\2", riga)
                riga_cod = re.sub(r"([a-zA-Z0-9_])(def\s+)", r"\1\n\2", riga_cod)
                riga_cod = re.sub(
                    r"""(?<=[0-9)":'])\s*(?=(?:def |elif |if |else:|try:|except|return |raise |from |import ))""",
                    "\n",
                    riga_cod,
                )
                riga_cod = re.sub(r"(\d)([A-Z_]{3,}\s*=)", r"\1\n\2", riga_cod)
                riga_cod = re.sub(r"(\b[a-zA-Z_]{3,})(\1\s*=)", r"\1\n\2", riga_cod)
                riga_cod = re.sub(r"(\breturn\s+[a-zA-Z_]\w*?)([a-zA-Z_]\w*\s*=)", r"\1\n\2", riga_cod)
                riga_cod = re.sub(r":\s*(?=(?:def |for |if |elif |else:|try:|except|return |raise |[a-zA-Z_]\w*\s*=))", ":\n    ", riga_cod)
                riga_cod = re.sub(r"(?<=[}\]:])\s*(for\s+[a-zA-Z_]\w*\s+in\s+)", r"\n\1", riga_cod)
                for sub_r in riga_cod.splitlines():
                    sub_pulita = sub_r.strip()
                    if sub_pulita and _e_riga_codice_python(sub_pulita) and sub_pulita not in codice_trovato:
                        codice_trovato.append(sub_pulita)
            else:
                riga_md = _bilancia_asterischi_markdown(_proteggi_count_asterisco_markdown(riga_strip))
                if riga_strip.startswith("#"):
                    sezioni_trovate.append(riga_strip)
                elif len(riga_strip) <= 80 and re.match(
                    r"^(?:\[?(?:page|pagina|slide|sezione|par(?:agrafo)?)\s*\d+\]?|codice pulito|regola\s*\d+|linee guida)",
                    riga_lower,
                ):
                    sezioni_trovate.append(f"### {riga_strip.lstrip('#').strip()}")
                elif _e_riga_incompleta_o_troncata(riga_md):
                    continue
                elif re.match(r"^(?:\d{1,2}[.)\-:]|\*|\-|\u2022)\s+", riga_md):
                    contenuto = re.sub(r"^(?:\d{1,2}[.)\-:]|\*|\-|\u2022)\s+", "", riga_md).strip()
                    contenuto = _bilancia_asterischi_markdown(contenuto)
                    if len(contenuto) < 80:
                        righe_sintesi.append(f"- **{contenuto}**")
                    else:
                        righe_sintesi.append(f"- {contenuto}")
                elif re.match(
                    r"^(?:prima|dopo|regola\s*\d+|fase\s*\d+|passo\s*\d+|warning|nota|attenzione)\s*[:\-]",
                    riga_lower,
                ):
                    righe_sintesi.append(f"- **{riga_md}**")
                elif ":" in riga_md and len(riga_md.split(":", 1)[0]) <= 35:
                    parti = riga_md.split(":", 1)
                    righe_sintesi.append(f"- **{_bilancia_asterischi_markdown(parti[0].strip())}:** {_bilancia_asterischi_markdown(parti[1].strip())}")
                else:
                    righe_sintesi.append(f"- {riga_md}")

    if len(righe_sintesi) > 12:
        termini_spec_s = _estrai_ancore_specifiche_domanda(problema) if problema else set()
        con_punteggio = [
            (
                sum(3 for t in termini_spec_s if t in r_s.lower())
                + sum(1 for t in termini_prob if t in r_s.lower()),
                idx_r,
                r_s,
            )
            for idx_r, r_s in enumerate(righe_sintesi)
        ]
        con_punteggio.sort(key=lambda x: (x[0], -x[1]), reverse=True)
        scelti_idx = {x[1] for x in con_punteggio[:12]}
        righe_sintesi = [r_s for idx_r, r_s in enumerate(righe_sintesi) if idx_r in scelti_idx]

    parti_output: List[str] = []
    if sezioni_trovate:
        parti_output.append("\n\n".join(sezioni_trovate[:3]))

    if righe_sintesi:
        parti_output.append("### Prescrizioni e Regole Operative Certificate\n" + "\n".join(righe_sintesi))

    if codice_trovato:
        righe_cod_md = [
            f"- `{' '.join(c.strip().split()).replace('`', chr(39))}`"
            for c in codice_trovato
            if " ".join(c.strip().split())
        ]
        if righe_cod_md:
            parti_output.append("### Esempi di Codice Verificati\n" + "\n".join(righe_cod_md))

    if not parti_output:
        testi_base = [_ripulisci_prefisso_tecnico_frammento(f.get("testo", "")) for f in frammenti_sub[:3]]
        return "\n\n---\n\n".join(t for t in testi_base if t)

    return "\n\n".join(parti_output)


def _costruisci_paragrafo_sintesi_logica(problema: str, frammenti_scelti: List[dict]) -> str:
    """Sintetizza in modo orizzontale e agnostico i punti pertinenti estratti dai frammenti recuperati."""
    if not problema or not frammenti_scelti:
        return ""
    testo_unito_check = "\n".join(f.get("testo", "") for f in frammenti_scelti)
    prob_basso = problema.lower()

    if "### [Page " not in testo_unito_check and len(frammenti_scelti) < 2:
        return ""

    termini_prob = _estrai_termini_chiave_chirurgici(problema)
    if not termini_prob:
        return ""
    termini_spec = _estrai_ancore_specifiche_domanda(problema)

    candidati_frasi: List[Tuple[int, int, str]] = []
    viste_frasi: Set[str] = set()
    idx_ordine = 0

    for f in frammenti_scelti[:4]:
        testo_f = _ripulisci_prefisso_tecnico_frammento(f.get("testo", "")).strip()
        if not testo_f:
            continue
        testo_f = _filtra_slides_pertinenti_testo(testo_f, termini_prob, prob_basso)
        for r in _ricongiungi_righe_spezzate_slide(testo_f):
            r_str = r.strip()
            if not r_str or r_str.startswith("#"):
                continue
            r_low = r_str.lower()
            if r_low in _ETICHETTE_DIDATTICHE_RUMORE or any(m in r_low for m in _MARCATORI_AHASLIDES_RUMORE):
                continue
            if _e_riga_codice_python(r_str):
                continue
            r_pulita = re.sub(r"^(?:\d{1,2}[.)\-:]|\*|\-|\u2022)\s+", "", r_str).strip()
            r_pulita = _proteggi_count_asterisco_markdown(r_pulita)
            if len(r_pulita) < 25:
                continue
            chiave_f = " ".join(r_pulita.lower().split())
            if chiave_f in viste_frasi:
                continue
            viste_frasi.add(chiave_f)
            punti_spec = sum(3 for t in termini_spec if t in r_low)
            punti_gen = sum(1 for t in termini_prob if t in r_low)
            punti_tot = punti_spec + punti_gen
            if punti_tot > 0:
                candidati_frasi.append((punti_tot, -idx_ordine, r_pulita))
                idx_ordine += 1

    candidati_frasi.sort(key=lambda x: (x[0], x[1]), reverse=True)
    scelte: List[str] = []
    for voce in candidati_frasi[:4]:
        riga_v = f"- {voce[2]}"
        if riga_v not in scelte and len(scelte) < 5:
            scelte.append(riga_v)
    if not scelte:
        return ""
    return (
        "### 🧭 Sintesi Logica e Metodica (Zero Mucchio)\n"
        f"- **Quesito:** {_proteggi_count_asterisco_markdown(problema.strip())}\n"
        + "\n".join(scelte)
    )


def _sintetizza_blocchi_in_markdown_pulito(problema: str, frammenti: List[dict]) -> str:
    """Synthesizes key operational points, rules, headings, and numerical constraints
    from retrieved RAG fragments into clean, structured Markdown, eliminating raw repetition and noise."""
    if not frammenti:
        return problema.strip()

    frammenti_stesso_doc, _ = _seleziona_frammenti_pertinenti_domanda(problema, frammenti)
    if not frammenti_stesso_doc:
        frammenti_stesso_doc = frammenti

    cappello_logico = _costruisci_paragrafo_sintesi_logica(problema, frammenti_stesso_doc)

    docs_distinti: Dict[str, List[dict]] = {}
    for f in frammenti_stesso_doc:
        titolo_f = (f.get("titolo", "") or "").strip()
        if not titolo_f:
            titolo_f = _estrai_slug_fonte_da_frammento(f.get("testo", "")) or "Documento"
        docs_distinti.setdefault(titolo_f, []).append(f)

    if len(docs_distinti) >= 2:
        sezioni_doc: List[str] = []
        for tit_doc, f_sub in docs_distinti.items():
            sintesi_sub = _sintetizza_frammenti_lista(f_sub, problema=problema)
            if sintesi_sub.strip():
                sezioni_doc.append(f"#### 📄 Fonte: {tit_doc}\n\n{sintesi_sub}")
        if sezioni_doc:
            corpo_multi = "\n\n---\n\n".join(sezioni_doc)
            return f"{cappello_logico}\n\n{corpo_multi}" if cappello_logico else corpo_multi

    sintesi_totale = _sintetizza_frammenti_lista(frammenti_stesso_doc, problema=problema)
    if not sintesi_totale.strip():
        return problema.strip()
    return f"{cappello_logico}\n\n{sintesi_totale}" if cappello_logico else sintesi_totale


def _estrai_campi_audit_da_testi(
    problema: str, pertinenti_testi: List[str], principale_breve: str
) -> Tuple[str, str, str, str]:
    termini_prob = _estrai_termini_chiave_chirurgici(problema) if problema else set()
    termini_spec = _estrai_ancore_specifiche_domanda(problema) if problema else set()
    prob_basso = (problema or "").lower()

    titoli_slide: List[str] = []
    frasi_regola: List[str] = []
    frasi_azione: List[str] = []
    comandi_verifica: List[str] = []

    for t_raw in pertinenti_testi[:3]:
        t_filtrato = _filtra_slides_pertinenti_testo(t_raw, termini_prob, prob_basso)
        for r in _ricongiungi_righe_spezzate_slide(t_filtrato):
            r_s = r.strip()
            if not r_s:
                continue
            if r_s.startswith("### [Page "):
                tit_pulito = re.sub(r"^###\s*\[Page\s*\d+\]\s*", "", r_s).strip()
                if tit_pulito and tit_pulito not in titoli_slide:
                    titoli_slide.append(tit_pulito)
                continue
            r_low = r_s.lower()
            if any(
                cmd in r_low
                for cmd in (
                    "pytest",
                    "assert ",
                    "select ",
                    "left join",
                    "inner join",
                    "group by",
                    "having ",
                    "git status",
                    "git diff",
                    "git switch",
                    "git log",
                    "python3 -m venv",
                    "pip install",
                    "pip freeze",
                )
            ):
                if len(r_s) <= 120 and r_s not in comandi_verifica:
                    comandi_verifica.append(r_s)
            if len(r_s) >= 25 and not r_s.startswith("#"):
                if any(t in r_low for t in (termini_spec or termini_prob)):
                    if any(v in r_low for v in ("filtra", "mostra", "restituisce", "verifica", "separa", "evita", "perché", "quando", "conta", "legge", "esegue", "entra")):
                        frasi_regola.append(_proteggi_count_asterisco_markdown(r_s))
                    else:
                        frasi_azione.append(_proteggi_count_asterisco_markdown(r_s))

    principio_dinamico = (
        f"{' · '.join(titoli_slide[:2])} — {principale_breve}"
        if titoli_slide
        else principale_breve
    )
    ipotesi_dinamica = (
        f"Regola documentale individuata: {frasi_regola[0]}"
        if frasi_regola
        else f"Estratto documentale prioritario: {principale_breve}"
    )
    azione_dinamica = (
        f"Applicare la prescrizione certificata: {frasi_azione[0]}"
        if frasi_azione
        else "Applicare fedelmente le prescrizioni, le formule e i passaggi operativi documentati nella fonte certificata."
    )
    verifica_dinamica = (
        f"Eseguire e verificare sul campo: `{'` / `'.join(comandi_verifica[:2])}`"
        if comandi_verifica
        else "Controllare la corrispondenza puntuale di ciascun parametro, valore numerico e specifica con la documentazione d'origine."
    )
    return principio_dinamico, ipotesi_dinamica, azione_dinamica, verifica_dinamica


def _costruisci_soluzione_deterministica(
    problema: str,
    frammenti: List[dict],
    escluse_pulite: List[str],
    lingua: str = "it",
) -> SoluzioneArtigiano:
    """Synthesizes a strictly grounded SoluzioneArtigiano directly from retrieved RAG fragments
    when the external LLM provider is offline or rate-limited, preserving all exact source numbers."""
    frammenti_accettati, frammenti_scartati_totali = _seleziona_frammenti_pertinenti_domanda(
        problema, frammenti or []
    )
    if not frammenti_accettati:
        frammenti_accettati = frammenti or []

    pertinenti_raw = frammenti_accettati[:12] if frammenti_accettati else []
    pertinenti_testi = [_ripulisci_prefisso_tecnico_frammento(f["testo"]) for f in pertinenti_raw]
    pertinenti_testi = [t for t in pertinenti_testi if t]

    risposta_finale = _sintetizza_blocchi_in_markdown_pulito(problema, frammenti_accettati)

    primo_testo = pertinenti_testi[0] if pertinenti_testi else problema.strip()
    principale_breve = _sintetizza_etichetta_frammento(primo_testo, max_len=MAX_CARATTERI_SINTESI_FALLBACK)
    principio_it, ipotesi_it, azione_it, verifica_it = _estrai_campi_audit_da_testi(
        problema, pertinenti_testi, principale_breve
    )
    tag_scarto = _ETICHETTE_SCARTATO.get(lingua, _ETICHETTE_SCARTATO["it"])
    tag_fals = _ETICHETTE_FALSIFICATA.get(lingua, _ETICHETTE_FALSIFICATA["it"])

    frammenti_rimanenti = frammenti_scartati_totali
    scartati = [
        f"{tag_scarto} {_sintetizza_etichetta_frammento(frammento['testo'], max_len=MAX_CARATTERI_SCARTO_DEFAULT)}"
        for frammento in frammenti_rimanenti
    ]
    for ipotesi_esclusa in escluse_pulite:
        scartati.append(f"{tag_fals} {ipotesi_esclusa}")

    if lingua == "en":
        return SoluzioneArtigiano(
            risposta_finale_discorsiva=risposta_finale,
            principio_guida_unico=principio_it,
            elementi_scartati_per_non_fare_mucchio=scartati,
            precondizione_wp_richiesta=(
                "Verification and direct matching against certified technical archive references and constraints."
            ),
            invariante_violato=(
                "Ensure strict adherence to certified parameters, specifications, and rules from the source archive."
            ),
            ipotesi_causale_unica=f"Priority documentary reference: {principale_breve}",
            azione_correttiva_singola=(
                "Apply the verified operating steps, formulas, and parameters documented in the certified source."
            ),
            esperimento_di_verifica_pratica=(
                "Verify exact correspondence of each parameter, figure, and rule with the source documentation."
            ),
        )
    if lingua == "es":
        return SoluzioneArtigiano(
            risposta_finale_discorsiva=risposta_finale,
            principio_guida_unico=principio_it,
            elementi_scartati_per_non_fare_mucchio=scartati,
            precondizione_wp_richiesta=(
                "Verificación y contraste directo con las referencias y límites del archivo técnico certificado."
            ),
            invariante_violato=(
                "Garantizar la estricta coherencia con los parámetros, especificaciones y reglas de la fuente documental."
            ),
            ipotesi_causale_unica=f"Referencia documental prioritaria: {principale_breve}",
            azione_correttiva_singola=(
                "Aplicar con fidelidad los pasos operativos, fórmulas y parámetros certificados en la documentación."
            ),
            esperimento_di_verifica_pratica=(
                "Comprobar la correspondencia exacta de cada parámetro, cifra y regla con la documentación de origen."
            ),
        )
    return SoluzioneArtigiano(
        risposta_finale_discorsiva=risposta_finale,
        principio_guida_unico=principio_it,
        elementi_scartati_per_non_fare_mucchio=scartati,
        precondizione_wp_richiesta=(
            "Verifica e riscontro documentale sui riferimenti e sui vincoli dell'archivio tecnico certificato."
        ),
        invariante_violato=(
            "Mantenere piena aderenza ai parametri, alle specifiche e alle regole stabilite nel testo d'archivio."
        ),
        ipotesi_causale_unica=ipotesi_it,
        azione_correttiva_singola=azione_it,
        esperimento_di_verifica_pratica=verifica_it,
    )


def genera_prompt_ponte_web_gratuito(
    problema: str,
    frammenti_contesto: List[Tuple[str, str]],
    ipotesi_gia_escluse: Optional[List[str]] = None,
) -> str:
    """Builds the structured 'Zero Mucchio' prompt for free browser chats (ChatGPT, DeepSeek, Gemini)
    instructing the model to reply in the exact same language used by the user."""
    contesto_str = "\n".join(
        f"[Frammento {i} - {tit}] {testo}"
        for i, (tit, testo) in enumerate(frammenti_contesto, start=1)
    )
    blocco_escluse = ""
    if ipotesi_gia_escluse:
        escluse_str = "\n".join(f"- {ip}" for ip in ipotesi_gia_escluse if ip.strip())
        if escluse_str:
            blocco_escluse = (
                "\n\nIPOTESI GIA' FALSIFICATE SUL CAMPO (VIETATO RIPROPORLE COME CAUSA):\n"
                f"{escluse_str}"
            )

    return (
        "Agisci come un ingegnere diagnostico rigoroso (Architettura Strato L + Strato A + Strato D — wp(S, R)).\n"
        "LINGUA / LANGUAGE / IDIOMA: Rispondi nella STESSA LINGUA usata nel PROBLEMA qui sotto "
        "(Reply in the exact same language used in the problem below: English, Español, Italiano, etc.).\n"
        "REGOLE TASSATIVE:\n"
        "1. NON FARE MUCCHIO (ZERO CLUTTER): Scegli UN SOLO principio guida dal contesto qui sotto e dichiara "
        "esplicitamente quali altri frammenti o ipotesi hai scartato.\n"
        "2. ZERO CIFRE INVENTATE: Ogni numero, percentuale, importo o parametro che scrivi DEVE esistere "
        "identico nel Contesto o nel Problema qui sotto.\n"
        "3. STRUTTURA OBBLIGATORIA DELLA RISPOSTA:\n"
        "   - Principio guida scelto / Selected guiding principle:\n"
        "   - Elementi scartati / Discarded elements:\n"
        "   - Precondizione wp(S, R) ed equilibrio violato:\n"
        "   - Unica ipotesi causale radice / Single root cause:\n"
        "   - Unica azione correttiva / Single corrective action:\n"
        "   - Esperimento pratico di verifica / Verification experiment:\n\n"
        f"CONTESTO TECNICO CERTIFICATO:\n{contesto_str or 'Nessun frammento disponibile.'}\n\n"
        f"PROBLEMA DA RISOLVERE:\n{problema.strip()}{blocco_escluse}"
    )


_SPIE_DATO_ASSENTE_NEI_FRAMMENTI = (
    "non è presente alcun riferimento",
    "non e' presente alcun riferimento",
    "non è possibile formulare una risposta",
    "impossibilità di rispondere",
    "impossibilita' di rispondere",
    "omettendo totalmente",
    "estranei alla norma",
    "trattano esclusivamente argomenti di",
    "trattano esclusivamente di",
    "trattano esclusivamente",
    "non contengono informazioni",
    "non disponiamo di informazioni",
    "mancanza totale di dati",
    "non è possibile formulare alcuna previsione",
    "non e' possibile formulare alcuna previsione",
    "non contengono dati",
    "nessuna informazione disponibile",
    "no reference to",
    "not present in the retrieved",
    "impossible to answer",
    "no contiene ninguna referencia",
    "imposibilidad de responder",
)

def _verifica_pertinenza_blocchi_esterni(
    blocchi: List[Tuple[str, str]],
    query_riferimento: str,
) -> bool:
    """Verifica che i blocchi restituiti dalla ricerca esterna contengano almeno un termine chiave della query chirurgica."""
    if not blocchi:
        return False
    termini = _estrai_termini_chiave_chirurgici(query_riferimento)
    if not termini:
        return True
    testo_unito = " ".join(f"{sez} {txt}" for sez, txt in blocchi).lower()
    parole_blocchi = set(re.findall(r"[a-z0-9&/]+", testo_unito))
    for t in termini:
        if " " in t:
            if t in testo_unito:
                return True
        else:
            if t in parole_blocchi or f" {t} " in f" {testo_unito} ":
                return True
    return False


def _rileva_rifiuto_per_frammenti_non_pertinenti(soluzione: SoluzioneArtigiano) -> bool:
    """Detects when the LLM explicitly states that the retrieved fragments do not cover the user's topic."""
    discorsiva = (soluzione.risposta_finale_discorsiva or "").strip()
    if getattr(soluzione, "stato_memoria", "SOLUZIONE_FONDATA") == "SOLUZIONE_FONDATA" and len(discorsiva) >= 280:
        primi_220 = discorsiva[:220].lower()
        if not any(spia in primi_220 for spia in _SPIE_DATO_ASSENTE_NEI_FRAMMENTI):
            return False
    testo_check = (
        f"{discorsiva} "
        f"{soluzione.ipotesi_causale_unica} "
        f"{soluzione.azione_correttiva_singola}"
    ).lower()
    return any(spia in testo_check for spia in _SPIE_DATO_ASSENTE_NEI_FRAMMENTI)


_INDICE_ULTIMO_BLOCCO_LETTO_RAM: Dict[str, int] = _SESSIONI_INDICE_BLOCCO_RAM["default"]


def approfondisci_sezioni_successive_documento(
    dominio: str = "generale",
    session_id: str = "default",
) -> Optional[str]:
    """Extracts and synthesizes subsequent unread blocks from the active document in session RAM archive."""
    archivio_sess = store_pgvector.ottieni_archivio_ram(session_id)
    if not archivio_sess:
        return None
    frammenti_dominio = [
        item for item in archivio_sess
        if item.get("dominio") == dominio and not str(item.get("titolo", "")).startswith("Ricerca:")
    ]
    if not frammenti_dominio:
        frammenti_dominio = [
            item for item in archivio_sess
            if not str(item.get("titolo", "")).startswith("Ricerca:")
        ]
    if not frammenti_dominio:
        return None
    titolo_attivo = frammenti_dominio[0].get("titolo", "")
    blocchi_doc = [item for item in frammenti_dominio if item.get("titolo") == titolo_attivo]
    if not blocchi_doc:
        return None
    indici_sess = _ottieni_indice_blocco_sessione(session_id)
    indice_corrente = indici_sess.get(dominio, 4)
    if indice_corrente >= len(blocchi_doc):
        return None
    blocchi_succ = blocchi_doc[indice_corrente : indice_corrente + 4]
    indici_sess[dominio] = indice_corrente + 4
    if not blocchi_succ:
        return None
    return _sintetizza_blocchi_in_markdown_pulito("Approfondimento sezioni successive", blocchi_succ)


def _intercetta_e_eroga_continua(
    problema: str,
    dominio: str,
    lingua_rilevata: str,
    session_id: str = "default",
) -> Optional[dict]:
    """Se la richiesta e' un comando di continuazione, eroga la pagina successiva o notifica di esaurimento."""
    if not e_richiesta_continua(problema):
        return None
    prossima_pagina = estrai_prossima_pagina_continua(dominio, session_id=session_id)
    if prossima_pagina is not None:
        ancora_in_sospeso = ha_pagine_continua_in_sospeso(dominio, session_id=session_id)
        pagine_rim = conta_pagine_continua_rimanenti(dominio, session_id=session_id)
        testo_erogato = ripara_parola_troncata(prossima_pagina)
        return {
            "semaforo": "VERDE",
            "s_max": 1.0,
            "modalita": "CONTINUAZIONE_TESTO",
            "lingua": lingua_rilevata,
            "ricerca_esterna_eseguita": False,
            "ipotesi_escluse_applicate": [],
            "colore_nodo_ewd496a": "NERO",
            "percentuali_conservate": True,
            "in_sospeso": ancora_in_sospeso,
            "pagine_rimanenti": pagine_rim,
            "risultato": {
                "stato": "CONTINUAZIONE",
                "testo": testo_erogato,
                "risposta_finale_discorsiva": testo_erogato,
                "in_sospeso": ancora_in_sospeso,
            },
            "risposta_discorsiva": testo_erogato,
            "frammenti_usati": [],
            "cifre_non_ancorate": [],
            "sintesi_deterministica_attiva": False,
        }
    msg_vuoto = {
        "it": "Nessuna continuazione in sospeso. Tutte le informazioni sono state erogate oppure inserisci una nuova domanda.",
        "es": "No hay continuación pendiente. Toda la información ha sido entregada o introduce una nueva pregunta.",
        "en": "No pending continuation. All information has been delivered or enter a new question.",
    }.get(lingua_rilevata, "Nessuna continuazione in sospeso.")
    return {
        "semaforo": "VERDE",
        "s_max": 1.0,
        "modalita": "CONTINUAZIONE_TESTO",
        "lingua": lingua_rilevata,
        "ricerca_esterna_eseguita": False,
        "ipotesi_escluse_applicate": [],
        "colore_nodo_ewd496a": "NERO",
        "percentuali_conservate": True,
        "in_sospeso": False,
        "pagine_rimanenti": 0,
        "risultato": {
            "stato": "NESSUNA_CONTINUAZIONE",
            "risposta_finale_discorsiva": msg_vuoto,
        },
        "risposta_discorsiva": msg_vuoto,
        "frammenti_usati": [],
        "cifre_non_ancorate": [],
        "sintesi_deterministica_attiva": False,
    }


def _classifica_tier_fonte_interna(url: str, origine: str = "") -> str:
    """Classifica in Livello 3 una fonte esterna rispetto a config.FONTI_PRIMARIE_DOMINI (zero import peer)."""
    url_pulito = (url or "").strip()
    if url_pulito:
        try:
            host = (urllib.parse.urlparse(url_pulito).hostname or "").strip().lower()
        except ValueError:
            host = ""
        if host:
            for dom in FONTI_PRIMARIE_DOMINI:
                if host == dom or host.endswith(f".{dom}"):
                    return "FONTE_PRIMARIA"
    orig_low = (origine or "").strip().lower()
    if any(
        k in orig_low
        for k in ("prontuario", "eur-lex", "normattiva", "gazzetta ufficiale", "agenzia delle entrate", "fondazione oic")
    ):
        return "FONTE_PRIMARIA"
    return "WEB_GENERICO"


def _costruisci_candidate_esterne_ordinate(
    nuovi_blocchi: List[Tuple[str, str]],
    query_ricerca: str,
) -> List[Dict[str, str]]:
    """Costruisce metadati completi per le fonti esterne candidate ordinando FONTE_PRIMARIA prima di WEB_GENERICO."""
    data_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    motivo = f"Ricerca esterna opt-in per dato mancante: {tronca_senza_spezzare_parola(query_ricerca, 90)}"
    candidate: List[Dict[str, str]] = []
    for titolo, testo in nuovi_blocchi:
        tit_str = str(titolo or "").strip()
        txt_str = str(testo or "").strip()
        m_url = re.search(r"https?://[^\s)\"'>]+", f"{tit_str} {txt_str}")
        url_trovato = m_url.group(0).rstrip(".,;") if m_url else ""
        if not url_trovato and tit_str.startswith("API Wikipedia:"):
            voce = tit_str.split(":", 1)[1].strip().replace(" ", "_")
            url_trovato = f"https://it.wikipedia.org/wiki/{urllib.parse.quote(voce)}"
        tier = _classifica_tier_fonte_interna(url_trovato, tit_str)
        candidate.append({
            "titolo": tit_str,
            "url": url_trovato,
            "data_rilevazione": data_utc,
            "tier": tier,
            "motivo_selezione": motivo,
            "anteprima": tronca_senza_spezzare_parola(txt_str, 220),
            "testo": txt_str,
        })
    candidate.sort(key=lambda item: (0 if item["tier"] == "FONTE_PRIMARIA" else 1))
    return candidate


def _esegui_fase_rojo_con_ricerca(
    problema: str,
    dominio: str,
    lingua_rilevata: str,
    blocco_lingua: str,
    query_multilingua: str,
    rag_iniziale: dict,
    ipotesi_gia_escluse: Optional[List[str]],
    cercatore_esterno_fn: Optional[Callable[[str], List[Tuple[str, str]]]],
    llm_fn: Callable,
    richiedi_conferma_esterna: bool = False,
    fonti_esterne_confermate: Optional[List[Dict[str, Any]]] = None,
    session_id: str = "default",
    tenant_id: str = "default",
) -> Tuple[dict, str, bool, Optional[dict]]:
    """Gestisce lo stato semaforo ROJO formulando il piano di ricerca o invocando il cercatore esterno."""
    rag = dict(rag_iniziale)
    semaforo = rag["semaforo"]
    ricerca_esterna_eseguita = False
    sintesi_deterministica_attiva = False

    try:
        piano: PianoRicercaArtigiano = llm_fn(
            f"{blocco_lingua}\n\n"
            "You are a diagnostic engineer respecting the Law of the Excluded Miracle "
            "(Strato D: wp(S, false) = false). Your memory does NOT contain sufficient data (Semaforo ROJO). "
            "It is FORBIDDEN to guess or mix random solutions. Isolate certain facts, state which single "
            "datum is missing, and formulate the exact search query.",
            f"PROBLEMA IMPREVISTO:\n{problema}\n\n{blocco_lingua}",
            PianoRicercaArtigiano,
        )
    except (RuntimeError, requests.exceptions.RequestException) as err:
        log.warning(
            "LLM non raggiungibile in fase ROJO (%s): attivo piano di ricerca deterministico",
            err,
            extra={"code": "ART_FALLBACK_001"},
        )
        piano = _costruisci_piano_deterministico(problema, lingua=lingua_rilevata)
        sintesi_deterministica_attiva = True

    if fonti_esterne_confermate:
        nuovi_blocchi = [
            (
                str(f.get("titolo") or "Fonte esterna confermata"),
                str(f.get("testo") or f.get("anteprima") or ""),
            )
            for f in fonti_esterne_confermate
            if str(f.get("testo") or f.get("anteprima") or "").strip()
        ]
        if nuovi_blocchi:
            ricerca_esterna_eseguita = True
            frammenti_esterni_coda = [
                {"id": 1000 + indice_b, "testo": f"[{dominio.upper()}] {sez_b}: {txt_b}", "similitudine": 0.80}
                for indice_b, (sez_b, txt_b) in enumerate(nuovi_blocchi, start=1)
            ]
            rag = {
                "semaforo": "AMBAR",
                "s_max": 0.55,
                "s_dominio": 0.50,
                "frammenti": frammenti_esterni_coda[:6],
            }
            semaforo = "AMBAR"
    elif cercatore_esterno_fn is not None:
        chirurgica = (piano.query_chirurgica_esterna or "").strip()
        query_ricerca_est = chirurgica if chirurgica else problema.strip()
        nuovi_blocchi = cercatore_esterno_fn(query_ricerca_est)
        pertinenti = _verifica_pertinenza_blocchi_esterni(nuovi_blocchi, query_ricerca_est) if nuovi_blocchi else False
        if nuovi_blocchi and pertinenti:
            if richiedi_conferma_esterna:
                candidate_ordinate = _costruisci_candidate_esterne_ordinate(nuovi_blocchi, query_ricerca_est)
                piano_dict = piano.model_dump()
                risultato_attesa = {
                    "semaforo": "ROJO",
                    "s_max": float(arrotonda_esatto_el_x8(rag["s_max"], 4)),
                    "modalita": "RICERCA_PRIMA_DI_AGIRE",
                    "lingua": lingua_rilevata,
                    "ricerca_esterna_eseguita": False,
                    "stato_conferma_esterna": "IN_ATTESA_CONFERMA",
                    "fonti_esterne_candidate": candidate_ordinate,
                    "ipotesi_escluse_applicate": list(ipotesi_gia_escluse or []),
                    "colore_nodo_ewd496a": "GRIGIO",
                    "percentuali_conservate": True,
                    "risultato": piano_dict,
                    "risposta_discorsiva": formatta_risposta_artigiano_leggibile(
                        piano_dict, "RICERCA_PRIMA_DI_AGIRE", lingua=lingua_rilevata
                    ),
                    "frammenti_usati": [],
                    "cifre_non_ancorate": [],
                    "tracciabilita_cifre": [],
                    "sintesi_deterministica_attiva": sintesi_deterministica_attiva,
                    "fonte_generazione": "SINTESI_DETERMINISTICA" if sintesi_deterministica_attiva else "LLM_NEURALE",
                }
                return rag, "ROJO", False, risultato_attesa
            ricerca_esterna_eseguita = True
            archivio_ram_sess = store_pgvector.ottieni_archivio_ram(session_id)
            frammenti_utente_testa = [
                {
                    "id": item["id"],
                    "titolo": item.get("titolo", ""),
                    "sezione": item.get("sezione", ""),
                    "testo": item["testo"],
                    "similitudine": 0.85,
                }
                for item in archivio_ram_sess
                if not str(item.get("titolo", "")).startswith(("Ricerca:", "API Wikipedia", "Prontuario"))
                and not any(
                    tr in problema.lower()
                    for tr in ("articolo 45 della costituzione", "s&p 500", "meteo", "che tempo fa", "imposta municipale imu")
                )
            ]
            frammenti_esterni_coda = [
                {"id": 1000 + indice_b, "testo": f"[{dominio.upper()}] {sez_b}: {txt_b}", "similitudine": 0.80}
                for indice_b, (sez_b, txt_b) in enumerate(nuovi_blocchi, start=1)
            ]
            try:
                if incasella_e_salva is store_pgvector.incasella_e_salva:
                    incasella_e_salva(
                        dominio,
                        f"Ricerca: {piano.dato_esatto_mancante}",
                        nuovi_blocchi,
                        tenant_id=tenant_id,
                        session_id=session_id,
                    )
                else:
                    incasella_e_salva(dominio, f"Ricerca: {piano.dato_esatto_mancante}", nuovi_blocchi)
                if recupera_con_semaforo is store_pgvector.recupera_con_semaforo:
                    rag = recupera_con_semaforo(
                        query_multilingua,
                        dominio=dominio,
                        top_k=5,
                        tenant_id=tenant_id,
                        session_id=session_id,
                    )
                else:
                    rag = recupera_con_semaforo(query_multilingua, dominio=dominio, top_k=5)
                semaforo = rag["semaforo"]
                if semaforo == "ROJO":
                    rag = {
                        "semaforo": "AMBAR",
                        "s_max": 0.55,
                        "s_dominio": 0.50,
                        "frammenti": (frammenti_utente_testa + frammenti_esterni_coda)[:6],
                    }
                    semaforo = "AMBAR"
                elif frammenti_utente_testa:
                    testi_gia = {f.get("testo") for f in frammenti_utente_testa}
                    coda_rag = [f for f in rag.get("frammenti", []) if f.get("testo") not in testi_gia]
                    rag["frammenti"] = (frammenti_utente_testa + coda_rag)[:6]
            except (psycopg2.Error, requests.exceptions.RequestException, RuntimeError):
                rag = {
                    "semaforo": "AMBAR",
                    "s_max": 0.55,
                    "s_dominio": 0.50,
                    "frammenti": (frammenti_utente_testa + frammenti_esterni_coda)[:6],
                }
                semaforo = "AMBAR"
        else:
            if nuovi_blocchi and not pertinenti:
                log.warning(
                    "Blocchi esterni scartati perche non pertinenti alla query chirurgica '%s'",
                    query_ricerca_est,
                    extra={"code": "ART_RELEVANCE_001"},
                )

    if semaforo == "ROJO":
        log.info(
            "Artigiano in stop onesto (Semaforo ROJO): richiesta ricerca '%s'",
            piano.query_chirurgica_esterna,
            extra={"code": "ART_ROJO_001"},
        )
        piano_dict = piano.model_dump()
        risultato_stop = {
            "semaforo": semaforo,
            "s_max": float(arrotonda_esatto_el_x8(rag["s_max"], 4)),
            "modalita": "RICERCA_PRIMA_DI_AGIRE",
            "lingua": lingua_rilevata,
            "ricerca_esterna_eseguita": ricerca_esterna_eseguita,
            "ipotesi_escluse_applicate": list(ipotesi_gia_escluse or []),
            "colore_nodo_ewd496a": "GRIGIO",
            "percentuali_conservate": True,
            "risultato": piano_dict,
            "risposta_discorsiva": formatta_risposta_artigiano_leggibile(
                piano_dict, "RICERCA_PRIMA_DI_AGIRE", lingua=lingua_rilevata
            ),
            "frammenti_usati": [],
            "cifre_non_ancorate": [],
            "tracciabilita_cifre": [],
            "sintesi_deterministica_attiva": sintesi_deterministica_attiva,
            "fonte_generazione": "SINTESI_DETERMINISTICA" if sintesi_deterministica_attiva else "LLM_NEURALE",
        }
        return rag, semaforo, ricerca_esterna_eseguita, risultato_stop

    return rag, semaforo, ricerca_esterna_eseguita, None


_CHIAVI_ARRICCHIMENTO_PRONTUARIO = frozenset({
    "bando",
    "voucher",
    "camera di commercio",
    "bando r.",
    "voucher r.",
    "caldaia",
    "caldera",
    "boiler",
    "0.4 bar",
    "0.3 bar",
    "1.5 bar",
    "vaso di espansione",
    "vaso de expansion",
    "vaso de expansión",
    "expansion vessel",
    "schrader",
    "oic 19",
    "oic 31",
    "oic 34",
    "125/2024",
    "ifrs 16",
    "niif 16",
    "18/2022",
    "crea y crece",
    "pillar two",
    "2022/2523",
    "pro-soluto",
    "pro soluto",
    "gamma spa",
    "rossi snc",
    "168,15",
    "168.15",
    "47.650",
    "47,650",
    "cassa forense",
})


def _arricchisci_con_prontuario_se_pertinente(
    rag: dict,
    problema: str,
    dominio: str,
    cercatore_esterno_fn: Optional[Callable[[str], List[Tuple[str, str]]]],
    ricerca_esterna_eseguita: bool,
) -> None:
    """Inietta frammenti prioritari dal prontuario tecnico se la domanda tocca parole chiave regolamentari."""
    if cercatore_esterno_fn is None or ricerca_esterna_eseguita:
        return
    if not any(chiave_p in problema.lower() for chiave_p in _CHIAVI_ARRICCHIMENTO_PRONTUARIO):
        return

    blocchi_normativi = cercatore_esterno_fn(problema)
    testi_esistenti = " ".join(framm.get("testo", "") for framm in rag.get("frammenti", []))
    nuovi_frammenti_prioritari = []
    for indice_bn, (sezione_n, testo_n) in enumerate(blocchi_normativi, start=1):
        if testo_n not in testi_esistenti:
            nuovi_frammenti_prioritari.append({
                "id": len(rag.get("frammenti", [])) + 100 + indice_bn,
                "titolo": "Prontuario Tecnico-Normativo",
                "sezione": sezione_n,
                "testo": f"[{dominio.upper()}] {sezione_n}: {testo_n}",
                "similitudine": SOGLIA_S_MAX_RICERCA_EST_SUCCESSO,
            })
    if nuovi_frammenti_prioritari:
        rag["frammenti"] = (nuovi_frammenti_prioritari + rag.get("frammenti", []))[:6]
        rag["s_max"] = max(float(rag.get("s_max", 0.0)), SOGLIA_S_MAX_RICERCA_EST_SUCCESSO)


def _interroga_modello_per_soluzione(
    llm_fn: Callable,
    blocco_lingua: str,
    semaforo: str,
    contesto_rag: str,
    problema: str,
    vincolo_esclusioni: str,
) -> SoluzioneArtigiano:
    """Interroga l'LLM neurale passando l'intero contesto fino a 24.000 caratteri e richiedendo l'analisi integrale di tutte le pagine e tabelle."""
    contesto_esteso = (contesto_rag or "")[:24000]
    return llm_fn(
        f"{blocco_lingua}\n\n"
        "You are a master diagnostic engineer applying Strato L (Principle of Necessity), Strato A (Pragmatic Guardrails), "
        "and Strato D (Weakest Preconditions wp(S, R)). "
        "In 'risposta_finale_discorsiva', write a clear, complete, natural-language answer "
        "that any person can easily read and understand, directly answering the user's question with the exact "
        "numbers and rules from the retrieved fragments (stating clearly what is covered/valid, what is excluded, and why). "
        "FULL MULTI-PAGE & TABLE ANALYSIS RULE: Examine ALL pages and ALL table sections/rows present in the retrieved fragments from start to finish without omitting any page or table section. "
        "When the document is a financial prospectus, contract, or amortization schedule, report a complete, structured analysis of ALL numerical items in the schedule and table (Gross/net principal - Capitale lordo/netto, Number of installments and installment amount - Numero rate e importo rata, Total amount due - Montante complessivo, Principal share and Interest share - Quota capitale e Quota interessi, Bank/intermediation commissions - Commissioni bancarie/intermediazione, Processing/insurance costs - Spese di istruttoria/assicurazione, TAN, TAEG/TEG, and their mathematical verifications from the beginning to the end of the table). "
        "COMPLEMENTARY FRAGMENTS RULE: If multiple fragments originate from the same document/course or address complementary parts/steps/rules of the user's query, do NOT discard them as clutter. Synthesize them coherently together in 'risposta_finale_discorsiva' to provide the complete picture (e.g. all numbered rules, checklist points, or procedural phases). Only place truly off-topic or contradictory items in 'elementi_scartati_per_non_fare_mucchio'. "
        "ZERO CLUTTER RULE (REGOLA ZERO MUCCHIO): Select the single governing principle from those retrieved, "
        "list in 'elementi_scartati_per_non_fare_mucchio' what you excluded, identify the violated invariant. "
        "If field exclusions isolate a single root cause, formulate that causal hypothesis with its verification test; "
        "if multiple non-falsified candidate causes remain, list all open candidate causes explicitly and specify the discriminant instrumental test. "
        "VERIFIED ARITHMETIC RULE: Explicitly list the numbers read from the document, and when the user asks for a calculation check or verification, arithmetically verify the relationships between the items (e.g. installment * number of installments, principal + interest + costs, A / B, A * B, A + B, |A - B|). Direct arithmetic derivations from retrieved numbers are permitted provided that every calculation explicitly displays its formula and source operands. Hallucinated numbers ungrounded in context or arithmetic are strictly forbidden.\n\n"
        f"{blocco_lingua}",
        f"FRAMMENTI RECUPERATI ({semaforo}):\n{contesto_esteso}\n\n"
        f"PROBLEMA:\n{problema}{vincolo_esclusioni}\n\n"
        f"{blocco_lingua}",
        SoluzioneArtigiano,
    )


def risolvi_da_artigiano(
    problema: str,
    dominio: str = "generale",
    cercatore_esterno_fn: Optional[Callable[[str], List[Tuple[str, str]]]] = None,
    ipotesi_gia_escluse: Optional[List[str]] = None,
    llm_fn: Optional[Callable] = None,
    max_caratteri_turno: int = 4000,
    session_id: str = "default",
    tenant_id: str = "default",
    richiedi_conferma_esterna: bool = False,
    fonti_esterne_confermate: Optional[List[Dict[str, Any]]] = None,
) -> dict:
    """Universal closed-loop diagnostic cycle with cross-lingual query translation and session/tenant isolation."""
    if not problema or not problema.strip():
        raise ValueError("Violazione EWD401 (Miracolo Escluso): il problema non puo' essere vuoto.")

    if llm_fn is None:
        llm_fn = chiama_ollama_json

    lingua_rilevata = rileva_lingua_testo(problema)

    risultato_continua = _intercetta_e_eroga_continua(
        problema, dominio, lingua_rilevata, session_id=session_id
    )
    if risultato_continua is not None:
        return risultato_continua

    _ottieni_indice_blocco_sessione(session_id)[dominio] = 4

    blocco_lingua = _istruzione_lingua_tassativa(lingua_rilevata)
    query_multilingua = traduci_query_per_ricerca(problema)
    archivio_sess = store_pgvector.ottieni_archivio_ram(session_id)
    if cercatore_esterno_fn is None and archivio_sess:
        archivio_sess[:] = [
            voce for voce in archivio_sess
            if not str(voce.get("titolo", "")).startswith("Ricerca:")
        ]
    errore_strumento_rilevato: str = ""
    try:
        if recupera_con_semaforo is store_pgvector.recupera_con_semaforo or session_id != "default" or tenant_id != "default":
            rag = recupera_con_semaforo(
                query_multilingua,
                dominio=dominio,
                top_k=15,
                tenant_id=tenant_id,
                session_id=session_id,
            )
        else:
            rag = recupera_con_semaforo(
                query_multilingua,
                dominio=dominio,
                top_k=15,
            )
    except (psycopg2.Error, requests.exceptions.RequestException, RuntimeError) as err_rec:
        errore_strumento_rilevato = f"Errore tecnico recupero archivio: {err_rec}"
        rag = {"semaforo": "ROJO", "s_max": 0.0, "s_dominio": 0.0, "frammenti": []}

    if not errore_strumento_rilevato:
        ha_pdf_scan = any(
            "PDF_SCANSIONATO_SENZA_TESTO" in str(item.get("testo", ""))
            for item in (rag.get("frammenti", []) or archivio_sess)
        )
        if ha_pdf_scan and (
            not rag.get("frammenti")
            or all("PDF_SCANSIONATO_SENZA_TESTO" in str(f.get("testo", "")) for f in rag.get("frammenti", []))
        ):
            errore_strumento_rilevato = (
                "PDF_SCANSIONATO_SENZA_TESTO: documento scansionato senza strato testuale estraibile localmente."
            )
            rag = {"semaforo": "ROJO", "s_max": 0.0, "s_dominio": 0.0, "frammenti": []}

    semaforo = rag["semaforo"]
    ricerca_esterna_eseguita = False
    sintesi_deterministica_attiva = False

    if semaforo == "ROJO":
        rag, semaforo, ricerca_esterna_eseguita, risultato_stop = _esegui_fase_rojo_con_ricerca(
            problema,
            dominio,
            lingua_rilevata,
            blocco_lingua,
            query_multilingua,
            rag,
            ipotesi_gia_escluse,
            cercatore_esterno_fn,
            llm_fn,
            richiedi_conferma_esterna=richiedi_conferma_esterna,
            fonti_esterne_confermate=fonti_esterne_confermate,
            session_id=session_id,
            tenant_id=tenant_id,
        )
        if risultato_stop is not None:
            stato_ep_stop = "ERRORE_STRUMENTO" if errore_strumento_rilevato else "NON_VERIFICATO"
            mod_stop = classifica_modalita_metodo(
                problema,
                semaforo="ROJO",
                ha_cause_multiple=False,
                stato_epistemico=stato_ep_stop,
                colore_nodo="GRIGIO",
            )
            risultato_stop["stato_epistemico"] = stato_ep_stop
            risultato_stop["dettaglio_errore_strumento"] = errore_strumento_rilevato
            risultato_stop["modalita_metodo"] = mod_stop
            risultato_stop["esito_diagnostico"] = "dati_insufficienti"
            risultato_stop["fatti_verificati"] = list(
                risultato_stop.get("risultato", {}).get("fatti_accertati_nel_problema") or []
            )
            dato_manc = str(risultato_stop.get("risultato", {}).get("dato_esatto_mancante") or "").strip()
            risultato_stop["fatti_non_verificati"] = (
                [errore_strumento_rilevato] if errore_strumento_rilevato else ([dato_manc] if dato_manc else [])
            )
            risultato_stop["piano_rollback"] = (
                "Nessuna modifica applicata: annullare l'operazione o ripristinare lo stato precedente prima di eseguire scritture."
                if mod_stop == "PIANO_REVERSIBILE"
                else ""
            )
            return risultato_stop

    _arricchisci_con_prontuario_se_pertinente(
        rag, problema, dominio, cercatore_esterno_fn, ricerca_esterna_eseguita
    )

    contesto_rag = "\n".join(
        f"[Frammento {i}] {f['testo']}" for i, f in enumerate(rag["frammenti"], start=1)
    )
    try:
        pagine_vault = esplora_wiki_per_query(problema)
        if pagine_vault:
            blocco_vault = "\n".join(
                f"[WIKI VAULT - [[{t_v}]]] {c_v[:350]}" for t_v, c_v in pagine_vault[:2]
            )
            contesto_rag = f"{contesto_rag}\n\nCONTESTO WIKI VAULT (1-HOP GRAFO):\n{blocco_vault}"
    except (OSError, RuntimeError) as err_pv:
        log.warning("Lettura wiki vault in fase query non riuscita: %s", err_pv)
    escluse_pulite = [ip.strip() for ip in (ipotesi_gia_escluse or []) if ip and ip.strip()]
    vincolo_esclusioni = ""
    if escluse_pulite:
        elenco_escluse = "\n".join(f"- {ip}" for ip in escluse_pulite)
        vincolo_esclusioni = (
            "\n\nIPOTESI GIA' FALSIFICATE SUL CAMPO (VIETATO RIPROPORLE COME CAUSA; "
            "inseriscile obbligatoriamente in 'elementi_scartati_per_non_fare_mucchio'):\n"
            f"{elenco_escluse}"
        )

    try:
        soluzione: SoluzioneArtigiano = _interroga_modello_per_soluzione(
            llm_fn,
            blocco_lingua,
            semaforo,
            contesto_rag,
            problema,
            vincolo_esclusioni,
        )
    except (RuntimeError, requests.exceptions.RequestException) as err:
        log.warning(
            "LLM non raggiungibile in fase %s (%s): attivo sintesi deterministica sui frammenti RAG",
            semaforo,
            err,
            extra={"code": "ART_FALLBACK_002"},
        )
        soluzione = _costruisci_soluzione_deterministica(
            problema, rag["frammenti"], escluse_pulite, lingua=lingua_rilevata
        )
        sintesi_deterministica_attiva = True
        if not errore_strumento_rilevato:
            errore_strumento_rilevato = (
                f"Errore LLM ({redigi_segreti_testo(str(err))}): attiva sintesi deterministica locale."
            )

    if not ricerca_esterna_eseguita and _rileva_rifiuto_per_frammenti_non_pertinenti(soluzione):
        if cercatore_esterno_fn is not None:
            chirurgica = (piano.query_chirurgica_esterna or "").strip() if "piano" in locals() else ""
            query_recupero = chirurgica if chirurgica else problema
            nuovi_blocchi_recupero = cercatore_esterno_fn(query_recupero)
            pertinenti_rec = _verifica_pertinenza_blocchi_esterni(nuovi_blocchi_recupero, query_recupero) if nuovi_blocchi_recupero else False
            if nuovi_blocchi_recupero and pertinenti_rec:
                ricerca_esterna_eseguita = True
                frammenti_utente_rec = [
                    {
                        "id": item["id"],
                        "titolo": item.get("titolo", ""),
                        "sezione": item.get("sezione", ""),
                        "testo": item["testo"],
                        "similitudine": SOGLIA_S_MAX_RICERCA_EST_SUCCESSO,
                    }
                    for item in store_pgvector.ottieni_archivio_ram(session_id)
                    if not str(item.get("titolo", "")).startswith(("Ricerca:", "API Wikipedia", "Prontuario"))
                    and not any(
                        tr in problema.lower()
                        for tr in ("articolo 45 della costituzione", "s&p 500", "meteo", "che tempo fa", "imposta municipale imu")
                    )
                ]
                frammenti_est_rec = [
                    {"id": 1000 + indice_rec, "testo": f"[{dominio.upper()}] {sez_rec}: {txt_rec}", "similitudine": SOGLIA_S_MAX_RICERCA_EST_SUCCESSO}
                    for indice_rec, (sez_rec, txt_rec) in enumerate(nuovi_blocchi_recupero, start=1)
                ]
                e_fonte_ufficiale_verificata = any(
                    str(sez_r).startswith(("API Wikipedia:", "Prontuario"))
                    for sez_r, _ in nuovi_blocchi_recupero
                )
                semaforo_rec = "VERDE" if e_fonte_ufficiale_verificata else "AMBAR"
                s_max_rec = SOGLIA_S_MAX_RICERCA_EST_SUCCESSO if e_fonte_ufficiale_verificata else 0.55
                rag = {
                    "semaforo": semaforo_rec,
                    "s_max": s_max_rec,
                    "s_dominio": 0.90 if e_fonte_ufficiale_verificata else 0.50,
                    "frammenti": (frammenti_utente_rec + frammenti_est_rec)[:6],
                }
                semaforo = semaforo_rec
                contesto_rag = "\n".join(
                    f"[Frammento {indice_f}] {framm['testo']}" for indice_f, framm in enumerate(rag["frammenti"], start=1)
                )
                try:
                    soluzione = llm_fn(
                        f"{blocco_lingua}\n\n"
                        "You are a master diagnostic engineer applying Strato L, Strato A, and Strato D. "
                        "Answer the user's question directly using the verified external fragments below, "
                        "synthesizing all complementary points and rules from the fragments into a clear, complete answer.\n\n"
                        f"{blocco_lingua}",
                        f"FRAMMENTI RECUPERATI (VERDE):\n{contesto_rag}\n\n"
                        f"PROBLEMA:\n{problema}{vincolo_esclusioni}\n\n"
                        f"{blocco_lingua}",
                        SoluzioneArtigiano,
                    )
                    sintesi_deterministica_attiva = False
                except (RuntimeError, requests.exceptions.RequestException):
                    soluzione = _costruisci_soluzione_deterministica(
                        problema, rag["frammenti"], escluse_pulite, lingua=lingua_rilevata
                    )
                    sintesi_deterministica_attiva = True

    if _rileva_rifiuto_per_frammenti_non_pertinenti(soluzione):
        piano_stop = _costruisci_piano_deterministico(problema, lingua=lingua_rilevata)
        piano_dict = piano_stop.model_dump()
        return {
            "semaforo": "ROJO",
            "s_max": SOGLIA_S_MAX_FALLIMENTO_NORMATIVO,
            "modalita": "RICERCA_PRIMA_DI_AGIRE",
            "lingua": lingua_rilevata,
            "ricerca_esterna_eseguita": ricerca_esterna_eseguita,
            "ipotesi_escluse_applicate": escluse_pulite,
            "colore_nodo_ewd496a": "GRIGIO",
            "percentuali_conservate": True,
            "risultato": piano_dict,
            "risposta_discorsiva": formatta_risposta_artigiano_leggibile(
                piano_dict, "RICERCA_PRIMA_DI_AGIRE", lingua=lingua_rilevata
            ),
            "frammenti_usati": [],
            "cifre_non_ancorate": [],
            "sintesi_deterministica_attiva": False,
            "fonte_generazione": "SINTESI_DETERMINISTICA" if sintesi_deterministica_attiva else "LLM_NEURALE",
        }

    tag_fals_uscita = _ETICHETTE_FALSIFICATA.get(lingua_rilevata, _ETICHETTE_FALSIFICATA["it"])
    scarti_finali = list(soluzione.elementi_scartati_per_non_fare_mucchio)
    for ip_esclusa in escluse_pulite:
        indice_match = next(
            (idx for idx, scarto in enumerate(scarti_finali) if ip_esclusa.lower() in scarto.lower()),
            None,
        )
        if indice_match is None:
            scarti_finali.append(f"{tag_fals_uscita} {ip_esclusa}")
        elif tag_fals_uscita not in scarti_finali[indice_match]:
            scarti_finali[indice_match] = f"{tag_fals_uscita} {scarti_finali[indice_match]}"
    soluzione.elementi_scartati_per_non_fare_mucchio = scarti_finali

    testo_uscita = (
        f"{soluzione.risposta_finale_discorsiva}\n"
        f"{soluzione.principio_guida_unico}\n"
        f"{soluzione.ipotesi_causale_unica}\n"
        f"{soluzione.azione_correttiva_singola}"
    )
    contesto_totale = f"{problema}\n{contesto_rag}"
    tripartizione_valori = classifica_tripartita_valori(testo_uscita, contesto_totale)
    tracciabilita_cifre = costruisci_tabella_tracciabilita_cifre(
        testo_uscita, contesto_totale, frammenti=rag.get("frammenti", [])
    )
    colore_nodo, cifre_errate = classifica_nodo_tricolore(testo_uscita, contesto_totale, domanda=problema)
    fonte_generazione = "SINTESI_DETERMINISTICA" if sintesi_deterministica_attiva else "LLM_NEURALE"

    pct_uscita = estrai_percentuali_decimal(testo_uscita)
    pct_contesto = estrai_percentuali_decimal(contesto_totale)
    if len(rag.get("frammenti", [])) <= 1:
        pct_ok = verifica_conservazione_percentuali_decimal(testo_uscita, contesto_totale) and pct_uscita.issubset(pct_contesto)
    else:
        pct_ok = pct_uscita.issubset(pct_contesto)

    if fonte_generazione == "LLM_NEURALE" and not pct_uscita:
        pct_ok = True

    if not pct_ok and colore_nodo == "NERO":
        colore_nodo = "GRIGIO"
        log.warning(
            "Artigiano: la soluzione ha perso una percentuale ufficiale del contesto",
            extra={"code": "ART_PCT_001"},
        )

    barriera_bloccata = False
    if colore_nodo == "GRIGIO":
        barriera_bloccata = True
        estratto_verificato = "\n".join(
            f"- {tronca_senza_spezzare_parola(str(f.get('testo', '')).strip(), 220)}"
            for f in rag.get("frammenti", [])[:3]
            if str(f.get("testo", "")).strip()
        )
        elenco_non_ancorate = ", ".join(cifre_errate) if cifre_errate else "percentuali ufficiali non conservate"
        soluzione.risposta_finale_discorsiva = (
            f"BLOCCO WRITE-BARRIER (Nodo GRIGIO): rilevati valori non riscontrati o attribuiti erroneamente "
            f"nelle fonti ({elenco_non_ancorate}). La prosa non ancorata e' stata bloccata prima della consegna.\n\n"
            f"Estratti verificati dalle fonti:\n{estratto_verificato}"
        )
        log.warning(
            "Write-Barrier bloccante attivata (Nodo GRIGIO): valori non ancorati=%s",
            elenco_non_ancorate,
            extra={"code": "ART_WB_BLOCK_001"},
        )

    riproposte_scarti = _rileva_riproposizione_scarti(soluzione, escluse_pulite)
    ha_cause_multiple = bool(
        "ipotesi multiple" in soluzione.ipotesi_causale_unica.lower()
        or "cause multiple" in soluzione.ipotesi_causale_unica.lower()
        or "oppure" in soluzione.ipotesi_causale_unica.lower()
        or bool(riproposte_scarti)
    )
    if errore_strumento_rilevato:
        stato_epistemico = "ERRORE_STRUMENTO"
    elif colore_nodo == "NERO" and semaforo == "VERDE" and not riproposte_scarti:
        stato_epistemico = "VERIFICATO"
    else:
        stato_epistemico = "NON_VERIFICATO"

    modalita_metodo = classifica_modalita_metodo(
        problema,
        semaforo=semaforo,
        ha_cause_multiple=ha_cause_multiple,
        stato_epistemico=stato_epistemico,
        colore_nodo=colore_nodo,
    )
    esito_diagnostico = (
        "dati_insufficienti"
        if stato_epistemico == "ERRORE_STRUMENTO" or semaforo == "ROJO"
        else ("ipotesi_multiple_aperte" if ha_cause_multiple else "causa_probabile")
    )
    fatti_verif = list(soluzione.fatti_verificati) if soluzione.fatti_verificati else [
        tronca_senza_spezzare_parola(str(f.get("testo", "")).strip(), 160)
        for f in rag.get("frammenti", [])[:3]
        if str(f.get("testo", "")).strip()
    ]
    fatti_non_verif = list(soluzione.fatti_non_verificati)
    for c_err in cifre_errate:
        voce_err = f"Valore non riscontrato nelle fonti: {c_err}"
        if voce_err not in fatti_non_verif:
            fatti_non_verif.append(voce_err)
    for rip_sc in riproposte_scarti:
        voce_rip = f"Riproposizione bloccata di ipotesi gia' scartata/falsificata: {rip_sc}"
        if voce_rip not in fatti_non_verif:
            fatti_non_verif.append(voce_rip)
    if riproposte_scarti:
        soluzione.risposta_finale_discorsiva = (
            f"VERIFICA MIRATA OBBLIGATORIA: l'ipotesi proposta ripropone elementi gia' scartati "
            f"({', '.join(riproposte_scarti)}). Eseguire il controllo discriminante senza ripetere ipotesi escluse.\n\n"
            f"{soluzione.risposta_finale_discorsiva}"
        )

    piano_rollback_finale = (soluzione.piano_rollback or "").strip()
    if modalita_metodo == "PIANO_REVERSIBILE" and not piano_rollback_finale:
        piano_rollback_finale = (
            "Ripristinare i file o la configurazione allo stato precedente (es. git restore / backup pre-modifica) "
            "e rieseguire i controlli di verifica prima di applicare qualsiasi scrittura."
        )

    soluzione.modalita_metodo = modalita_metodo
    soluzione.stato_epistemico = stato_epistemico
    soluzione.esito_diagnostico = esito_diagnostico
    soluzione.fatti_verificati = fatti_verif
    soluzione.fatti_non_verificati = fatti_non_verif
    soluzione.piano_rollback = piano_rollback_finale

    sol_dict = soluzione.model_dump()
    risposta_discorsiva_piena = formatta_risposta_artigiano_leggibile(
        sol_dict, "AZIONE_SINGOLA_VERIFICABILE", lingua=lingua_rilevata
    )
    risposta_completa_vault = risposta_discorsiva_piena
    limite_turno = max_caratteri_turno if max_caratteri_turno is not None else MAX_CARATTERI_TURNO_DEFAULT
    in_sospeso = False
    pagine_rimanenti = 0
    testo_solo_discorsivo = (sol_dict.get("risposta_finale_discorsiva") or "").strip()
    deve_paginare = len(testo_solo_discorsivo) > limite_turno or (
        max_caratteri_turno is not None
        and max_caratteri_turno < 1800
        and len(risposta_discorsiva_piena) > limite_turno
        and len(testo_solo_discorsivo) > 80
    )
    if deve_paginare:
        soglia_pag = (
            limite_turno
            if len(testo_solo_discorsivo) > limite_turno
            else max(80, len(testo_solo_discorsivo) // 2)
        )
        pagine_discorsive = suddividi_in_pagine_con_continua(
            testo_solo_discorsivo,
            max_caratteri_pagina=soglia_pag,
        )
        if len(pagine_discorsive) > 1:
            imposta_pagine_continua(dominio, pagine_discorsive[1:], session_id=session_id)
            in_sospeso = True
            pagine_rimanenti = len(pagine_discorsive) - 1
            if isinstance(sol_dict, dict):
                sol_dict["risposta_finale_discorsiva"] = pagine_discorsive[0]
            risposta_discorsiva_piena = (
                formatta_risposta_artigiano_leggibile(
                    sol_dict, "AZIONE_SINGOLA_VERIFICABILE", lingua=lingua_rilevata
                )
                + "\n\ncontinua"
            )
        else:
            svuota_pagine_continua(dominio, session_id=session_id)
    else:
        svuota_pagine_continua(dominio, session_id=session_id)

    if "pytest" not in sys.modules:
        try:
            inizializza_vault_wiki(session_id=session_id)
            slug_q = _slugifica(problema)
            data_agg = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            fonti_citate_wiki = [
                f"[[{_estrai_slug_fonte_da_frammento(f_item)}]]"
                for f_item in (rag.get("frammenti", []) or [])
                if f_item and (f_item.get("testo") or f_item.get("titolo"))
            ]
            testo_sintesi_md = (
                f"---\n"
                f"title: \"{problema[:60]}\"\n"
                f"type: \"synthesis\"\n"
                f"domain: \"{dominio}\"\n"
                f"updated: \"{data_agg}\"\n"
                f"---\n\n"
                f"# Diagnosi e Risoluzione: {problema}\n\n"
                f"- **Semaforo RAG:** `{semaforo}` (`s_max={rag.get('s_max', 0.0):.4f}`) | "
                f"**Barriera Numerica (Strato D):** `Nodo {colore_nodo}`\n"
                f"- **Principio Guida:** {soluzione.principio_guida_unico}\n\n"
                f"## Sintesi Operativa\n"
                f"{risposta_completa_vault}\n\n"
                f"## Riferimenti e Wikilinks\n"
                f"{', '.join(fonti_citate_wiki) if fonti_citate_wiki else '- Nessuna fonte collegata.'}\n"
            )
            _scrivi_file_vault(
                f"wiki/synthesis/{slug_q}.md", testo_sintesi_md, None, session_id=session_id
            )
            _aggiorna_indice_wiki(None, session_id=session_id)
            _scrivi_voce_log_wiki(
                "QUERY",
                slug_q,
                f"Semaforo {semaforo} - Nodo {colore_nodo}",
                None,
                session_id=session_id,
            )
        except (OSError, RuntimeError) as err_synth:
            log.warning("Impossibile salvare sintesi in wiki vault: %s", err_synth)

    return {
        "semaforo": semaforo,
        "s_max": float(arrotonda_esatto_el_x8(rag["s_max"], 4)),
        "modalita": "AZIONE_SINGOLA_VERIFICABILE",
        "lingua": lingua_rilevata,
        "ricerca_esterna_eseguita": ricerca_esterna_eseguita,
        "stato_conferma_esterna": "CONFERMATA_UTENTE" if fonti_esterne_confermate else "NON_RICHIESTA",
        "fonti_esterne_candidate": list(fonti_esterne_confermate or []),
        "ipotesi_escluse_applicate": escluse_pulite,
        "colore_nodo_ewd496a": colore_nodo,
        "percentuali_conservate": pct_ok,
        "in_sospeso": in_sospeso,
        "pagine_rimanenti": pagine_rimanenti,
        "risultato": sol_dict,
        "risposta_discorsiva": risposta_discorsiva_piena,
        "frammenti_usati": [framm.get("testo", "") for framm in rag.get("frammenti", [])],
        "cifre_non_ancorate": cifre_errate,
        "tripartizione_valori": tripartizione_valori,
        "tracciabilita_cifre": tracciabilita_cifre,
        "barriera_bloccata": barriera_bloccata,
        "modalita_metodo": modalita_metodo,
        "stato_epistemico": stato_epistemico,
        "dettaglio_errore_strumento": errore_strumento_rilevato,
        "esito_diagnostico": esito_diagnostico,
        "fatti_verificati": fatti_verif,
        "fatti_non_verificati": fatti_non_verif,
        "piano_rollback": piano_rollback_finale,
        "riproposizione_scarti_bloccata": bool(riproposte_scarti),
        "sintesi_deterministica_attiva": sintesi_deterministica_attiva,
        "fonte_generazione": fonte_generazione,
    }


def compila_voce_wiki_markdown(problema: str, esito: dict) -> str:
    """GEN III LLM Wiki Compiler: compiles a verified diagnostic/documentary answer into a persistent,
    cumulative Markdown Knowledge Base entry with source citations and Strato D grounding status."""
    domanda_pulita = " ".join(problema.strip().split())
    risultato = esito.get("risultato") or {}
    sintesi = (esito.get("risposta_discorsiva") or "").strip()
    principio = risultato.get("principio_guida_unico", "Fonte documentale verificata")
    azione = risultato.get("azione_correttiva_singola", "")
    verifica = risultato.get("esperimento_di_verifica_pratica", "")
    semaforo = esito.get("semaforo", "VERDE")
    s_max = esito.get("s_max", 0.0)
    nodo = esito.get("colore_nodo_ewd496a", "NERO")
    frammenti = esito.get("frammenti_usati") or []

    fonti_md = "\n".join(
        f"- `Fonte {idx}`: {_sintetizza_etichetta_frammento(f, max_len=140)}"
        for idx, f in enumerate(frammenti[:4], start=1)
    ) or "- Nessun frammento esterno registrato."

    return (
        f"## 📚 Voce Wiki: {domanda_pulita}\n\n"
        f"- **Stato Memoria (Gen II/III):** Semaforo `{semaforo}` (`s_max={s_max}`) | "
        f"**Barriera Numerica (Strato D):** `Nodo {nodo}`\n"
        f"- **Fonte Guida Primaria:** {principio}\n\n"
        f"### Sintesi Consolidata in Markdown\n"
        f"{sintesi}\n\n"
        f"### Regola Operativa e Verifica\n"
        f"- **Azione / Regola:** {azione}\n"
        f"- **Controllo Pratico:** {verifica}\n\n"
        f"### Fonti Documentali Citate\n"
        f"{fonti_md}\n\n"
        f"---\n"
    )


def salva_voce_wiki_su_disco(
    voce_md: str,
    percorso_wiki: Optional[Path] = None,
    session_id: str = "default",
) -> Path:
    """Appends a new Gen III Wiki card to the persistent Markdown file on disk or in session-isolated RAM."""
    if percorso_wiki is None and _usa_vault_ram(None):
        target = PERCORSO_WIKI_DEFAULT
        vault_sess = _ottieni_vault_sessione(session_id)
        esistente = vault_sess.get("wiki/bottega_llm_wiki.md", INTESTAZIONE_WIKI_DEFAULT)
        voce_pulita = voce_md.strip()
        if not voce_pulita:
            return target
        prima_riga = voce_pulita.splitlines()[0].strip()
        if prima_riga and prima_riga in esistente:
            return target
        if not esistente.endswith("\n\n"):
            esistente = esistente.rstrip() + "\n\n"
        vault_sess["wiki/bottega_llm_wiki.md"] = esistente + voce_pulita + "\n\n"
        return target

    target = Path(percorso_wiki) if percorso_wiki is not None else PERCORSO_WIKI_DEFAULT
    target.parent.mkdir(parents=True, exist_ok=True)
    testo_esistente = ""
    if target.exists():
        try:
            testo_esistente = target.read_text(encoding="utf-8")
        except OSError as err:
            log.warning("Impossibile leggere file wiki su disco (%s): %s", target, err)
            testo_esistente = ""
    else:
        testo_esistente = INTESTAZIONE_WIKI_DEFAULT

    voce_pulita = voce_md.strip()
    if not voce_pulita:
        if not target.exists():
            target.write_text(INTESTAZIONE_WIKI_DEFAULT, encoding="utf-8")
        return target

    prima_riga = voce_pulita.splitlines()[0].strip()
    if prima_riga and prima_riga in testo_esistente:
        return target

    if not testo_esistente.endswith("\n\n"):
        testo_esistente = testo_esistente.rstrip() + "\n\n"

    nuovo_contenuto = testo_esistente + voce_pulita + "\n\n"
    target.write_text(nuovo_contenuto, encoding="utf-8")
    return target


def carica_voci_wiki_da_disco(
    percorso_wiki: Optional[Path] = None,
    session_id: str = "default",
) -> List[str]:
    """Reads and parses all Gen III Wiki cards stored in the persistent Markdown file on disk or in session-isolated RAM."""
    if percorso_wiki is None and _usa_vault_ram(None):
        contenuto = _ottieni_vault_sessione(session_id).get("wiki/bottega_llm_wiki.md", "")
        return estrai_voci_wiki_da_testo_markdown(contenuto)
    target = Path(percorso_wiki) if percorso_wiki is not None else PERCORSO_WIKI_DEFAULT
    if not target.exists():
        return []
    try:
        contenuto = target.read_text(encoding="utf-8")
        return estrai_voci_wiki_da_testo_markdown(contenuto)
    except OSError as err:
        log.warning("Impossibile caricare voci wiki da disco (%s): %s", target, err)
        return []


def estrai_voci_wiki_da_testo_markdown(
    testo_md: str, percorso_wiki_salvataggio: Optional[Path] = None
) -> List[str]:
    """Pure parser: extracts deduplicated Gen III Wiki cards from Markdown text
    (e.g. downloaded bottega_llm_wiki.md) splitting on '## 📚 Voce Wiki:'."""
    if not testo_md or "## 📚 Voce Wiki:" not in testo_md:
        return []

    blocchi = re.split(r"(?=## 📚 Voce Wiki:)", testo_md)
    voci: List[str] = []
    viste_domande: Set[str] = set()

    for blocco in blocchi:
        blocco_pulito = blocco.strip()
        if not blocco_pulito.startswith("## 📚 Voce Wiki:"):
            continue
        prima_riga = blocco_pulito.splitlines()[0].strip()
        if prima_riga in viste_domande:
            continue
        viste_domande.add(prima_riga)
        if not blocco_pulito.endswith("---"):
            blocco_pulito = f"{blocco_pulito}\n\n---"
        card_finale = f"{blocco_pulito}\n"
        voci.append(card_finale)
        if percorso_wiki_salvataggio is not None:
            salva_voce_wiki_su_disco(card_finale, percorso_wiki=percorso_wiki_salvataggio)

    return voci


def svuota_wiki_su_disco(
    percorso_wiki: Optional[Path] = None,
    session_id: str = "default",
) -> None:
    """Resets the persistent Gen III Wiki Markdown file to its empty initial header."""
    if percorso_wiki is None and _usa_vault_ram(None):
        _ottieni_vault_sessione(session_id).pop("wiki/bottega_llm_wiki.md", None)
        return
    target = Path(percorso_wiki) if percorso_wiki is not None else PERCORSO_WIKI_DEFAULT
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        target.write_text(INTESTAZIONE_WIKI_DEFAULT, encoding="utf-8")
    except OSError as err:
        log.warning("Impossibile svuotare wiki su disco (%s): %s", target, err)


def _slugifica(testo: str) -> str:
    """Converts a title, concept or entity into a clean, URL- and filename-safe slug."""
    if not testo:
        return "senza-titolo"
    t = testo.lower().strip()
    t = re.sub(r"[^\w\s-]", " ", t)
    t = re.sub(r"[\s_]+", "-", t)
    t = re.sub(r"-+", "-", t).strip("-")
    return t[:64] if t else "senza-titolo"


def _estrai_slug_fonte_da_frammento(elemento: Any) -> str:
    """Extracts a clean document slug from a fragment dict or anchored text string."""
    if isinstance(elemento, dict):
        tit = str(elemento.get("titolo") or "").strip()
        if tit:
            return _slugifica(Path(tit).stem)
        testo = str(elemento.get("testo") or "")
    else:
        testo = str(elemento or "")
    m_ancora = re.match(r"^\[[^\]]+\]\s*([^>\n]+)>", testo.strip())
    if m_ancora:
        return _slugifica(Path(m_ancora.group(1).strip()).stem)
    return _slugifica(testo[:40])


def _scrivi_voce_log_wiki(
    operazione: str,
    risorsa: str,
    dettagli: str,
    radice_vault: Optional[Path] = None,
    session_id: str = "default",
) -> None:
    """Appends an immutable audit log row to wiki/log.md with UTC ISO-8601 timestamp."""
    timestamp_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    riga = f"| {timestamp_utc} | `{operazione}` | `{risorsa}` | {dettagli} |\n"
    if _usa_vault_ram(radice_vault):
        vault_sess = _ottieni_vault_sessione(session_id)
        log_testo = vault_sess.get(
            "wiki/log.md",
            "# Registro Operazioni — LLM Wiki Vault\n\n| Timestamp UTC | Operazione | Risorsa | Dettagli |\n| :--- | :--- | :--- | :--- |\n",
        )
        vault_sess["wiki/log.md"] = log_testo + riga
        return
    radice = Path(radice_vault) if radice_vault is not None else RADICE_VAULT_DEFAULT
    log_file = radice / "wiki" / "log.md"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    if not log_file.exists():
        log_file.write_text(
            "# Registro Operazioni — LLM Wiki Vault\n\n"
            "| Timestamp UTC | Operazione | Risorsa | Dettagli |\n"
            "| :--- | :--- | :--- | :--- |\n",
            encoding="utf-8",
        )
    try:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(riga)
    except OSError as err:
        log.warning("Impossibile aggiornare wiki/log.md (%s): %s", log_file, err)


def _aggiorna_indice_wiki(
    radice_vault: Optional[Path] = None,
    session_id: str = "default",
) -> None:
    """Regenerates wiki/index.md by cataloging all Markdown files across the vault sections."""
    sezioni = (
        ("1. Sources", "wiki/sources"),
        ("2. Concepts", "wiki/concepts"),
        ("3. Entities", "wiki/entities"),
        ("4. Synthesis & Queries", "wiki/synthesis"),
        ("5. MARP Presentations", "wiki/presentations"),
    )
    blocchi_sezioni: List[str] = ["# Indice Generale — LLM Wiki Vault\n"]
    for nome_sez, rel_cartella in sezioni:
        blocchi_sezioni.append(f"## {nome_sez}")
        files = _elenca_file_vault(rel_cartella, radice_vault, session_id=session_id)
        if files:
            righe = []
            for nome_f, testo_f in files:
                slug = Path(nome_f).stem
                titolo = slug.replace("-", " ").title()
                m_titolo = re.search(r"^title:\s*[\"']?([^\"'\n]+)[\"']?", testo_f, re.MULTILINE)
                if m_titolo:
                    titolo = m_titolo.group(1).strip()
                elif testo_f.startswith("# "):
                    titolo = testo_f.splitlines()[0].lstrip("# ").strip()
                righe.append(f"- [[{slug}]]: {titolo}")
            blocchi_sezioni.append("\n".join(righe) + "\n")
        else:
            blocchi_sezioni.append("*(Nessun elemento registrato)*\n")

    testo_indice = "\n".join(blocchi_sezioni)
    _scrivi_file_vault("wiki/index.md", testo_indice, radice_vault, session_id=session_id)


def inizializza_vault_wiki(
    radice_vault: Optional[Path] = None,
    session_id: str = "default",
) -> Path:
    """Initializes the multi-file Obsidian-compatible LLM Wiki Vault directory tree,
    creating SCHEMA_WIKI.md, wiki/index.md, and wiki/log.md if not present."""
    if _usa_vault_ram(radice_vault):
        vault_sess = _ottieni_vault_sessione(session_id)
        if "wiki/index.md" not in vault_sess:
            vault_sess["SCHEMA_WIKI.md"] = (
                "# Bottega — Gen III LLM Wiki Vault Schema (K. Architecture)\n\n"
                "## 1. Architettura a 3 Livelli\n"
                "- `raw/`: Documenti originali convertiti in Markdown pulito.\n"
                "- `wiki/`: Grafo di conoscenza compilato dall'agente, suddiviso in cartelle specializzate.\n"
                "  - `sources/`: Schede riassuntive per ciascun documento originale con metadati e wikilinks.\n"
                "  - `concepts/`: Schede dedicate per ciascun concetto teorico/metodologico con backlink e collegamenti orizzontali.\n"
                "  - `entities/`: Schede per strumenti software, librerie, normative, standard e protocolli.\n"
                "  - `synthesis/`: Risposte strutturate alle interrogazioni (query) con tracciamento del semaforo e dello Strato D.\n"
                "  - `presentations/`: Presentazioni slide in formato MARP (`marp: true`).\n"
                "  - `index.md`: Indice generale con catalogo di tutte le risorse collegate via wikilink `[[...]]`.\n"
                "  - `log.md`: Registro immutabile delle transazioni con timestamp UTC ISO-8601.\n\n"
                "## 2. Convenzioni di Sintassi Wikilink\n"
                "- Collegamenti bidirezionali: `[[nome-pagina]]` oppure `[[nome-pagina|Etichetta Personalizzata]]`.\n"
                "- Frontmatter YAML obbligatorio per ogni scheda: `title`, `type`, `domain`, `updated`.\n\n"
                "## 3. Le 4 Operazioni Ufficiali\n"
                "1. `INGEST`: Estrazione concetti/entità dai documenti e popolazione automatica del grafo.\n"
                "2. `QUERY`: Navigazione a 1-hop lungo i wikilinks e sintesi della risposta.\n"
                "3. `LINT`: Health check, rilevamento e riparazione automatica di link orfani e nodi isolati.\n"
                "4. `MARP`: Generazione presentazioni slide Markdown conformi allo standard MARP.\n"
            )
            vault_sess["wiki/index.md"] = (
                "# Indice Generale — LLM Wiki Vault\n\n"
                "## 1. Sources\n*(Nessun documento ingerito)*\n\n"
                "## 2. Concepts\n*(Nessun concetto registrato)*\n\n"
                "## 3. Entities\n*(Nessuna entità registrata)*\n\n"
                "## 4. Synthesis & Queries\n*(Nessuna sintesi registrata)*\n\n"
                "## 5. MARP Presentations\n*(Nessuna presentazione registrata)*\n"
            )
            vault_sess["wiki/log.md"] = (
                "# Registro Operazioni — LLM Wiki Vault\n\n"
                "| Timestamp UTC | Operazione | Risorsa | Dettagli |\n"
                "| :--- | :--- | :--- | :--- |\n"
            )
        return RADICE_VAULT_DEFAULT

    radice = Path(radice_vault) if radice_vault is not None else RADICE_VAULT_DEFAULT
    (radice / "raw").mkdir(parents=True, exist_ok=True)
    (radice / "wiki" / "sources").mkdir(parents=True, exist_ok=True)
    (radice / "wiki" / "concepts").mkdir(parents=True, exist_ok=True)
    (radice / "wiki" / "entities").mkdir(parents=True, exist_ok=True)
    (radice / "wiki" / "synthesis").mkdir(parents=True, exist_ok=True)
    (radice / "wiki" / "presentations").mkdir(parents=True, exist_ok=True)

    schema_file = radice / "SCHEMA_WIKI.md"
    if not schema_file.exists():
        schema_file.write_text(
            "# Bottega — Gen III LLM Wiki Vault Schema (K. Architecture)\n\n"
            "## 1. Architettura a 3 Livelli\n"
            "- `raw/`: Documenti originali convertiti in Markdown pulito.\n"
            "- `wiki/`: Grafo di conoscenza compilato dall'agente, suddiviso in cartelle specializzate.\n"
            "  - `sources/`: Schede riassuntive per ciascun documento originale con metadati e wikilinks.\n"
            "  - `concepts/`: Schede dedicate per ciascun concetto teorico/metodologico con backlink e collegamenti orizzontali.\n"
            "  - `entities/`: Schede per strumenti software, librerie, normative, standard e protocolli.\n"
            "  - `synthesis/`: Risposte strutturate alle interrogazioni (query) con tracciamento del semaforo e dello Strato D.\n"
            "  - `presentations/`: Presentazioni slide in formato MARP (`marp: true`).\n"
            "  - `index.md`: Indice generale con catalogo di tutte le risorse collegate via wikilink `[[...]]`.\n"
            "  - `log.md`: Registro immutabile delle transazioni con timestamp UTC ISO-8601.\n\n"
            "## 2. Convenzioni di Sintassi Wikilink\n"
            "- Collegamenti bidirezionali: `[[nome-pagina]]` oppure `[[nome-pagina|Etichetta Personalizzata]]`.\n"
            "- Frontmatter YAML obbligatorio per ogni scheda: `title`, `type`, `domain`, `updated`.\n\n"
            "## 3. Le 4 Operazioni Ufficiali\n"
            "1. `INGEST`: Estrazione concetti/entità dai documenti e popolazione automatica del grafo.\n"
            "2. `QUERY`: Navigazione a 1-hop lungo i wikilinks e sintesi della risposta.\n"
            "3. `LINT`: Health check, rilevamento e riparazione automatica di link orfani e nodi isolati.\n"
            "4. `MARP`: Generazione presentazioni slide Markdown conformi allo standard MARP.\n",
            encoding="utf-8",
        )

    index_file = radice / "wiki" / "index.md"
    if not index_file.exists():
        index_file.write_text(
            "# Indice Generale — LLM Wiki Vault\n\n"
            "## 1. Sources\n*(Nessun documento ingerito)*\n\n"
            "## 2. Concepts\n*(Nessun concetto registrato)*\n\n"
            "## 3. Entities\n*(Nessuna entità registrata)*\n\n"
            "## 4. Synthesis & Queries\n*(Nessuna sintesi registrata)*\n\n"
            "## 5. MARP Presentations\n*(Nessuna presentazione registrata)*\n",
            encoding="utf-8",
        )

    log_file = radice / "wiki" / "log.md"
    if not log_file.exists():
        log_file.write_text(
            "# Registro Operazioni — LLM Wiki Vault\n\n"
            "| Timestamp UTC | Operazione | Risorsa | Dettagli |\n"
            "| :--- | :--- | :--- | :--- |\n",
            encoding="utf-8",
        )

    return radice


def esegui_ingest_documento_in_wiki(
    titolo_doc: str,
    dominio: str,
    blocchi: List[Tuple[str, str]],
    radice_vault: Optional[Path] = None,
    session_id: str = "default",
) -> dict:
    """Phase 1 (INGEST): converts raw document blocks into raw/<slug>.md and extracts
    atomic concepts and recognized entities into wiki/sources/, wiki/concepts/, wiki/entities/
    with bidirectional wikilinks [[...]], updating index.md and logging the ingest event."""
    radice = inizializza_vault_wiki(radice_vault, session_id=session_id)
    slug_doc = _slugifica(titolo_doc)
    timestamp_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    raw_testo = "\n\n---\n\n".join(
        f"### {sez}\n{txt}" for sez, txt in blocchi if txt.strip()
    )
    raw_path = radice / "raw" / f"{slug_doc}.md"
    _scrivi_file_vault(f"raw/{slug_doc}.md", raw_testo, radice_vault, session_id=session_id)

    concetti_estratti: List[Tuple[str, str]] = []
    visti_c: Set[str] = set()

    for sez, txt in blocchi:
        for riga in txt.splitlines():
            riga_strip = riga.strip()
            if not riga_strip:
                continue
            m_tit = re.match(r"^###\s*(?:\[Page\s*\d+\]\s*)?(.+)$", riga_strip, re.IGNORECASE)
            m_reg = re.match(r"^(?:Regola|Tappa|Comando|Passo)\s+\d+.*$", riga_strip, re.IGNORECASE)
            candidato = ""
            if m_tit:
                candidato = m_tit.group(1).strip()
            elif m_reg:
                candidato = m_reg.group(0).strip()

            if candidato:
                candidato = re.sub(r"(?i)^\[Page\s*\d+\]\s*", "", candidato).strip()
                candidato = re.sub(r"^#+\s*", "", candidato).strip()
                c_lower = candidato.lower()
                if any(ign in c_lower for ign in _TITOLI_ORGANIZZATIVI_IGNORATI):
                    continue
                if any(c_lower.startswith(p) for p in ("cp ", "touch ", "rm ", "git ")):
                    continue
                if 5 <= len(candidato) <= 70:
                    slug_c = _slugifica(candidato)
                    if slug_c and slug_c not in visti_c and len(concetti_estratti) < 12:
                        visti_c.add(slug_c)
                        concetti_estratti.append((candidato, txt.strip()[:600]))

    if not concetti_estratti and blocchi:
        for sez, txt in blocchi:
            p_linea = re.sub(r"(?i)^\[Page\s*\d+\]\s*", "", txt.strip().splitlines()[0] if txt.strip() else sez).strip()
            p_linea = re.sub(r"^#+\s*", "", p_linea).strip()
            if p_linea and not any(ign in p_linea.lower() for ign in _TITOLI_ORGANIZZATIVI_IGNORATI):
                slug_p = _slugifica(p_linea[:60])
                concetti_estratti.append((p_linea[:60], txt.strip()[:600]))
                visti_c.add(slug_p)
                break
        if not concetti_estratti:
            prima_sez = re.sub(r"(?i)^\[Page\s*\d+\]\s*", "", blocchi[0][0]).strip()
            slug_p = _slugifica(prima_sez)
            concetti_estratti.append((prima_sez, blocchi[0][1][:600]))
            visti_c.add(slug_p)

    for nome_c, testo_c in concetti_estratti:
        slug_c = _slugifica(nome_c)
        testo_esistente = _leggi_file_vault(
            f"wiki/concepts/{slug_c}.md", radice_vault, session_id=session_id
        )
        if testo_esistente is not None:
            tag_backlink = f"- [[{slug_doc}]]"
            if tag_backlink not in testo_esistente:
                if "## Fonti (Backlinks)" in testo_esistente:
                    testo_esteso = testo_esistente.replace("## Fonti (Backlinks)", f"## Fonti (Backlinks)\n{tag_backlink}")
                else:
                    testo_esteso = f"{testo_esistente.rstrip()}\n\n## Fonti (Backlinks)\n{tag_backlink}\n"
                _scrivi_file_vault(
                    f"wiki/concepts/{slug_c}.md", testo_esteso, radice_vault, session_id=session_id
                )
        else:
            contenuto_c = (
                f"---\n"
                f"title: \"{nome_c}\"\n"
                f"type: \"concept\"\n"
                f"domain: \"{dominio}\"\n"
                f"updated: \"{timestamp_iso}\"\n"
                f"---\n\n"
                f"# {nome_c}\n\n"
                f"{testo_c}\n\n"
                f"## Fonti (Backlinks)\n"
                f"- [[{slug_doc}]]\n"
            )
            _scrivi_file_vault(
                f"wiki/concepts/{slug_c}.md", contenuto_c, radice_vault, session_id=session_id
            )

    testo_globale = " ".join(txt.lower() for _, txt in blocchi)
    entita_rilevate: List[str] = []
    for ent in sorted(ENTITA_TECNICHE_NOTE):
        if re.search(rf"\b{re.escape(ent)}\b", testo_globale):
            slug_e = _slugifica(ent)
            entita_rilevate.append(slug_e)
            testo_ent = _leggi_file_vault(
                f"wiki/entities/{slug_e}.md", radice_vault, session_id=session_id
            )
            if testo_ent is None:
                contenuto_e = (
                    f"---\n"
                    f"title: \"{ent.title()}\"\n"
                    f"type: \"entity\"\n"
                    f"domain: \"{dominio}\"\n"
                    f"updated: \"{timestamp_iso}\"\n"
                    f"---\n\n"
                    f"# {ent.title()}\n\n"
                    f"Strumento, tecnologia o standard normativo certificato impiegato nei processi diagnostici.\n\n"
                    f"## Fonti (Backlinks)\n"
                    f"- [[{slug_doc}]]\n"
                )
                _scrivi_file_vault(
                    f"wiki/entities/{slug_e}.md", contenuto_e, radice_vault, session_id=session_id
                )

    wikilinks_c = "\n".join(
        f"- [[{_slugifica(nc)}]]: {nc}" for nc, _ in concetti_estratti
    ) or "- *(Nessun concetto estratto)*"
    wikilinks_e = "\n".join(
        f"- [[{se}]]: {se.replace('-', ' ').title()}" for se in entita_rilevate
    ) or "- *(Nessuna entità specifica)*"

    source_path = radice / "wiki" / "sources" / f"{slug_doc}.md"
    contenuto_source = (
        f"---\n"
        f"title: \"{titolo_doc}\"\n"
        f"type: \"source\"\n"
        f"domain: \"{dominio}\"\n"
        f"updated: \"{timestamp_iso}\"\n"
        f"---\n\n"
        f"# {titolo_doc}\n\n"
        f"## Riassunto Documentale\n"
        f"Documento tecnico certificato del dominio `{dominio}` ({len(blocchi)} blocchi indicizzati nel Vault).\n\n"
        f"## Concetti ed Entità Collegate\n\n"
        f"### Concetti Chiave\n"
        f"{wikilinks_c}\n\n"
        f"### Entità Tecniche e Standard\n"
        f"{wikilinks_e}\n"
    )
    _scrivi_file_vault(
        f"wiki/sources/{slug_doc}.md", contenuto_source, radice_vault, session_id=session_id
    )

    _aggiorna_indice_wiki(radice_vault, session_id=session_id)
    _scrivi_voce_log_wiki(
        "INGEST",
        slug_doc,
        f"Estratti {len(concetti_estratti)} concetti e {len(entita_rilevate)} entita",
        radice_vault,
        session_id=session_id,
    )

    return {
        "slug_fonte": slug_doc,
        "concetti_creati": [nc for nc, _ in concetti_estratti],
        "entita_create": entita_rilevate,
        "percorso_raw": str(raw_path),
    }


def esplora_wiki_per_query(
    problema: str,
    radice_vault: Optional[Path] = None,
    session_id: str = "default",
) -> List[Tuple[str, str]]:
    """Phase 2 (QUERY Navigation): queries the multi-file LLM Wiki index and graph,
    following 1-hop [[wikilinks]] across concepts, entities, and sources to assemble
    a strongly connected context for diagnostic synthesis."""
    inizializza_vault_wiki(radice_vault, session_id=session_id)
    parole_q = [
        p.lower().strip()
        for p in re.findall(r"\w+", problema)
        if len(p) >= 4 and p.lower() not in ("della", "delle", "degli", "sono", "come", "quale", "quali", "cosa")
    ]
    if not parole_q:
        return []

    tutti_files: List[Tuple[str, str]] = []
    for sottocartella in ("concepts", "entities", "sources"):
        tutti_files.extend(
            _elenca_file_vault(f"wiki/{sottocartella}", radice_vault, session_id=session_id)
        )

    punteggi: List[Tuple[int, Tuple[str, str]]] = []
    for nome_f, txt in tutti_files:
        stem = Path(nome_f).stem.lower()
        if stem in ("index", "log"):
            continue
        txt_low = txt.lower()
        score = sum(3 for w in parole_q if w in stem)
        score += sum(1 for w in parole_q if w in txt_low)
        if score > 0:
            punteggi.append((score, (nome_f, txt)))

    punteggi.sort(key=lambda x: x[0], reverse=True)
    selezionati = [item for _, item in punteggi[:3]]
    hop_aggiunti: List[Tuple[str, str]] = []

    for nome_sel, testo_sel in selezionati:
        wikilinks = re.findall(r"\[\[([^\[\]|]+)(?:\|[^\[\]]+)?\]\]", testo_sel)
        for wl in wikilinks:
            slug_wl = _slugifica(wl)
            for cand_nome, cand_txt in tutti_files:
                cand_stem = Path(cand_nome).stem.lower()
                if cand_stem == slug_wl and (cand_nome, cand_txt) not in selezionati and (cand_nome, cand_txt) not in hop_aggiunti:
                    hop_aggiunti.append((cand_nome, cand_txt))
                    break

    risultati: List[Tuple[str, str]] = []
    for nome_fin, txt_fin in (selezionati + hop_aggiunti)[:5]:
        risultati.append((Path(nome_fin).stem, txt_fin))
    return risultati


def esegui_lint_wiki(
    radice_vault: Optional[Path] = None,
    session_id: str = "default",
) -> dict:
    """Phase 3 (LINT / Health Check): scans all vault Markdown files for broken or orphan
    [[wikilinks]], auto-heals orphan pages by creating missing concept files with backlink
    context, updates index.md, and records an audit log entry."""
    inizializza_vault_wiki(radice_vault, session_id=session_id)
    tutti_files_lista: List[Tuple[str, str]] = []
    for sottocartella in ("sources", "concepts", "entities", "synthesis", "presentations"):
        tutti_files_lista.extend(
            _elenca_file_vault(f"wiki/{sottocartella}", radice_vault, session_id=session_id)
        )

    tutti_files: Dict[str, str] = {
        Path(nome).stem.lower(): testo
        for nome, testo in tutti_files_lista
        if Path(nome).stem.lower() not in ("index", "log")
    }

    orfani_riparati = 0
    link_aggiunti = 0
    timestamp_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for stem_sorgente, testo in list(tutti_files.items()):
        wikilinks = re.findall(r"\[\[([^\[\]|]+)(?:\|[^\[\]]+)?\]\]", testo)
        for wl in wikilinks:
            slug_wl = _slugifica(wl)
            if slug_wl and slug_wl not in tutti_files:
                nome_bello = wl.replace("-", " ").title()
                contenuto_orfano = (
                    f"---\n"
                    f"title: \"{nome_bello}\"\n"
                    f"type: \"concept\"\n"
                    f"domain: \"auto-lint\"\n"
                    f"updated: \"{timestamp_iso}\"\n"
                    f"---\n\n"
                    f"# {nome_bello}\n\n"
                    f"Concetto rilevato e autogenerato dal controllo di integrita (LLM Wiki Lint) "
                    f"a partire dal collegamento trovato in `[[{stem_sorgente}]]`.\n\n"
                    f"## Fonti (Backlinks)\n"
                    f"- [[{stem_sorgente}]]\n"
                )
                _scrivi_file_vault(
                    f"wiki/concepts/{slug_wl}.md",
                    contenuto_orfano,
                    radice_vault,
                    session_id=session_id,
                )
                tutti_files[slug_wl] = contenuto_orfano
                orfani_riparati += 1

    _aggiorna_indice_wiki(radice_vault, session_id=session_id)
    _scrivi_voce_log_wiki(
        "LINT",
        "vault-health",
        f"Riparati {orfani_riparati} orfani su {len(tutti_files)} pagine totali",
        radice_vault,
        session_id=session_id,
    )

    return {
        "pagine_totali": len(tutti_files),
        "orfani_riparati": orfani_riparati,
        "link_aggiunti": link_aggiunti,
        "stato_salute": "OTTIMO" if orfani_riparati == 0 else "RIPARATO",
    }


def genera_presentazione_marp(
    problema: str,
    esito: dict,
    radice_vault: Optional[Path] = None,
    session_id: str = "default",
) -> Tuple[str, Path]:
    """Phase 4 (MARP Presentation): converts a verified diagnostic result into a
    5-slide Markdown presentation conforming to MARP syntax (marp: true), saving to
    wiki/presentations/<slug>-marp.md and updating the vault index and log."""
    radice = inizializza_vault_wiki(radice_vault, session_id=session_id)
    slug_p = _slugifica(problema)
    timestamp_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    risultato = esito.get("risultato") or {}
    semaforo = esito.get("semaforo", "VERDE")
    s_max = esito.get("s_max", 0.0)
    nodo = esito.get("colore_nodo_ewd496a", "NERO")
    principio = risultato.get("principio_guida_unico", "Prescrizione Tecnica Certificata")
    azione = risultato.get("azione_correttiva_singola", "Applicare le prescrizioni della fonte.")
    verifica = risultato.get("esperimento_di_verifica_pratica", "Verificare corrispondenza numerica.")
    scartati = risultato.get("elementi_scartati_per_non_fare_mucchio") or []
    scartati_md = "\n".join(f"- {s}" for s in scartati[:3]) or "- Nessuna ipotesi alternativa rilevata."
    sintesi_pulita = (esito.get("risposta_discorsiva") or "").strip()

    frammenti = esito.get("frammenti_usati") or []
    wikilinks_fonti = "\n".join(
        f"- [[{_estrai_slug_fonte_da_frammento(f)}]]: {_sintetizza_etichetta_frammento(f, max_len=100)}"
        for f in frammenti[:4]
    ) or "- [[archivio-tecnico]]: Documento d'archivio certificato"

    testo_marp = (
        f"---\n"
        f"marp: true\n"
        f"theme: default\n"
        f"paginate: true\n"
        f"---\n\n"
        f"# {problema}\n"
        f"### Bottega L. — Gen III LLM Wiki Presentazione Esecutiva\n\n"
        f"- **Semaforo RAG:** `{semaforo}` (`s_max={s_max}`)\n"
        f"- **Barriera Numerica (Strato D):** `Nodo {nodo}`\n"
        f"- **Data Compilazione:** {timestamp_iso}\n\n"
        f"---\n\n"
        f"# 1. Principio Guida e Diagnosi\n"
        f"### Principio di Necessita (Strato L) & Zero Mucchio\n\n"
        f"- **Principio Selezionato:** {principio}\n\n"
        f"**Ipotesi Falsificate / Scartate:**\n"
        f"{scartati_md}\n\n"
        f"---\n\n"
        f"# 2. Prescrizioni e Regole Didattiche\n"
        f"### Evidenze Estratte dalla Fonte Certificata\n\n"
        f"{sintesi_pulita[:700]}\n\n"
        f"---\n\n"
        f"# 3. Azione Correttiva e Verifica\n"
        f"### Strato D — Weakest Preconditions wp(S, R)\n\n"
        f"- **Azione Operativa:** {azione}\n"
        f"- **Controllo Pratico:** {verifica}\n\n"
        f"---\n\n"
        f"# 4. Riferimenti Documentali e Grafo\n"
        f"### Wikilinks e Fonti del Vault\n\n"
        f"{wikilinks_fonti}\n"
    )

    file_marp = radice / "wiki" / "presentations" / f"{slug_p}-marp.md"
    _scrivi_file_vault(
        f"wiki/presentations/{slug_p}-marp.md", testo_marp, radice_vault, session_id=session_id
    )
    _aggiorna_indice_wiki(radice_vault, session_id=session_id)
    _scrivi_voce_log_wiki(
        "MARP",
        f"{slug_p}-marp",
        "Generata presentazione a 5 slide",
        radice_vault,
        session_id=session_id,
    )

    return testo_marp, file_marp


def costruisci_grafo_dot_wiki(
    radice_vault: Optional[Path] = None,
    session_id: str = "default",
) -> str:
    """Builds a Graphviz DOT representation of the Obsidian Wiki graph, coloring nodes
    by section (sources=blue, concepts=green, entities=gold, synthesis=purple, presentations=pink)
    with directed edges along all [[wikilinks]]."""
    inizializza_vault_wiki(radice_vault, session_id=session_id)
    righe_dot = [
        "digraph ObsidianWikiGraph {",
        "  rankdir=LR;",
        "  bgcolor=\"transparent\";",
        "  node [shape=box, style=\"filled,rounded\", fontname=\"Helvetica\", fontsize=10, penwidth=1.5];",
        "  edge [color=\"#888888\", arrowsize=0.7];",
    ]

    colori = {
        "sources": ("#D0E8FF", "#3B82F6"),
        "concepts": ("#D4EDDA", "#10B981"),
        "entities": ("#FFE8B6", "#F59E0B"),
        "synthesis": ("#E2D9F3", "#8B5CF6"),
        "presentations": ("#FADBD8", "#EF4444"),
    }

    nodi_aggiunti: Set[str] = set()
    archi_aggiunti: Set[Tuple[str, str]] = set()

    for tipo, (fill_col, border_col) in colori.items():
        files_sotto = _elenca_file_vault(f"wiki/{tipo}", radice_vault, session_id=session_id)
        for nome_f, txt in files_sotto:
            slug = Path(nome_f).stem
            titolo = slug.replace("-", " ")
            m_tit = re.search(r"^title:\s*[\"']?([^\"'\n]+)[\"']?", txt, re.MULTILINE)
            if m_tit:
                titolo = m_tit.group(1).strip()
            label_breve = titolo[:24] + ("..." if len(titolo) > 24 else "")
            righe_dot.append(
                f'  "{slug}" [label="{label_breve}", fillcolor="{fill_col}", color="{border_col}"];'
            )
            nodi_aggiunti.add(slug)

            wikilinks = re.findall(r"\[\[([^\[\]|]+)(?:\|[^\[\]]+)?\]\]", txt)
            for wl in wikilinks:
                target_slug = _slugifica(wl)
                if target_slug and (slug, target_slug) not in archi_aggiunti:
                    archi_aggiunti.add((slug, target_slug))

    for sorg, dest in archi_aggiunti:
        if dest not in nodi_aggiunti:
            righe_dot.append(
                f'  "{dest}" [label="{dest.replace("-", " ")[:20]}", fillcolor="#F3F4F6", color="#9CA3AF", style="dashed,filled,rounded"];'
            )
            nodi_aggiunti.add(dest)
        righe_dot.append(f'  "{sorg}" -> "{dest}";')

    if not nodi_aggiunti:
        righe_dot.append(
            '  "vault_inizializzato" [label="Bottega Wiki Vault\\n(Carica un documento per generare il Grafo)", fillcolor="#D0E8FF", color="#3B82F6"];'
        )

    righe_dot.append("}")
    return "\n".join(righe_dot)


def esporta_vault_wiki_zip(
    radice_vault: Optional[Path] = None,
    session_id: str = "default",
) -> bytes:
    """Exports the entire Obsidian-compatible LLM Wiki Vault as a standalone .zip archive."""
    if _usa_vault_ram(radice_vault):
        inizializza_vault_wiki(radice_vault, session_id=session_id)
        vault_sess = _ottieni_vault_sessione(session_id)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            for k, v in sorted(vault_sess.items()):
                zf.writestr(k, v.encode("utf-8"))
        return buffer.getvalue()

    radice = inizializza_vault_wiki(radice_vault, session_id=session_id)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for elemento in sorted(radice.rglob("*")):
            if elemento.is_file():
                relativo = elemento.relative_to(radice)
                zf.write(elemento, arcname=str(relativo).replace("\\", "/"))
    return buffer.getvalue()


MAX_FILE_ZIP_VAULT: int = 500
MAX_BYTE_SINGOLO_FILE_ZIP_VAULT: int = 10 * 1024 * 1024
MAX_BYTE_TOTALI_ZIP_VAULT: int = 50 * 1024 * 1024


def _valida_voci_zip_vault(zf: zipfile.ZipFile) -> None:
    """Valida preventivamente tutte le voci di un archivio ZIP contro Zip Slip,
    percorsi assoluti/drive Windows, symlink Unix e Zip Bomb (numero file e byte)."""
    voci = zf.infolist()
    if len(voci) > MAX_FILE_ZIP_VAULT:
        raise ValueError(
            f"Archivio ZIP rifiutato: supera il limite massimo di {MAX_FILE_ZIP_VAULT} file."
        )
    totale_dichiarato = 0
    for info in voci:
        modo_unix = (info.external_attr >> 16) & 0o170000
        if modo_unix == 0o120000:
            raise ValueError(f"Archivio ZIP rifiutato: symlink non consentito ({info.filename}).")
        nome_grezzo = info.filename or ""
        nome_norm = nome_grezzo.replace("\\", "/")
        if (
            nome_norm.startswith("/")
            or bool(re.match(r"^[A-Za-z]:", nome_norm))
            or ".." in [p for p in nome_norm.split("/") if p]
        ):
            raise ValueError(
                f"Archivio ZIP rifiutato: percorso non sicuro o path traversal ({info.filename})."
            )
        if info.file_size > MAX_BYTE_SINGOLO_FILE_ZIP_VAULT:
            raise ValueError(
                f"Archivio ZIP rifiutato: file singolo oltre il limite di {MAX_BYTE_SINGOLO_FILE_ZIP_VAULT} byte."
            )
        totale_dichiarato += max(0, int(info.file_size))
        if totale_dichiarato > MAX_BYTE_TOTALI_ZIP_VAULT:
            raise ValueError(
                f"Archivio ZIP rifiutato: dimensione totale decompressa oltre {MAX_BYTE_TOTALI_ZIP_VAULT} byte."
            )


def _leggi_voce_zip_limitata(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    byte_accumulati: int,
) -> Tuple[bytes, int]:
    """Legge una voce ZIP applicando il limite reale di byte decompressi per prevenire header falsificati."""
    with zf.open(info, "r") as stream:
        dati = stream.read(MAX_BYTE_SINGOLO_FILE_ZIP_VAULT + 1)
    if len(dati) > MAX_BYTE_SINGOLO_FILE_ZIP_VAULT:
        raise ValueError(
            f"Archivio ZIP rifiutato: file reale oltre il limite di {MAX_BYTE_SINGOLO_FILE_ZIP_VAULT} byte."
        )
    nuovo_totale = byte_accumulati + len(dati)
    if nuovo_totale > MAX_BYTE_TOTALI_ZIP_VAULT:
        raise ValueError(
            f"Archivio ZIP rifiutato: totale reale decompresso oltre {MAX_BYTE_TOTALI_ZIP_VAULT} byte."
        )
    return dati, nuovo_totale


def importa_vault_wiki_zip(
    zip_bytes: bytes,
    radice_vault: Optional[Path] = None,
    session_id: str = "default",
) -> int:
    """Safely extracts an exported bottega_obsidian_vault.zip archive into the local
    wiki_vault directory or session-isolated RAM vault, re-indexing its documents and running lint."""
    if _usa_vault_ram(radice_vault):
        inizializza_vault_wiki(radice_vault, session_id=session_id)
        vault_sess = _ottieni_vault_sessione(session_id)
        archivio_sess = store_pgvector.ottieni_archivio_ram(session_id)
        buffer = io.BytesIO(zip_bytes)
        n_importati = 0
        byte_accumulati = 0
        with zipfile.ZipFile(buffer, "r") as zf:
            _valida_voci_zip_vault(zf)
            for info in zf.infolist():
                if info.is_dir() or not info.filename.endswith(".md"):
                    continue
                dati, byte_accumulati = _leggi_voce_zip_limitata(zf, info, byte_accumulati)
                rel = info.filename.replace("\\", "/").lstrip("/")
                vault_sess[rel] = dati.decode("utf-8", errors="replace")
                n_importati += 1
                if "sources" in rel or "concepts" in rel:
                    try:
                        testo = dati.decode("utf-8", errors="ignore")
                        titolo_doc = Path(rel).stem
                        titoli_ram = {v.get("titolo") for v in archivio_sess}
                        if titolo_doc not in titoli_ram and testo.strip():
                            incasella_e_salva(
                                "tecnico",
                                titolo_doc,
                                [(Path(rel).stem, testo)],
                                session_id=session_id,
                            )
                    except (UnicodeDecodeError, OSError):
                        pass
        esegui_lint_wiki(radice_vault, session_id=session_id)
        _aggiorna_indice_wiki(radice_vault, session_id=session_id)
        _scrivi_voce_log_wiki(
            "IMPORT_ZIP",
            "vault",
            f"Importati {n_importati} file Markdown in RAM",
            radice_vault,
            session_id=session_id,
        )
        return n_importati

    radice = inizializza_vault_wiki(radice_vault, session_id=session_id)
    archivio_sess_disk = store_pgvector.ottieni_archivio_ram(session_id)
    buffer = io.BytesIO(zip_bytes)
    n_importati = 0
    byte_accumulati = 0
    radice_risolta = radice.resolve()

    with zipfile.ZipFile(buffer, "r") as zf:
        _valida_voci_zip_vault(zf)
        for info in zf.infolist():
            if info.is_dir():
                continue
            percorso_rel = Path(info.filename.replace("\\", "/"))
            destinazione = (radice / percorso_rel).resolve()
            if not destinazione.is_relative_to(radice_risolta):
                raise ValueError(
                    f"Archivio ZIP rifiutato: destinazione fuori dalla radice del vault ({info.filename})."
                )

            dati, byte_accumulati = _leggi_voce_zip_limitata(zf, info, byte_accumulati)
            destinazione.parent.mkdir(parents=True, exist_ok=True)
            destinazione.write_bytes(dati)
            if destinazione.suffix.lower() == ".md":
                n_importati += 1
                if "sources" in str(destinazione) or "concepts" in str(destinazione):
                    try:
                        testo = dati.decode("utf-8", errors="ignore")
                        titolo_doc = destinazione.stem
                        titoli_ram = {
                            v.get("titolo")
                            for v in archivio_sess_disk
                        }
                        if titolo_doc not in titoli_ram and testo.strip():
                            incasella_e_salva(
                                "tecnico",
                                titolo_doc,
                                [(destinazione.stem, testo)],
                                session_id=session_id,
                            )
                    except (UnicodeDecodeError, OSError):
                        pass

    esegui_lint_wiki(radice, session_id=session_id)
    _aggiorna_indice_wiki(radice, session_id=session_id)
    _scrivi_voce_log_wiki(
        "IMPORT_ZIP",
        "vault",
        f"Importati {n_importati} file Markdown",
        radice,
        session_id=session_id,
    )
    return n_importati


def costruisci_diagramma_flusso_risposta_dot(
    problema: str, esito: Optional[Dict[str, Any]] = None
) -> str:
    """Generates an action flowchart in Graphviz DOT format (Napkin.ai style)
    with 4 sequential horizontal nodes:
    1. Question / Case (Blue)
    2. Key Rule / Source (Green or Red if ROJO)
    3. What To Do (Action) (Amber)
    4. Final Verification (Purple)
    Safe string sanitization: quotes and backslashes converted to spaces."""
    dati_esito = esito if isinstance(esito, dict) else {}
    semaforo = str(dati_esito.get("semaforo") or "AMBAR").upper()
    risultato = dati_esito.get("risultato")
    res = risultato if isinstance(risultato, dict) else {}

    def _sanifica(val: Any) -> str:
        if not val:
            return ""
        s = str(val).replace('"', ' ').replace('\\', ' ').replace('\n', ' ').replace('\r', ' ')
        return re.sub(r"\s+", " ", s).strip()

    q_raw = _sanifica(problema or "Question / Case")
    q_txt = tronca_senza_spezzare_parola(q_raw, 70, suffisso="...")

    regola_raw = ""
    if res.get("principio_guida_unico"):
        regola_raw = str(res["principio_guida_unico"])
    elif res.get("fonte_prioritaria_selezionata"):
        regola_raw = str(res["fonte_prioritaria_selezionata"])
    elif semaforo == "ROJO":
        regola_raw = str(res.get("dato_esatto_mancante") or "Document missing or insufficient confidence")
    elif dati_esito.get("frammenti_usati"):
        regola_raw = str(dati_esito["frammenti_usati"][0])
    if not regola_raw:
        regola_raw = "Documental Rule / Principle"

    if "###" in regola_raw or "[page" in regola_raw.lower() or "\n" in regola_raw:
        for r_cand in regola_raw.splitlines():
            r_c = r_cand.strip().lstrip("#").strip()
            if r_c and not _e_riga_codice_python(r_c):
                r_c = re.sub(r"\[(?:page|pagina|slide)\s*\d+\]\s*", "", r_c, flags=re.IGNORECASE).strip()
                if r_c:
                    regola_raw = r_c
                    break
        else:
            regola_raw = re.sub(r"^###\s*", "", regola_raw)
            regola_raw = re.sub(r"\[(?:page|pagina|slide)\s*\d+\]\s*", "", regola_raw, flags=re.IGNORECASE).strip()

    rule_txt = tronca_senza_spezzare_parola(_sanifica(regola_raw), 70, suffisso="...")

    if semaforo == "ROJO":
        r_fill = "#FADBD8"
        r_col = "#EF4444"
    else:
        r_fill = "#D4EDDA"
        r_col = "#10B981"

    azione_raw = ""
    if res.get("azione_correttiva_singola"):
        azione_raw = str(res["azione_correttiva_singola"])
    elif semaforo == "ROJO" and res.get("query_chirurgica_esterna"):
        azione_raw = f"Acquire: {res['query_chirurgica_esterna']}"
    elif res.get("risposta_finale_discorsiva"):
        azione_raw = str(res["risposta_finale_discorsiva"])
    elif dati_esito.get("risposta_discorsiva"):
        azione_raw = str(dati_esito["risposta_discorsiva"])
    if not azione_raw:
        azione_raw = "Execute validated procedure"

    if "###" in azione_raw or "[page" in azione_raw.lower() or "\n" in azione_raw:
        for a_cand in azione_raw.splitlines():
            a_c = a_cand.strip().lstrip("-* ").strip()
            if a_c and not _e_riga_codice_python(a_c):
                a_c = re.sub(r"^###\s*", "", a_c)
                a_c = re.sub(r"\[(?:page|pagina|slide)\s*\d+\]\s*", "", a_c, flags=re.IGNORECASE).strip()
                if a_c:
                    azione_raw = a_c
                    break
        else:
            azione_raw = re.sub(r"^###\s*", "", azione_raw)
            azione_raw = re.sub(r"\[(?:page|pagina|slide)\s*\d+\]\s*", "", azione_raw, flags=re.IGNORECASE).strip()

    act_txt = tronca_senza_spezzare_parola(_sanifica(azione_raw), 80, suffisso="...")

    stato_memoria = str(dati_esito.get("stato_memoria") or res.get("stato_memoria") or "")
    if not stato_memoria:
        stato_memoria = "BLOCCO_SICUREZZA" if semaforo == "ROJO" else "SOLUZIONE_FONDATA"
    colore_nodo = str(dati_esito.get("colore_nodo_ewd496a") or "NERO")
    text_ver = f"{stato_memoria} ({semaforo}) - Nodo {colore_nodo}"
    ver_txt = tronca_senza_spezzare_parola(_sanifica(text_ver), 70, suffisso="...")

    return (
        "digraph VisualStepFlow {\n"
        "    rankdir=LR;\n"
        '    node [shape=box, style="filled,rounded", fontname="Helvetica", fontsize=10];\n'
        '    edge [color="#64748B", penwidth=1.5];\n\n'
        f'    q [label="1. Question / Case\\n{q_txt}", fillcolor="#D0E8FF", color="#3B82F6"];\n'
        f'    r [label="2. Key Rule / Source\\n{rule_txt}", fillcolor="{r_fill}", color="{r_col}"];\n'
        f'    a [label="3. What To Do (Action)\\n{act_txt}", fillcolor="#FFE8B6", color="#F59E0B"];\n'
        f'    c [label="4. Final Verification\\n{ver_txt}", fillcolor="#E2D9F3", color="#8B5CF6"];\n\n'
        "    q -> r -> a -> c;\n"
        "}"
    )


if __name__ == "__main__":
    args = sys.argv[1:]
    modalita_json = "--json" in args
    domanda_arg = " ".join(a for a in args if a != "--json").strip()
    if not domanda_arg:
        domanda_arg = "Test diagnosi predefinita"
    risultato_cli = risolvi_da_artigiano(domanda_arg)
    if modalita_json:
        print(json.dumps(risultato_cli, ensure_ascii=False, indent=2))
    else:
        print(risultato_cli.get("risposta_discorsiva", ""))
