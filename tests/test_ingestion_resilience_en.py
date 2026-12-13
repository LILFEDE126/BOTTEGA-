"""Offline ingestion resilience, OCR branch safety, PG fallback and OpenRouter search tests.

Covers dirty tabular ingestion (irregular pipes, tabs, multi-space alignment, UTF-8 BOM,
NBSP, mixed EUR/€ symbols, 2-line split headers), all branches of
_estrai_testo_ocr_da_pdf_scansionato, PostgreSQL OperationalError fallback to
session-isolated RAM, and seed_bottega._cerca_tramite_openrouter_online.
"""

import io
import json
import logging
import urllib.error
import urllib.request
import psycopg2
import pytest
import requests

import grounding_numerico
import logging_bottega
import risolutore_artigiano
import seed_bottega
import store_pgvector


def test_dirty_tables_bom_tabs_irregular_pipes_and_split_headers_ground_cleanly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies dirty industrial tables with UTF-8 BOM, NBSP, tab/pipe/multi-space
    columns, mixed €/EUR currencies, and 2-line split headers index into isolated RAM,
    retrieve VERDE, and pass Strato D Decimal Write-Barrier (Node NERO)."""
    monkeypatch.setattr(store_pgvector, "_POSTGRES_OFFLINE", True)
    monkeypatch.setattr(
        store_pgvector,
        "calcola_embedding",
        lambda testi: [store_pgvector._embedding_lessicale_locale(t) for t in testi],
    )
    sid = "sess_dirty_table_v39"
    store_pgvector.svuota_sessione_ram(sid)

    dirty_table_text = (
        "\ufeffCodice_SKU | Pressione Nominale\n"
        "(bar) | Coppia Serraggio (Nm) | Costo Unitario\n\n"
        "|VLV-904||45,50\u00a0bar|||128,00 Nm||€1.250,00|\n"
        "PMP-310\t18,75 bar\t64,50 Nm\tEUR 890,50\n"
        "FLT-772     12,00 bar     35,00 Nm     420,00€\n"
    )
    raw_bytes = dirty_table_text.encode("utf-8")

    try:
        blocks = store_pgvector.estrai_blocchi_documento(
            "Listino_Valvole_Sporco.csv", raw_bytes, session_id=sid
        )
        assert len(blocks) >= 1
        joined_blocks = "\n".join(txt for _, txt in blocks)
        assert "\ufeff" not in joined_blocks
        assert "\u00a0" not in joined_blocks
        assert joined_blocks.lstrip().startswith("Codice_SKU")
        assert "VLV-904" in joined_blocks
        assert "PMP-310" in joined_blocks
        assert "FLT-772" in joined_blocks
        assert "1.250,00" in joined_blocks
        assert "890,50" in joined_blocks

        inserted = store_pgvector.incasella_e_salva(
            "tecnico", "Listino_Valvole_Sporco.csv", blocks, session_id=sid
        )
        assert inserted >= 1

        rag = store_pgvector.recupera_con_semaforo(
            "Qual e la pressione nominale e il costo unitario della valvola VLV-904?",
            dominio="tecnico",
            top_k=5,
            session_id=sid,
        )
        assert rag["semaforo"] == "VERDE"
        ctx = "\n".join(f["testo"] for f in rag["frammenti"])

        candidate_ok = (
            "Per il codice VLV-904 la pressione nominale e 45,50 bar, "
            "la coppia e 128,00 Nm e il costo unitario e 1.250,00 EUR."
        )
        colore_ok, orfane_ok = grounding_numerico.classifica_nodo_tricolore(candidate_ok, ctx)
        assert colore_ok == "NERO", f"Unexpected orphan figures on dirty table: {orfane_ok}"
        assert orfane_ok == []

        candidate_hallucinated = (
            "Per il codice VLV-904 la pressione nominale e 49,50 bar e il costo e 1.299,00 EUR."
        )
        colore_bad, orfane_bad = grounding_numerico.classifica_nodo_tricolore(
            candidate_hallucinated, ctx
        )
        assert colore_bad == "GRIGIO"
        assert len(orfane_bad) >= 1
    finally:
        risolutore_artigiano.svuota_tutte_strutture_sessione(sid)


def test_scanned_pdf_ocr_all_branches_mocked_offline_and_header_key_redaction(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Exercises every branch of _estrai_testo_ocr_da_pdf_scansionato offline:
    >20 MB payload rejection, missing API key, HTTP 429/500/Timeout/malformed JSON
    with redacted logs and x-goog-api-key header (never ?key= in URL), valid mocked
    OCR page parsing, and strict network ban when consenti_ocr_cloud=False."""
    monkeypatch.setattr(store_pgvector, "PDFIUM_DISPONIBILE", False)
    monkeypatch.setattr(logging_bottega.log, "propagate", True)

    def _forbid_urlopen(*args, **kwargs):
        raise AssertionError("urllib.request.urlopen must not be called in forbidden branch!")

    monkeypatch.setattr(urllib.request, "urlopen", _forbid_urlopen)

    oversized_bytes = b"%PDF-1.4\n" + (b"0" * (20 * 1024 * 1024 + 16))
    assert store_pgvector._estrai_testo_ocr_da_pdf_scansionato(oversized_bytes) == []
    assert store_pgvector._estrai_testo_ocr_da_pdf_scansionato(b"") == []

    monkeypatch.setattr(store_pgvector, "risolvi_chiave_api", lambda provider="gemini": "")
    assert store_pgvector._estrai_testo_ocr_da_pdf_scansionato(b"%PDF-1.4 minimal") == []

    monkeypatch.setattr(
        store_pgvector,
        "risolvi_chiave_api",
        lambda provider="gemini": "AIzaSyMockedOfflineKey1234567890abcdef",
    )

    minimal_scanned_pdf = (
        b"%PDF-1.4\n1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
        b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n"
        b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>endobj\n"
        b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n"
        b"0000000058 00000 n \n0000000115 00000 n \n"
        b"trailer<< /Size 4 /Root 1 0 R >>\nstartxref\n180\n%%EOF"
    )
    sid_scan = "sess_ocr_ban_v39"
    store_pgvector.svuota_sessione_ram(sid_scan)
    blocks_no_consent = store_pgvector.estrai_blocchi_documento(
        "Scan_No_Consent.pdf",
        minimal_scanned_pdf,
        consenti_ocr_cloud=False,
        session_id=sid_scan,
    )
    assert blocks_no_consent == [("Page 1", "PDF_SCANSIONATO_SENZA_TESTO")]
    store_pgvector.svuota_sessione_ram(sid_scan)

    seen_requests = []
    failure_sequence = [
        urllib.error.HTTPError(
            url="https://generativelanguage.googleapis.com/v1beta/models/gemini:generateContent?key=AIzaSyLeakedInError1234567890abcd",
            code=429,
            msg="Too Many Requests",
            hdrs=None,
            fp=None,
        ),
        urllib.error.HTTPError(
            url="https://generativelanguage.googleapis.com/v1beta/models/gemini:generateContent",
            code=500,
            msg="Internal Server Error",
            hdrs=None,
            fp=None,
        ),
        TimeoutError("OCR socket timed out with Bearer sk-proj-LeakedToken1234567890abcdef"),
        "MALFORMED_JSON",
    ]
    call_idx = {"n": 0}

    class _FakeResp:
        def __init__(self, raw_payload: bytes) -> None:
            self._raw = raw_payload

        def read(self) -> bytes:
            return self._raw

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    def _failing_urlopen(req: urllib.request.Request, timeout: float = 45.0):
        seen_requests.append(req)
        idx = call_idx["n"]
        call_idx["n"] += 1
        item = failure_sequence[idx % len(failure_sequence)]
        if item == "MALFORMED_JSON":
            return _FakeResp(b"{corrupted json payload")
        raise item

    monkeypatch.setattr(urllib.request, "urlopen", _failing_urlopen)
    with caplog.at_level(logging.WARNING, logger="bottega"):
        res_fail = store_pgvector._estrai_testo_ocr_da_pdf_scansionato(minimal_scanned_pdf)
    assert res_fail == []
    assert len(seen_requests) >= 4
    for req_obj in seen_requests:
        assert "?key=" not in req_obj.full_url
        assert "AIzaSy" not in req_obj.full_url
        assert (
            req_obj.get_header("X-goog-api-key")
            == "AIzaSyMockedOfflineKey1234567890abcdef"
        )

    ocr_logs = [rec.getMessage() for rec in caplog.records if getattr(rec, "code", "") == "OCR_HTTP_001"]
    assert len(ocr_logs) >= 1
    combined_logs = "\n".join(ocr_logs)
    assert "AIzaSyLeakedInError1234567890abcd" not in combined_logs
    assert "sk-proj-LeakedToken1234567890abcdef" not in combined_logs

    valid_ocr_json = json.dumps(
        {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": "internal chain", "thought": True},
                            {
                                "text": (
                                    "### [Page 1]\nVerbale Collaudo Pressione 32,50 bar\n"
                                    "### [Page 2]\nCoppia flangia certificata 110 Nm"
                                )
                            },
                        ]
                    }
                }
            ]
        }
    ).encode("utf-8")
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda req, timeout=45.0: _FakeResp(valid_ocr_json)
    )
    pages_ok = store_pgvector._estrai_testo_ocr_da_pdf_scansionato(minimal_scanned_pdf)
    assert len(pages_ok) == 2
    assert pages_ok[0][0] == 1 and "32,50 bar" in pages_ok[0][1]
    assert pages_ok[1][0] == 2 and "110 Nm" in pages_ok[1][1]


def test_postgres_operational_error_falls_back_cleanly_to_session_isolated_ram(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies that when PostgreSQL raises psycopg2.OperationalError during incasella_e_salva
    and recupera_con_semaforo, persistence degrades seamlessly to session-isolated RAM
    without cross-session leakage or uncaught exceptions."""
    monkeypatch.setattr(store_pgvector, "_POSTGRES_OFFLINE", False)
    monkeypatch.setattr(
        store_pgvector,
        "calcola_embedding",
        lambda testi: [store_pgvector._embedding_lessicale_locale(t) for t in testi],
    )

    def _broken_pg_connect(**kwargs):
        raise psycopg2.OperationalError("simulated PostgreSQL connection refusal on 5432")

    monkeypatch.setattr(psycopg2, "connect", _broken_pg_connect)

    sid_a = "sess_pg_fallback_a"
    sid_b = "sess_pg_fallback_b"
    store_pgvector.svuota_sessione_ram(sid_a)
    store_pgvector.svuota_sessione_ram(sid_b)

    try:
        with pytest.raises(psycopg2.OperationalError):
            store_pgvector.inizializza_schema()

        n_a = store_pgvector.incasella_e_salva(
            "tecnico",
            "Fallback_Spec_A.txt",
            [("Section 1", "Compressor CMP-808 discharge pressure is 14,20 bar.")],
            tenant_id="tenant_a",
            session_id=sid_a,
        )
        assert n_a == 1

        rag_a = store_pgvector.recupera_con_semaforo(
            "What is the discharge pressure of compressor CMP-808?",
            dominio="tecnico",
            tenant_id="tenant_a",
            session_id=sid_a,
        )
        assert rag_a["semaforo"] == "VERDE"
        assert "14,20 bar" in rag_a["frammenti"][0]["testo"]

        rag_b = store_pgvector.recupera_con_semaforo(
            "What is the discharge pressure of compressor CMP-808?",
            dominio="tecnico",
            tenant_id="tenant_b",
            session_id=sid_b,
        )
        assert rag_b["semaforo"] == "ROJO"
        assert rag_b["frammenti"] == []
    finally:
        store_pgvector.svuota_sessione_ram(sid_a)
        store_pgvector.svuota_sessione_ram(sid_b)


def test_seed_bottega_openrouter_online_all_branches_offline(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Covers all branches of seed_bottega._cerca_tramite_openrouter_online offline:
    blank API key (0 network calls), timeout, HTTP 500 with secret redaction, and
    valid mocked response routed via cerca_nel_prontuario_esterno."""

    monkeypatch.setattr(logging_bottega.log, "propagate", True)

    def _forbid_post(*args, **kwargs):
        raise AssertionError("requests.post must not be called when OpenRouter key is blank!")

    monkeypatch.setattr(requests, "post", _forbid_post)
    assert seed_bottega._cerca_tramite_openrouter_online(" hydraulic threshold ", "") is None
    assert seed_bottega._cerca_tramite_openrouter_online(" hydraulic threshold ", "   ") is None

    def _timeout_post(*args, **kwargs):
        raise requests.exceptions.Timeout(
            "OpenRouter timeout with Authorization: Bearer sk-or-v1-Secret998877665544332211"
        )

    monkeypatch.setattr(requests, "post", _timeout_post)
    with caplog.at_level(logging.WARNING, logger="bottega"):
        assert (
            seed_bottega._cerca_tramite_openrouter_online("normativa UNI 10200", "sk-or-test")
            is None
        )

    class _FakeHttpResp:
        def __init__(self, status_code: int, payload: dict) -> None:
            self.status_code = status_code
            self._payload = payload

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise requests.exceptions.HTTPError(
                    f"HTTP {self.status_code} error ?key=AIzaSyHiddenToken1234567890abcdef"
                )

        def json(self) -> dict:
            return self._payload

    monkeypatch.setattr(
        requests,
        "post",
        lambda *a, **kw: _FakeHttpResp(500, {}),
    )
    with caplog.at_level(logging.WARNING, logger="bottega"):
        assert (
            seed_bottega._cerca_tramite_openrouter_online("normativa UNI 10200", "sk-or-test")
            is None
        )

    seed_logs = "\n".join(
        rec.getMessage() for rec in caplog.records if getattr(rec, "code", "") == "SEED_WEB_002"
    )
    assert "sk-or-v1-Secret998877665544332211" not in seed_logs
    assert "AIzaSyHiddenToken1234567890abcdef" not in seed_logs

    captured_calls = []

    def _ok_post(url, headers=None, json=None, timeout=None):
        captured_calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return _FakeHttpResp(
            200,
            {
                "choices": [
                    {
                        "message": {
                            "content": "  Verified technical standard threshold: 27,50 bar nominal.  "
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(requests, "post", _ok_post)
    direct_hit = seed_bottega._cerca_tramite_openrouter_online(
        "threshold XYZ-991", "sk-or-dummy-offline"
    )
    assert direct_hit is not None
    assert direct_hit[0] == "Web Search AI (OpenRouter Online): threshold XYZ-991"
    assert direct_hit[1] == "Verified technical standard threshold: 27,50 bar nominal."
    assert captured_calls[0]["headers"]["Authorization"] == "Bearer sk-or-dummy-offline"

    cascaded = seed_bottega.cerca_nel_prontuario_esterno(
        "threshold XYZ-991 unknown external topic",
        provider="openrouter",
        api_key="sk-or-dummy-offline",
    )
    assert len(cascaded) == 1
    assert cascaded[0][0].startswith("Web Search AI (OpenRouter Online):")
    assert "27,50 bar" in cascaded[0][1]


def test_pdfium_png_crop_encoder_and_tabular_audit_extractor_branches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercises pure PNG crop encoding, installment gap grouping, and session-isolated
    tabular audit extraction cache without external network calls."""
    assert store_pgvector._estrai_numeri_rata_presenti("") == set()
    sample_schedule = "| 1 | 150,00 | 120,00 | 30,00 |\n| 2 | 150,00 | 121,00 | 29,00 |\n| 15 | 150,00 | 135,00 | 15,00 |"
    assert store_pgvector._estrai_numeri_rata_presenti(sample_schedule) == {1, 2, 15}
    assert store_pgvector._raggruppa_intervalli_mancanti([]) == []
    assert store_pgvector._raggruppa_intervalli_mancanti([3, 4, 5, 10, 11]) == [(3, 5), (10, 11)]

    class _FakeBitmap:
        width = 4
        height = 2
        stride = 12
        n_channels = 3
        buffer = bytes([10, 20, 30] * 8)

    png_full = store_pgvector._codifica_bitmap_pdfium_in_png(_FakeBitmap())
    png_crop = store_pgvector._codifica_bitmap_ritaglio_in_png(_FakeBitmap(), 0.0, 0.5)
    assert png_full.startswith(b"\x89PNG\r\n\x1a\n")
    assert png_crop.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(png_crop) <= len(png_full)

    class _EmptyBitmap:
        width = 0
        height = 0
        stride = 0
        n_channels = 3
        buffer = b""

    assert store_pgvector._codifica_bitmap_pdfium_in_png(_EmptyBitmap()) == b""

    assert store_pgvector.estrai_pagine_complete_per_audit_tabellare(b"") == []
    oversized = b"%PDF" + (b"x" * (20 * 1024 * 1024 + 8))
    assert store_pgvector.estrai_pagine_complete_per_audit_tabellare(oversized) == []

    class _FakeTextPage:
        def get_text_bounded(self) -> str:
            return "Numero rate: 12\n| 1 | 100,00 |\nTAEG: 5,20%"

    class _FakePage:
        def get_textpage(self):
            return _FakeTextPage()

        def render(self, scale: float = 2.0):
            return _FakeBitmap()

    class _FakePdfDoc:
        def __init__(self, raw: bytes) -> None:
            self._pages = [_FakePage()]

        def __len__(self) -> int:
            return 1

        def __getitem__(self, idx: int):
            return self._pages[idx]

        def close(self) -> None:
            return None

    class _FakePdfiumModule:
        PdfDocument = _FakePdfDoc

    monkeypatch.setattr(store_pgvector, "PDFIUM_DISPONIBILE", True)
    monkeypatch.setattr(store_pgvector, "pdfium", _FakePdfiumModule)
    monkeypatch.setattr(
        store_pgvector,
        "risolvi_chiave_api",
        lambda provider="gemini": "AIzaSyMockTabKey1234567890abcdef",
    )
    monkeypatch.setattr(
        store_pgvector,
        "_invia_parti_multimodali_gemini_ocr",
        lambda parti, chiavi, modelli: "| 1 | 100,00 |\n| 2 | 100,00 |\nTAN_DICHIARATO: 4,90%",
    )

    sid_tab = "sess_tabular_audit_v39"
    store_pgvector.svuota_sessione_ram(sid_tab)
    try:
        pages_vis = store_pgvector.estrai_pagine_complete_per_audit_tabellare(
            b"%PDF-1.4 fake schedule",
            consenti_ocr_cloud=True,
            session_id=sid_tab,
        )
        assert len(pages_vis) == 1
        assert "TAN_DICHIARATO: 4,90%" in pages_vis[0][1]
        cached_hit = store_pgvector.estrai_pagine_complete_per_audit_tabellare(
            b"%PDF-1.4 fake schedule",
            consenti_ocr_cloud=False,
            session_id=sid_tab,
        )
        assert cached_hit == pages_vis
    finally:
        store_pgvector.svuota_sessione_ram(sid_tab)

