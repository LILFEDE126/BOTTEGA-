#!/usr/bin/env python3
"""Ring 4 (THE Interfaces, Performance & Hygiene) English QA suite:
api_bottega, app.py AST/UI invariants, offline concurrency load, and clean-room checks."""

import ast
from concurrent.futures import ThreadPoolExecutor
import math
import pathlib
import time

from pydantic import ValidationError
import pytest

import api_bottega
import config
import risolutore_artigiano
import store_pgvector


def test_api_bottega_fail_closed_auth_isolation_and_secret_redaction(monkeypatch):
    monkeypatch.delenv("BOTTEGA_API_KEY", raising=False)
    monkeypatch.setattr(config, "BOTTEGA_API_KEY", "")

    health = api_bottega.esegui_health()
    assert health["status"] == "ok"
    assert "postgres_locale_attivo" in health

    req_a = api_bottega.RichiestaIngest(
        dominio="tecnico",
        titolo="TenantA_Spec",
        testo="Component K-900 nominal torque is 75,00 Nm.",
        tenant_id="tenant_a",
        session_id="api_sess_a",
    )
    for invalid_key in (None, "", "   ", "wrong-key"):
        with pytest.raises(PermissionError):
            api_bottega.esegui_ingest(req_a, api_key_header=invalid_key)

    with pytest.raises(ValidationError):
        api_bottega.RichiestaIngest(
            titolo="Doc", testo="Body", unexpected_extra_field="forbidden"
        )

    monkeypatch.setenv("BOTTEGA_API_KEY", "strong-v38-api-key")
    risolutore_artigiano.svuota_tutte_strutture_sessione("api_sess_a")
    risolutore_artigiano.svuota_tutte_strutture_sessione("api_sess_b")

    res_ing = api_bottega.esegui_ingest(req_a, api_key_header="strong-v38-api-key")
    assert res_ing["status"] == "ok"
    assert res_ing["frammenti_inseriti"] == 1

    def mock_llm(_s, _u, schema):
        if schema is risolutore_artigiano.PianoRicercaArtigiano:
            return risolutore_artigiano._costruisci_piano_deterministico("K-900", lingua="en")
        return schema(
            principio_guida_unico="Component K-900 torque specification",
            elementi_scartati_per_non_fare_mucchio=[],
            precondizione_wp_richiesta="TenantA_Spec",
            invariante_violato="None",
            ipotesi_causale_unica="75,00 Nm",
            azione_correttiva_singola="Tighten to 75,00 Nm",
            esperimento_di_verifica_pratica="Torque wrench",
            risposta_finale_discorsiva="Component K-900 nominal torque is 75,00 Nm.",
        )

    solve_a = api_bottega.esegui_solve(
        api_bottega.RichiestaSolve(
            problema="What is the nominal torque of Component K-900?",
            dominio="tecnico",
            tenant_id="tenant_a",
            session_id="api_sess_a",
        ),
        api_key_header="strong-v38-api-key",
        llm_fn=mock_llm,
    )
    assert solve_a["semaforo"] == "VERDE"
    assert solve_a["stato_epistemico"] == "VERIFICATO"

    solve_b = api_bottega.esegui_solve(
        api_bottega.RichiestaSolve(
            problema="What is the nominal torque of Component K-900?",
            dominio="tecnico",
            tenant_id="tenant_b",
            session_id="api_sess_b",
        ),
        api_key_header="strong-v38-api-key",
        llm_fn=mock_llm,
    )
    assert solve_b["semaforo"] == "ROJO"

    def explode_secret(**_kw):
        raise RuntimeError("Upstream failure with Bearer leak_tok_987 and gsk_LeakGroq999")

    monkeypatch.setattr(store_pgvector, "incasella_e_salva", explode_secret)
    with pytest.raises(RuntimeError) as exc_ing:
        api_bottega.esegui_ingest(req_a, api_key_header="strong-v38-api-key")
    assert "leak_tok_987" not in str(exc_ing.value)
    assert "gsk_LeakGroq999" not in str(exc_ing.value)
    assert "[REDACTED]" in str(exc_ing.value)

    risolutore_artigiano.svuota_tutte_strutture_sessione("api_sess_a")
    risolutore_artigiano.svuota_tutte_strutture_sessione("api_sess_b")


def test_app_ui_ast_invariants_honest_badges_redaction_and_features():
    root = pathlib.Path(config.__file__).resolve().parent
    src = (root / "app.py").read_text(encoding="utf-8")
    tree = ast.parse(src)

    def _is_expander_call(node: ast.AST) -> bool:
        return (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "expander"
        )

    def _check_nested_expanders(node: ast.AST, inside_expander: bool = False) -> None:
        is_with_exp = isinstance(node, ast.With) and any(
            _is_expander_call(item.context_expr) for item in node.items
        )
        if is_with_exp and inside_expander:
            raise AssertionError(f"Nested st.expander detected at app.py:{node.lineno}")
        for child in ast.iter_child_nodes(node):
            _check_nested_expanders(child, inside_expander=inside_expander or is_with_exp)

    _check_nested_expanders(tree)

    for forbidden_claim in ("100% Verified", "never used to train", "non indovina mai"):
        assert forbidden_claim not in src

    assert "redigi_segreti_testo" in src
    assert "tracciabilita_cifre" in src
    assert "fonti_esterne_confermate" in src


def test_offline_concurrency_load_100_ops_p95_and_zero_memory_residue():
    latencies_ms = []

    def run_op(op_idx: int) -> bool:
        sid = f"load_sess_{op_idx % 10}"
        t0 = time.perf_counter()
        store_pgvector.incasella_e_salva(
            "tecnico",
            f"Doc_{op_idx}",
            [("Sec", f"Session {sid} item M-{op_idx} pressure {10 + (op_idx % 50)},50 bar.")],
            session_id=sid,
        )
        res = store_pgvector.recupera_con_semaforo(
            f"What is the pressure of item M-{op_idx}?", "tecnico", session_id=sid
        )
        lat_ms = (time.perf_counter() - t0) * 1000.0
        latencies_ms.append(lat_ms)
        other_sid = f"load_sess_{(op_idx + 1) % 10}"
        joined = " ".join(f.get("testo", "") for f in res.get("frammenti", []))
        assert other_sid not in joined
        return res["semaforo"] in ("VERDE", "AMBAR")

    with ThreadPoolExecutor(max_workers=10) as pool:
        outcomes = list(pool.map(run_op, range(100)))

    assert len(outcomes) == 100
    assert all(outcomes)
    sorted_lat = sorted(latencies_ms)
    p95 = sorted_lat[max(0, min(len(sorted_lat) - 1, math.ceil(0.95 * len(sorted_lat)) - 1))]
    assert p95 < 500.0

    store_pgvector.pulisci_sessioni_scadute_ram(ttl_secondi=0)
    for i in range(10):
        assert store_pgvector.conta_frammenti_archivio_ram(session_id=f"load_sess_{i}") == 0


def test_dependencies_pinned_and_clean_room_assets():
    root = pathlib.Path(config.__file__).resolve().parent
    reqs = [
        line.strip()
        for line in (root / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert len(reqs) >= 10
    for req in reqs:
        assert "==" in req, f"Unpinned dependency in requirements.txt: {req}"

    for svg_name in ("bottega_architecture_en.svg", "bottega_preview.svg"):
        svg_txt = (root / "assets" / svg_name).read_text(encoding="utf-8")
        assert "JISO" not in svg_txt
        assert "46 passed" not in svg_txt
