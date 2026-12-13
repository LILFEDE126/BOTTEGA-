#!/usr/bin/env python3
"""Layer 4 (THE): Multilingual Streamlit Dashboard (EN / ES / IT) with Free Cloud APIs,
automatic submodule hot-reload, automatic API key detection, live streaming and PDF archive."""

import hashlib
import html
import importlib
import re
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional
import psycopg2
import streamlit as st

import config
import logging_bottega
import anatomia_ast
import geometria_semaforo
import grounding_numerico
import ispezione_moduli
import presidio_concorrenza
import store_pgvector
import client_ollama
import seed_bottega
import cascata_strutturata
import risolutore_artigiano

_VERSIONE_MODULI_THE = "2026.12.11.v35"
INTERVALLO_STREAMING_UI_SECONDI = 0.01
ALTEZZA_TEXTAREA_UI = 120
ALTEZZA_CODICE_UI = 200
ALTEZZA_ESCLUSIONI_UI = 90
ALTEZZA_AUDIT_WEB_UI = 140
DIVISORE_MB = 1024 * 1024


def _formatta_stato_copertura_ui(semaforo: str, stato_epistemico: str) -> Dict[str, str]:
    """Maps internal retrieval and epistemic engine codes into plain-English user-facing labels."""
    stato_ep = (stato_epistemico or "").strip().upper()
    sem = (semaforo or "").strip().upper()
    if stato_ep == "ERRORE_STRUMENTO":
        return {
            "titolo": "Could not read file or connect to service",
            "sottotitolo": "Technical issue while reading your document or reaching the model.",
            "badge": "Technical issue",
        }
    if sem == "VERDE":
        return {
            "titolo": "Found in your documents",
            "sottotitolo": "Source coverage: High",
            "badge": "High coverage",
        }
    if sem == "AMBAR":
        return {
            "titolo": "Partial match — please review the details below",
            "sottotitolo": "Source coverage: Partial",
            "badge": "Partial coverage",
        }
    return {
        "titolo": "Not found in your documents",
        "sottotitolo": "Source coverage: Insufficient — no answer was guessed.",
        "badge": "Insufficient coverage",
    }


def _formatta_stato_cifre_ui(colore_nodo: str, n_bloccati: int = 0) -> Dict[str, str]:
    """Maps internal numeric write-barrier state into plain-English user-facing copy."""
    colore = (colore_nodo or "").strip().upper()
    bloccati = max(0, int(n_bloccati or 0))
    if colore == "NERO" and bloccati == 0:
        return {
            "titolo": "Numbers checked against sources",
            "sottotitolo": "Every cited figure matches or is derived from your documents.",
            "badge": "Checked",
        }
    return {
        "titolo": "Unverified numbers held back",
        "sottotitolo": "One or more figures could not be confirmed in your documents and were stopped.",
        "badge": f"Held back ({max(1, bloccati)})" if bloccati > 0 else "Held back",
    }


def _formatta_tabella_tracciabilita_ui(righe: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Translates raw engine figure-traceability rows into clean plain-English table columns."""
    mappa_stato = {
        "trovato": "Found in document",
        "calcolato": "Calculated",
        "non_verificato": "Unverified (held back)",
    }
    risultato: List[Dict[str, str]] = []
    for riga in righe or []:
        if not isinstance(riga, dict):
            continue
        stato_raw = str(riga.get("stato") or "").strip().lower()
        risultato.append({
            "Value": str(riga.get("valore") or ""),
            "Unit": str(riga.get("unita") or ""),
            "Status": mappa_stato.get(stato_raw, "Unverified (held back)"),
            "Source Excerpt": str(riga.get("passaggio_fonte") or ""),
            "Formula": str(riga.get("formula") or ""),
        })
    return risultato


def _formatta_tier_fonte_ui(tier: str, stato_conferma: str = "") -> str:
    """Translates external source tier and confirmation state into plain-English labels."""
    if (stato_conferma or "").strip().upper() == "IN_ATTESA_CONFERMA":
        return "Waiting for your confirmation"
    tier_norm = (tier or "").strip().upper()
    if tier_norm == "FONTE_PRIMARIA":
        return "Official Reference Source"
    if tier_norm == "IN_ATTESA_CONFERMA":
        return "Waiting for your confirmation"
    if tier_norm == "FONTE_WEB_ESTERNA":
        return "External Web Page (Opt-In)"
    return "External Web Page (Opt-In)"


def _formatta_modalita_audit_ui(modalita_metodo: str, esito_diagnostico: str = "") -> Dict[str, str]:
    """Translates internal routing mode and diagnostic outcome into plain-English labels."""
    mappa_mod = {
        "RISPOSTA_DIRETTA": "Direct answer",
        "VERIFICA_MIRATA": "Targeted verification",
        "PIANO_REVERSIBILE": "Reversible step plan",
    }
    mappa_esito = {
        "causa_probabile": "Single supported explanation",
        "ipotesi_multiple_aperte": "Multiple open possibilities",
        "dati_insufficienti": "Insufficient evidence",
    }
    mod_norm = (modalita_metodo or "").strip().upper()
    esito_norm = (esito_diagnostico or "").strip().lower()
    return {
        "modalita": mappa_mod.get(mod_norm, "Direct answer"),
        "esito": mappa_esito.get(esito_norm, "Single supported explanation"),
    }


def _formatta_categoria_ui(categoria: str) -> str:
    """Maps internal document category keys into plain-English UI labels."""
    mappa_cat = {
        "generale": "General",
        "tecnico": "Technical",
        "normativo": "Legal / Regulatory",
    }
    return mappa_cat.get((categoria or "").strip().lower(), str(categoria or "General"))


def _formatta_risposta_stop_onesto_ui(
    risposta_grezza: str,
    risultato: Dict[str, Any],
    n_doc_sessione: int = 0,
    anteprime_doc: Optional[Dict[str, str]] = None,
) -> str:
    """Rewrites raw Italian ROJO Stop Onesto engine boilerplate into clear plain English
    while preserving all four diagnostic fields and optional safe capped document previews
    without leaking internal tokens."""
    testo = (risposta_grezza or "").strip()
    res = risultato if isinstance(risultato, dict) else {}
    stato_mem = str(res.get("stato_memoria") or "").strip().upper()
    marcatori = (
        "Stop Onesto",
        "Semaforo ROJO",
        "Dati Insufficienti in Memoria",
        "INSUFFICIENTE_CERCA_FUORI",
    )
    e_stop_onesto = stato_mem == "INSUFFICIENTE_CERCA_FUORI" or any(m in testo for m in marcatori)
    if not e_stop_onesto:
        return testo

    fatti_lista = res.get("fatti_accertati_nel_problema")
    if isinstance(fatti_lista, list) and fatti_lista:
        fatti_str = "\n".join(f"- {str(f).strip()}" for f in fatti_lista if str(f).strip())
    else:
        m_fatti = re.search(
            r"\*\*Fatti accertati nella richiesta:\*\*\s*(.*?)(?:\n\n\*\*Dato esatto mancante:\*\*|\Z)",
            testo,
            flags=re.DOTALL,
        )
        fatti_str = m_fatti.group(1).strip() if m_fatti else ""

    dato_mancante = str(res.get("dato_esatto_mancante") or "").strip()
    if not dato_mancante:
        m_dato = re.search(
            r"\*\*Dato esatto mancante:\*\*\s*(.*?)(?:\n\n\*\*Ricerca consigliata:\*\*|\Z)",
            testo,
            flags=re.DOTALL,
        )
        dato_mancante = m_dato.group(1).strip() if m_dato else ""

    ricerca = str(res.get("query_chirurgica_esterna") or "").strip()
    if not ricerca:
        m_ric = re.search(
            r"\*\*Ricerca consigliata:\*\*\s*`?([^`\n]+)`?",
            testo,
        )
        ricerca = m_ric.group(1).strip() if m_ric else ""

    verifica = str(res.get("ispezione_preliminare_sul_campo") or "").strip()
    if not verifica:
        m_ver = re.search(
            r"\*\*Verifica preliminare da eseguire:\*\*\s*(.*?)\Z",
            testo,
            flags=re.DOTALL,
        )
        verifica = m_ver.group(1).strip() if m_ver else ""

    if int(n_doc_sessione or 0) <= 0:
        intro = (
            "No documents are loaded in this session yet — add a file in the sidebar first, "
            "then ask your question again."
        )
    else:
        intro = (
            "Your loaded documents do not contain matching information for this question — "
            "stopped before guessing."
        )

    blocchi = [intro]
    if fatti_str:
        blocchi.append(f"**Confirmed from your request:**\n{fatti_str}")
    if dato_mancante:
        blocchi.append(f"**Missing detail:** {dato_mancante}")
    if ricerca:
        blocchi.append(f"**Suggested search:** `{ricerca}`")
    if verifica:
        blocchi.append(f"**Recommended first check:** {verifica}")

    if int(n_doc_sessione or 0) > 0 and isinstance(anteprime_doc, dict) and anteprime_doc:
        voci_anteprima = list(anteprime_doc.items())
        righe_preview = ["**Loaded document preview:**"]
        for nome_p, testo_p in voci_anteprima[:3]:
            nome_sicuro = html.escape(str(nome_p or "").strip(), quote=False)
            estratto_red = logging_bottega.redigi_segreti_testo(
                re.sub(r"\s+", " ", str(testo_p or "")).strip()
            )
            if len(estratto_red) > 350:
                estratto_red = estratto_red[:347].rstrip() + "..."
            estratto_sicuro = html.escape(estratto_red, quote=False).replace("`", "'")
            righe_preview.append(f"- **{nome_sicuro}**: {estratto_sicuro}")
        if len(voci_anteprima) > 3:
            righe_preview.append(
                f"... and {len(voci_anteprima) - 3} more loaded documents."
            )
        blocchi.append("\n".join(righe_preview))

    return "\n\n".join(blocchi)


def _costruisci_visual_summary_ui(
    problema: str,
    esito: Dict[str, Any],
    info_copertura: Dict[str, str],
    info_cifre: Dict[str, str],
) -> List[Dict[str, str]]:
    """Builds four clean plain-English summary cards for the Visual Summary section,
    ensuring zero internal engine tokens and clean separation between title and body."""
    dati = esito if isinstance(esito, dict) else {}
    res = dati.get("risultato") if isinstance(dati.get("risultato"), dict) else {}
    sem = str(dati.get("semaforo") or "ROJO").strip().upper()

    def _pulisci_breve(val: Any, limite: int = 120) -> str:
        s = re.sub(r"\s+", " ", str(val or "")).strip()
        if len(s) <= limite:
            return s
        return s[: limite - 3].rstrip() + "..."

    domanda_txt = _pulisci_breve(problema or "Your question")

    if res.get("principio_guida_unico"):
        regola_txt = _pulisci_breve(res["principio_guida_unico"])
    elif res.get("fonte_prioritaria_selezionata"):
        regola_txt = _pulisci_breve(res["fonte_prioritaria_selezionata"])
    elif sem == "ROJO":
        regola_txt = _pulisci_breve(
            res.get("dato_esatto_mancante") or "No matching excerpt found in loaded documents"
        )
    elif dati.get("frammenti_usati"):
        regola_txt = _pulisci_breve(dati["frammenti_usati"][0])
    else:
        regola_txt = "Loaded session documents"

    if res.get("azione_correttiva_singola"):
        azione_txt = _pulisci_breve(res["azione_correttiva_singola"])
    elif sem == "ROJO" and res.get("query_chirurgica_esterna"):
        azione_txt = _pulisci_breve(f"Upload or search: {res['query_chirurgica_esterna']}")
    elif sem == "ROJO":
        azione_txt = "Add a relevant document in the sidebar or refine your question."
    elif res.get("risposta_finale_discorsiva"):
        azione_txt = _pulisci_breve(res["risposta_finale_discorsiva"])
    else:
        azione_txt = "Review the verified answer and source excerpts above."

    verifica_txt = f"{info_copertura['badge']} — {info_cifre['titolo']}"

    return [
        {"titolo": "1. Question / Case", "testo": domanda_txt, "colore": "#3B82F6"},
        {
            "titolo": "2. Key Rule / Source",
            "testo": regola_txt,
            "colore": "#EF4444" if sem == "ROJO" else "#10B981",
        },
        {"titolo": "3. What To Do (Action)", "testo": azione_txt, "colore": "#F59E0B"},
        {"titolo": "4. Final Verification", "testo": verifica_txt, "colore": "#8B5CF6"},
    ]


def _filtra_fonti_esterne_pertinenti_ui(
    fonti_candidate: List[Dict[str, Any]],
    problema: str,
    dato_mancante: str = "",
    ricerca_consigliata: str = "",
) -> List[Dict[str, Any]]:
    """Deterministically filters out off-topic external reference candidates in Layer 4
    by matching thematic query terms ONLY against real candidate content (title, URL,
    excerpt/snippet) and NEVER against selection notes that echo the user prompt."""
    if not fonti_candidate:
        return []
    stopwords_tema = frozenset({
        "questo", "questa", "questi", "queste", "documento", "documenti", "essere",
        "utile", "come", "prova", "davanti", "controllo", "della", "delle", "degli",
        "dello", "nella", "nelle", "negli", "nello", "sono", "siamo", "siete", "stato",
        "stata", "stati", "state", "dalla", "dalle", "dagli", "dallo", "sulla", "sulle",
        "sugli", "sullo", "alla", "alle", "agli", "allo", "quale", "quali", "quanto",
        "quanti", "quanta", "quante", "dove", "quando", "perche", "senza", "anche",
        "molto", "tutto", "tutti", "tutte", "from", "with", "that", "this", "what",
        "when", "where", "which", "have", "your", "into", "about", "document", "documents",
        "file", "files", "does", "will", "would", "could", "should", "there", "their",
        "they", "them", "been", "were", "only", "more", "some", "para", "como", "esta",
        "este", "esto", "sobre", "pero", "donde", "cuando", "cual", "quien", "todo",
        "todos", "todas", "tiene", "tienen", "local", "archive", "contains", "primary",
        "technical", "specification",
    })

    def _estrai_termini(testo: str) -> set:
        tokens = re.findall(r"[a-zA-Z0-9\u00C0-\u017F]{4,}", (testo or "").lower())
        return {tok for tok in tokens if tok not in stopwords_tema}

    termini_prioritari = _estrai_termini(f"{dato_mancante} {ricerca_consigliata}")
    termini_problema = _estrai_termini(problema)
    termini_query = termini_prioritari if termini_prioritari else termini_problema
    if not termini_query:
        return list(fonti_candidate)

    filtrate: List[Dict[str, Any]] = []
    for cand in fonti_candidate:
        if not isinstance(cand, dict):
            continue
        testo_reale = " ".join(
            str(cand.get(campo) or "")
            for campo in ("titolo", "title", "url", "estratto", "snippet", "testo", "contenuto")
        )
        termini_cand = _estrai_termini(testo_reale)
        if not termini_cand:
            continue
        pertinente = any(
            tq in termini_cand
            or (
                len(tq) >= 5
                and any(len(tc) >= 5 and tq[:5] == tc[:5] for tc in termini_cand)
            )
            for tq in termini_query
        )
        if pertinente:
            filtrate.append(cand)
    return filtrate


def _ottieni_session_id_ui() -> str:
    """Restituisce l'identificativo univoco della sessione browser corrente (mai 'default')."""
    sid = st.session_state.get("bottega_session_id")
    if not sid or sid == "default":
        sid = f"sess_{uuid.uuid4().hex}"
        st.session_state["bottega_session_id"] = sid
    return sid


def _allinea_moduli_in_memoria() -> None:
    """Forces Python on Streamlit Cloud to reload Layers 0..3 from disk when a new git commit is deployed,
    preventing stale sys.modules cache and ImportError while preserving all active session-isolated RAM stores."""
    sid_corrente = _ottieni_session_id_ui()
    necessita_reload = (
        not hasattr(store_pgvector, "conta_frammenti_archivio_ram")
        or not hasattr(store_pgvector, "normalizza_spazi_testo_pdf")
        or not hasattr(risolutore_artigiano, "formatta_risposta_artigiano_leggibile")
        or not hasattr(risolutore_artigiano, "compila_voce_wiki_markdown")
        or not hasattr(risolutore_artigiano, "carica_voci_wiki_da_disco")
        or not hasattr(risolutore_artigiano, "esegui_ingest_documento_in_wiki")
        or not hasattr(config, "ha_chiave_dedicata_provider")
        or not hasattr(grounding_numerico, "esegui_audit_matematico_tabella_pdf")
        or not hasattr(grounding_numerico, "anonimizza_testo_finanziario")
        or not hasattr(grounding_numerico, "irr_bisection")
        or not hasattr(grounding_numerico, "_riallinea_colonne_riga_per_riga")
        or not hasattr(grounding_numerico, "_riconcilia_costi_accessori_subset_sum")
        or not hasattr(store_pgvector, "estrai_pagine_complete_per_audit_tabellare")
        or not hasattr(store_pgvector, "_CACHE_AUDIT_PAGINE_PDF")
        or not hasattr(store_pgvector, "_raggruppa_intervalli_mancanti")
        or not hasattr(cascata_strutturata, "esegui_audit_pdf_scansionato_python_first")
    )
    if necessita_reload:
        snapshot_sessioni_ram = {
            chiave_s: list(voci_s)
            for chiave_s, voci_s in getattr(store_pgvector, "_SESSIONI_MEMORIA_RAM", {}).items()
        }
        snapshot_vault_ram = {
            chiave_v: dict(mappa_v)
            for chiave_v, mappa_v in getattr(risolutore_artigiano, "_SESSIONI_VAULT_RAM", {}).items()
        }
        moduli_ordinati = (
            config,
            logging_bottega,
            anatomia_ast,
            geometria_semaforo,
            grounding_numerico,
            ispezione_moduli,
            presidio_concorrenza,
            store_pgvector,
            client_ollama,
            seed_bottega,
            cascata_strutturata,
            risolutore_artigiano,
        )
        for modulo in moduli_ordinati:
            nome_mod = getattr(modulo, "__name__", "")
            if nome_mod in importlib.sys.modules:
                importlib.reload(modulo)

        for sid_snap, voci_snap in snapshot_sessioni_ram.items():
            if voci_snap and not store_pgvector.ottieni_archivio_ram(sid_snap):
                for voce in voci_snap:
                    if "testo" in voce:
                        voce["testo"] = store_pgvector.normalizza_spazi_testo_pdf(voce["testo"])
                store_pgvector.ottieni_archivio_ram(sid_snap).extend(voci_snap)

        mappa_vault_post = getattr(risolutore_artigiano, "_SESSIONI_VAULT_RAM", None)
        if isinstance(mappa_vault_post, dict):
            for sid_v_snap, files_v_snap in snapshot_vault_ram.items():
                if files_v_snap and not mappa_vault_post.get(sid_v_snap):
                    mappa_vault_post[sid_v_snap] = dict(files_v_snap)

    st.session_state["_versione_moduli_the"] = _VERSIONE_MODULI_THE

    archivio_sess_corrente = st.session_state.get("documenti_archivio_sessione", {})
    if archivio_sess_corrente:
        archivio_ram_sess = store_pgvector.ottieni_archivio_ram(sid_corrente)
        titoli_in_ram = {voce_ram.get("titolo") for voce_ram in archivio_ram_sess}
        for nome_doc_s, meta_doc_s in archivio_sess_corrente.items():
            blocchi_s = meta_doc_s.get("blocchi") or []
            if blocchi_s and nome_doc_s not in titoli_in_ram:
                store_pgvector.incasella_e_salva(
                    meta_doc_s.get("dominio", "generale"),
                    nome_doc_s,
                    blocchi_s,
                    session_id=sid_corrente,
                )


_allinea_moduli_in_memoria()

if "sessione_web_effimera_attiva" not in st.session_state:
    sid_nuova = _ottieni_session_id_ui()
    if not store_pgvector.e_postgres_locale_attivo():
        risolutore_artigiano.svuota_tutte_strutture_sessione(session_id=sid_nuova)
        risolutore_artigiano.pulisci_sessioni_scadute_ram()
    st.session_state["documenti_archivio_sessione"] = {}
    st.session_state["bytes_documenti_sessione"] = {}
    st.session_state["anteprime_documenti_sessione"] = {}
    st.session_state["_hashes_uploader_gestiti"] = set()
    st.session_state["_uploader_nonce"] = 0
    st.session_state["llm_wiki_voci"] = []
    st.session_state["parti_discorso_accumulate"] = []
    st.session_state["ultimo_esito_artigiano"] = None
    st.session_state["sessione_web_effimera_attiva"] = True

if "llm_wiki_voci" not in st.session_state:
    st.session_state["llm_wiki_voci"] = risolutore_artigiano.carica_voci_wiki_da_disco(
        session_id=_ottieni_session_id_ui()
    )

PROMPT_TASCHINO_UNIVERSALE = (
    "Follow these verification rules strictly:\n"
    "1. STOP ON MISSING DATA: If an objective fact is missing from the provided sources, DO NOT guess. "
    "Reply only with confirmed facts, the single missing item, and what to check first.\n"
    "2. SINGLE CLEAR EXPLANATION: Do not mix unrelated guesses. State one primary rule, "
    "list ruled-out alternatives clearly, and give one practical verification check.\n"
    "3. NUMBER CHECKING: Never invent or round numbers, codes, or percentages not present in the sources.\n"
    "4. LANGUAGE: Always reply in the exact same language used by the user."
)

DOMINI_DISPONIBILI = ("generale", "tecnico", "normativo")
ESTENSIONI_SUPPORTATE = frozenset({".pdf", ".txt", ".md", ".csv", ".py", ".zip"})
PROVIDERS_DISPONIBILI = ("gemini", "groq", "openrouter", "ollama", "deepseek", "openai")

_STILE_EDITORIALE_SOBRIO = """
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=Inter:wght@400;500;600&display=swap');

.block-container {
    padding-top: 2rem;
    padding-bottom: 2.5rem;
    max-width: 1180px;
}
div[data-testid="stMetricValue"], code, pre {
    font-family: 'IBM Plex Mono', monospace !important;
    font-variant-numeric: tabular-nums;
}
div[data-testid="stMetric"] {
    border: 1px solid rgba(128, 128, 128, 0.24);
    border-radius: 10px;
    padding: 0.75rem 1rem;
}
blockquote {
    border-left: 3px solid #2F6B5A !important;
    padding-left: 1rem !important;
}
.bottega-steps-bar {
    border: 1px solid rgba(47, 107, 90, 0.35);
    border-radius: 10px;
    padding: 0.75rem 1rem;
    margin-bottom: 1rem;
    font-size: 0.96rem;
    line-height: 1.5;
}
.bottega-footer-disclaimer {
    text-align: center;
    font-size: 0.88rem;
    opacity: 0.85;
    margin-top: 2rem;
    margin-bottom: 0.5rem;
    font-variant-numeric: tabular-nums;
}
.bottega-visual-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 0.75rem;
    margin-top: 0.5rem;
    margin-bottom: 1rem;
}
.bottega-visual-card {
    border: 1px solid rgba(128, 128, 128, 0.28);
    border-top-width: 4px;
    border-radius: 10px;
    padding: 0.75rem 0.9rem;
    background: rgba(128, 128, 128, 0.05);
}
.bottega-card-title {
    font-weight: 600;
    font-size: 0.9rem;
    margin-bottom: 0.4rem;
    line-height: 1.3;
}
.bottega-card-body {
    font-size: 0.88rem;
    line-height: 1.45;
    overflow-wrap: anywhere;
}
@media (max-width: 768px) {
    .block-container {
        padding-top: 1rem;
        padding-left: 0.75rem;
        padding-right: 0.75rem;
    }
    div[data-testid="stMetric"] {
        padding: 0.55rem 0.7rem;
    }
    div[data-testid="stMetricValue"] {
        font-size: 1.15rem !important;
    }
    .bottega-steps-bar {
        font-size: 0.88rem;
        padding: 0.65rem 0.8rem;
    }
    .bottega-visual-grid {
        grid-template-columns: 1fr;
    }
}
</style>
"""

_HTML_JS_ZERO_AXIOS = """
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<script src="https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js"></script>
<style>
  body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    margin: 0; padding: 4px; background: transparent;
  }
  .btn-mob {
    display: block; width: 100%; box-sizing: border-box; padding: 9px 12px;
    background-color: rgb(13, 110, 253); color: white; border: none; border-radius: 6px;
    font-size: 13px; font-weight: 600; cursor: pointer; text-align: center;
  }
  .btn-mob:active { background-color: rgb(11, 94, 215); }
  .btn-copy {
    display: none; width: 100%; box-sizing: border-box; margin-top: 6px; padding: 6px 10px;
    background-color: rgb(248, 249, 250); color: rgb(33, 37, 41); border: 1px solid rgb(206, 212, 218);
    border-radius: 6px; font-size: 12px; cursor: pointer; text-align: center;
  }
  .status-box { margin-top: 6px; font-size: 12px; line-height: 1.3; }
</style>
</head>
<body>
  <input type="file" id="mob_file_input" accept=".pdf,.txt,.md,.csv,.py,.zip" multiple style="display:none;" />
  <button type="button" class="btn-mob" onclick="document.getElementById('mob_file_input').click();">
    📱 Select PDF or Files from Phone / Tablet
  </button>
  <button type="button" id="btn_copia_appunti" class="btn-copy">
    📋 Copy text only (for your own notes — use Save below to query it here)
  </button>
  <div id="mob_status" class="status-box"></div>

<script>
  if (typeof pdfjsLib !== 'undefined') {
    pdfjsLib.GlobalWorkerOptions.workerSrc = 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js';
  }

  let testoGlobaleEstratto = '';

  document.getElementById('mob_file_input').addEventListener('change', async function(e) {
    const files = e.target.files;
    if (!files || files.length === 0) return;
    const stBox = document.getElementById('mob_status');
    const cpBtn = document.getElementById('btn_copia_appunti');
    stBox.innerHTML = '<span style="color:rgb(13, 110, 253);">⏳ Reading file in local device memory...</span>';

    try {
      let testiAccumulati = [];
      let primoNome = files[0].name;

      for (let i = 0; i < files.length; i++) {
        const file = files[i];
        const nomeLower = file.name.toLowerCase();

        if (nomeLower.endsWith('.pdf')) {
          const ab = await file.arrayBuffer();
          const loadingTask = pdfjsLib.getDocument({ data: new Uint8Array(ab) });
          const pdfDoc = await loadingTask.promise;
          let testoPdf = '';
          for (let p = 1; p <= pdfDoc.numPages; p++) {
            const page = await pdfDoc.getPage(p);
            const content = await page.getTextContent();
            const stringhePagina = content.items.map(function(item) { return item.str; }).join(' ');
            testoPdf += stringhePagina + '\\n\\n';
          }
          testiAccumulati.push(testoPdf);
        } else {
          const testoTxt = await file.text();
          testiAccumulati.push(testoTxt);
        }
      }

      testoGlobaleEstratto = testiAccumulati.join('\\n--- [Next Document] ---\\n');

      function commitReactField(el, val, isTextarea) {
        if (!el) return false;
        const proto = isTextarea
          ? (window.parent && window.parent.HTMLTextAreaElement && window.parent.HTMLTextAreaElement.prototype) || Object.getPrototypeOf(el)
          : (window.parent && window.parent.HTMLInputElement && window.parent.HTMLInputElement.prototype) || Object.getPrototypeOf(el);
        const desc = Object.getOwnPropertyDescriptor(proto, 'value') || Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value');
        const setter = desc && desc.set;
        el.focus();
        if (setter) {
          setter.call(el, val);
        } else {
          el.value = val;
        }
        if (el._valueTracker && typeof el._valueTracker.setValue === 'function') {
          el._valueTracker.setValue('__bottega_prev__');
        }
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
        if (isTextarea) {
          el.dispatchEvent(new KeyboardEvent('keydown', {
            key: 'Enter',
            code: 'Enter',
            keyCode: 13,
            which: 13,
            ctrlKey: true,
            bubbles: true
          }));
        }
        el.blur();
        el.dispatchEvent(new FocusEvent('blur', { bubbles: true }));
        return true;
      }

      let syncOk = false;
      try {
        const parentDoc = window.parent.document;
        const ta = parentDoc.querySelector('textarea[aria-label="Document Text to Save in Archive:"]') ||
                   parentDoc.querySelector('textarea[aria-label="Testo del documento da salvare in Archivio:"]') ||
                   parentDoc.querySelector('textarea[placeholder*="extracted from your file"]') ||
                   parentDoc.querySelector('textarea[placeholder*="testo estratto"]') ||
                   parentDoc.querySelector('textarea[placeholder*="Paste your document content"]') ||
                   parentDoc.querySelector('textarea[placeholder*="Incolla"]');
        const inpTitle = parentDoc.querySelector('input[aria-label="Document Title:"]') ||
                         parentDoc.querySelector('input[aria-label="Nome documento (Mobile):"]');

        if (ta && inpTitle) {
          commitReactField(inpTitle, primoNome, false);
          syncOk = true;
          stBox.innerHTML = '<span style="color:rgb(13, 110, 253);">⏳ Syncing extracted text to Save box...</span>';
          setTimeout(function() {
            commitReactField(ta, testoGlobaleEstratto, true);
            stBox.innerHTML = '<span style="color:rgb(15, 81, 50);font-weight:600;">✅ Read & synced (' + primoNome + ')! Now click \\"Save Document to Knowledge Base\\" below.</span>';
          }, 80);
        } else {
          stBox.innerHTML = '<span style="color:rgb(180, 83, 9);font-weight:600;">⚠️ File read (' + primoNome + '), but automatic field sync was unavailable. Use the copy button below and paste into \\"Document Text to Save in Archive\\", then click Save.</span>';
        }
      } catch (errParent) {
        testoGlobaleEstratto = testiAccumulati.join('\\n');
        stBox.innerHTML = '<span style="color:rgb(180, 83, 9);font-weight:600;">⚠️ File read (' + primoNome + '), but browser sandbox blocked auto-fill. Copy and paste into \\"Document Text to Save in Archive\\", then click Save.</span>';
      }

      if (!syncOk) {
        cpBtn.style.display = 'block';
      } else {
        cpBtn.style.display = 'block';
      }
    } catch (errLettura) {
      stBox.innerHTML = '<span style="color:rgb(176, 42, 55);">❌ Error reading file: ' + errLettura.message + '</span>';
    }
  });

  document.getElementById('btn_copia_appunti').addEventListener('click', function() {
    if (!testoGlobaleEstratto) return;
    navigator.clipboard.writeText(testoGlobaleEstratto).then(function() {
      document.getElementById('btn_copia_appunti').innerText = '✅ Text Copied to Clipboard!';
    }).catch(function() {
      document.getElementById('btn_copia_appunti').innerText = '❌ Error copying text';
    });
  });
</script>
</body>
</html>
"""


def _stream_testo_parole(testo: str):
    """Yields the complete markdown text block atomically to preserve all newlines and code formatting."""
    yield testo


def _conta_frammenti_ram_sicuro(titolo=None) -> int:
    """Safely counts fragments in the current browser session's isolated RAM archive."""
    sid_ui = _ottieni_session_id_ui()
    archivio = store_pgvector.ottieni_archivio_ram(sid_ui)
    if titolo is None:
        return len(archivio)
    return sum(1 for item in archivio if item.get("titolo") == titolo)


def _costruisci_anteprima_documento_ui(
    blocchi_doc: List[Any],
    max_caratteri: int = 350,
) -> str:
    """Builds a deterministic, secret-redacted plain-text preview capped at max_caratteri."""
    parti: List[str] = []
    for blocco in blocchi_doc or []:
        if isinstance(blocco, (tuple, list)) and len(blocco) >= 2:
            testo_b = str(blocco[1] or "").strip()
        else:
            testo_b = str(blocco or "").strip()
        if testo_b:
            parti.append(testo_b)
    testo_unito = re.sub(r"\s+", " ", " ".join(parti)).strip()
    testo_redatto = logging_bottega.redigi_segreti_testo(testo_unito)
    if len(testo_redatto) <= max_caratteri:
        return testo_redatto
    return testo_redatto[: max_caratteri - 3].rstrip() + "..."


def _ingerisci_file_caricati_sessione(
    files_caricati,
    dominio_scelto: str,
    max_documenti: int,
    max_megabyte: int,
    limite_bytes: int,
    forza_reindicizzazione: bool = False,
) -> int:
    """Shared idempotent ingestion pipeline for uploaded files into session-isolated RAM,
    Wiki Vault, and deterministic session document previews."""
    if not files_caricati:
        return 0
    if "documenti_archivio_sessione" not in st.session_state:
        st.session_state["documenti_archivio_sessione"] = {}
    archivio_sess = st.session_state["documenti_archivio_sessione"]
    anteprime_sess = st.session_state.setdefault("anteprime_documenti_sessione", {})
    hashes_gestiti = st.session_state.setdefault("_hashes_uploader_gestiti", set())
    files_da_elaborare = list(files_caricati)
    if len(files_da_elaborare) > max_documenti:
        st.warning(
            f"Maximum limit of {max_documenti} documents per request reached: "
            f"indexing the first {max_documenti} files."
        )
        files_da_elaborare = files_da_elaborare[:max_documenti]

    bytes_totali_correnti = sum(
        info["size_bytes"]
        for nome_f, info in archivio_sess.items()
        if nome_f not in {file_up.name for file_up in files_da_elaborare}
    )

    ram_globale = _conta_frammenti_ram_sicuro()
    nuovi_elaborati_ora = 0

    for singolo_file in files_da_elaborare:
        estensione = Path(singolo_file.name).suffix.lower()
        if estensione not in ESTENSIONI_SUPPORTATE:
            st.warning(
                f"Unsupported file format for '{singolo_file.name}': "
                f"only .pdf, .txt, .md, .csv, .py, .zip are accepted."
            )
            continue

        raw_bytes = singolo_file.getvalue()
        dim_file = len(raw_bytes)
        sha_file = hashlib.sha256(raw_bytes).hexdigest()
        chiave_doc = f"{dominio_scelto}:{sha_file}"
        info_esistente = archivio_sess.get(singolo_file.name)

        if (
            not forza_reindicizzazione
            and sha_file in hashes_gestiti
            and info_esistente is not None
            and info_esistente.get("chiave") == chiave_doc
            and ram_globale > 0
        ):
            continue

        if estensione == ".zip":
            n_zip = risolutore_artigiano.importa_vault_wiki_zip(
                raw_bytes, session_id=_ottieni_session_id_ui()
            )
            st.success(f"Knowledge Base archive restored: {n_zip} Markdown files imported.")
            st.toast(f"Knowledge Base restored: {n_zip} Markdown files imported.")
            hashes_gestiti.add(sha_file)
            nuovi_elaborati_ora += 1
            continue

        testo_file_wiki = raw_bytes.decode("utf-8", errors="ignore")
        if "## 📚 Voce Wiki:" in testo_file_wiki:
            voci_ripristinate = risolutore_artigiano.estrai_voci_wiki_da_testo_markdown(testo_file_wiki)
            if voci_ripristinate:
                sid_card_up = _ottieni_session_id_ui()
                if "llm_wiki_voci" not in st.session_state:
                    st.session_state["llm_wiki_voci"] = risolutore_artigiano.carica_voci_wiki_da_disco(
                        session_id=sid_card_up
                    )
                voci_wiki_stato = st.session_state["llm_wiki_voci"]
                for voce_r in voci_ripristinate:
                    if voce_r not in voci_wiki_stato:
                        voci_wiki_stato.append(voce_r)
                    risolutore_artigiano.salva_voce_wiki_su_disco(voce_r, session_id=sid_card_up)
                st.toast(f"Knowledge Base: {len(voci_ripristinate)} saved notes restored.")
        if singolo_file.name not in archivio_sess and len(archivio_sess) >= max_documenti:
            st.warning(
                f"Archive already holds {max_documenti}/{max_documenti} documents. "
                f"Skipped '{singolo_file.name}'."
            )
            continue
        if bytes_totali_correnti + dim_file > limite_bytes:
            st.warning(
                f"Total size limit of {max_megabyte} MB per request exceeded: "
                f"skipped '{singolo_file.name}'."
            )
            continue

        bytes_totali_correnti += dim_file

        if (
            forza_reindicizzazione
            or info_esistente is None
            or info_esistente.get("chiave") != chiave_doc
            or ram_globale == 0
        ):
            try:
                sid_ui = _ottieni_session_id_ui()
                blocchi_doc = store_pgvector.estrai_blocchi_documento(
                    singolo_file.name, raw_bytes, session_id=sid_ui
                )
                testo_estratto_check = " ".join(
                    str(b[1] if isinstance(b, (tuple, list)) and len(b) >= 2 else b).strip()
                    for b in (blocchi_doc or [])
                ).strip()
                e_pdf_scansionato = estensione == ".pdf" and (
                    not blocchi_doc
                    or "PDF_SCANSIONATO_SENZA_TESTO" in testo_estratto_check
                    or len(testo_estratto_check) < 30
                )
                if e_pdf_scansionato:
                    msg_scan = (
                        f"Scanned/image-only PDF detected ({singolo_file.name}) — "
                        "no selectable text layer found. Paste transcribed text into "
                        "'Phone / Tablet Zero-Axios File Reader or Paste Text' below, then click Save."
                    )
                    st.warning(msg_scan)
                    avvisi_scan = st.session_state.setdefault("_avvisi_pdf_scansionati", [])
                    if msg_scan not in avvisi_scan:
                        avvisi_scan.append(msg_scan)
                    hashes_gestiti.add(sha_file)
                    continue
                n_ins = 0
                if not blocchi_doc:
                    st.warning(f"No readable text found in '{singolo_file.name}'.")
                else:
                    try:
                        store_pgvector.inizializza_schema()
                    except psycopg2.Error as err_init:
                        logging_bottega.log.info(
                            "Inizializzazione PostgreSQL non riuscita (%s): memorizzazione nell'archivio RAM",
                            err_init,
                            extra={"code": "APP_INIT_001"},
                        )
                    n_ins = store_pgvector.incasella_e_salva(
                        dominio_scelto, singolo_file.name, blocchi_doc, session_id=sid_ui
                    )
                    ram_globale = _conta_frammenti_ram_sicuro()
                    try:
                        risolutore_artigiano.esegui_ingest_documento_in_wiki(
                            singolo_file.name, dominio_scelto, blocchi_doc, session_id=sid_ui
                        )
                    except (OSError, RuntimeError) as err_ing:
                        logging_bottega.log.warning(
                            "Wiki Vault Ingest errore (%s): %s", singolo_file.name, err_ing
                        )
                    anteprime_sess[singolo_file.name] = _costruisci_anteprima_documento_ui(blocchi_doc)
                archivio_sess[singolo_file.name] = {
                    "chiave": chiave_doc,
                    "dominio": dominio_scelto,
                    "blocchi": blocchi_doc,
                    "size_bytes": dim_file,
                    "n_frammenti": len(blocchi_doc),
                    "n_nuovi": n_ins,
                }
                st.session_state.setdefault("bytes_documenti_sessione", {})[singolo_file.name] = raw_bytes
                hashes_gestiti.add(sha_file)
                nuovi_elaborati_ora += 1
            except (RuntimeError, ValueError, OSError, psycopg2.Error, KeyError, TypeError) as err:
                logging_bottega.log_exception(
                    "Errore indicizzazione documento caricato: %s", "APP_DOC_001", err
                )
                st.error(
                    logging_bottega.redigi_segreti_testo(
                        f"Could not read document '{singolo_file.name}': {err}"
                    )
                )

    return nuovi_elaborati_ora


def _elabora_file_caricati(
    files_caricati,
    dominio_scelto: str,
    max_documenti: int,
    max_megabyte: int,
    limite_bytes: int,
) -> int:
    """Backward-compatible wrapper delegating to the shared idempotent session ingestion pipeline."""
    return _ingerisci_file_caricati_sessione(
        files_caricati,
        dominio_scelto,
        max_documenti,
        max_megabyte,
        limite_bytes,
    )


def _salva_testo_incollato_in_archivio(
    titolo_doc: str,
    testo_doc: str,
    dominio_scelto: str,
    max_documenti: int,
    max_megabyte: int,
    limite_bytes: int,
) -> bool:
    """Salva direttamente testo incollato in archivio e RAM senza upload multipart Axios."""
    titolo_pulito = titolo_doc.strip()
    if not titolo_pulito:
        st.warning("Please specify a document title (e.g. 'Note.txt' or 'Codice_Appalti').")
        return False
    if not Path(titolo_pulito).suffix:
        titolo_pulito = f"{titolo_pulito}.txt"

    testo_pulito = testo_doc.strip()
    if not testo_pulito:
        st.warning(
            "No text to save yet — wait for transcription to finish or paste text above, then click Save."
        )
        return False

    if "## 📚 Voce Wiki:" in testo_pulito:
        voci_ripristinate = risolutore_artigiano.estrai_voci_wiki_da_testo_markdown(testo_pulito)
        if voci_ripristinate:
            sid_card_p = _ottieni_session_id_ui()
            if "llm_wiki_voci" not in st.session_state:
                st.session_state["llm_wiki_voci"] = risolutore_artigiano.carica_voci_wiki_da_disco(
                    session_id=sid_card_p
                )
            voci_wiki_stato = st.session_state["llm_wiki_voci"]
            for voce_r in voci_ripristinate:
                if voce_r not in voci_wiki_stato:
                    voci_wiki_stato.append(voce_r)
                risolutore_artigiano.salva_voce_wiki_su_disco(voce_r, session_id=sid_card_p)
            st.toast(f"Knowledge Base: {len(voci_ripristinate)} saved notes restored.")

    raw_bytes = testo_pulito.encode("utf-8")
    dim_file = len(raw_bytes)

    if "documenti_archivio_sessione" not in st.session_state:
        st.session_state["documenti_archivio_sessione"] = {}
    archivio_sess = st.session_state["documenti_archivio_sessione"]

    if titolo_pulito not in archivio_sess and len(archivio_sess) >= max_documenti:
        st.warning(
            f"Archive already holds {max_documenti}/{max_documenti} documents. Skipped '{titolo_pulito}'."
        )
        return False

    bytes_totali_correnti = sum(
        info["size_bytes"]
        for nome_f, info in archivio_sess.items()
        if nome_f != titolo_pulito
    )
    if bytes_totali_correnti + dim_file > limite_bytes:
        st.warning(
            f"Total size limit of {max_megabyte} MB per request exceeded: skipped '{titolo_pulito}'."
        )
        return False

    sha_file = hashlib.sha256(raw_bytes).hexdigest()
    chiave_doc = f"{dominio_scelto}:{sha_file}"

    try:
        sid_paste = _ottieni_session_id_ui()
        nome_per_estrazione = (
            f"{Path(titolo_pulito).stem}.txt"
            if Path(titolo_pulito).suffix.lower() == ".pdf"
            else titolo_pulito
        )
        blocchi_doc = store_pgvector.estrai_blocchi_documento(
            nome_per_estrazione, raw_bytes, session_id=sid_paste
        )
        n_ins = 0
        if not blocchi_doc:
            st.warning(f"No readable text extracted from '{titolo_pulito}'.")
            return False
        try:
            store_pgvector.inizializza_schema()
        except psycopg2.Error as err_init:
            logging_bottega.log.info(
                "Inizializzazione PostgreSQL non riuscita (%s): memorizzazione nell'archivio RAM",
                err_init,
                extra={"code": "APP_INIT_002"},
            )
        n_ins = store_pgvector.incasella_e_salva(
            dominio_scelto, titolo_pulito, blocchi_doc, session_id=sid_paste
        )
        try:
            risolutore_artigiano.esegui_ingest_documento_in_wiki(
                titolo_pulito, dominio_scelto, blocchi_doc, session_id=sid_paste
            )
        except (OSError, RuntimeError) as err_ing_p:
            logging_bottega.log.warning(
                "Wiki Vault Ingest errore (%s): %s", titolo_pulito, err_ing_p
            )
        archivio_sess[titolo_pulito] = {
            "chiave": chiave_doc,
            "dominio": dominio_scelto,
            "blocchi": blocchi_doc,
            "size_bytes": dim_file,
            "n_frammenti": len(blocchi_doc),
            "n_nuovi": n_ins,
        }
        st.session_state.setdefault("bytes_documenti_sessione", {})[titolo_pulito] = raw_bytes
        fn_anteprima = globals().get("_costruisci_anteprima_documento_ui")
        if callable(fn_anteprima):
            anteprima_doc = fn_anteprima(blocchi_doc)
        else:
            parti_fb = [
                str(b[1] if isinstance(b, (tuple, list)) and len(b) >= 2 else b).strip()
                for b in (blocchi_doc or [])
            ]
            testo_fb = logging_bottega.redigi_segreti_testo(" ".join(" ".join(parti_fb).split()))
            anteprima_doc = testo_fb if len(testo_fb) <= 350 else testo_fb[:347].rstrip() + "..."
        st.session_state.setdefault("anteprime_documenti_sessione", {})[
            titolo_pulito
        ] = anteprima_doc
        st.toast(f"'{titolo_pulito}' successfully saved into memory ({len(blocchi_doc)} fragments)!")
        return True
    except (RuntimeError, ValueError, OSError, psycopg2.Error, KeyError, TypeError) as err:
        logging_bottega.log_exception(
            "Errore salvataggio testo incollato in archivio: %s", "APP_DOC_002", err
        )
        st.error(
            logging_bottega.redigi_segreti_testo(
                f"Could not index pasted document '{titolo_pulito}': {err}"
            )
        )
        return False


max_docs = getattr(config, "MAX_DOCUMENTI_PER_RICHIESTA", 30)
max_mb = getattr(config, "MAX_MB_PER_RICHIESTA", 200)
max_bytes = getattr(config, "MAX_BYTES_PER_RICHIESTA", 200 * DIVISORE_MB)

st.set_page_config(
    page_title="Bottega — Document Assistant & Number Checker",
    layout="wide",
    initial_sidebar_state="auto",
)
st.markdown(_STILE_EDITORIALE_SOBRIO, unsafe_allow_html=True)
st.title("Bottega — Document Assistant")
st.caption(
    "Ask questions about your documents in English, Spanish, Italian, or any language. "
    "Answers are checked against your files, and unconfirmed numbers are held back."
)

with st.sidebar:
    st.header("1. AI Provider")
    provider_cfg = getattr(config, "LLM_PROVIDER", "gemini")
    idx_provider_default = (
        PROVIDERS_DISPONIBILI.index(provider_cfg)
        if provider_cfg in PROVIDERS_DISPONIBILI
        else 0
    )
    provider_ui = st.selectbox(
        "Select AI Provider:",
        PROVIDERS_DISPONIBILI,
        index=idx_provider_default,
        help="Choose local Ollama or a Cloud API provider with your own API key (never switches providers silently).",
    )
    fn_risolvi_chiave = getattr(config, "risolvi_chiave_api", None)
    chiave_dedicata = (
        fn_risolvi_chiave(provider=provider_ui)
        if callable(fn_risolvi_chiave)
        else getattr(config, "LLM_API_KEY", "")
    )
    api_key_ui = ""
    model_ui = ""
    if provider_ui != "ollama":
        if chiave_dedicata:
            st.success(f"{provider_ui.upper()} API key active from environment settings.")
            with st.expander("Optional: Override API Key or Model"):
                api_key_ui = st.text_input(
                    f"Custom API Key ({provider_ui.upper()}):",
                    type="password",
                    help="Leave blank to use your configured environment key.",
                )
                model_ui = st.text_input(
                    "Model (optional, press Enter for default):",
                    placeholder="e.g. gemini-2.5-flash or openrouter/free",
                )
        else:
            st.warning(
                f"No {provider_ui.upper()} API key configured yet. "
                f"Enter your {provider_ui.upper()} key below or switch to local Ollama."
            )
            api_key_ui = st.text_input(
                f"{provider_ui.upper()} API Key:",
                type="password",
                help=f"Enter your {provider_ui.upper()} API key (kept only for this browser session).",
            )
            model_ui = st.text_input(
                "Model (optional, press Enter for default):",
                placeholder=f"Default for {provider_ui}",
            )
    else:
        st.info(
            "Local Ollama mode (127.0.0.1:11434) — runs locally with zero data sent to external cloud providers."
        )

    st.divider()
    st.header("2. Your Documents")
    if not store_pgvector.e_postgres_locale_attivo():
        st.info("Web Ephemeral RAM Mode: files stay only in temporary session memory and are cleared on page reload.")
    else:
        st.success("Local PostgreSQL Mode: documents are stored exclusively in your local database.")
    dominio_doc = st.selectbox(
        "Document Category:",
        DOMINI_DISPONIBILI,
        key="dom_upload",
        format_func=_formatta_categoria_ui,
        help="Optional category label for organizing uploaded documents (General, Technical, Legal / Regulatory).",
    )
    if "documenti_archivio_sessione" not in st.session_state:
        st.session_state["documenti_archivio_sessione"] = {}

    uploader_nonce = int(st.session_state.get("_uploader_nonce", 0))
    files_caricati = st.file_uploader(
        f"Upload digital PDF or text files (.pdf, .txt, .md, .csv, .py — auto-loaded, max {max_docs} files / {max_mb} MB):",
        key=f"bottega_uploader_{uploader_nonce}",
        accept_multiple_files=True,
    )
    clic_salva = st.button("Save to Archive")

    with st.expander("Phone / Tablet Zero-Axios File Reader or Paste Text"):
        st.caption(
            "Reads digital PDFs (pdf.js) and text files directly on your device, "
            "or lets you paste text already transcribed from photos or scans."
        )
        st.components.v1.html(_HTML_JS_ZERO_AXIOS, height=135)
        titolo_mobile = st.text_input(
            "Document Title:",
            value="Mobile_Document.pdf",
            key="titolo_mobile_doc",
            help="Name used to identify this document in your session.",
        )
        testo_mobile = st.text_area(
            "Document Text to Save in Archive:",
            key="testo_mobile_area",
            height=100,
            placeholder="Text extracted from your file will appear here automatically, or you can paste it manually...",
        )
        testo_mob_pulito = testo_mobile.strip()
        if testo_mob_pulito:
            sha_mob = hashlib.sha256(testo_mob_pulito.encode("utf-8")).hexdigest()
            gia_salvato_mob = any(
                str(meta_m.get("chiave", "")).endswith(f":{sha_mob}")
                for meta_m in st.session_state.get("documenti_archivio_sessione", {}).values()
            )
            if not gia_salvato_mob:
                st.warning("Text ready — click Save below to load it into this session.")
        if st.button("Save Document to Knowledge Base", type="primary", key="btn_salva_mobile"):
            if _salva_testo_incollato_in_archivio(
                titolo_mobile,
                testo_mobile,
                dominio_doc,
                max_docs,
                max_mb,
                max_bytes,
            ):
                st.rerun()

    if files_caricati:
        with st.spinner("Reading and indexing your documents..."):
            nuovi_sb = _ingerisci_file_caricati_sessione(
                files_caricati,
                dominio_doc,
                max_docs,
                max_mb,
                max_bytes,
                forza_reindicizzazione=bool(clic_salva),
            )
        if nuovi_sb > 0:
            st.success(f"Loaded {nuovi_sb} new file(s) into this session.")
        if clic_salva and nuovi_sb == 0 and st.session_state.get("documenti_archivio_sessione"):
            st.toast("All uploaded documents are already loaded and ready.")

    archivio_attivo = st.session_state.get("documenti_archivio_sessione", {})
    if archivio_attivo:
        tot_docs = len(archivio_attivo)
        tot_frammenti_ram = _conta_frammenti_ram_sicuro()
        tot_frammenti = tot_frammenti_ram if tot_frammenti_ram > 0 else sum(
            voce_att["n_frammenti"] for voce_att in archivio_attivo.values()
        )
        tot_mb = sum(voce_att["size_bytes"] for voce_att in archivio_attivo.values()) / DIVISORE_MB
        st.success(
            f"Loaded Documents: {tot_docs}/{max_docs} files ready "
            f"({tot_frammenti} sections in memory, {tot_mb:.2f} MB / {max_mb} MB)."
        )
        with st.expander(f"Loaded Documents ({tot_docs}/{max_docs})"):
            for idx_d, (nome_d, meta_d) in enumerate(archivio_attivo.items(), start=1):
                n_new = meta_d.get("n_nuovi", meta_d["n_frammenti"])
                nota_dup = " [already indexed]" if (n_new == 0 and meta_d["n_frammenti"] > 0) else ""
                st.caption(
                    f"{idx_d}. {nome_d} — {n_new} new / {meta_d['n_frammenti']} sections{nota_dup} "
                    f"({meta_d['dominio']}, {meta_d['size_bytes'] / DIVISORE_MB:.2f} MB)"
                )
            if st.button("Clear All Uploaded Documents"):
                st.session_state["documenti_archivio_sessione"] = {}
                st.session_state["bytes_documenti_sessione"] = {}
                st.session_state["anteprime_documenti_sessione"] = {}
                st.session_state["_avvisi_pdf_scansionati"] = []
                st.session_state["_hashes_uploader_gestiti"] = set()
                st.session_state["_uploader_nonce"] = int(st.session_state.get("_uploader_nonce", 0)) + 1
                risolutore_artigiano.svuota_tutte_strutture_sessione(session_id=_ottieni_session_id_ui())
                st.rerun()

archivio_centrale = st.session_state.get("documenti_archivio_sessione", {})



chiave_effettiva_ui = (
    api_key_ui.strip()
    if api_key_ui.strip()
    else (chiave_dedicata if provider_ui != "ollama" else None)
)

llm_selezionato_fn = client_ollama.costruisci_llm_fn(
    provider=provider_ui,
    api_key=chiave_effettiva_ui,
    model=model_ui.strip() if model_ui.strip() else None,
)


def _cercatore_cascata_ui(query_ricerca: str):
    return seed_bottega.cerca_nel_prontuario_esterno(
        query_ricerca,
        provider=provider_ui,
        api_key=chiave_effettiva_ui,
    )


tab_artigiano, tab_wiki, tab_ponte_web, tab_codice = st.tabs([
    "1. Ask Your Documents",
    "2. Knowledge Base",
    "3. Check External AI",
    "4. Code & Math Inspector",
])

with tab_artigiano:
    st.markdown(
        '<div class="bottega-steps-bar">'
        "<strong>1. Add your documents</strong> in the left sidebar &nbsp;&rarr;&nbsp; "
        "<strong>2. Ask a question</strong> below &nbsp;&rarr;&nbsp; "
        "<strong>3. Review the answer and checked numbers.</strong>"
        "</div>",
        unsafe_allow_html=True,
    )
    if archivio_centrale:
        nomi_caricati = list(archivio_centrale.keys())
        preview_nomi = ", ".join(nomi_caricati[:3])
        if len(nomi_caricati) > 3:
            preview_nomi = f"{preview_nomi} (+{len(nomi_caricati) - 3} more)"
        st.success(f"Loaded documents ({len(nomi_caricati)}): {preview_nomi}")
    else:
        st.info("Loaded documents in this session: 0 — open the left sidebar to upload or paste a file.")
    problema_testo = st.text_area(
        "Ask any question about your uploaded documents (in English, Italian, Spanish, or any language):",
        height=ALTEZZA_TEXTAREA_UI,
        placeholder="Type your question here...",
    )
    col_dom, col_escl = st.columns([1, 2])
    with col_dom:
        dominio_scelto = st.selectbox(
            "Priority Category:",
            DOMINI_DISPONIBILI,
            format_func=_formatta_categoria_ui,
            help="Prioritizes documents saved under this category while still searching all loaded files.",
        )
        cerca_fuori = st.checkbox(
            "Allow optional external reference search if the answer is not found in your documents",
            value=False,
        )
    with col_escl:
        ipotesi_escluse_testo = st.text_area(
            "Possibilities already ruled out (one per line, optional):",
            height=ALTEZZA_ESCLUSIONI_UI,
            placeholder="Optional: list causes or options you have already checked and ruled out...",
            help="Any item listed here will be excluded as a proposed cause.",
        )

    clic_risolvi = st.button("Get Verified Answer", type="primary")

    if clic_risolvi:
        testo_input_effettivo = problema_testo.strip()
        if not testo_input_effettivo:
            st.warning("Please enter a question first.")
        else:
            lista_escluse = [
                riga.strip() for riga in ipotesi_escluse_testo.splitlines() if riga.strip()
            ]
            cercatore_fn = _cercatore_cascata_ui if cerca_fuori else None
            e_continua = risolutore_artigiano.e_richiesta_continua(testo_input_effettivo)
            try:
                with st.spinner("Searching your documents and checking cited numbers..."):
                    sid_ui = _ottieni_session_id_ui()
                    if e_continua:
                        esito = risolutore_artigiano.risolvi_da_artigiano(
                            "continua",
                            dominio=dominio_scelto,
                            cercatore_esterno_fn=cercatore_fn,
                            ipotesi_gia_escluse=lista_escluse,
                            llm_fn=llm_selezionato_fn,
                            session_id=sid_ui,
                        )
                        testo_cont = esito.get("risposta_discorsiva", "")
                        parte_pulita = risolutore_artigiano.rimuovi_coda_audit_6_punti(testo_cont)
                        parti = st.session_state.setdefault("parti_discorso_accumulate", [])
                        if parte_pulita:
                            if parti:
                                parti[-1] = re.sub(r"(?:\n\s*)*continua\s*$", "", parti[-1], flags=re.IGNORECASE).rstrip()
                            parti.append(parte_pulita)
                        esito_orig = st.session_state.get("esito_principale_originale")
                        st.session_state["ultimo_esito_artigiano"] = esito_orig if esito_orig is not None else esito
                    else:
                        esito = risolutore_artigiano.risolvi_da_artigiano(
                            testo_input_effettivo,
                            dominio=dominio_scelto,
                            cercatore_esterno_fn=cercatore_fn,
                            ipotesi_gia_escluse=lista_escluse,
                            llm_fn=llm_selezionato_fn,
                            max_caratteri_turno=4000,
                            session_id=sid_ui,
                            richiedi_conferma_esterna=bool(cerca_fuori),
                        )
                        if esito.get("stato_conferma_esterna") == "IN_ATTESA_CONFERMA":
                            st.session_state["fonti_esterne_in_attesa"] = list(
                                esito.get("fonti_esterne_candidate") or []
                            )
                            st.session_state["contesto_conferma_esterna"] = {
                                "problema": testo_input_effettivo,
                                "dominio": dominio_scelto,
                                "escluse": lista_escluse,
                            }
                        else:
                            st.session_state["fonti_esterne_in_attesa"] = []
                        st.session_state["esito_principale_originale"] = esito
                        st.session_state["ultimo_esito_artigiano"] = esito
                        st.session_state["ultima_domanda_artigiano"] = testo_input_effettivo
                        testo_grezzo = (
                            esito.get("risultato", {}).get("risposta_finale_discorsiva")
                            or esito.get("risposta_discorsiva")
                            or ""
                        )
                        parte_pulita = risolutore_artigiano.rimuovi_coda_audit_6_punti(testo_grezzo)
                        st.session_state["parti_discorso_accumulate"] = [parte_pulita if parte_pulita else testo_grezzo]

                voce_wiki = risolutore_artigiano.compila_voce_wiki_markdown(testo_input_effettivo, esito)
                voci_wiki = st.session_state.setdefault("llm_wiki_voci", [])
                if voce_wiki not in voci_wiki:
                    voci_wiki.append(voce_wiki)
                risolutore_artigiano.salva_voce_wiki_su_disco(
                    voce_wiki, session_id=_ottieni_session_id_ui()
                )
            except (RuntimeError, ValueError, OSError, psycopg2.Error, KeyError, TypeError) as err:
                logging_bottega.log_exception(
                    "Errore in risolvi_da_artigiano UI: %s", "APP_ART_001", err
                )
                st.error(
                    logging_bottega.redigi_segreti_testo(
                        f"Could not complete the request ({provider_ui}): {err}"
                    )
                )

    fonti_attesa_grezze = st.session_state.get("fonti_esterne_in_attesa") or []
    ctx_conf_corrente = st.session_state.get("contesto_conferma_esterna") or {}
    esito_corr_ui = st.session_state.get("ultimo_esito_artigiano") or {}
    res_corr_ui = (
        esito_corr_ui.get("risultato")
        if isinstance(esito_corr_ui.get("risultato"), dict)
        else {}
    )
    fonti_attesa = _filtra_fonti_esterne_pertinenti_ui(
        fonti_attesa_grezze,
        problema=str(
            ctx_conf_corrente.get("problema")
            or st.session_state.get("ultima_domanda_artigiano")
            or ""
        ),
        dato_mancante=str(res_corr_ui.get("dato_esatto_mancante") or ""),
        ricerca_consigliata=str(res_corr_ui.get("query_chirurgica_esterna") or ""),
    )
    if fonti_attesa_grezze and not fonti_attesa:
        st.info("No relevant external reference sources were found for this question.")
    elif fonti_attesa:
        st.warning(
            f"{_formatta_tier_fonte_ui('', 'IN_ATTESA_CONFERMA')}: "
            "review these external sources before including them in the answer."
        )
        righe_fonti_ui = [
            {
                "Title": str(f.get("titolo", "")),
                "URL": str(f.get("url", "")),
                "Date": str(f.get("data_rilevazione", "")),
                "Source Type": _formatta_tier_fonte_ui(str(f.get("tier", ""))),
                "Selection Note": str(f.get("motivo_selezione", "")),
            }
            for f in fonti_attesa
        ]
        st.dataframe(righe_fonti_ui, use_container_width=True, hide_index=True)
        if st.button("Confirm and use these external sources", type="primary", key="btn_conferma_fonti_esterne"):
            ctx_conf = st.session_state.get("contesto_conferma_esterna") or {}
            esito_conf = risolutore_artigiano.risolvi_da_artigiano(
                str(ctx_conf.get("problema") or problema_testo.strip()),
                dominio=str(ctx_conf.get("dominio") or dominio_scelto),
                ipotesi_gia_escluse=list(ctx_conf.get("escluse") or []),
                llm_fn=llm_selezionato_fn,
                max_caratteri_turno=4000,
                session_id=_ottieni_session_id_ui(),
                fonti_esterne_confermate=fonti_attesa,
            )
            st.session_state["fonti_esterne_in_attesa"] = []
            st.session_state["esito_principale_originale"] = esito_conf
            st.session_state["ultimo_esito_artigiano"] = esito_conf
            testo_conf = (
                esito_conf.get("risultato", {}).get("risposta_finale_discorsiva")
                or esito_conf.get("risposta_discorsiva")
                or ""
            )
            st.session_state["parti_discorso_accumulate"] = [
                risolutore_artigiano.rimuovi_coda_audit_6_punti(testo_conf) or testo_conf
            ]
            st.rerun()

    esito = st.session_state.get("ultimo_esito_artigiano")
    if esito:
        stato_ep = str(esito.get("stato_epistemico") or "VERIFICATO").upper()
        mod_metodo = str(esito.get("modalita_metodo") or "RISPOSTA_DIRETTA").upper()
        esito_diag = str(esito.get("esito_diagnostico") or "")
        sem_corrente = str(esito.get("semaforo") or "ROJO").upper()
        usa_web_est = bool(esito.get("ricerca_esterna_eseguita"))
        pct_copertura = int(round(float(esito.get("s_max", 0.0)) * 100))

        info_copertura = _formatta_stato_copertura_ui(sem_corrente, stato_ep)
        info_audit = _formatta_modalita_audit_ui(mod_metodo, esito_diag)
        n_nonv = len(esito.get("cifre_non_ancorate") or [])
        info_cifre = _formatta_stato_cifre_ui(
            str(esito.get("colore_nodo_ewd496a") or ""), n_nonv
        )

        if stato_ep == "ERRORE_STRUMENTO":
            valore_metrica_copertura = "Error"
        elif sem_corrente == "VERDE":
            valore_metrica_copertura = f"High ({pct_copertura}%)"
        elif sem_corrente == "AMBAR":
            valore_metrica_copertura = f"Partial ({pct_copertura}%)"
        else:
            valore_metrica_copertura = f"None ({pct_copertura}%)"

        if stato_ep == "ERRORE_STRUMENTO":
            valore_metrica_stato = "Error"
        elif esito.get("modalita") == "RICERCA_PRIMA_DI_AGIRE":
            valore_metrica_stato = "Stopped"
        elif usa_web_est:
            valore_metrica_stato = "External"
        elif sem_corrente == "AMBAR":
            valore_metrica_stato = "Review"
        else:
            valore_metrica_stato = "Answered"

        if info_cifre["badge"] == "Checked":
            valore_metrica_cifre = "Checked"
        else:
            valore_metrica_cifre = info_cifre["badge"]

        m1, m2, m3 = st.columns(3)
        m1.metric("Source Coverage", valore_metrica_copertura)
        m2.metric("Answer Status", valore_metrica_stato)
        m3.metric("Numbers Check", valore_metrica_cifre)

        parti_acc = st.session_state.get("parti_discorso_accumulate", [])
        if parti_acc:
            discorso_completo = "\n\n".join(parti_acc)
        else:
            testo_base = (
                esito.get("risultato", {}).get("risposta_finale_discorsiva")
                or esito.get("risposta_discorsiva")
                or ""
            )
            discorso_completo = risolutore_artigiano.rimuovi_coda_audit_6_punti(testo_base) or testo_base

        if esito.get("fonte_generazione") == "LLM_NEURALE":
            st.caption("Generated by AI model and checked against your source documents.")
        elif esito.get("fonte_generazione") == "SINTESI_DETERMINISTICA":
            st.caption("Generated by local offline summary.")

        if stato_ep == "ERRORE_STRUMENTO":
            st.markdown(f"### {info_copertura['titolo']}")
            st.caption(info_copertura["sottotitolo"])
            if esito.get("dettaglio_errore_strumento"):
                st.warning(
                    logging_bottega.redigi_segreti_testo(
                        f"Technical detail: {esito['dettaglio_errore_strumento']}"
                    )
                )
        elif usa_web_est:
            st.markdown("### Answer Using Confirmed External Sources")
            st.caption("Origin: optional external reference search explicitly confirmed by you.")
        else:
            st.markdown(f"### {info_copertura['titolo']}")
            st.caption(info_copertura["sottotitolo"])

        if discorso_completo:
            discorso_render = _formatta_risposta_stop_onesto_ui(
                discorso_completo,
                esito.get("risultato") or {},
                n_doc_sessione=len(archivio_centrale),
                anteprime_doc=st.session_state.get("anteprime_documenti_sessione", {}),
            )
            st.markdown(discorso_render)
        st.caption(f"{info_cifre['titolo']}: {info_cifre['sottotitolo']}")

        tabella_cifre = esito.get("tracciabilita_cifre") or []
        if tabella_cifre:
            st.markdown("#### Checked Numbers Breakdown")
            righe_tracciabilita_ui = _formatta_tabella_tracciabilita_ui(tabella_cifre)
            st.dataframe(righe_tracciabilita_ui, use_container_width=True, hide_index=True)

        if risolutore_artigiano.ha_pagine_continua_in_sospeso(
            dominio_scelto, session_id=_ottieni_session_id_ui()
        ):
            st.info("More content is available for this answer. Click below to read the next section.")
            if st.button("Continue Reading — Next Part", type="primary", key="btn_continua_sotto"):
                with st.spinner("Loading next section..."):
                    esito_cont = risolutore_artigiano.risolvi_da_artigiano(
                        "continua",
                        dominio=dominio_scelto,
                        session_id=_ottieni_session_id_ui(),
                    )
                    testo_cont = esito_cont.get("risposta_discorsiva", "")
                    parte_pulita = risolutore_artigiano.rimuovi_coda_audit_6_punti(testo_cont)
                    parti = st.session_state.setdefault("parti_discorso_accumulate", [])
                    if parte_pulita:
                        if parti:
                            parti[-1] = re.sub(r"(?:\n\s*)*continua\s*$", "", parti[-1], flags=re.IGNORECASE).rstrip()
                        parti.append(parte_pulita)
                    esito_orig = st.session_state.get("esito_principale_originale")
                    st.session_state["ultimo_esito_artigiano"] = esito_orig if esito_orig is not None else esito_cont
                    st.rerun()

        st.markdown("#### Visual Summary")
        schede_visuali = _costruisci_visual_summary_ui(
            st.session_state.get("ultima_domanda_artigiano", problema_testo),
            esito,
            info_copertura,
            info_cifre,
        )
        html_schede = ['<div class="bottega-visual-grid">']
        for scheda in schede_visuali:
            titolo_esc = html.escape(scheda["titolo"])
            testo_esc = html.escape(scheda["testo"])
            colore_esc = html.escape(scheda["colore"])
            html_schede.append(
                f'<div class="bottega-visual-card" style="border-top-color:{colore_esc};">'
                f'<div class="bottega-card-title">{titolo_esc}</div>\n'
                f'<div class="bottega-card-body">{testo_esc}</div>'
                f"</div>"
            )
        html_schede.append("</div>")
        st.markdown("\n".join(html_schede), unsafe_allow_html=True)

        with st.expander("Technical Audit Details", expanded=False):
            st.markdown(
                f"- **Coverage score:** {pct_copertura}% ({info_copertura['badge']})\n"
                f"- **Answer mode:** {info_audit['modalita']}\n"
                f"- **Diagnostic outcome:** {info_audit['esito']}\n"
                f"- **Numbers check:** {info_cifre['titolo']}\n"
                f"- **Session ID:** `{_ottieni_session_id_ui()}`"
            )
            if esito.get("frammenti_usati"):
                st.markdown("#### Source Excerpts Used")
                for idx_f, testo_f in enumerate(esito["frammenti_usati"], start=1):
                    st.markdown(f"**Excerpt {idx_f}:**\n> {testo_f}")
            if esito.get("cifre_non_ancorate"):
                st.warning(
                    f"Unverified numbers held back: {', '.join(str(c) for c in esito['cifre_non_ancorate'])}"
                )
            st.json({
                "Coverage score": f"{pct_copertura}%",
                "Source status": info_copertura["badge"],
                "Answer mode": info_audit["modalita"],
                "Diagnostic outcome": info_audit["esito"],
                "Numbers check": info_cifre["badge"],
                "Session ID": _ottieni_session_id_ui(),
                "Source excerpts count": len(esito.get("frammenti_usati") or []),
            })

with tab_wiki:
    st.subheader("Knowledge Base & Visual Map")
    st.caption("Organizes your uploaded files and saved answers into linked Markdown notes with 1-click export.")

    sid_wiki = _ottieni_session_id_ui()
    modalita_vault_ram = not store_pgvector.e_postgres_locale_attivo()
    radice_vault = (
        None
        if modalita_vault_ram
        else risolutore_artigiano.inizializza_vault_wiki(session_id=sid_wiki)
    )
    n_sources = len(risolutore_artigiano._elenca_file_vault("wiki/sources", radice_vault=radice_vault, session_id=sid_wiki))
    n_concepts = len(risolutore_artigiano._elenca_file_vault("wiki/concepts", radice_vault=radice_vault, session_id=sid_wiki))
    n_entities = len(risolutore_artigiano._elenca_file_vault("wiki/entities", radice_vault=radice_vault, session_id=sid_wiki))
    n_synthesis = len(risolutore_artigiano._elenca_file_vault("wiki/synthesis", radice_vault=radice_vault, session_id=sid_wiki))
    n_presentations = len(risolutore_artigiano._elenca_file_vault("wiki/presentations", radice_vault=radice_vault, session_id=sid_wiki))

    m_v1, m_v2, m_v3, m_v4, m_v5 = st.columns(5)
    m_v1.metric("Sources", n_sources)
    m_v2.metric("Concepts", n_concepts)
    m_v3.metric("Entities", n_entities)
    m_v4.metric("Saved Answers", n_synthesis)
    m_v5.metric("Slide Decks", n_presentations)

    b1, b2, b3, b4 = st.columns(4)
    with b1:
        if st.button("Check Links & Repair Notes", key="btn_lint_wiki_tab"):
            esito_lint = risolutore_artigiano.esegui_lint_wiki(radice_vault, session_id=sid_wiki)
            st.success(
                f"Check complete | "
                f"Total Pages: {esito_lint['pagine_totali']} | "
                f"Repaired Links: {esito_lint['orfani_riparati']}"
            )
            st.rerun()
    with b2:
        if st.button("Create 5-Slide Summary", key="btn_marp_slides_tab"):
            ult_prob = st.session_state.get(
                "ultima_domanda_artigiano", "Bottega Executive Presentation"
            )
            ult_esito = st.session_state.get("ultimo_esito_artigiano") or {
                "semaforo": "VERDE",
                "s_max": 1.0,
                "colore_nodo_ewd496a": "NERO",
                "risultato": {"principio_guida_unico": "Bottega Knowledge Base"},
                "risposta_discorsiva": "Executive summary generated from Knowledge Base.",
            }
            testo_marp, path_marp = risolutore_artigiano.genera_presentazione_marp(
                ult_prob, ult_esito, radice_vault, session_id=sid_wiki
            )
            st.session_state["ultimo_marp_testo"] = testo_marp
            st.session_state["ultimo_marp_nome"] = path_marp.name
            st.success(f"Slide summary created: {path_marp.name}")

    with b3:
        dati_zip = risolutore_artigiano.esporta_vault_wiki_zip(radice_vault, session_id=sid_wiki)
        st.download_button(
            "Download Full Knowledge Base (.zip)",
            data=dati_zip,
            file_name="bottega_obsidian_vault.zip",
            mime="application/zip",
            key="dl_vault_zip_tab",
        )

    with b4:
        if st.button("Reset Knowledge Base", key="btn_reset_vault"):
            if modalita_vault_ram:
                risolutore_artigiano.svuota_vault_ram(session_id=sid_wiki)
            elif radice_vault is not None:
                for sub in ("synthesis", "concepts", "entities", "sources", "presentations", "raw"):
                    sub_dir = radice_vault / ("raw" if sub == "raw" else f"wiki/{sub}")
                    if sub_dir.is_dir():
                        for f_rm in sub_dir.glob("*"):
                            try:
                                if f_rm.is_file():
                                    f_rm.unlink()
                            except OSError:
                                pass
                risolutore_artigiano.inizializza_vault_wiki(radice_vault, session_id=sid_wiki)
            st.success("Knowledge Base cleared.")
            st.rerun()

    if "ultimo_marp_testo" in st.session_state:
        st.download_button(
            f"Download Slide Summary ({st.session_state.get('ultimo_marp_nome', 'slides.md')})",
            data=logging_bottega.redigi_segreti_testo(
                st.session_state["ultimo_marp_testo"]
            ).encode("utf-8"),
            file_name=st.session_state.get("ultimo_marp_nome", "presentation_marp.md"),
            mime="text/markdown",
            key="dl_marp_tab",
        )

    st.markdown("### Visual Knowledge Map (Wikilinks Graph)")
    st.graphviz_chart(
        risolutore_artigiano.costruisci_grafo_dot_wiki(radice_vault, session_id=sid_wiki)
    )

    st.markdown("### Browse Knowledge Base Pages (.md)")
    nomi_md = risolutore_artigiano.elenca_tutte_pagine_vault(
        radice_vault=radice_vault, session_id=sid_wiki
    )
    if nomi_md:
        scelta_p = st.selectbox("Select Page to View:", nomi_md, key="sel_wiki_page")
        contenuto_file = risolutore_artigiano._leggi_file_vault(
            scelta_p, radice_vault=radice_vault, session_id=sid_wiki
        )
        if contenuto_file is not None:
            nome_dl = Path(scelta_p).name
            contenuto_redatto = logging_bottega.redigi_segreti_testo(contenuto_file)
            contenuto_sicuro_ui = re.sub(
                r"</?script\b[^>]*>",
                lambda m: html.escape(m.group(0), quote=False),
                contenuto_redatto,
                flags=re.IGNORECASE,
            )
            st.markdown(contenuto_sicuro_ui)
            st.download_button(
                f"Download {nome_dl}",
                data=contenuto_redatto.encode("utf-8"),
                file_name=nome_dl,
                mime="text/markdown",
                key=f"dl_md_page_{Path(scelta_p).stem}",
            )
    else:
        st.info("No pages in the Knowledge Vault yet. Upload documents or ask questions to populate it.")

with tab_ponte_web:
    st.subheader("Zero-API Mode: Prepare a Prompt & Check External AI Answers")
    st.markdown(
        "Use this tab to combine your local document excerpts with any external web AI chat "
        "(ChatGPT, DeepSeek, Claude, Gemini) at **zero API cost**. "
        "In Step 2, paste the external reply below so Bottega checks every number and percentage against your sources."
    )
    with st.expander("Universal Instructions (Copy & paste into any web AI)"):
        st.code(PROMPT_TASCHINO_UNIVERSALE, language="markdown")

    problema_web = st.text_area(
        "Question to prepare for an external web AI:",
        key="prob_web",
        height=ALTEZZA_TEXTAREA_UI,
        placeholder="Write the question you want to ask using excerpts from your documents...",
    )
    escluse_web = st.text_input(
        "Options already ruled out (comma-separated, optional):",
        placeholder="Optional: comma-separated items already checked...",
    )

    if st.button("Step 1 — Generate Grounded Prompt"):
        if not problema_web.strip():
            st.warning("Please enter a question first.")
        else:
            lista_escl_w = [voce_w.strip() for voce_w in escluse_web.split(",") if voce_w.strip()]
            query_tradotta_w = client_ollama.traduci_query_per_ricerca(problema_web)
            blocchi_trovati = []
            try:
                rag_w = store_pgvector.recupera_con_semaforo(
                    query_tradotta_w,
                    dominio="generale",
                    top_k=4,
                    session_id=_ottieni_session_id_ui(),
                )
                for idx_rw, fr_w in enumerate(rag_w.get("frammenti", []), start=1):
                    blocchi_trovati.append((f"Archive Fragment {idx_rw}", fr_w["testo"]))
            except (RuntimeError, ValueError, OSError, psycopg2.Error, KeyError, TypeError) as err_web:
                logging_bottega.log_exception(
                    "Errore recupero RAG in Free Web Bridge: %s", "APP_WEB_001", err_web
                )
            for sez_est, txt_est in seed_bottega.cerca_nel_prontuario_locale(problema_web):
                if not any(txt_est in blocco_es[1] for blocco_es in blocchi_trovati):
                    blocchi_trovati.append((sez_est, txt_est))

            prompt_pronto = risolutore_artigiano.genera_prompt_ponte_web_gratuito(
                problema_web,
                blocchi_trovati,
                ipotesi_gia_escluse=lista_escl_w,
            )
            st.session_state["ultimo_contesto_web"] = "\n".join(
                [problema_web] + [f"{tit_b}: {cont_b}" for tit_b, cont_b in blocchi_trovati]
            )
            st.session_state["ultimo_problema_web"] = problema_web
            st.info("Copy the prompt below and paste it into ChatGPT, DeepSeek, Claude, or Gemini:")
            st.code(prompt_pronto, language="markdown")

    st.divider()
    risposta_incollata = st.text_area(
        "Step 2 — Paste the web AI response here to check every number against your sources:",
        height=ALTEZZA_AUDIT_WEB_UI,
        placeholder="Paste the response from your external web AI here...",
    )
    if st.button("Step 2 — Check Numbers in External Response"):
        if not risposta_incollata.strip():
            st.warning("Paste the web AI response first.")
        else:
            ctx_verifica = st.session_state.get("ultimo_contesto_web", problema_web)
            colore_w, orfane_w = grounding_numerico.classifica_nodo_tricolore(
                risposta_incollata, ctx_verifica
            )
            pct_w = grounding_numerico.verifica_conservazione_percentuali_decimal(
                risposta_incollata, ctx_verifica
            )
            st.session_state["ultimo_audit_web"] = {
                "colore": colore_w,
                "pct_ok": pct_w,
                "orfane": orfane_w,
                "testo": risposta_incollata.strip(),
                "problema": st.session_state.get("ultimo_problema_web", problema_web),
            }

    audit_corrente = st.session_state.get("ultimo_audit_web")
    if audit_corrente and risposta_incollata.strip() == audit_corrente.get("testo"):
        info_cifre_web = _formatta_stato_cifre_ui(
            audit_corrente["colore"], len(audit_corrente.get("orfane") or [])
        )
        if audit_corrente["colore"] == "NERO" and audit_corrente["pct_ok"]:
            st.success(f"{info_cifre_web['titolo']}: {info_cifre_web['sottotitolo']}")
            if st.button("Optional: Save Checked Response to Session Memory"):
                titolo_audit = grounding_numerico.tronca_senza_spezzare_parola(
                    audit_corrente["problema"], 50
                )
                n_salvati_web = store_pgvector.incasella_e_salva(
                    "generale",
                    f"Checked External Answer: {titolo_audit}",
                    [("Checked Response", audit_corrente["testo"])],
                    session_id=_ottieni_session_id_ui(),
                )
                st.toast(f"Saved {n_salvati_web} checked section(s) to session memory.")
        else:
            st.error(
                logging_bottega.redigi_segreti_testo(
                    f"{info_cifre_web['titolo']}: unconfirmed figures detected "
                    f"({audit_corrente['orfane']}) | percentages matched: {audit_corrente['pct_ok']}. "
                    "This reply was held back and will not be saved to session memory."
                )
            )

with tab_codice:
    codice_incollato = st.text_area(
        "Paste Python code to inspect:",
        height=ALTEZZA_CODICE_UI,
        placeholder="def calculate_margin(price, cost):\n    return price - cost",
    )
    col1, col2 = st.columns(2)

    with col1:
        if st.button("4A. Deterministic AST Anatomy Only (Instant, Zero LLM)"):
            if not codice_incollato.strip():
                st.warning("Please enter Python code first.")
            else:
                try:
                    dati_ast = anatomia_ast.analizza_codice_ast(codice_incollato)
                    st.success(
                        f"Functions/Methods: {dati_ast['numero_funzioni']} | "
                        f"Bare excepts: {dati_ast['totale_except_nudi']} | "
                        f"Unbounded loops: {dati_ast['cicli_senza_variante']} | "
                        f"Mutable globals: {dati_ast['usi_global_mutabili']}"
                    )
                    st.graphviz_chart(dati_ast["dot_graph"])
                    st.json(dati_ast["funzioni"])
                except SyntaxError as err:
                    st.error(logging_bottega.redigi_segreti_testo(f"Syntax error at line {err.lineno}: {err.msg}"))

    with col2:
        if st.button("4B. Run Full Code Review & Document Cross-Check", type="primary"):
            if not codice_incollato.strip():
                st.warning("Please enter Python code first.")
            else:
                try:
                    anatomia_ast.analizza_codice_ast(codice_incollato)
                except SyntaxError as err:
                    st.error(logging_bottega.redigi_segreti_testo(f"Syntax error at line {err.lineno}: {err.msg}"))
                    st.stop()

                with tempfile.TemporaryDirectory() as tmpdir:
                    tmp_path = Path(tmpdir) / "codice_analizzato.py"
                    tmp_path.write_text(codice_incollato, encoding="utf-8")
                    try:
                        with st.spinner("Running code structure analysis and document cross-check..."):
                            referto = cascata_strutturata.esegui_cascata(str(tmp_path), llm_fn=llm_selezionato_fn)
                        st.markdown(referto)
                        st.download_button(
                            "Download Markdown Report",
                            referto,
                            file_name="bottega_code_report.md",
                            mime="text/markdown",
                        )
                    except (RuntimeError, ValueError, OSError, psycopg2.Error, KeyError, TypeError) as err:
                        logging_bottega.log_exception(
                            "Errore in esegui_cascata UI: %s", "APP_CAS_001", err
                        )
                        st.error(
                            logging_bottega.redigi_segreti_testo(
                                f"Error during code review ({provider_ui}): {err}"
                            )
                        )

    st.markdown("---")
    st.markdown("### 4C. Financial Schedule & Amortization Table Checker")
    st.caption(
        "Runs exact decimal math first: inspects installment rows, checks principal + interest sums, "
        "residual balance progression, and recalculates effective annual rates before AI commentary."
    )
    archivio_per_audit = st.session_state.get("documenti_archivio_sessione", {})
    opzioni_doc_audit = ["(Upload a PDF file directly below)"] + list(archivio_per_audit.keys())
    doc_scelto_audit = st.selectbox(
        "Select an already uploaded document from Archive (or upload below):",
        opzioni_doc_audit,
        index=1 if len(opzioni_doc_audit) > 1 else 0,
        key="sel_doc_audit_4c",
    )
    file_pdf_audit_4c = st.file_uploader(
        "Or upload a financial or amortization PDF directly for decimal verification:",
        type=["pdf", "txt", "md", "csv"],
        key="up_pdf_audit_4c",
    )
    quesito_audit_4c = st.text_input(
        "Specific Audit Question (optional):",
        value="",
        placeholder="Write here...",
        key="q_audit_4c",
    )
    if st.button("Run Decimal Math Audit", type="primary", key="btn_run_4c"):
        nome_doc_4c = ""
        testo_doc_4c = ""
        bytes_doc_4c = b""
        if file_pdf_audit_4c is not None:
            nome_doc_4c = file_pdf_audit_4c.name
            bytes_doc_4c = file_pdf_audit_4c.getvalue()
        elif doc_scelto_audit in archivio_per_audit:
            nome_doc_4c = doc_scelto_audit
            meta_4c = archivio_per_audit[doc_scelto_audit]
            bytes_doc_4c = st.session_state.get("bytes_documenti_sessione", {}).get(doc_scelto_audit, b"")
            blocchi_4c = meta_4c.get("blocchi") or []
            testo_doc_4c = "\n\n".join(
                f"### [{sez_b}]\n{txt_b}" for sez_b, txt_b in blocchi_4c if txt_b
            )
        if not nome_doc_4c and not testo_doc_4c and not bytes_doc_4c:
            st.warning("Please select a loaded document from the Archive or upload a PDF file first.")
        else:
            try:
                with st.spinner("Running exact decimal schedule check followed by AI review..."):
                    esito_4c = cascata_strutturata.esegui_audit_pdf_scansionato_python_first(
                        testo_doc_4c,
                        nome_doc_4c or "Financial_Document.pdf",
                        domanda_specifica=quesito_audit_4c,
                        contenuto_bytes=bytes_doc_4c,
                        llm_fn=llm_selezionato_fn,
                    )
                st.session_state["ultimo_esito_audit_4c"] = esito_4c
            except (RuntimeError, ValueError, OSError, KeyError, TypeError) as err_4c:
                logging_bottega.log_exception(
                    "Errore in 4C Python-First Math Audit: %s", "APP_CAS_4C", err_4c
                )
                st.error(
                    logging_bottega.redigi_segreti_testo(
                        f"Error during decimal math audit: {err_4c}"
                    )
                )

    esito_4c_salvato = st.session_state.get("ultimo_esito_audit_4c")
    if isinstance(esito_4c_salvato, dict):
        st.markdown(str(esito_4c_salvato.get("tabulato_audit_python", "")))
        audit_py_4c = esito_4c_salvato.get("audit_python") or {}
        righe_estratte_4c = audit_py_4c.get("righe_tabella_normalizzate") or []
        strato_l_4c = audit_py_4c.get("strato_l_osservazione") or {}
        if isinstance(righe_estratte_4c, list) and righe_estratte_4c:
            n_ocr_lette = strato_l_4c.get("n_rate_lette_da_ocr", len(righe_estratte_4c))
            n_att_4c = strato_l_4c.get("n_rate_atteso", len(righe_estratte_4c))
            riall_4c = strato_l_4c.get("rate_riallineate_ocr") or []
            st.markdown(
                f"#### Extracted Installment Schedule Snapshot (`{n_ocr_lette} / {n_att_4c}` rows read"
                + (f" · Realigned rows: `{len(riall_4c)}`" if riall_4c else "")
                + ")"
            )
            righe_chiave: list = []
            indici_inclusi: set = set()
            for row_item in righe_estratte_4c[:5]:
                r_num = row_item.get("rata")
                if r_num not in indici_inclusi:
                    righe_chiave.append(row_item)
                    indici_inclusi.add(r_num)
            for row_item in righe_estratte_4c:
                if row_item.get("riallineata_ocr") and row_item.get("rata") not in indici_inclusi:
                    righe_chiave.append(row_item)
                    indici_inclusi.add(row_item.get("rata"))
            for row_item in righe_estratte_4c[-5:]:
                r_num = row_item.get("rata")
                if r_num not in indici_inclusi:
                    righe_chiave.append(row_item)
                    indici_inclusi.add(r_num)
            st.dataframe(righe_chiave, use_container_width=True, hide_index=True)
            with st.expander(
                f"Inspect All {len(righe_estratte_4c)} Extracted Installment Rows",
                expanded=False,
            ):
                st.dataframe(righe_estratte_4c, use_container_width=True, hide_index=True)
        st.markdown("---")
        st.markdown(str(esito_4c_salvato.get("valutazione_llm_markdown", "")))
        st.download_button(
            "Download Full Math Audit Report (.md)",
            data=str(esito_4c_salvato.get("referto_completo_markdown", "")).encode("utf-8"),
            file_name=f"math_audit_{Path(str(esito_4c_salvato.get('nome_documento', 'doc'))).stem}.md",
            mime="text/markdown",
            key="dl_audit_4c_md",
        )

st.divider()
st.markdown(
    '<p class="bottega-footer-disclaimer">'
    "Bottega uses AI and can make mistakes, including about people or numbers — "
    "always verify outputs against the quoted source excerpts."
    "</p>",
    unsafe_allow_html=True,
)
with st.expander("Privacy, Data Handling & How Checking Works", expanded=False):
    st.markdown(
        """
**1. Privacy & Data Handling (Local On-Premise vs. Cloud API)**
- **Local On-Premise Mode (Ollama + Local PostgreSQL):** No document data leaves your machine or private infrastructure.
- **Web Ephemeral RAM Mode:** Uploaded files (`.pdf`, `.txt`, `.md`, `.csv`, `.py`) live only in temporary, session-isolated memory and are removed when you clear your documents, reload the page, or after session inactivity.
- **Cloud API Mode (if you choose an external cloud provider or confirm optional web search):** Only the selected text excerpts needed to answer your question are sent to the provider you chose (Gemini, Groq, OpenRouter, OpenAI, or DeepSeek) under that provider's terms. Bottega never sends data silently to a provider you did not choose.
- **Clear Your Session:** Click **Clear All Uploaded Documents** in the left sidebar at any time to wipe your current session's documents and saved notes.

**2. How Answer & Number Checking Works**
- **Source Matching:** Bottega searches your loaded files first and stops honestly when the required information is missing.
- **Number Checking:** Cited numbers, units, signs, and exact decimal calculations are checked against your documents; unconfirmed figures are held back instead of being presented as fact.
- **Optional External Reference Gate:** External web or reference sources are never used without your explicit opt-in and confirmation.
"""
    )
