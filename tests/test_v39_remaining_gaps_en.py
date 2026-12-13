#!/usr/bin/env python3
"""v39 English QA suite closing remaining post-v38 gaps:
- Ring 4 REST endpoint parity (api_bottega.py with offline FastAPI stub)
- Ring 4 Streamlit UI helpers, session isolation, NameError & gate checks (app.py)
"""

import ast
from concurrent.futures import ThreadPoolExecutor
import importlib
import pathlib
import sys
from types import ModuleType, SimpleNamespace

from pydantic import ValidationError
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


def test_relational_barrier_revision_conflict_and_torque_units_nm():
    import grounding_numerico

    ctx_revs = (
        "Revisione 2022 (superata): coppia di serraggio flangia F10 pari a 45 Nm.\n"
        "Revisione 2025 (vigente): sostituisce rev. 2022; nuova coppia di serraggio flangia F10 pari a 52 Nm."
    )
    q_rev = "Qual e la coppia di serraggio vigente nella revisione 2025 per la flangia F10?"
    full_ctx = f"{q_rev}\n{ctx_revs}"

    col_clean, err_clean = grounding_numerico.classifica_nodo_tricolore(
        "Nella revisione 2025 vigente la coppia di serraggio della flangia F10 e' 52 Nm.",
        full_ctx,
        domanda=q_rev,
    )
    assert col_clean == "NERO"
    assert err_clean == []

    col_invented, err_invented = grounding_numerico.classifica_nodo_tricolore(
        "Nella revisione 2025 la coppia della flangia F10 e' 58 Nm.",
        full_ctx,
        domanda=q_rev,
    )
    assert col_invented == "GRIGIO"
    assert "58" in err_invented

    col_swapped, err_swapped = grounding_numerico.classifica_nodo_tricolore(
        "Nella revisione 2025 la coppia della flangia F10 e' 45 Nm.",
        full_ctx,
        domanda=q_rev,
    )
    assert col_swapped == "GRIGIO"
    assert "45" in err_swapped

    col_unit_mismatch, err_unit_mismatch = grounding_numerico.classifica_nodo_tricolore(
        "Nella revisione 2025 la coppia della flangia F10 e' 52 bar.",
        full_ctx,
        domanda=q_rev,
    )
    assert col_unit_mismatch == "GRIGIO"
    assert err_unit_mismatch != []

    col_sign_flip, err_sign_flip = grounding_numerico.classifica_nodo_tricolore(
        "Scostamento coppia -12,50%.",
        "Scostamento coppia +12,50%.",
    )
    assert col_sign_flip == "GRIGIO"
    assert err_sign_flip != []


def test_scanned_pdf_and_ocr_guard_without_silent_exfiltration(monkeypatch):
    import urllib.request
    import grounding_numerico
    import requests

    def forbid_network(*_a, **_kw):
        raise AssertionError("Network call forbidden in scanned PDF / OCR privacy test")

    monkeypatch.setattr(requests, "post", forbid_network)
    monkeypatch.setattr(requests, "get", forbid_network)
    monkeypatch.setattr(urllib.request, "urlopen", forbid_network)
    for key_var in ("LLM_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(key_var, raising=False)
    monkeypatch.setattr(config, "LLM_API_KEY", "")

    class FakeBlankPage:
        def extract_text(self):
            return "  "

    class FakeBlankReader:
        def __init__(self, *_a, **_kw):
            self.pages = [FakeBlankPage()]

    monkeypatch.setattr(store_pgvector, "PdfReader", FakeBlankReader)
    monkeypatch.setattr(store_pgvector, "PDFIUM_DISPONIBILE", False)

    sid_ocr = "v39_ocr_privacy"
    store_pgvector.svuota_sessione_ram(sid_ocr)

    blocks_no_optin = store_pgvector.estrai_blocchi_documento(
        "scanned_contract.pdf",
        b"%PDF-1.4 simulated scan without text",
        consenti_ocr_cloud=False,
        session_id=sid_ocr,
    )
    assert any("PDF_SCANSIONATO_SENZA_TESTO" in txt for _, txt in blocks_no_optin)

    assert store_pgvector._estrai_testo_ocr_da_pdf_scansionato(b"%PDF-1.4 simulated scan") == []
    pages_optin_no_key = store_pgvector.estrai_pagine_complete_per_audit_tabellare(
        b"%PDF-1.4 simulated scan audit",
        consenti_ocr_cloud=True,
        session_id=sid_ocr,
    )
    assert isinstance(pages_optin_no_key, list)

    dirty_table = (
        "|  Codice  ||   Qta   |  Prezzo_Unit   |\n"
        "|  KX-12   ||    3    |   14,50 €      |\n"
        "|  KX-99   ||    2    |   80,00 EUR    |"
    )

    def forbid_external_cloud_allow_loopback_offline(url, *_a, **_kw):
        url_str = str(url)
        if not url_str.startswith(("http://127.0.0.1", "http://localhost")):
            raise AssertionError(f"External network call forbidden: {url_str}")
        raise requests.exceptions.ConnectionError("Local Ollama offline in CI")

    monkeypatch.setattr(requests, "post", forbid_external_cloud_allow_loopback_offline)
    store_pgvector.incasella_e_salva(
        "tecnico", "dirty_listino.txt", [("Tabella", dirty_table)], session_id=sid_ocr
    )
    rag_dirty = store_pgvector.recupera_con_semaforo(
        "Quanto costa il lotto di 3 pezzi KX-12 a 14,50 EUR?",
        "tecnico",
        session_id=sid_ocr,
    )
    assert rag_dirty["semaforo"] in ("VERDE", "AMBAR")
    ctx_dirty = "\n".join(f["testo"] for f in rag_dirty["frammenti"])
    col_ok, err_ok = grounding_numerico.classifica_nodo_tricolore(
        "Il totale per 3 pezzi KX-12 a 14,50 EUR ciascuno e' 43,50 EUR.",
        ctx_dirty,
    )
    assert col_ok == "NERO"
    assert err_ok == []

    store_pgvector.svuota_sessione_ram(sid_ocr)


def test_si_unit_regex_word_boundaries_and_sku_anti_false_green(monkeypatch):
    import grounding_numerico

    assert grounding_numerico._estrai_coppie_valore_unita("variabile 10 nm_test e 10 bar_max e 12 mpa2") == set()

    col_pos, err_pos = grounding_numerico.classifica_nodo_tricolore(
        "Pressione 12 MPa, depressione 250 kPa, regime 3000 rpm, coppia 45 N·m.",
        "Specifica: pressione 12 MPa, depressione 250 kPa, regime 3000 rpm, coppia 45 Nm.",
    )
    assert col_pos == "NERO"
    assert err_pos == []

    col_inv_si, err_inv_si = grounding_numerico.classifica_nodo_tricolore(
        "Pressione 19 MPa e regime 4500 rpm.",
        "Specifica: pressione 12 MPa e regime 3000 rpm.",
    )
    assert col_inv_si == "GRIGIO"
    assert "19" in err_inv_si and "4500" in err_inv_si

    assert store_pgvector._estrai_codici_sku_tecnici("utf-8 v39 http2 a4 h24 mp4 b2b q3") == set()
    assert store_pgvector._estrai_codici_sku_tecnici("kx-12 p-10 f10 t900") == {"kx-12", "p-10", "f10", "t900"}

    off_topic_q = "Qual e il fatturato previsionale 2029 con utf-8 v39 http2 a4 h24?"
    it_doc = "Manuale parser: il modulo legge file utf-8 tramite protocollo http2 versione v39 fogli a4 h24."
    assert store_pgvector.ha_termine_tematico(off_topic_q, off_topic_q.lower(), it_doc) is False

    sid_sku = "v39_sku_guard"
    store_pgvector.svuota_sessione_ram(sid_sku)
    store_pgvector.incasella_e_salva("tecnico", "parser_doc.txt", [("Sez 1", it_doc)], session_id=sid_sku)
    rag_off = store_pgvector.recupera_con_semaforo(off_topic_q, "tecnico", session_id=sid_sku)
    assert rag_off["semaforo"] == "ROJO"
    store_pgvector.svuota_sessione_ram(sid_sku)

    monkeypatch.setenv("BOTTEGA_API_KEY", "v39-valid-key")
    bad_req = api_bottega.RichiestaSolve(problema="   ", dominio="tecnico")
    with pytest.raises(PermissionError):
        api_bottega.esegui_solve(bad_req, api_key_header="wrong-key")


def test_api_bottega_rejects_whitespace_only_and_control_char_identifiers_and_oversized_payloads():
    for invalid_id in ("   ", "\t\n", "tenant\x00evil", "sess\r\ninject", "dom\x1fbad", "id\x7fdel"):
        with pytest.raises(ValidationError):
            api_bottega.RichiestaIngest(
                dominio="tecnico",
                titolo="ValidTitle",
                testo="Valid technical body 10 bar.",
                tenant_id=invalid_id,
                session_id="sess_ok",
            )
        with pytest.raises(ValidationError):
            api_bottega.RichiestaIngest(
                dominio="tecnico",
                titolo="ValidTitle",
                testo="Valid technical body 10 bar.",
                tenant_id="tenant_ok",
                session_id=invalid_id,
            )
        with pytest.raises(ValidationError):
            api_bottega.RichiestaSolve(
                problema="What is the pressure?",
                dominio="tecnico",
                tenant_id=invalid_id,
                session_id="sess_ok",
            )
        with pytest.raises(ValidationError):
            api_bottega.RichiestaSolve(
                problema="What is the pressure?",
                dominio="tecnico",
                tenant_id="tenant_ok",
                session_id=invalid_id,
            )

    for blank_meta in ("   ", "\t", "Title\x00Null"):
        with pytest.raises(ValidationError):
            api_bottega.RichiestaIngest(
                dominio="tecnico",
                titolo=blank_meta,
                testo="Valid body",
            )
        with pytest.raises(ValidationError):
            api_bottega.RichiestaIngest(
                dominio=blank_meta,
                titolo="ValidTitle",
                testo="Valid body",
            )

    with pytest.raises(ValidationError):
        api_bottega.RichiestaIngest(
            dominio="tecnico",
            titolo="ValidTitle",
            testo="Payload with NUL\x00byte inside body",
        )
    with pytest.raises(ValidationError):
        api_bottega.RichiestaIngest(
            dominio="tecnico",
            titolo="ValidTitle",
            testo="x" * (api_bottega.MAX_LUNGHEZZA_TESTO_INGEST_API + 1),
        )
    with pytest.raises(ValidationError):
        api_bottega.RichiestaSolve(
            problema="q" * (api_bottega.MAX_LUNGHEZZA_PROBLEMA_API + 1),
        )


def test_api_bottega_multitenant_concurrent_ingest_and_solve_zero_leak(monkeypatch):
    monkeypatch.setenv("BOTTEGA_API_KEY", "v39-concurrent-secret")
    monkeypatch.setattr(store_pgvector, "_POSTGRES_OFFLINE", True)
    monkeypatch.setattr(
        store_pgvector,
        "calcola_embedding",
        lambda testi: [store_pgvector._embedding_lessicale_locale(t) for t in testi],
    )
    store_pgvector.svuota_sessione_ram("default")

    sessions_created = []

    def _deterministic_worker_llm(_sys_p: str, user_p: str, schema_cls):
        if schema_cls is risolutore_artigiano.PianoRicercaArtigiano:
            return risolutore_artigiano.PianoRicercaArtigiano(
                fatti_accertati_nel_problema=["No cross-tenant fragment visible."],
                dato_esatto_mancante="Missing tenant datum",
                query_chirurgica_esterna="tenant isolated datasheet",
                ispezione_preliminare_sul_campo="Check local tenant archive.",
            )
        if "ALPHA-710" in user_p:
            val_txt = "88,50 bar"
            sku_txt = "ALPHA-710"
        else:
            val_txt = "19,25 bar"
            sku_txt = "BETA-420"
        return risolutore_artigiano.SoluzioneArtigiano(
            principio_guida_unico=f"Isolated spec for {sku_txt}",
            elementi_scartati_per_non_fare_mucchio=[],
            precondizione_wp_richiesta="Authenticated tenant context",
            invariante_violato="None",
            ipotesi_causale_unica=f"Nominal rating {val_txt}",
            azione_correttiva_singola=f"Maintain {val_txt}",
            esperimento_di_verifica_pratica=f"Verify {val_txt} on {sku_txt}",
            risposta_finale_discorsiva=f"Verified pressure for {sku_txt} is {val_txt}.",
        )

    def _worker_task(worker_idx: int) -> dict:
        is_alpha = (worker_idx % 2) == 0
        tenant = "tenant_alpha" if is_alpha else "tenant_beta"
        sid = f"conc_v39_{tenant}_{worker_idx}"
        own_sku = "ALPHA-710" if is_alpha else "BETA-420"
        other_sku = "BETA-420" if is_alpha else "ALPHA-710"
        own_val = "88,50 bar" if is_alpha else "19,25 bar"
        other_val = "19,25 bar" if is_alpha else "88,50 bar"

        ing = api_bottega.esegui_ingest(
            api_bottega.RichiestaIngest(
                dominio="tecnico",
                titolo=f"{own_sku}_Doc_{worker_idx}.txt",
                testo=f"Datasheet {own_sku}: certified maximum operating pressure is {own_val}.",
                tenant_id=tenant,
                session_id=sid,
            ),
            api_key_header="v39-concurrent-secret",
        )
        own_solve = api_bottega.esegui_solve(
            api_bottega.RichiestaSolve(
                problema=f"What is the certified maximum operating pressure for {own_sku}?",
                dominio="tecnico",
                tenant_id=tenant,
                session_id=sid,
            ),
            api_key_header="v39-concurrent-secret",
            llm_fn=_deterministic_worker_llm,
        )
        cross_solve = api_bottega.esegui_solve(
            api_bottega.RichiestaSolve(
                problema=f"What is the certified maximum operating pressure for {other_sku}?",
                dominio="tecnico",
                tenant_id=tenant,
                session_id=sid,
            ),
            api_key_header="v39-concurrent-secret",
            llm_fn=_deterministic_worker_llm,
        )
        return {
            "sid": sid,
            "ing": ing,
            "own_solve": own_solve,
            "cross_solve": cross_solve,
            "own_val": own_val,
            "other_val": other_val,
        }

    try:
        with ThreadPoolExecutor(max_workers=10) as pool:
            outcomes = list(pool.map(_worker_task, range(16)))

        assert len(outcomes) == 16
        for item in outcomes:
            sessions_created.append(item["sid"])
            assert item["ing"]["status"] == "ok"
            assert item["ing"]["frammenti_inseriti"] == 1
            assert item["own_solve"]["semaforo"] == "VERDE"
            assert item["own_solve"]["colore_nodo_ewd496a"] == "NERO"
            assert item["own_val"] in item["own_solve"]["risposta_discorsiva"]
            assert item["other_val"] not in item["own_solve"]["risposta_discorsiva"]
            assert item["cross_solve"]["semaforo"] == "ROJO"
        assert store_pgvector.conta_frammenti_archivio_ram(session_id="default") == 0
    finally:
        for sid_clean in sessions_created:
            risolutore_artigiano.svuota_tutte_strutture_sessione(sid_clean)



