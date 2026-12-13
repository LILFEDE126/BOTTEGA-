"""Offline Streamlit AppTest runtime suite for Layer 4 (app.py).

Executes app.py through streamlit.testing.v1.AppTest with external network and
PostgreSQL disabled, verifying clean startup without secrets.toml, multi-session
RAM/Wiki isolation, Tab 2 Wiki rendering, error secret redaction, per-number
traceability tables, and the two-stage external source confirmation gate.
"""

import ast
from pathlib import Path
import sys
import threading
from typing import Any, Dict, List
import psycopg2
import pytest
import requests
from streamlit.testing.v1 import AppTest

import client_ollama
import risolutore_artigiano
import seed_bottega
import store_pgvector

APP_PATH = Path(__file__).resolve().parent.parent / "app.py"


def _isolate_offline_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    """Blocks external network calls, propagates active sys.gettrace() to AppTest worker threads,
    and forces ephemeral Web RAM mode."""
    active_trace = sys.gettrace()
    if active_trace is not None:
        monkeypatch.setattr(threading, "_trace_hook", active_trace, raising=False)

    def _forbid_http(*args, **kwargs):
        raise AssertionError("External HTTP requests are strictly forbidden in offline AppTest.")

    def _offline_pg(*args, **kwargs):
        raise psycopg2.OperationalError("PostgreSQL disabled in offline AppTest")

    monkeypatch.setattr(requests, "get", _forbid_http)
    monkeypatch.setattr(requests, "post", _forbid_http)
    monkeypatch.setattr(psycopg2, "connect", _offline_pg)
    monkeypatch.setattr(store_pgvector, "e_postgres_locale_attivo", lambda: False)
    monkeypatch.setattr(store_pgvector, "_POSTGRES_OFFLINE", True)
    monkeypatch.setattr(
        store_pgvector,
        "calcola_embedding",
        lambda testi: [store_pgvector._embedding_lessicale_locale(t) for t in testi],
    )


def _install_deterministic_offline_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replaces costruisci_llm_fn with an offline schema-aware deterministic stub."""

    def _fake_builder(provider=None, api_key=None, model=None):
        def _fake_llm(system_prompt: str, user_prompt: str, schema_cls):
            if schema_cls is risolutore_artigiano.PianoRicercaArtigiano:
                return risolutore_artigiano.PianoRicercaArtigiano(
                    fatti_accertati_nel_problema=["Local archive contains 0 matching fragments."],
                    dato_esatto_mancante="Primary technical specification",
                    query_chirurgica_esterna="pressione nominale 45 bar normativa",
                    ispezione_preliminare_sul_campo="Verify primary datasheet pressure rating.",
                )
            return risolutore_artigiano.SoluzioneArtigiano(
                principio_guida_unico="Verified hydraulic pressure conservation",
                elementi_scartati_per_non_fare_mucchio=["Unrelated electrical hypothesis"],
                precondizione_wp_richiesta="Calibrated pressure gauge connected before actuation",
                invariante_violato="Nominal pressure threshold 45 bar",
                ipotesi_causale_unica="Regulator calibration drift beyond 45 bar",
                azione_correttiva_singola="Inspect regulator against 45 bar limit.",
                esperimento_di_verifica_pratica="Measure gauge pressure at 45 bar setpoint.",
                risposta_finale_discorsiva=(
                    "According to the verified technical source, the nominal limit is 45 bar."
                ),
            )

        return _fake_llm

    monkeypatch.setattr(client_ollama, "costruisci_llm_fn", _fake_builder)


def _click_button_by_label(at: AppTest, target_label: str) -> None:
    """Finds a rendered Streamlit button by exact or substring label and clicks it."""
    for btn in list(at.button) + list(at.sidebar.button):
        if btn.label == target_label or target_label in btn.label:
            btn.click()
            return
    available = [b.label for b in list(at.button) + list(at.sidebar.button)]
    raise AssertionError(f"Button '{target_label}' not found among {available}")


def _set_text_area_by_label(at: AppTest, label_substring: str, value: str) -> None:
    """Finds a rendered Streamlit text_area by label substring and sets its value."""
    for ta in list(at.text_area) + list(at.sidebar.text_area):
        if label_substring in ta.label:
            ta.set_value(value)
            return
    available = [ta.label for ta in list(at.text_area) + list(at.sidebar.text_area)]
    raise AssertionError(f"TextArea '{label_substring}' not found among {available}")


def test_app_runtime_boots_cleanly_without_secrets_toml_and_enforces_honest_labels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies app.py boots via AppTest with zero unhandled exceptions even when no
    .streamlit/secrets.toml file exists, assigns a unique non-default session_id,
    and renders honest disclaimers without exaggerated verification claims."""
    _isolate_offline_runtime(monkeypatch)
    _install_deterministic_offline_llm(monkeypatch)

    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    assert not at.exception, f"Unhandled startup exception in app.py: {at.exception}"

    sid = at.session_state["bottega_session_id"]
    assert isinstance(sid, str) and sid.startswith("sess_") and sid != "default"
    assert at.session_state["documenti_archivio_sessione"] == {}

    rendered_texts = "\n".join(
        [m.value for m in at.markdown]
        + [c.value for c in at.caption]
        + [i.value for i in at.info]
        + [i.value for i in at.sidebar.info]
        + [w.value for w in at.warning]
    )
    assert "Web Ephemeral RAM Mode" in rendered_texts
    assert "Bottega uses AI and can make mistakes" in rendered_texts
    for forbidden_claim in ("100% Verified", "never used to train", "non indovina mai"):
        assert forbidden_claim not in rendered_texts


def test_app_runtime_two_sessions_isolated_paste_solve_wiki_and_clear_purge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Runs two independent AppTest browser sessions side-by-side, verifying full RAM
    archive and Wiki Vault isolation per session_id and surgical single-session purge."""
    _isolate_offline_runtime(monkeypatch)
    _install_deterministic_offline_llm(monkeypatch)
    store_pgvector.svuota_sessione_ram("default")
    risolutore_artigiano.svuota_tutte_strutture_sessione("default")

    at_alpha = AppTest.from_file(APP_PATH, default_timeout=20).run()
    at_beta = AppTest.from_file(APP_PATH, default_timeout=20).run()
    assert not at_alpha.exception
    assert not at_beta.exception

    sid_alpha = at_alpha.session_state["bottega_session_id"]
    sid_beta = at_beta.session_state["bottega_session_id"]
    assert sid_alpha != sid_beta
    assert sid_alpha != "default" and sid_beta != "default"

    try:
        at_alpha.text_input(key="titolo_mobile_doc").set_value("Alpha_Spec.txt")
        at_alpha.text_area(key="testo_mobile_area").set_value(
            "### Hydraulic Valve Spec\nNominal working pressure limit is 45 bar under Python test bench."
        )
        at_alpha.button(key="btn_salva_mobile").click()
        at_alpha.run()
        assert not at_alpha.exception

        at_beta.text_input(key="titolo_mobile_doc").set_value("Beta_Contract.txt")
        at_beta.text_area(key="testo_mobile_area").set_value(
            "### Thermal Boiler Note\nMaximum storage temperature is 80 celsius in Docker node."
        )
        at_beta.button(key="btn_salva_mobile").click()
        at_beta.run()
        assert not at_beta.exception

        ram_alpha = store_pgvector.ottieni_archivio_ram(sid_alpha)
        ram_beta = store_pgvector.ottieni_archivio_ram(sid_beta)
        assert any(item.get("titolo") == "Alpha_Spec.txt" for item in ram_alpha)
        assert all(item.get("titolo") != "Beta_Contract.txt" for item in ram_alpha)
        assert any(item.get("titolo") == "Beta_Contract.txt" for item in ram_beta)
        assert all(item.get("titolo") != "Alpha_Spec.txt" for item in ram_beta)
        assert len(store_pgvector.ottieni_archivio_ram("default")) == 0

        pages_alpha = risolutore_artigiano.elenca_tutte_pagine_vault(
            radice_vault=None, session_id=sid_alpha
        )
        pages_beta = risolutore_artigiano.elenca_tutte_pagine_vault(
            radice_vault=None, session_id=sid_beta
        )
        pages_default = risolutore_artigiano.elenca_tutte_pagine_vault(
            radice_vault=None, session_id="default"
        )
        assert any("alpha-spec" in p for p in pages_alpha)
        assert all("beta-contract" not in p for p in pages_alpha)
        assert any("beta-contract" in p for p in pages_beta)
        assert all("alpha-spec" not in p for p in pages_beta)
        assert pages_default == []

        at_alpha.button(key="btn_lint_wiki_tab").click()
        at_alpha.run()
        assert not at_alpha.exception

        at_alpha.button(key="btn_marp_slides_tab").click()
        at_alpha.run()
        assert not at_alpha.exception
        assert "ultimo_marp_testo" in at_alpha.session_state

        _click_button_by_label(at_beta, "Clear All Uploaded Documents")
        at_beta.run()
        assert not at_beta.exception

        assert len(store_pgvector.ottieni_archivio_ram(sid_beta)) == 0
        assert (
            risolutore_artigiano.elenca_tutte_pagine_vault(
                radice_vault=None, session_id=sid_beta
            )
            == []
        )
        assert len(store_pgvector.ottieni_archivio_ram(sid_alpha)) >= 1
        assert any(
            "alpha-spec" in p
            for p in risolutore_artigiano.elenca_tutte_pagine_vault(
                radice_vault=None, session_id=sid_alpha
            )
        )
    finally:
        risolutore_artigiano.svuota_tutte_strutture_sessione(sid_alpha)
        risolutore_artigiano.svuota_tutte_strutture_sessione(sid_beta)
        risolutore_artigiano.svuota_tutte_strutture_sessione("default")


def test_app_runtime_tab2_wiki_page_selector_and_redacted_error_handling(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verifies Tab 2 Wiki page viewing/downloading executes cleanly without NameError
    and UI st.error banners redact leaked API keys and URL query tokens."""
    _isolate_offline_runtime(monkeypatch)
    _install_deterministic_offline_llm(monkeypatch)

    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    assert not at.exception
    sid = at.session_state["bottega_session_id"]

    try:
        at.text_input(key="titolo_mobile_doc").set_value("Torque_Guide.md")
        at.text_area(key="testo_mobile_area").set_value(
            "### Flange Torque Procedure\nTighten bolts to 45 bar equivalent load under Python audit."
        )
        at.button(key="btn_salva_mobile").click()
        at.run()
        assert not at.exception

        wiki_select = at.selectbox(key="sel_wiki_page")
        assert len(wiki_select.options) >= 1
        selected_page = wiki_select.value
        assert isinstance(selected_page, str) and selected_page.endswith(".md")
        assert Path(selected_page).stem != ""

        def _boom_with_secrets(*args, **kwargs):
            raise RuntimeError(
                "Provider error at https://generativelanguage.googleapis.com/v1beta?key=AIzaSySecretKey998877665544332211 "
                "headers Authorization: Bearer sk-proj-SuperSecretToken1234567890abcdef"
            )

        monkeypatch.setattr(risolutore_artigiano, "risolvi_da_artigiano", _boom_with_secrets)

        _set_text_area_by_label(
            at,
            "Ask any question about your uploaded documents",
            "What is the nominal pressure limit?",
        )
        _click_button_by_label(at, "Get Verified Answer")
        at.run()
        assert not at.exception
        assert len(at.error) >= 1
        err_msg = at.error[0].value
        assert "[REDACTED]" in err_msg
        assert "AIzaSySecretKey998877665544332211" not in err_msg
        assert "sk-proj-SuperSecretToken1234567890abcdef" not in err_msg
        captured = capsys.readouterr()
        assert "AIzaSySecretKey998877665544332211" not in captured.err
        assert "sk-proj-SuperSecretToken1234567890abcdef" not in captured.err
        assert "TypeError: not all arguments converted" not in captured.err
    finally:
        risolutore_artigiano.svuota_tutte_strutture_sessione(sid)


def test_app_runtime_traceability_table_two_stage_external_gate_and_tabs_3_4(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies the 2-stage external source confirmation gate, per-number traceability
    dataframe rendering, Tab 3 Free Web Bridge audit, and Tab 4 AST inspector."""
    _isolate_offline_runtime(monkeypatch)
    _install_deterministic_offline_llm(monkeypatch)

    monkeypatch.setattr(
        seed_bottega,
        "cerca_nel_prontuario_esterno",
        lambda query, provider=None, api_key=None: [
            (
                "Normattiva https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:decreto:2025",
                "Articolo tecnico: la pressione nominale massima certificata e pari a 45 bar.",
            )
        ],
    )

    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    assert not at.exception
    sid = at.session_state["bottega_session_id"]

    try:
        _set_text_area_by_label(
            at,
            "Ask any question about your uploaded documents",
            "Qual e la pressione nominale massima certificata in bar?",
        )
        at.checkbox[0].set_value(True)
        _click_button_by_label(at, "Get Verified Answer")
        at.run()
        assert not at.exception

        pending = at.session_state["fonti_esterne_in_attesa"]
        assert len(pending) == 1
        assert pending[0]["tier"] == "FONTE_PRIMARIA"
        warnings_text = "\n".join(w.value for w in at.warning)
        assert "Waiting for your confirmation" in warnings_text

        at.button(key="btn_conferma_fonti_esterne").click()
        at.run()
        assert not at.exception
        assert at.session_state["fonti_esterne_in_attesa"] == []

        esito_finale = at.session_state["ultimo_esito_artigiano"]
        assert esito_finale["stato_conferma_esterna"] == "CONFERMATA_UTENTE"
        assert len(esito_finale.get("tracciabilita_cifre") or []) >= 1

        metric_labels = [m.label for m in at.metric]
        assert "Source Coverage" in metric_labels
        assert "Answer Status" in metric_labels
        assert "Numbers Check" in metric_labels
        assert len(at.dataframe) >= 1

        at.text_area(key="prob_web").set_value("Check hydraulic threshold 45 bar")
        _click_button_by_label(at, "Step 1 — Generate Grounded Prompt")
        at.run()
        assert not at.exception
        assert len(at.code) >= 2

        _set_text_area_by_label(
            at,
            "Step 2 — Paste the web AI response here",
            "The system fails at an invented 999.75 bar threshold.",
        )
        _click_button_by_label(at, "Step 2 — Check Numbers in External Response")
        at.run()
        assert not at.exception
        assert any("Unverified numbers held back" in e.value for e in at.error)

        _set_text_area_by_label(
            at,
            "Paste Python code to inspect:",
            "def compute_delta(a: int, b: int) -> int:\n    return a - b\n",
        )
        _click_button_by_label(at, "4A. Deterministic AST Anatomy Only")
        at.run()
        assert not at.exception
        assert any("Functions/Methods: 1" in s.value for s in at.success)
    finally:
        risolutore_artigiano.svuota_tutte_strutture_sessione(sid)


def _load_app_viewmodel_helpers() -> Dict[str, Any]:
    """Compiles only the pure L4 ViewModel functions from app.py without executing Streamlit UI."""
    src = APP_PATH.read_text(encoding="utf-8")
    tree = ast.parse(src)
    target_names = {
        "_formatta_stato_copertura_ui",
        "_formatta_stato_cifre_ui",
        "_formatta_tabella_tracciabilita_ui",
        "_formatta_tier_fonte_ui",
        "_formatta_modalita_audit_ui",
    }
    fn_nodes = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in target_names
    ]
    assert {n.name for n in fn_nodes} == target_names
    mod = ast.Module(body=fn_nodes, type_ignores=[])
    ns: Dict[str, Any] = {"Any": Any, "Dict": Dict, "List": List}
    exec(compile(mod, filename=str(APP_PATH), mode="exec"), ns)
    return ns


def test_app_viewmodel_maps_all_internal_states_and_traceability_to_plain_english() -> None:
    """Verifies every pure L4 ViewModel mapper translates internal engine codes into
    plain, honest English with zero internal jargon and zero forbidden claims."""
    vm = _load_app_viewmodel_helpers()
    fmt_cov = vm["_formatta_stato_copertura_ui"]
    fmt_num = vm["_formatta_stato_cifre_ui"]
    fmt_tab = vm["_formatta_tabella_tracciabilita_ui"]
    fmt_tier = vm["_formatta_tier_fonte_ui"]
    fmt_mode = vm["_formatta_modalita_audit_ui"]

    cov_err = fmt_cov("ROJO", "ERRORE_STRUMENTO")
    assert cov_err["titolo"] == "Could not read file or connect to service"
    assert cov_err["badge"] == "Technical issue"

    cov_ok = fmt_cov("VERDE", "VERIFICATO")
    assert cov_ok["titolo"] == "Found in your documents"
    assert cov_ok["badge"] == "High coverage"

    cov_partial = fmt_cov("AMBAR", "VERIFICATO")
    assert cov_partial["titolo"] == "Partial match — please review the details below"
    assert cov_partial["badge"] == "Partial coverage"

    cov_miss = fmt_cov("ROJO", "NON_VERIFICATO")
    assert cov_miss["titolo"] == "Not found in your documents"
    assert cov_miss["badge"] == "Insufficient coverage"

    num_ok = fmt_num("NERO", 0)
    assert num_ok["titolo"] == "Numbers checked against sources"
    assert "Every cited figure matches" in num_ok["sottotitolo"]

    num_bad = fmt_num("GRIGIO", 2)
    assert num_bad["titolo"] == "Unverified numbers held back"
    assert "Held back (2)" == num_bad["badge"]

    rows = fmt_tab(
        [
            {
                "valore": "45,00",
                "unita": "bar",
                "stato": "trovato",
                "passaggio_fonte": "Datasheet page 1: 45,00 bar",
                "formula": "",
            },
            {
                "valore": "90,00",
                "unita": "bar",
                "stato": "calcolato",
                "passaggio_fonte": "Derived",
                "formula": "45,00 * 2",
            },
            {
                "valore": "999,00",
                "unita": "bar",
                "stato": "non_verificato",
                "passaggio_fonte": "Not found",
                "formula": "",
            },
        ]
    )
    assert [r["Status"] for r in rows] == [
        "Found in document",
        "Calculated",
        "Unverified (held back)",
    ]
    assert list(rows[0].keys()) == ["Value", "Unit", "Status", "Source Excerpt", "Formula"]

    assert fmt_tier("FONTE_PRIMARIA") == "Official Reference Source"
    assert fmt_tier("FONTE_WEB_ESTERNA") == "External Web Page (Opt-In)"
    assert fmt_tier("WEB_GENERICO") == "External Web Page (Opt-In)"
    assert fmt_tier("FONTE_PRIMARIA", "IN_ATTESA_CONFERMA") == "Waiting for your confirmation"

    m1 = fmt_mode("RISPOSTA_DIRETTA", "causa_probabile")
    assert m1 == {"modalita": "Direct answer", "esito": "Single supported explanation"}
    m2 = fmt_mode("VERIFICA_MIRATA", "ipotesi_multiple_aperte")
    assert m2 == {"modalita": "Targeted verification", "esito": "Multiple open possibilities"}
    m3 = fmt_mode("PIANO_REVERSIBILE", "dati_insufficienti")
    assert m3 == {"modalita": "Reversible step plan", "esito": "Insufficient evidence"}

    all_outputs = "\n".join(
        [
            str(cov_err),
            str(cov_ok),
            str(cov_partial),
            str(cov_miss),
            str(num_ok),
            str(num_bad),
            str(rows),
            fmt_tier("FONTE_PRIMARIA"),
            fmt_tier("FONTE_WEB_ESTERNA"),
            fmt_tier("FONTE_PRIMARIA", "IN_ATTESA_CONFERMA"),
            str(m1),
            str(m2),
            str(m3),
        ]
    )
    for jargon in ("ROJO", "AMBAR", "NERO", "GRIGIO", "EWD496A", "ERRORE_STRUMENTO", "s_max"):
        assert jargon not in all_outputs
    for banned in ("100% Verified", "Verified from Your Files", "never used to train", "non indovina mai"):
        assert banned not in all_outputs


def _collect_all_rendered_ui_text(at: AppTest) -> str:
    """Collects every user-visible text string rendered by AppTest across main body and sidebar."""
    chunks: List[str] = []
    for scope in (at, at.sidebar):
        for attr in ("title", "header", "subheader", "markdown", "caption", "info", "success", "warning", "error"):
            for elem in getattr(scope, attr, []):
                chunks.append(str(getattr(elem, "value", "")))
        for m in getattr(scope, "metric", []):
            chunks.append(str(getattr(m, "label", "")))
            chunks.append(str(getattr(m, "value", "")))
    return "\n".join(chunks)


def test_app_runtime_plain_english_no_jargon_across_states(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Runs AppTest across initial startup and all engine outcome states (VERDE/NERO,
    AMBAR/GRIGIO, ROJO, ERRORE_STRUMENTO, traceability table, and external source gate),
    verifying zero exceptions, zero internal jargon, zero forbidden promises, and
    session isolation."""
    _isolate_offline_runtime(monkeypatch)
    _install_deterministic_offline_llm(monkeypatch)
    store_pgvector.svuota_sessione_ram("default")

    forbidden_jargon = (
        "ROJO",
        "AMBAR",
        "NERO",
        "GRIGIO",
        "EWD496A",
        "EWD196",
        "s_max",
        "RISPOSTA_DIRETTA",
        "VERIFICA_MIRATA",
        "PIANO_REVERSIBILE",
        "ERRORE_STRUMENTO",
        "Artigiano",
        "Semaforo",
    )
    forbidden_claims = (
        "100% Verified",
        "Verified from Your Files",
        "never used to train",
        "non indovina mai",
    )

    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    assert not at.exception
    sid = at.session_state["bottega_session_id"]
    assert sid != "default"

    try:
        initial_text = _collect_all_rendered_ui_text(at)
        assert "1. Add your documents" in initial_text
        assert "2. Ask a question" in initial_text
        assert "3. Review the answer and checked numbers." in initial_text
        for tok in forbidden_jargon:
            assert tok not in initial_text, f"Jargon '{tok}' leaked in initial state"
        for claim in forbidden_claims:
            assert claim not in initial_text, f"Forbidden claim '{claim}' leaked in initial state"

        scenarios = [
            {
                "name": "verde_nero",
                "esito": {
                    "semaforo": "VERDE",
                    "s_max": 0.92,
                    "modalita": "AZIONE_SINGOLA_VERIFICABILE",
                    "modalita_metodo": "RISPOSTA_DIRETTA",
                    "stato_epistemico": "VERIFICATO",
                    "esito_diagnostico": "causa_probabile",
                    "colore_nodo_ewd496a": "NERO",
                    "fonte_generazione": "LLM_NEURALE",
                    "risposta_discorsiva": "The nominal working pressure is 45 bar.",
                    "risultato": {"risposta_finale_discorsiva": "The nominal working pressure is 45 bar."},
                    "tripartizione_valori": {"valori_trovati": ["45"], "valori_calcolati": []},
                    "cifre_non_ancorate": [],
                    "frammenti_usati": ["Datasheet excerpt: maximum working pressure is 45 bar."],
                    "tracciabilita_cifre": [
                        {
                            "valore": "45",
                            "unita": "bar",
                            "stato": "trovato",
                            "passaggio_fonte": "Datasheet page 1: 45 bar",
                            "formula": "",
                        }
                    ],
                },
                "expected": "Found in your documents",
            },
            {
                "name": "ambar_grigio",
                "esito": {
                    "semaforo": "AMBAR",
                    "s_max": 0.58,
                    "modalita": "AZIONE_SINGOLA_VERIFICABILE",
                    "modalita_metodo": "VERIFICA_MIRATA",
                    "stato_epistemico": "VERIFICATO",
                    "esito_diagnostico": "ipotesi_multiple_aperte",
                    "colore_nodo_ewd496a": "GRIGIO",
                    "fonte_generazione": "SINTESI_DETERMINISTICA",
                    "risposta_discorsiva": "Partial match found; confirm valve setpoint before adjustment.",
                    "risultato": {"risposta_finale_discorsiva": "Partial match found; confirm valve setpoint before adjustment."},
                    "tripartizione_valori": {"valori_trovati": [], "valori_calcolati": []},
                    "cifre_non_ancorate": ["999.00"],
                    "frammenti_usati": ["Maintenance log excerpt."],
                    "tracciabilita_cifre": [],
                },
                "expected": "Partial match",
            },
            {
                "name": "rojo_stop",
                "esito": {
                    "semaforo": "ROJO",
                    "s_max": 0.12,
                    "modalita": "RICERCA_PRIMA_DI_AGIRE",
                    "modalita_metodo": "PIANO_REVERSIBILE",
                    "stato_epistemico": "NON_VERIFICATO",
                    "esito_diagnostico": "dati_insufficienti",
                    "colore_nodo_ewd496a": "GRIGIO",
                    "fonte_generazione": "SINTESI_DETERMINISTICA",
                    "risposta_discorsiva": "The requested figure is not present in your uploaded files.",
                    "risultato": {"risposta_finale_discorsiva": "The requested figure is not present in your uploaded files."},
                    "tripartizione_valori": {"valori_trovati": [], "valori_calcolati": []},
                    "cifre_non_ancorate": [],
                    "frammenti_usati": [],
                    "tracciabilita_cifre": [],
                },
                "expected": "Not found in your documents",
            },
            {
                "name": "errore_strumento",
                "esito": {
                    "semaforo": "ROJO",
                    "s_max": 0.0,
                    "modalita": "RICERCA_PRIMA_DI_AGIRE",
                    "modalita_metodo": "VERIFICA_MIRATA",
                    "stato_epistemico": "ERRORE_STRUMENTO",
                    "esito_diagnostico": "dati_insufficienti",
                    "colore_nodo_ewd496a": "GRIGIO",
                    "dettaglio_errore_strumento": "Scanned PDF contains no readable text layer.",
                    "risposta_discorsiva": "Unable to read text from the uploaded scan.",
                    "risultato": {"risposta_finale_discorsiva": "Unable to read text from the uploaded scan."},
                    "tripartizione_valori": {"valori_trovati": [], "valori_calcolati": []},
                    "cifre_non_ancorate": [],
                    "frammenti_usati": [],
                    "tracciabilita_cifre": [],
                },
                "expected": "Could not read file or connect to service",
            },
        ]

        for scen in scenarios:
            at.session_state["ultimo_esito_artigiano"] = scen["esito"]
            at.session_state["parti_discorso_accumulate"] = [scen["esito"]["risposta_discorsiva"]]
            at.session_state["fonti_esterne_in_attesa"] = [
                {
                    "titolo": "Official Decree 2025",
                    "url": "https://www.normattiva.it/example",
                    "data_rilevazione": "2026-12-13T10:00:00Z",
                    "tier": "FONTE_PRIMARIA",
                    "motivo_selezione": "Matches missing pressure datum",
                }
            ]
            at.run()
            assert not at.exception, f"Exception in scenario {scen['name']}: {at.exception}"
            rendered = _collect_all_rendered_ui_text(at)
            assert scen["expected"] in rendered
            assert "Waiting for your confirmation" in rendered
            for tok in forbidden_jargon:
                assert tok not in rendered, f"Jargon '{tok}' leaked in scenario {scen['name']}"
            for claim in forbidden_claims:
                assert claim not in rendered, f"Forbidden claim '{claim}' leaked in scenario {scen['name']}"

        assert store_pgvector.conta_frammenti_archivio_ram(session_id="default") == 0
    finally:
        risolutore_artigiano.svuota_tutte_strutture_sessione(sid)


def test_app_runtime_sanitizes_real_engine_rojo_boilerplate_and_visual_summary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Feeds the exact real Italian Stop Onesto ROJO engine boilerplate into AppTest
    and verifies plain-English sanitization (both with 0 and >=1 loaded docs),
    preservation of all 4 diagnostic fields, clean Visual Summary separation,
    short mobile-safe metric badges, and zero internal tokens or forbidden claims."""
    _isolate_offline_runtime(monkeypatch)
    _install_deterministic_offline_llm(monkeypatch)
    store_pgvector.svuota_sessione_ram("default")

    real_rojo_text = (
        "### Stop Onesto (Semaforo ROJO — Dati Insufficienti in Memoria)\n\n"
        "Per non inventare cifre o fare ipotesi a caso, il sistema si e' fermato prima di rispondere:\n\n"
        "**Fatti accertati nella richiesta:**\n- Request asks about certified valve setpoint\n\n"
        "**Dato esatto mancante:** Primary datasheet maximum bar rating\n\n"
        "**Ricerca consigliata:** `datasheet max pressure bar`\n\n"
        "**Verifica preliminare da eseguire:** Inspect nameplate on valve body"
    )
    real_rojo_esito = {
        "semaforo": "ROJO",
        "s_max": 0.0,
        "modalita": "RICERCA_PRIMA_DI_AGIRE",
        "modalita_metodo": "PIANO_REVERSIBILE",
        "stato_epistemico": "NON_VERIFICATO",
        "esito_diagnostico": "dati_insufficienti",
        "colore_nodo_ewd496a": "GRIGIO",
        "fonte_generazione": "SINTESI_DETERMINISTICA",
        "risposta_discorsiva": real_rojo_text,
        "risultato": {
            "stato_memoria": "INSUFFICIENTE_CERCA_FUORI",
            "fatti_accertati_nel_problema": ["Request asks about certified valve setpoint"],
            "dato_esatto_mancante": "Primary datasheet maximum bar rating",
            "query_chirurgica_esterna": "datasheet max pressure bar",
            "ispezione_preliminare_sul_campo": "Inspect nameplate on valve body",
        },
        "tripartizione_valori": {"valori_trovati": [], "valori_calcolati": []},
        "cifre_non_ancorate": [],
        "frammenti_usati": [],
        "tracciabilita_cifre": [],
    }

    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    assert not at.exception
    sid = at.session_state["bottega_session_id"]

    try:
        at.session_state["ultima_domanda_artigiano"] = "Leggi il certificato e dimmi la pressione massima"
        at.session_state["ultimo_esito_artigiano"] = real_rojo_esito
        at.session_state["parti_discorso_accumulate"] = [real_rojo_text]
        at.run()
        assert not at.exception

        rendered_empty = _collect_all_rendered_ui_text(at)
        assert "No documents are loaded in this session yet" in rendered_empty
        assert "Confirmed from your request" in rendered_empty
        assert "Missing detail" in rendered_empty
        assert "Primary datasheet maximum bar rating" in rendered_empty
        assert "Suggested search" in rendered_empty
        assert "datasheet max pressure bar" in rendered_empty
        assert "Recommended first check" in rendered_empty
        assert "Inspect nameplate on valve body" in rendered_empty
        assert "Visual Summary" in rendered_empty
        assert "1. Question / Case</div>\n<div class=\"bottega-card-body\">Leggi" in rendered_empty
        assert "1. Question / CaseLeggi" not in rendered_empty
        assert "4. Final Verification" in rendered_empty

        metric_map = {m.label: m.value for m in at.metric}
        assert metric_map["Source Coverage"] == "None (0%)"
        assert metric_map["Answer Status"] == "Stopped"
        assert metric_map["Numbers Check"] == "Held back"

        for leak in (
            "ROJO",
            "GRIGIO",
            "INSUFFICIENTE_CERCA_FUORI",
            "Semaforo ROJO",
            "Stop Onesto",
            "100% Verified",
            "Verified from Your Files",
            "never used to train",
            "non indovina mai",
        ):
            assert leak not in rendered_empty, f"Forbidden token '{leak}' leaked in ROJO view"

        at.session_state["documenti_archivio_sessione"] = {
            "other_file.txt": {
                "chiave": "generale:abc",
                "dominio": "generale",
                "blocchi": [("Section 1", "Unrelated note text.")],
                "size_bytes": 20,
                "n_frammenti": 1,
                "n_nuovi": 1,
            }
        }
        at.run()
        assert not at.exception
        rendered_loaded = _collect_all_rendered_ui_text(at)
        assert "Your loaded documents do not contain matching information for this question" in rendered_loaded
        assert "Stop Onesto" not in rendered_loaded
        assert "INSUFFICIENTE_CERCA_FUORI" not in rendered_loaded
    finally:
        risolutore_artigiano.svuota_tutte_strutture_sessione(sid)


def test_app_runtime_mobile_paste_saves_to_session_ram_and_shows_loaded_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies the 0-documents session badge, English category formatting, mobile paste
    save button indexing into the current session_id RAM only (zero leak to 'default'),
    and live badge update showing the loaded document title."""
    _isolate_offline_runtime(monkeypatch)
    _install_deterministic_offline_llm(monkeypatch)
    store_pgvector.svuota_sessione_ram("default")

    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    assert not at.exception
    sid = at.session_state["bottega_session_id"]
    assert sid != "default"

    try:
        initial_text = _collect_all_rendered_ui_text(at)
        assert "Loaded documents in this session: 0" in initial_text

        cat_sb = at.sidebar.selectbox(key="dom_upload")
        assert cat_sb.value == "generale"
        assert cat_sb.proto.options == ["General", "Technical", "Legal / Regulatory"]

        at.text_input(key="titolo_mobile_doc").set_value("certificate.pdf")
        at.text_area(key="testo_mobile_area").set_value(
            "### Boiler Certificate\nCertified operating pressure is 45 bar under annual inspection."
        )
        at.button(key="btn_salva_mobile").click()
        at.run()
        assert not at.exception

        ram_curr = store_pgvector.ottieni_archivio_ram(sid)
        assert any(item.get("titolo") == "certificate.pdf" for item in ram_curr)
        assert len(store_pgvector.ottieni_archivio_ram("default")) == 0

        updated_text = _collect_all_rendered_ui_text(at)
        assert "Loaded documents (1): certificate.pdf" in updated_text
    finally:
        risolutore_artigiano.svuota_tutte_strutture_sessione(sid)
        store_pgvector.svuota_sessione_ram("default")


def test_app_idempotent_file_auto_ingest_clear_all_and_reupload_cycle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies idempotent auto-ingest via st.file_uploader, session-only RAM indexing,
    deterministic preview caching, Clear All reset via _uploader_nonce without accidental
    re-ingest on subsequent rerun, legitimate re-upload of the same file, and the mobile
    unsaved-text prompt."""
    import streamlit as st

    _isolate_offline_runtime(monkeypatch)
    _install_deterministic_offline_llm(monkeypatch)
    store_pgvector.svuota_sessione_ram("default")

    class _FakeUploadedFile:
        def __init__(self, name: str, data: bytes) -> None:
            self.name = name
            self._data = data

        def getvalue(self) -> bytes:
            return self._data

    sample_file = _FakeUploadedFile(
        "Policy_A.txt",
        b"### Annual Policy A\nCoverage limit is 50000 EUR for residential water damage.",
    )
    uploads_by_key: Dict[str, List[Any]] = {"bottega_uploader_0": [sample_file]}
    orig_file_uploader = st.file_uploader

    def _patched_file_uploader(label: str, *args, **kwargs):
        key = kwargs.get("key")
        if isinstance(key, str) and key.startswith("bottega_uploader_"):
            return uploads_by_key.get(key, [])
        return orig_file_uploader(label, *args, **kwargs)

    monkeypatch.setattr(st, "file_uploader", _patched_file_uploader)

    ingest_calls: List[str] = []
    orig_incasella = store_pgvector.incasella_e_salva

    def _counting_incasella(*args, **kwargs):
        ingest_calls.append(str(kwargs.get("session_id", "")))
        return orig_incasella(*args, **kwargs)

    monkeypatch.setattr(store_pgvector, "incasella_e_salva", _counting_incasella)

    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    assert not at.exception
    sid = at.session_state["bottega_session_id"]
    assert sid != "default"

    try:
        assert len(ingest_calls) == 1
        assert ingest_calls[0] == sid
        assert len(store_pgvector.ottieni_archivio_ram(sid)) >= 1
        assert len(store_pgvector.ottieni_archivio_ram("default")) == 0
        assert "Policy_A.txt" in at.session_state["documenti_archivio_sessione"]
        assert "50000 EUR" in at.session_state["anteprime_documenti_sessione"]["Policy_A.txt"]
        assert "Loaded documents (1): Policy_A.txt" in _collect_all_rendered_ui_text(at)

        at.run()
        assert not at.exception
        assert len(ingest_calls) == 1

        _click_button_by_label(at, "Clear All Uploaded Documents")
        at.run()
        assert not at.exception
        assert at.session_state["_uploader_nonce"] == 1
        assert at.session_state["documenti_archivio_sessione"] == {}
        assert at.session_state["anteprime_documenti_sessione"] == {}
        assert at.session_state["_hashes_uploader_gestiti"] == set()
        assert len(store_pgvector.ottieni_archivio_ram(sid)) == 0
        assert len(ingest_calls) == 1

        at.run()
        assert not at.exception
        assert len(ingest_calls) == 1
        assert len(store_pgvector.ottieni_archivio_ram(sid)) == 0

        uploads_by_key["bottega_uploader_1"] = [sample_file]
        at.run()
        assert not at.exception
        assert len(ingest_calls) == 2
        assert "Policy_A.txt" in at.session_state["documenti_archivio_sessione"]
        assert "Loaded documents (1): Policy_A.txt" in _collect_all_rendered_ui_text(at)

        at.text_area(key="testo_mobile_area").set_value("Unsaved mobile note waiting for Save click.")
        at.run()
        assert not at.exception
        assert "Text ready — click Save below to load it into this session." in _collect_all_rendered_ui_text(at)
    finally:
        risolutore_artigiano.svuota_tutte_strutture_sessione(sid)
        store_pgvector.svuota_sessione_ram("default")


def test_app_runtime_loaded_doc_preview_on_zero_match_is_capped_escaped_and_honest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Loads 4 documents (including hostile HTML script tags and a fake API key) via the
    real session save flow, asks an unrelated low-match ROJO question, and verifies honest
    None (...)/Stopped/Held back metrics, a capped (max 3 + overflow note) deterministic
    document preview, and full-page (Tab 1 + Tab 2 Wiki) secret redaction and script
    neutralization with zero internal jargon or forbidden claims."""
    _isolate_offline_runtime(monkeypatch)
    _install_deterministic_offline_llm(monkeypatch)
    store_pgvector.svuota_sessione_ram("default")

    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    assert not at.exception
    sid = at.session_state["bottega_session_id"]

    try:
        docs_to_load = [
            (
                "Insurance_1.txt",
                "Policy holder coverage 25000 EUR <script>alert(1)</script> token gsk_testsecret1234567890",
            ),
            ("Insurance_2.txt", "Deductible schedule for storm events is 500 EUR per claim."),
            ("Insurance_3.txt", "Annual renewal window opens 30 days prior to expiration."),
            ("Insurance_4_Overflow.txt", "Fourth document that must be capped behind overflow line."),
        ]
        for doc_title, doc_body in docs_to_load:
            at.text_input(key="titolo_mobile_doc").set_value(doc_title)
            at.text_area(key="testo_mobile_area").set_value(doc_body)
            at.button(key="btn_salva_mobile").click()
            at.run()
            assert not at.exception

        _set_text_area_by_label(
            at,
            "Ask any question about your uploaded documents",
            "Quantum orbital resonance frequency of Neptunian glaciers?",
        )
        _click_button_by_label(at, "Get Verified Answer")
        at.run()
        assert not at.exception

        metric_map = {m.label: m.value for m in at.metric}
        assert at.session_state["ultimo_esito_artigiano"]["semaforo"] == "ROJO"
        assert metric_map["Source Coverage"].startswith("None (")
        assert metric_map["Answer Status"] == "Stopped"
        assert metric_map["Numbers Check"] == "Held back"

        rendered = _collect_all_rendered_ui_text(at)
        assert "Loaded document preview" in rendered
        assert "Insurance_1.txt" in rendered
        assert "Insurance_2.txt" in rendered
        assert "Insurance_3.txt" in rendered
        assert "... and 1 more loaded documents." in rendered
        assert "[REDACTED]" in rendered
        assert "gsk_testsecret1234567890" not in rendered
        assert "<script>alert(1)</script>" not in rendered
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered

        preview_md = "\n".join(
            m.value for m in at.markdown if "Loaded document preview" in m.value
        )
        assert "Insurance_4_Overflow.txt" not in preview_md

        for forbidden in (
            "ROJO",
            "GRIGIO",
            "Stop Onesto",
            "INSUFFICIENTE_CERCA_FUORI",
            "100% Verified",
            "Verified from Your Files",
            "never used to train",
            "non indovina mai",
        ):
            assert forbidden not in rendered, f"Forbidden token '{forbidden}' leaked in rendered UI"
    finally:
        risolutore_artigiano.svuota_tutte_strutture_sessione(sid)
        store_pgvector.svuota_sessione_ram("default")


def test_app_runtime_scanned_pdf_via_uploader_guides_to_scan_reader_with_zero_cloud_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies that uploading a digital PDF via st.file_uploader auto-ingests into the
    current session_id RAM, whereas uploading a scanned/image-only PDF triggers zero
    cloud OCR calls and displays an actionable warning guiding the user to the on-device
    Photo / Scanned PDF Transcriber."""
    import streamlit as st

    _isolate_offline_runtime(monkeypatch)
    _install_deterministic_offline_llm(monkeypatch)
    store_pgvector.svuota_sessione_ram("default")

    class _FakeUpload:
        def __init__(self, name: str, data: bytes) -> None:
            self.name = name
            self._data = data

        def getvalue(self) -> bytes:
            return self._data

    digital_pdf = _FakeUpload("Digital_Manual.pdf", b"%PDF-1.4\n%digital-text-layer")
    scanned_pdf = _FakeUpload("Scanned_Invoice.pdf", b"%PDF-1.4\n%image-only-scan")
    uploads_state: Dict[str, List[Any]] = {"bottega_uploader_0": [digital_pdf, scanned_pdf]}
    orig_uploader = st.file_uploader

    def _patched_uploader(label: str, *args, **kwargs):
        key = kwargs.get("key")
        if isinstance(key, str) and key.startswith("bottega_uploader_"):
            return uploads_state.get(key, [])
        return orig_uploader(label, *args, **kwargs)

    orig_extract = store_pgvector.estrai_blocchi_documento

    def _stub_extract(nome_file: str, raw_bytes: bytes, **kwargs):
        if nome_file == "Digital_Manual.pdf":
            return [("Page 1", "Certified turbine operating pressure is 42 bar nominal.")]
        if nome_file == "Scanned_Invoice.pdf":
            return [("PDF", "PDF_SCANSIONATO_SENZA_TESTO: no selectable text layer")]
        return orig_extract(nome_file, raw_bytes, **kwargs)

    monkeypatch.setattr(st, "file_uploader", _patched_uploader)
    monkeypatch.setattr(store_pgvector, "estrai_blocchi_documento", _stub_extract)

    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    assert not at.exception
    sid = at.session_state["bottega_session_id"]

    try:
        rendered = _collect_all_rendered_ui_text(at)
        assert "Loaded documents (1): Digital_Manual.pdf" in rendered
        assert "Scanned/image-only PDF detected (Scanned_Invoice.pdf)" in rendered
        assert "Phone / Tablet Zero-Axios File Reader or Paste Text" in rendered
        assert "Digital_Manual.pdf" in at.session_state["documenti_archivio_sessione"]
        assert "Scanned_Invoice.pdf" not in at.session_state["documenti_archivio_sessione"]
        assert len(store_pgvector.ottieni_archivio_ram("default")) == 0
    finally:
        risolutore_artigiano.svuota_tutte_strutture_sessione(sid)
        store_pgvector.svuota_sessione_ram("default")


def test_app_runtime_scan_transcriber_preserves_scan_flow_and_warns_on_empty_save(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies that clicking Save Document to Knowledge Base with empty/whitespace text
    displays a clear warning instead of failing silently, and that saving transcribed text
    indexes into the isolated session_id RAM with secret-redacted preview."""
    _isolate_offline_runtime(monkeypatch)
    _install_deterministic_offline_llm(monkeypatch)
    store_pgvector.svuota_sessione_ram("default")

    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    assert not at.exception
    sid = at.session_state["bottega_session_id"]

    try:
        at.text_input(key="titolo_mobile_doc").set_value("Scan_Photo.pdf")
        at.text_area(key="testo_mobile_area").set_value("   ")
        at.button(key="btn_salva_mobile").click()
        at.run()
        assert not at.exception

        rendered_empty = _collect_all_rendered_ui_text(at)
        assert "No text to save yet" in rendered_empty
        assert at.session_state["documenti_archivio_sessione"] == {}

        at.text_area(key="testo_mobile_area").set_value(
            "Transcribed scan text: policy renewal limit 12000 EUR token gsk_scansecret987654321"
        )
        at.button(key="btn_salva_mobile").click()
        at.run()
        assert not at.exception

        assert "Scan_Photo.pdf" in at.session_state["documenti_archivio_sessione"]
        assert "Loaded documents (1): Scan_Photo.pdf" in _collect_all_rendered_ui_text(at)
        preview = at.session_state["anteprime_documenti_sessione"]["Scan_Photo.pdf"]
        assert "[REDACTED]" in preview
        assert "gsk_scansecret987654321" not in preview
        assert len(store_pgvector.ottieni_archivio_ram("default")) == 0
    finally:
        risolutore_artigiano.svuota_tutte_strutture_sessione(sid)
        store_pgvector.svuota_sessione_ram("default")


def test_app_runtime_filters_off_topic_wikipedia_candidates_and_keeps_relevant_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies that the optional external reference search checkbox defaults to False,
    off-topic Wikipedia candidates (even when their Selection Note echoes the user query)
    are filtered out completely in Layer 4, and genuinely relevant candidates remain gated
    under 'Waiting for your confirmation'."""
    _isolate_offline_runtime(monkeypatch)
    _install_deterministic_offline_llm(monkeypatch)
    store_pgvector.svuota_sessione_ram("default")

    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    assert not at.exception
    sid = at.session_state["bottega_session_id"]

    try:
        ext_checkboxes = [
            cb for cb in at.checkbox
            if "Allow optional external reference search" in cb.label
        ]
        assert len(ext_checkboxes) == 1
        assert ext_checkboxes[0].value is False

        at.session_state["contesto_conferma_esterna"] = {
            "problema": "Questa assicurazione viaggio copre lo smarrimento dei passaporti?",
            "dominio": "generale",
            "escluse": [],
        }
        at.session_state["ultimo_esito_artigiano"] = {
            "semaforo": "ROJO",
            "s_max": 0.0,
            "modalita": "RICERCA_PRIMA_DI_AGIRE",
            "stato_epistemico": "NON_VERIFICATO",
            "colore_nodo_ewd496a": "GRIGIO",
            "risposta_discorsiva": "Not found.",
            "risultato": {
                "stato_memoria": "INSUFFICIENTE_CERCA_FUORI",
                "dato_esatto_mancante": "Copertura assicurazione viaggio per smarrimento passaporti",
                "query_chirurgica_esterna": "assicurazione viaggio smarrimento passaporti",
            },
        }
        at.session_state["fonti_esterne_in_attesa"] = [
            {
                "titolo": "API Wikipedia: Benito Mussolini",
                "url": "https://it.wikipedia.org/wiki/Benito_Mussolini",
                "estratto": "Benito Amilcare Andrea Mussolini fu un politico italiano.",
                "data_rilevazione": "2026-12-13T10:00:00Z",
                "tier": "WEB_GENERICO",
                "motivo_selezione": "Richiesta utente: assicurazione viaggio smarrimento passaporti",
            },
            {
                "titolo": "API Wikipedia: Cronologia del fascismo italiano",
                "url": "https://it.wikipedia.org/wiki/Cronologia_del_fascismo_italiano",
                "estratto": "Cronologia degli eventi storici dal 1919 al 1945.",
                "data_rilevazione": "2026-12-13T10:00:00Z",
                "tier": "WEB_GENERICO",
                "motivo_selezione": "Richiesta utente: assicurazione viaggio smarrimento passaporti",
            },
        ]
        at.run()
        assert not at.exception

        rendered_junk = _collect_all_rendered_ui_text(at)
        assert "Mussolini" not in rendered_junk
        assert "fascismo" not in rendered_junk
        assert "Waiting for your confirmation" not in rendered_junk
        assert "No relevant external reference sources were found for this question." in rendered_junk
        assert not any(b.key == "btn_conferma_fonti_esterne" for b in at.button)

        at.session_state["fonti_esterne_in_attesa"] = [
            {
                "titolo": "API Wikipedia: Benito Mussolini",
                "url": "https://it.wikipedia.org/wiki/Benito_Mussolini",
                "estratto": "Benito Amilcare Andrea Mussolini fu un politico italiano.",
                "data_rilevazione": "2026-12-13T10:00:00Z",
                "tier": "WEB_GENERICO",
                "motivo_selezione": "Richiesta utente: assicurazione viaggio smarrimento passaporti",
            },
            {
                "titolo": "Guida Assicurazione Viaggio e Smarrimento Passaporto",
                "url": "https://www.ivass.it/consumatori/assicurazione-viaggio",
                "estratto": "Indicazioni ufficiali su polizza viaggio e smarrimento passaporti.",
                "data_rilevazione": "2026-12-13T10:00:00Z",
                "tier": "FONTE_PRIMARIA",
                "motivo_selezione": "Copertura dato mancante",
            },
        ]
        at.run()
        assert not at.exception

        rendered_mixed = _collect_all_rendered_ui_text(at)
        assert "Waiting for your confirmation" in rendered_mixed
        assert "Mussolini" not in rendered_mixed
        assert any(b.key == "btn_conferma_fonti_esterne" for b in at.button)
        df_vals = str(at.dataframe[0].value)
        assert "Assicurazione Viaggio" in df_vals
        assert "Mussolini" not in df_vals
    finally:
        risolutore_artigiano.svuota_tutte_strutture_sessione(sid)
        store_pgvector.svuota_sessione_ram("default")


def test_app_mobile_js_bridge_commits_state_to_react_streamlit_safely() -> None:
    """Inspects _HTML_JS_ZERO_AXIOS via AST to verify reliable React/Streamlit state
    commitment (native setters, _valueTracker, focus/input/change/ctrlKey Enter/blur,
    staggered sync, zero URL/query_params leakage) and honest capability labeling
    consistent with loaded client-side libraries."""
    src = APP_PATH.read_text(encoding="utf-8")
    tree = ast.parse(src)
    assign_node = next(
        (
            n for n in ast.walk(tree)
            if isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "_HTML_JS_ZERO_AXIOS" for t in n.targets)
        ),
        None,
    )
    assert assign_node is not None
    js_html = ast.literal_eval(assign_node.value)
    assert isinstance(js_html, str)

    assert "HTMLInputElement.prototype" in js_html
    assert "HTMLTextAreaElement.prototype" in js_html
    assert "_valueTracker" in js_html
    assert ".focus()" in js_html
    assert "new Event('input', { bubbles: true })" in js_html
    assert "new Event('change', { bubbles: true })" in js_html
    assert "ctrlKey: true" in js_html
    assert "new FocusEvent('blur', { bubbles: true })" in js_html
    assert "setTimeout(" in js_html

    for unsafe_channel in ("query_params", "window.location", "history.replaceState"):
        assert unsafe_channel not in js_html

    has_ocr_lib = "tesseract" in js_html.lower()
    if not has_ocr_lib:
        assert "Photo / Scanned PDF Transcriber" not in src
        assert "Phone / Tablet Zero-Axios File Reader or Paste Text" in src
        assert "paste text already transcribed from photos or scans" in src


def test_app_runtime_mobile_reader_pdf_title_save_persists_and_answers_without_empty_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reproduces mobile saving of a .pdf-titled document with UTF-8 extracted text via
    AppTest, verifying zero empty-save warning, session-only RAM persistence, real
    retrieval on a relevant question, and clean Clear All reset."""
    _isolate_offline_runtime(monkeypatch)
    _install_deterministic_offline_llm(monkeypatch)
    store_pgvector.svuota_sessione_ram("default")

    at = AppTest.from_file(APP_PATH, default_timeout=20).run()
    assert not at.exception
    sid = at.session_state["bottega_session_id"]

    try:
        at.text_input(key="titolo_mobile_doc").set_value("sample_policy.pdf")
        at.text_area(key="testo_mobile_area").set_value(
            "### Travel Insurance Policy 2026\n"
            "Policy number POL-8842 covers baggage loss up to 45 bar equivalent limit 1500 EUR "
            "and passport replacement expenses up to 500 EUR."
        )
        at.button(key="btn_salva_mobile").click()
        at.run()
        assert not at.exception

        rendered_saved = _collect_all_rendered_ui_text(at)
        assert "No text to save yet" not in rendered_saved
        assert "Loaded documents (1): sample_policy.pdf" in rendered_saved
        assert len(store_pgvector.ottieni_archivio_ram(sid)) >= 1
        assert len(store_pgvector.ottieni_archivio_ram("default")) == 0

        _set_text_area_by_label(
            at,
            "Ask any question about your uploaded documents",
            "What is the baggage loss limit and passport replacement coverage in policy POL-8842?",
        )
        _click_button_by_label(at, "Get Verified Answer")
        at.run()
        assert not at.exception

        esito = at.session_state["ultimo_esito_artigiano"]
        assert esito is not None
        assert float(esito.get("s_max", 0.0)) > 0.0
        rendered_ans = _collect_all_rendered_ui_text(at)
        assert "No documents are loaded in this session yet" not in rendered_ans

        _click_button_by_label(at, "Clear All Uploaded Documents")
        at.run()
        assert not at.exception
        assert at.session_state["documenti_archivio_sessione"] == {}
        assert at.session_state["anteprime_documenti_sessione"] == {}
        assert len(store_pgvector.ottieni_archivio_ram(sid)) == 0
    finally:
        risolutore_artigiano.svuota_tutte_strutture_sessione(sid)
        store_pgvector.svuota_sessione_ram("default")



