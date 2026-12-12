#!/usr/bin/env python3
"""Ring 2 (THE I/O & Connectors) English QA suite: store_pgvector and client_ollama."""

from concurrent.futures import ThreadPoolExecutor
import io
import time
from types import SimpleNamespace

from pydantic import BaseModel
import pytest
import requests

import client_ollama
import risolutore_artigiano
import store_pgvector


class _DummySchema(BaseModel):
    answer: str


def _forbid_network(*_args, **_kwargs):
    raise AssertionError("Network call forbidden in offline Ring 2 test")


def test_store_forbids_network_and_cloud_ocr_on_local_and_scanned_pdfs(monkeypatch):
    monkeypatch.setattr(requests, "post", _forbid_network)
    monkeypatch.setattr(requests, "get", _forbid_network)

    empty_blocks = store_pgvector.estrai_blocchi_documento("empty.pdf", b"", consenti_ocr_cloud=False)
    assert empty_blocks == []

    corrupt_blocks = store_pgvector.estrai_blocchi_documento(
        "corrupt.pdf", b"%PDF-1.4\ncorrupted binary payload", consenti_ocr_cloud=False
    )
    assert isinstance(corrupt_blocks, list)

    class _FakeEmptyPage:
        def extract_text(self):
            return "   "

    class _FakeEmptyReader:
        def __init__(self, *_a, **_kw):
            self.pages = [_FakeEmptyPage()]

    monkeypatch.setattr(store_pgvector, "PdfReader", _FakeEmptyReader)
    scanned_blocks = store_pgvector.estrai_blocchi_documento(
        "scanned_invoice.pdf", b"%PDF-1.4 fake scanned", consenti_ocr_cloud=False
    )
    joined = " ".join(txt for _, txt in scanned_blocks)
    assert "PDF_SCANSIONATO_SENZA_TESTO" in joined


def test_store_multithreaded_ram_isolation_all_5_stores_and_ttl():
    sid_a = "ring2_mt_alpha"
    sid_b = "ring2_mt_beta"
    risolutore_artigiano.svuota_tutte_strutture_sessione(sid_a)
    risolutore_artigiano.svuota_tutte_strutture_sessione(sid_b)

    def writer_worker(idx: int) -> None:
        if idx % 2 == 0:
            store_pgvector.incasella_e_salva(
                "tecnico",
                f"AlphaDoc_{idx}",
                [("Sec", f"Alpha secret specification pressure {100 + idx} bar")],
                session_id=sid_a,
            )
            store_pgvector.ottieni_cache_blocchi_ram(sid_a)[f"ka_{idx}"] = [("s", "alpha")]
            store_pgvector.ottieni_cache_audit_ram(sid_a)[f"aa_{idx}"] = "audit_alpha"
            risolutore_artigiano._ottieni_vault_sessione(sid_a)[f"sources/a_{idx}.md"] = "alpha_vault"
            risolutore_artigiano._ottieni_continua_sessione(sid_a)[f"ca_{idx}"] = ["p1"]
        else:
            store_pgvector.incasella_e_salva(
                "tecnico",
                f"BetaDoc_{idx}",
                [("Sec", f"Beta confidential torque {500 + idx} Nm")],
                session_id=sid_b,
            )
            store_pgvector.ottieni_cache_blocchi_ram(sid_b)[f"kb_{idx}"] = [("s", "beta")]
            store_pgvector.ottieni_cache_audit_ram(sid_b)[f"ab_{idx}"] = "audit_beta"
            risolutore_artigiano._ottieni_vault_sessione(sid_b)[f"sources/b_{idx}.md"] = "beta_vault"
            risolutore_artigiano._ottieni_continua_sessione(sid_b)[f"cb_{idx}"] = ["p2"]

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(writer_worker, range(16)))

    assert store_pgvector.conta_frammenti_archivio_ram(session_id=sid_a) == 8
    assert store_pgvector.conta_frammenti_archivio_ram(session_id=sid_b) == 8
    assert store_pgvector.conta_frammenti_archivio_ram(titolo="AlphaDoc_0", session_id=sid_a) == 1
    assert store_pgvector.conta_frammenti_archivio_ram(titolo="BetaDoc_1", session_id=sid_a) == 0

    risolutore_artigiano.svuota_tutte_strutture_sessione(sid_b)
    assert store_pgvector.conta_frammenti_archivio_ram(session_id=sid_b) == 0
    assert len(store_pgvector.ottieni_cache_blocchi_ram(sid_b)) == 0
    assert len(store_pgvector.ottieni_cache_audit_ram(sid_b)) == 0
    assert len(risolutore_artigiano._ottieni_vault_sessione(sid_b)) == 0
    assert len(risolutore_artigiano._ottieni_continua_sessione(sid_b)) == 0

    assert store_pgvector.conta_frammenti_archivio_ram(session_id=sid_a) == 8
    assert len(store_pgvector.ottieni_cache_blocchi_ram(sid_a)) == 8
    assert len(store_pgvector.ottieni_cache_audit_ram(sid_a)) == 8
    assert len(risolutore_artigiano._ottieni_vault_sessione(sid_a)) == 8
    assert len(risolutore_artigiano._ottieni_continua_sessione(sid_a)) == 8

    removed = store_pgvector.pulisci_sessioni_scadute_ram(ttl_secondi=0)
    assert removed >= 1
    assert store_pgvector.conta_frammenti_archivio_ram(session_id=sid_a) == 0


def test_store_uncovered_helpers_markdown_ocr_parse_and_png():
    md = store_pgvector._formatta_pagina_in_markdown(3, "Header Title\nLine one\nLine two")
    assert md.startswith("### [Page 3] Header Title")
    assert "Line one" in md
    assert store_pgvector._formatta_pagina_in_markdown(1, "   \n  ") == ""

    parsed = store_pgvector._parse_testo_ocr_in_pagine("### [Page 1] Alpha\nBody 1\n### [Page 2] Beta\nBody 2")
    assert len(parsed) == 2
    assert parsed[0][0] == 1 and "Alpha" in parsed[0][1]
    assert parsed[1][0] == 2 and "Beta" in parsed[1][1]
    assert store_pgvector._parse_testo_ocr_in_pagine("") == []

    rate_nums = store_pgvector._estrai_numeri_rata_presenti("Rata 1 | 120,00 | 100,00\nRata 2 | 120,00 | 101,00")
    assert rate_nums == {1, 2}
    assert store_pgvector._estrai_numeri_rata_presenti("") == set()

    class _FakeBitmap:
        def __init__(self):
            self.width = 2
            self.height = 2
            self.stride = 6
            self.buffer = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 0])

        def get_width(self):
            return self.width

        def get_height(self):
            return self.height

        def get_stride(self):
            return self.stride

        def get_buffer(self):
            return memoryview(self.buffer)

    png_bytes = store_pgvector._codifica_bitmap_pdfium_in_png(_FakeBitmap())
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")


def test_store_postgres_sqli_parameterization_and_base_exception_close(monkeypatch):
    executed = []
    closed_flag = {"closed": False}

    class _FakeCursor:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def execute(self, sql, params=None):
            executed.append((str(sql), params))

        def fetchone(self):
            return None

        def fetchall(self):
            return []

    class _FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def cursor(self):
            return _FakeCursor()

        def close(self):
            closed_flag["closed"] = True

    monkeypatch.setattr(store_pgvector.psycopg2, "connect", lambda **_kw: _FakeConn())
    monkeypatch.setattr(store_pgvector, "register_vector", lambda _c: None)
    monkeypatch.setattr(store_pgvector, "_POSTGRES_OFFLINE", False)

    with pytest.raises(GeneratorExit):
        with store_pgvector.connessione_db(registra_vettore=True):
            raise GeneratorExit("abort")
    assert closed_flag["closed"] is True

    sqli_tenant = "'; DROP TABLE memoria_bottega; --"
    store_pgvector.recupera_con_semaforo("pressure limit", "tecnico", tenant_id=sqli_tenant)
    for sql, params in executed:
        assert "DROP TABLE" not in sql
        if params is not None and "WHERE tenant_id = %s" in sql:
            assert sqli_tenant in params


def test_store_retrieval_edge_cases_and_zero_match_rojo():
    sid = "ring2_edge_cases"
    store_pgvector.svuota_sessione_ram(sid)
    store_pgvector.incasella_e_salva(
        "tecnico",
        "valve_spec.txt",
        [("Sec 1", "Valve P-10 maximum pressure is 12,5 bar. Error E04 indicates low voltage.")],
        session_id=sid,
    )

    for bad_query in ("", "   ", "!!! ??? ...", "\x00\x00", "🔥💧 مرحبا", "x" * 50000):
        res = store_pgvector.recupera_con_semaforo(bad_query, "tecnico", session_id=sid)
        assert res["semaforo"] == "ROJO"

    res_p10 = store_pgvector.recupera_con_semaforo("What is the pressure of P-10?", "tecnico", session_id=sid)
    assert res_p10["semaforo"] in ("VERDE", "AMBAR")
    assert any("12,5" in f["testo"] for f in res_p10["frammenti"])

    res_miss = store_pgvector.recupera_con_semaforo("quarterly revenue forecast 2029", "tecnico", session_id=sid)
    assert res_miss["semaforo"] == "ROJO"
    store_pgvector.svuota_sessione_ram(sid)


def test_client_ollama_no_silent_rerouting_and_http_error_matrix(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    called_urls = []

    def timeout_ollama(url, **_kw):
        called_urls.append(url)
        if "googleapis.com" in url:
            raise AssertionError("Silent rerouting to Google Cloud is forbidden!")
        raise requests.exceptions.Timeout("local ollama timed out")

    monkeypatch.setattr(requests, "post", timeout_ollama)
    with pytest.raises(RuntimeError):
        client_ollama.chiama_ollama_json("sys", "usr", _DummySchema, max_passi_variante=2, provider="ollama")
    assert all("googleapis.com" not in u for u in called_urls)

    calls_401 = {"n": 0}

    def post_401(url, **_kw):
        calls_401["n"] += 1
        resp = requests.Response()
        resp.status_code = 401
        raise requests.exceptions.HTTPError("401 Unauthorized", response=resp)

    monkeypatch.setattr(requests, "post", post_401)
    with pytest.raises(RuntimeError):
        client_ollama.chiama_ollama_json(
            "sys", "usr", _DummySchema, max_passi_variante=3, provider="groq", api_key="dummy-groq-key"
        )
    assert calls_401["n"] == 1

    calls_500 = {"n": 0}

    def post_500_then_ok(url, headers=None, **_kw):
        calls_500["n"] += 1
        if calls_500["n"] == 1:
            resp = requests.Response()
            resp.status_code = 500
            raise requests.exceptions.HTTPError("500 Internal Server Error", response=resp)
        if calls_500["n"] == 2:
            return SimpleNamespace(
                raise_for_status=lambda: None,
                json=lambda: {"choices": [{"message": {"content": '{"bad_key": 123}'}}]},
            )
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"choices": [{"message": {"content": '```json\n{"answer": "ok_recovered"}\n```'}}]},
        )

    monkeypatch.setattr(requests, "post", post_500_then_ok)
    res_rec = client_ollama.chiama_ollama_json(
        "sys",
        "usr",
        _DummySchema,
        max_passi_variante=3,
        provider="openai_compat",
        base_url="http://127.0.0.1:8000/v1/",
        api_key="local-key",
    )
    assert res_rec.answer == "ok_recovered"
    assert calls_500["n"] == 3

    seen_headers = {}
    seen_urls = []

    def post_gemini_header_check(url, headers=None, **_kw):
        seen_urls.append(url)
        if headers:
            seen_headers.update(headers)
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"candidates": [{"content": {"parts": [{"text": '{"answer": "gem_ok"}'}]}}]},
        )

    monkeypatch.setattr(requests, "post", post_gemini_header_check)
    raw_gem = client_ollama._invia_richiesta_gemini_nativa(
        "test-gem-key-header", "gemini-2.5-flash", "sys", "usr", 10
    )
    assert "gem_ok" in raw_gem
    assert all("?key=" not in u for u in seen_urls)
    assert seen_headers.get("x-goog-api-key") == "test-gem-key-header"

    assert client_ollama.rileva_lingua_testo("What is the maximum pressure?") == "en"
    assert client_ollama.rileva_lingua_testo("Cual es la presion maxima?") == "es"
    assert "pressione" in client_ollama.traduci_query_per_ricerca("maximum pressure").lower()
