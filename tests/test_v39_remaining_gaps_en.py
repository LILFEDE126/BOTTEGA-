#!/usr/bin/env python3
"""v39 English QA suite closing remaining post-v38 gaps:
- Ring 4 REST endpoint parity (api_bottega.py with offline FastAPI stub)
- Ring 4 Streamlit UI helpers, session isolation, NameError & gate checks (app.py)
"""

import ast
import importlib
import pathlib
import sys
from types import ModuleType, SimpleNamespace

import pytest

import api_bottega
import config
import logging_bottega
import risolutore_artigiano
import store_pgvector


def test_api_bottega_endpoints_http_and_handlers_parity_and_fail_closed(monkeypatch):
    assert api_bottega.app is None

    class FakeHTTPException(Exception):
        def __init__(self, status_code: int, detail: str):
            super().__init__(detail)
            self.status_code = status_code
            self.detail = detail

    def fake_header(default=None, alias=None):
        return default

    class FakeFastAPI:
        def __init__(self, title: str = "", version: str = ""):
            self.title = title
            self.version = version
            self.routes = {}

        def get(self, path: str):
            def decorator(fn):
                self.routes[("GET", path)] = fn
                return fn
            return decorator

        def post(self, path: str):
            def decorator(fn):
                self.routes[("POST", path)] = fn
                return fn
            return decorator

    fake_fastapi_mod = ModuleType("fastapi")
    fake_fastapi_mod.FastAPI = FakeFastAPI
    fake_fastapi_mod.Header = fake_header
    fake_fastapi_mod.HTTPException = FakeHTTPException

    try:
        monkeypatch.setitem(sys.modules, "fastapi", fake_fastapi_mod)
        importlib.reload(api_bottega)

        assert api_bottega.app is not None
        assert ("GET", "/health") in api_bottega.app.routes
        assert ("POST", "/ingest") in api_bottega.app.routes
        assert ("POST", "/solve") in api_bottega.app.routes

        assert api_bottega.endpoint_health() == api_bottega.esegui_health()

        monkeypatch.delenv("BOTTEGA_API_KEY", raising=False)
        monkeypatch.setattr(config, "BOTTEGA_API_KEY", "")
        req_ing = api_bottega.RichiestaIngest(
            dominio="tecnico",
            titolo="ValveSpec",
            testo="Valve V-500 maximum pressure is 16,5 bar.",
            tenant_id="t_rest_a",
            session_id="s_rest_a",
        )

        for bad_key in (None, "", "   ", "wrong"):
            with pytest.raises(FakeHTTPException) as exc_401:
                api_bottega.endpoint_ingest(req_ing, x_api_key=bad_key)
            assert exc_401.value.status_code == 401

        monkeypatch.setenv("BOTTEGA_API_KEY", "v39-rest-secret-key")
        risolutore_artigiano.svuota_tutte_strutture_sessione("s_rest_a")
        risolutore_artigiano.svuota_tutte_strutture_sessione("s_rest_b")

        out_endpoint_ing = api_bottega.endpoint_ingest(req_ing, x_api_key="v39-rest-secret-key")
        assert out_endpoint_ing["status"] == "ok"
        assert out_endpoint_ing["frammenti_inseriti"] == 1
        assert out_endpoint_ing["tenant_id"] == "t_rest_a"
        assert out_endpoint_ing["session_id"] == "s_rest_a"

        req_whitespace = api_bottega.RichiestaSolve(
            problema="   ",
            dominio="tecnico",
            tenant_id="t_rest_a",
            session_id="s_rest_a",
        )
        with pytest.raises(FakeHTTPException) as exc_422:
            api_bottega.endpoint_solve(req_whitespace, x_api_key="v39-rest-secret-key")
        assert exc_422.value.status_code == 422

        req_solve_b = api_bottega.RichiestaSolve(
            problema="What is the maximum pressure of Valve V-500?",
            dominio="tecnico",
            tenant_id="t_rest_b",
            session_id="s_rest_b",
        )
        out_b = api_bottega.endpoint_solve(req_solve_b, x_api_key="v39-rest-secret-key")
        assert out_b["semaforo"] == "ROJO"

        def boom_with_token(**_kw):
            raise OSError("DB socket failed with Bearer super_secret_999 and AIzaSyKeyLeak123456")

        monkeypatch.setattr(risolutore_artigiano, "risolvi_da_artigiano", boom_with_token)
        with pytest.raises(FakeHTTPException) as exc_500:
            api_bottega.endpoint_solve(req_solve_b, x_api_key="v39-rest-secret-key")
        assert exc_500.value.status_code == 500
        assert "super_secret_999" not in exc_500.value.detail
        assert "AIzaSyKeyLeak123456" not in exc_500.value.detail
        assert "[REDACTED]" in exc_500.value.detail
    finally:
        risolutore_artigiano.svuota_tutte_strutture_sessione("s_rest_a")
        risolutore_artigiano.svuota_tutte_strutture_sessione("s_rest_b")
        sys.modules.pop("fastapi", None)
        importlib.reload(api_bottega)
        assert api_bottega.app is None


def test_app_ui_helpers_traceability_and_two_stage_web_gate():
    root = pathlib.Path(config.__file__).resolve().parent
    src = (root / "app.py").read_text(encoding="utf-8")
    tree = ast.parse(src)

    all_names = [n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)]
    defined_targets = {
        n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
    }
    assert "file_sel" not in (set(all_names) - defined_targets), (
        "Undefined NameError symbol 'file_sel' detected in app.py"
    )

    for call_node in [n for n in ast.walk(tree) if isinstance(n, ast.Call)]:
        if isinstance(call_node.func, ast.Attribute) and call_node.func.attr in (
            "incasella_e_salva",
            "recupera_con_semaforo",
            "risolvi_da_artigiano",
        ):
            kw_names = {kw.arg for kw in call_node.keywords if kw.arg}
            assert "session_id" in kw_names, (
                f"Missing session_id keyword in {call_node.func.attr} at app.py:{call_node.lineno}"
            )
        if (
            isinstance(call_node.func, ast.Attribute)
            and isinstance(call_node.func.value, ast.Name)
            and call_node.func.value.id == "st"
            and call_node.func.attr == "error"
        ):
            arg_dump = ast.unparse(call_node.args[0]) if call_node.args else ""
            assert "redigi_segreti_testo" in arg_dump, (
                f"Unredacted st.error call at app.py:{call_node.lineno}"
            )

    helper_names = {
        "_ottieni_session_id_ui",
        "_allinea_moduli_in_memoria",
        "_stream_testo_parole",
        "_conta_frammenti_ram_sicuro",
        "_salva_testo_incollato_in_archivio",
    }
    helper_nodes = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in helper_names
    ]
    helper_mod = ast.Module(body=helper_nodes, type_ignores=[])
    ast.fix_missing_locations(helper_mod)

    warnings_seen = []
    errors_seen = []
    toasts_seen = []
    fake_st = SimpleNamespace(
        session_state={"bottega_session_id": "default", "_versione_moduli_the": "v39"},
        warning=lambda m: warnings_seen.append(m),
        error=lambda m: errors_seen.append(m),
        toast=lambda m: toasts_seen.append(m),
    )

    import hashlib
    import psycopg2
    import uuid

    ns = {
        "st": fake_st,
        "uuid": uuid,
        "Path": pathlib.Path,
        "hashlib": hashlib,
        "psycopg2": psycopg2,
        "importlib": importlib,
        "_VERSIONE_MODULI_THE": "v39",
        "config": config,
        "logging_bottega": logging_bottega,
        "anatomia_ast": __import__("anatomia_ast"),
        "geometria_semaforo": __import__("geometria_semaforo"),
        "grounding_numerico": __import__("grounding_numerico"),
        "ispezione_moduli": __import__("ispezione_moduli"),
        "presidio_concorrenza": __import__("presidio_concorrenza"),
        "store_pgvector": store_pgvector,
        "client_ollama": __import__("client_ollama"),
        "seed_bottega": __import__("seed_bottega"),
        "cascata_strutturata": __import__("cascata_strutturata"),
        "risolutore_artigiano": risolutore_artigiano,
    }
    exec(compile(helper_mod, filename="app_helpers", mode="exec"), ns)

    sid_generated = ns["_ottieni_session_id_ui"]()
    assert sid_generated.startswith("sess_")
    assert sid_generated != "default"
    assert list(ns["_stream_testo_parole"]("block\ntext")) == ["block\ntext"]

    store_pgvector.svuota_sessione_ram("default")
    store_pgvector.svuota_sessione_ram(sid_generated)

    assert ns["_salva_testo_incollato_in_archivio"]("", "body", "tecnico", 10, 10, 100000) is False
    assert ns["_salva_testo_incollato_in_archivio"]("Title", "   ", "tecnico", 10, 10, 100000) is False

    saved_ok = ns["_salva_testo_incollato_in_archivio"](
        "MobilePasteNote",
        "Turbine T-77 nominal speed is 3000 rpm and pressure is 15,5 bar.",
        "tecnico",
        10,
        10,
        100000,
    )
    assert saved_ok is True
    assert ns["_conta_frammenti_ram_sicuro"]() == 1
    assert ns["_conta_frammenti_ram_sicuro"]("MobilePasteNote.txt") == 1
    assert store_pgvector.conta_frammenti_archivio_ram(session_id="default") == 0

    store_pgvector.svuota_sessione_ram(sid_generated)
    assert ns["_conta_frammenti_ram_sicuro"]() == 0
    ns["_allinea_moduli_in_memoria"]()
    assert ns["_conta_frammenti_ram_sicuro"]() == 1
    assert store_pgvector.conta_frammenti_archivio_ram(session_id="default") == 0

    risolutore_artigiano.svuota_tutte_strutture_sessione(sid_generated)
