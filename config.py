#!/usr/bin/env python3
"""Layer 0 (THE): Validated environment configuration, Free Cloud providers and 5 acyclic rings (0..4)."""

import os
import sys
from types import MappingProxyType
from typing import Optional
from dotenv import load_dotenv

load_dotenv()

MODELLI_FALLBACK_GEMINI = (
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
    "gemini-flash-latest",
)

MODELLI_NATIVI_GEMINI_LIVE = (
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
    "gemini-3-flash-preview",
)

_VARIABILI_CHIAVE_PER_PROVIDER = MappingProxyType({
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY", "LLM_API_KEY"),
    "groq": ("GROQ_API_KEY",),
    "openrouter": ("OPENROUTER_API_KEY",),
    "deepseek": ("DEEPSEEK_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
})


def _leggi_secret_streamlit(nome_chiave: str) -> str:
    """Safely reads a key from st.secrets when running inside Streamlit Cloud without importing streamlit at Layer 0."""
    mod_st = sys.modules.get("streamlit")
    if mod_st is None:
        return ""
    try:
        secrets_obj = getattr(mod_st, "secrets", None)
        if secrets_obj is not None and nome_chiave in secrets_obj:
            valore = secrets_obj[nome_chiave]
            return str(valore).strip() if valore is not None else ""
    except (KeyError, AttributeError, TypeError, ValueError, RuntimeError, OSError):
        return ""
    return ""


def _normalizza_chiave_api(valore: Optional[str]) -> str:
    """Normalizes an API key string without any hardcoded default credentials."""
    if not valore or not valore.strip():
        return ""
    return valore.strip()


BOTTEGA_ENV = (os.getenv("BOTTEGA_ENV") or "dev").strip().lower()
LLM_PROVIDER = (
    os.getenv("LLM_PROVIDER")
    or _leggi_secret_streamlit("LLM_PROVIDER")
    or "gemini"
).strip().lower()
LLM_BASE_URL = (os.getenv("LLM_BASE_URL") or "").strip().rstrip("/")
LLM_MODEL = (os.getenv("LLM_MODEL") or "").strip()
BOTTEGA_API_KEY = (os.getenv("BOTTEGA_API_KEY") or "").strip()
LLM_API_KEY = (
    _normalizza_chiave_api(os.getenv("LLM_API_KEY"))
    or _normalizza_chiave_api(os.getenv("GEMINI_API_KEY"))
    or _normalizza_chiave_api(os.getenv("GOOGLE_API_KEY"))
    or _normalizza_chiave_api(_leggi_secret_streamlit("LLM_API_KEY"))
    or _normalizza_chiave_api(_leggi_secret_streamlit("GEMINI_API_KEY"))
).strip()


def risolvi_chiave_api(api_key: Optional[str] = None, provider: Optional[str] = None) -> str:
    """Resolves the active Cloud LLM API key strictly from caller input, environment or st.secrets without hardcoded defaults."""
    if api_key is not None and api_key.strip():
        return _normalizza_chiave_api(api_key)

    prov = (provider or "gemini").strip().lower()
    if prov in _VARIABILI_CHIAVE_PER_PROVIDER and prov != "gemini":
        for nome_var in _VARIABILI_CHIAVE_PER_PROVIDER[prov]:
            da_secret = _normalizza_chiave_api(_leggi_secret_streamlit(nome_var))
            if da_secret:
                return da_secret
            da_env = _normalizza_chiave_api(os.getenv(nome_var))
            if da_env:
                return da_env
        llm_env_generica = _normalizza_chiave_api(
            os.getenv("LLM_API_KEY") or _leggi_secret_streamlit("LLM_API_KEY") or ""
        )
        if llm_env_generica and not llm_env_generica.startswith(("AQ.", "AIza")):
            return llm_env_generica
        return ""

    for nome_var in ("LLM_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        da_secret = _normalizza_chiave_api(_leggi_secret_streamlit(nome_var))
        if da_secret:
            return da_secret
        da_env = _normalizza_chiave_api(os.getenv(nome_var))
        if da_env:
            return da_env
    return _normalizza_chiave_api(LLM_API_KEY)


def ha_chiave_dedicata_provider(provider: str, api_key: Optional[str] = None) -> bool:
    """Returns True if the selected provider has a valid dedicated API key configured."""
    prov = (provider or "gemini").strip().lower()
    if prov == "ollama":
        return False
    return bool(risolvi_chiave_api(api_key=api_key, provider=prov))


def get_db_config() -> dict:
    """Returns database connection parameters. Forbids default or missing passwords when BOTTEGA_ENV='prod'."""
    password = os.getenv("DB_PASSWORD")
    if BOTTEGA_ENV == "prod" and (not password or password == "bottega2026"):
        raise RuntimeError(
            "Sicurezza (BOTTEGA_ENV=prod): impostare una DB_PASSWORD robusta nel file .env."
        )
    return {
        "host": os.getenv("DB_HOST") or "127.0.0.1",
        "port": int(os.getenv("DB_PORT") or "5432"),
        "dbname": os.getenv("DB_NAME") or "bottega",
        "user": os.getenv("DB_USER") or "postgres",
        "password": password or "bottega2026",
    }


OLLAMA_BASE_URL = (os.getenv("OLLAMA_BASE_URL") or "http://127.0.0.1:11434").rstrip("/")
OLLAMA_CHAT_URL = f"{OLLAMA_BASE_URL}/api/chat"
OLLAMA_EMBED_URL = f"{OLLAMA_BASE_URL}/api/embed"

OLLAMA_LLM_MODEL = os.getenv("OLLAMA_LLM_MODEL") or "qwen2.5-coder:7b"
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL") or "nomic-embed-text"
EMBED_DIM = int(os.getenv("EMBED_DIM") or "768")

PROVIDER_CLOUD_CONFIG = MappingProxyType({
    "gemini": MappingProxyType({
        "chat_url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "default_model": "gemini-2.5-flash",
    }),
    "groq": MappingProxyType({
        "chat_url": "https://api.groq.com/openai/v1/chat/completions",
        "default_model": "llama-3.3-70b-versatile",
    }),
    "openrouter": MappingProxyType({
        "chat_url": "https://openrouter.ai/api/v1/chat/completions",
        "default_model": "openrouter/free",
    }),
    "deepseek": MappingProxyType({
        "chat_url": "https://api.deepseek.com/chat/completions",
        "default_model": "deepseek-chat",
    }),
    "openai": MappingProxyType({
        "chat_url": "https://api.openai.com/v1/chat/completions",
        "default_model": "gpt-4o-mini",
    }),
})


def get_llm_endpoint_config(
    provider: Optional[str] = None,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
) -> dict:
    """Returns endpoint URL, model name and API key for local Ollama, OpenAI-compatible servers
    (vLLM, llama-server, Ollama /v1) or Cloud API providers. Never silently reroutes providers."""
    prov = (provider or LLM_PROVIDER or "gemini").strip().lower()
    if prov == "ollama":
        return {
            "provider": "ollama",
            "chat_url": OLLAMA_CHAT_URL,
            "model": model or OLLAMA_LLM_MODEL,
            "api_key": "",
        }
    if prov in ("openai_compat", "openai-compat", "custom"):
        base_eff = (base_url or os.getenv("LLM_BASE_URL") or LLM_BASE_URL or "").strip().rstrip("/")
        if not base_eff:
            raise RuntimeError(
                "LLM_BASE_URL obbligatorio per il provider 'openai_compat' (es. http://127.0.0.1:8000/v1)."
            )
        chat_url_eff = (
            base_eff if base_eff.endswith("/chat/completions") else f"{base_eff}/chat/completions"
        )
        chiave_eff = (
            api_key.strip()
            if (api_key is not None and api_key.strip())
            else (os.getenv("LLM_API_KEY") or "").strip()
        )
        modello_eff = (model or os.getenv("LLM_MODEL") or LLM_MODEL or OLLAMA_LLM_MODEL).strip()
        return {
            "provider": "openai_compat",
            "chat_url": chat_url_eff,
            "model": modello_eff,
            "api_key": chiave_eff,
        }
    if prov not in PROVIDER_CLOUD_CONFIG:
        raise ValueError(f"Provider LLM non supportato: '{prov}'.")

    chiave_specifica = (
        api_key.strip()
        if (api_key is not None and api_key.strip())
        else risolvi_chiave_api(api_key=None, provider=prov)
    )

    info = PROVIDER_CLOUD_CONFIG[prov]
    if not chiave_specifica:
        raise RuntimeError(
            f"Chiave API mancante per il provider '{prov}'. Imposta la variabile d'ambiente dedicata o inseriscila nella UI."
        )
    modello_effettivo = (model or "").strip()
    if prov == "gemini":
        if not modello_effettivo or not modello_effettivo.lower().startswith("gemini-"):
            modello_effettivo = info["default_model"]
    elif not modello_effettivo:
        modello_effettivo = info["default_model"]
    return {
        "provider": prov,
        "chat_url": info["chat_url"],
        "model": modello_effettivo,
        "api_key": chiave_specifica,
    }


TAU_DOMINIO = float(os.getenv("TAU_DOMINIO") or "0.30")
TAU_BASSO = float(os.getenv("TAU_BASSO") or "0.45")
TAU_ALTO = float(os.getenv("TAU_ALTO") or "0.60")
RRF_K = int(os.getenv("RRF_K") or "60")

if not (0.0 <= TAU_DOMINIO <= TAU_BASSO <= TAU_ALTO <= 1.0):
    raise ValueError(
        f"Invariante soglie violato: richiesto 0 <= TAU_DOMINIO ({TAU_DOMINIO}) "
        f"<= TAU_BASSO ({TAU_BASSO}) <= TAU_ALTO ({TAU_ALTO}) <= 1."
    )
if RRF_K < 1:
    raise ValueError(f"RRF_K deve essere >= 1, ricevuto: {RRF_K}")

PESO_VETTORIALE = 1.0
PESO_FTS_LINGUA = 1.0
PESO_FTS_SIMPLE = 1.3

CAPITALE_SLOT_CONCORRENTI = int(os.getenv("CAPITALE_SLOT_CONCORRENTI") or "8")
MAX_PASSI_VARIANTE_T = int(os.getenv("MAX_PASSI_VARIANTE_T") or "3")
MAX_DOCUMENTI_PER_RICHIESTA = int(os.getenv("MAX_DOCUMENTI_PER_RICHIESTA") or "30")
MAX_MB_PER_RICHIESTA = int(os.getenv("MAX_MB_PER_RICHIESTA") or "200")
MAX_BYTES_PER_RICHIESTA = MAX_MB_PER_RICHIESTA * 1024 * 1024

MAX_CARATTERI_PARAGRAFO_PDF = 3500
MAX_CARATTERI_TURNO_DEFAULT = 3200
MAX_CARATTERI_PAGINA_DEFAULT = 2400
MAX_CARATTERI_TITOLO_RICERCA = 80
MAX_CARATTERI_SNIPPET_WEB = 70
MAX_CARATTERI_ESTRATTO_WIKI = 1800
MAX_CARATTERI_SINTESI_FALLBACK = 280
LIMITE_ITERAZIONI_D = 10000
LIMITE_ITERAZIONI_DIJKSTRA = LIMITE_ITERAZIONI_D
SOGLIA_S_MAX_RICERCA_EST_SUCCESSO = 0.95
SOGLIA_S_MAX_FALLIMENTO_NORMATIVO = 0.18
TIMEOUT_HTTP_BREVE = 10
TIMEOUT_HTTP_MEDIO = 20
TIMEOUT_HTTP_LUNGO = 120
TIMEOUT_OLLAMA_SECONDS = int(os.getenv("TIMEOUT_OLLAMA_SECONDS") or "180")
TIMEOUT_OLLAMA_FALLBACK_SECONDS = int(os.getenv("TIMEOUT_OLLAMA_FALLBACK_SECONDS") or "120")

_FONTI_PRIMARIE_DOMINI_DEFAULT = (
    "eur-lex.europa.eu",
    "normattiva.it",
    "gazzettaufficiale.it",
    "fondazioneoic.eu",
    "agenziaentrate.gov.it",
    "mise.gov.it",
    "mimit.gov.it",
    "iso.org",
)
_env_fonti_primarie = (os.getenv("BOTTEGA_FONTI_PRIMARIE_DOMINI") or "").strip()
FONTI_PRIMARIE_DOMINI = frozenset(
    d.strip().lower()
    for d in (_env_fonti_primarie.split(",") if _env_fonti_primarie else _FONTI_PRIMARIE_DOMINI_DEFAULT)
    if d.strip()
)

GERARCHIA_LIVELLI_THE = MappingProxyType({
    "config": 0,
    "logging_bottega": 0,
    "anatomia_ast": 0,
    "geometria_semaforo": 1,
    "grounding_numerico": 1,
    "ispezione_moduli": 1,
    "presidio_concorrenza": 1,
    "store_pgvector": 2,
    "client_ollama": 2,
    "seed_bottega": 3,
    "cascata_strutturata": 3,
    "risolutore_artigiano": 3,
    "app": 4,
    "api_bottega": 4,
})


def opzioni_ollama_deterministiche(num_predict: int = 1024) -> dict:
    """Returns a fresh dictionary with deterministic sampling parameters (temperature=0.0, seed=42)."""
    return {
        "temperature": 0.0,
        "seed": 42,
        "num_predict": num_predict,
    }
