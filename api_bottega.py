#!/usr/bin/env python3
"""Layer 4 (THE): Thin headless REST API entrypoint (FastAPI optional) with strict Pydantic
input validation (extra='forbid'), constant-time X-API-Key auth and zero business logic."""

import hmac
import os
from typing import Any, Callable, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

import config
import logging_bottega
import risolutore_artigiano
import store_pgvector


MAX_LUNGHEZZA_PROBLEMA_API: int = 8000
MAX_LUNGHEZZA_TESTO_INGEST_API: int = 200000
MAX_LUNGHEZZA_TITOLO_API: int = 240
MAX_IPOTESI_ESCLUSE_API: int = 30


def _valida_identificatore_sicuro_api(valore: str, nome_campo: str) -> str:
    """Rejects whitespace-only strings and ASCII control characters in API identifiers and metadata."""
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in valore):
        raise ValueError(f"Field '{nome_campo}' contains forbidden control characters.")
    pulito = valore.strip()
    if not pulito:
        raise ValueError(f"Field '{nome_campo}' cannot be blank or whitespace-only.")
    return pulito


def _valida_payload_senza_controllo_binario(valore: str, nome_campo: str, consenti_solo_spazi: bool = False) -> str:
    """Rejects NUL bytes and binary control characters while allowing standard newlines and tabs."""
    if any((ord(ch) < 32 and ch not in ("\n", "\r", "\t")) or ord(ch) == 127 for ch in valore):
        raise ValueError(f"Field '{nome_campo}' contains forbidden binary control characters.")
    if not consenti_solo_spazi and not valore.strip():
        raise ValueError(f"Field '{nome_campo}' cannot be blank or whitespace-only.")
    return valore


class RichiestaIngest(BaseModel):
    """Validated input contract for indexing a document or text block into an isolated session/tenant."""

    model_config = ConfigDict(extra="forbid")

    dominio: str = Field(default="generale", min_length=1, max_length=64)
    titolo: str = Field(..., min_length=1, max_length=MAX_LUNGHEZZA_TITOLO_API)
    sezione: str = Field(default="Sezione 1", min_length=1, max_length=120)
    testo: str = Field(..., min_length=1, max_length=MAX_LUNGHEZZA_TESTO_INGEST_API)
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    session_id: str = Field(default="default", min_length=1, max_length=128)

    @field_validator("dominio", "titolo", "sezione", "tenant_id", "session_id")
    @classmethod
    def _controlla_campi_identificativi(cls, valore: str, info) -> str:
        return _valida_identificatore_sicuro_api(valore, str(info.field_name))

    @field_validator("testo")
    @classmethod
    def _controlla_testo_ingest(cls, valore: str) -> str:
        return _valida_payload_senza_controllo_binario(valore, "testo", consenti_solo_spazi=False)


class RichiestaSolve(BaseModel):
    """Validated input contract for deterministic RAG + Write-Barrier resolution."""

    model_config = ConfigDict(extra="forbid")

    problema: str = Field(..., min_length=1, max_length=MAX_LUNGHEZZA_PROBLEMA_API)
    dominio: str = Field(default="generale", min_length=1, max_length=64)
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    session_id: str = Field(default="default", min_length=1, max_length=128)
    ipotesi_gia_escluse: List[str] = Field(default_factory=list, max_length=MAX_IPOTESI_ESCLUSE_API)
    max_caratteri_turno: int = Field(default=4000, ge=200, le=20000)

    @field_validator("dominio", "tenant_id", "session_id")
    @classmethod
    def _controlla_identificativi_solve(cls, valore: str, info) -> str:
        return _valida_identificatore_sicuro_api(valore, str(info.field_name))

    @field_validator("problema")
    @classmethod
    def _controlla_problema_solve(cls, valore: str) -> str:
        return _valida_payload_senza_controllo_binario(valore, "problema", consenti_solo_spazi=True)


def verifica_api_key(chiave_header: Optional[str]) -> None:
    """Verifies X-API-Key against BOTTEGA_API_KEY in constant time (hmac.compare_digest), failing closed."""
    chiave_attesa = (os.getenv("BOTTEGA_API_KEY") or config.BOTTEGA_API_KEY or "").strip()
    if not chiave_attesa:
        raise PermissionError(
            "BOTTEGA_API_KEY is not configured: headless API requests are denied (fail-closed)."
        )
    chiave_ricevuta = (chiave_header or "").strip()
    if not chiave_ricevuta or not hmac.compare_digest(chiave_ricevuta, chiave_attesa):
        raise PermissionError("Missing or invalid X-API-Key header.")


def esegui_health() -> Dict[str, Any]:
    """Pure GET /health handler returning service status and storage mode."""
    return {
        "status": "ok",
        "engine": "bottega-leonardesca-v38",
        "postgres_locale_attivo": store_pgvector.e_postgres_locale_attivo(),
    }


def esegui_ingest(
    richiesta: RichiestaIngest,
    api_key_header: Optional[str] = None,
) -> Dict[str, Any]:
    """Thin POST /ingest handler: authenticates, validates and delegates indexing to Ring 2."""
    verifica_api_key(api_key_header)
    try:
        n_inseriti = store_pgvector.incasella_e_salva(
            dominio=richiesta.dominio,
            titolo=richiesta.titolo,
            blocchi=[(richiesta.sezione, richiesta.testo)],
            tenant_id=richiesta.tenant_id,
            session_id=richiesta.session_id,
        )
    except (PermissionError, ValueError):
        raise
    except Exception as err_ingest:
        msg_pulito = logging_bottega.redigi_segreti_testo(str(err_ingest))
        raise RuntimeError(f"Internal error during ingest: {msg_pulito}") from None
    return {
        "status": "ok",
        "frammenti_inseriti": n_inseriti,
        "dominio": richiesta.dominio,
        "tenant_id": richiesta.tenant_id,
        "session_id": richiesta.session_id,
    }


def esegui_solve(
    richiesta: RichiestaSolve,
    api_key_header: Optional[str] = None,
    llm_fn: Optional[Callable] = None,
) -> Dict[str, Any]:
    """Thin POST /solve handler: authenticates, validates and delegates resolution to Ring 3."""
    verifica_api_key(api_key_header)
    kwargs_solve: Dict[str, Any] = {
        "problema": richiesta.problema,
        "dominio": richiesta.dominio,
        "ipotesi_gia_escluse": richiesta.ipotesi_gia_escluse,
        "max_caratteri_turno": richiesta.max_caratteri_turno,
        "session_id": richiesta.session_id,
        "tenant_id": richiesta.tenant_id,
    }
    if llm_fn is not None:
        kwargs_solve["llm_fn"] = llm_fn
    try:
        return risolutore_artigiano.risolvi_da_artigiano(**kwargs_solve)
    except (PermissionError, ValueError):
        raise
    except Exception as err_solve:
        msg_pulito = logging_bottega.redigi_segreti_testo(str(err_solve))
        raise RuntimeError(f"Internal error during solve: {msg_pulito}") from None


try:
    from fastapi import FastAPI, Header, HTTPException

    app = FastAPI(title="Bottega Leonardesca Headless API", version="38.0")

    @app.get("/health")
    def endpoint_health() -> Dict[str, Any]:
        """Exposes service health and active persistence backend."""
        return esegui_health()

    @app.post("/ingest")
    def endpoint_ingest(
        richiesta: RichiestaIngest,
        x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    ) -> Dict[str, Any]:
        """Exposes tenant/session-isolated document indexing."""
        try:
            return esegui_ingest(richiesta, api_key_header=x_api_key)
        except PermissionError as err_auth:
            raise HTTPException(status_code=401, detail=str(err_auth)) from err_auth
        except ValueError as err_val:
            raise HTTPException(
                status_code=422,
                detail=logging_bottega.redigi_segreti_testo(str(err_val)),
            ) from None
        except RuntimeError as err_int:
            raise HTTPException(
                status_code=500,
                detail=logging_bottega.redigi_segreti_testo(str(err_int)),
            ) from None

    @app.post("/solve")
    def endpoint_solve(
        richiesta: RichiestaSolve,
        x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    ) -> Dict[str, Any]:
        """Exposes tenant/session-isolated RAG + Write-Barrier resolution."""
        try:
            return esegui_solve(richiesta, api_key_header=x_api_key)
        except PermissionError as err_auth:
            raise HTTPException(status_code=401, detail=str(err_auth)) from err_auth
        except ValueError as err_val:
            raise HTTPException(
                status_code=422,
                detail=logging_bottega.redigi_segreti_testo(str(err_val)),
            ) from None
        except RuntimeError as err_int:
            raise HTTPException(
                status_code=500,
                detail=logging_bottega.redigi_segreti_testo(str(err_int)),
            ) from None
except ImportError:
    app = None
