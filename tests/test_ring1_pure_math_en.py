#!/usr/bin/env python3
"""Ring 1 (THE Pure Math & Guardrails) English QA suite:
geometria_semaforo, grounding_numerico, ispezione_moduli, presidio_concorrenza."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import math
import pathlib
import tempfile

import pytest

import config
import geometria_semaforo
import grounding_numerico
import ispezione_moduli
import presidio_concorrenza


def test_geometria_l2_cosine_rrf_exact_math_and_semaphore_guards():
    with pytest.raises(ValueError):
        geometria_semaforo.normalizza_l2([0.0, 0.0, 0.0])

    v_norm = geometria_semaforo.normalizza_l2([3.0, 4.0])
    assert math.isclose(v_norm[0], 0.6, rel_tol=1e-9)
    assert math.isclose(v_norm[1], 0.8, rel_tol=1e-9)

    with pytest.raises(ValueError):
        geometria_semaforo.similitudine_coseno([1.0, 0.0], [1.0, 0.0, 0.0])

    assert math.isclose(geometria_semaforo.similitudine_coseno([0.6, 0.8], [0.6, 0.8]), 1.0, rel_tol=1e-9)

    anchored = geometria_semaforo.costruisci_testo_ancorato(" finance ", " Report A ", " Page 2 ", " Value 10 ")
    assert anchored == "[FINANCE] Report A > Page 2\n\nValue 10"

    rrf_two_vs_simple = geometria_semaforo.fondi_rrf(
        [{"id": 1, "similitudine": 0.9}],
        [{"id": 1, "similitudine": 0.9}],
        [{"id": 2, "similitudine": 0.9}],
        top_k=2,
    )
    assert rrf_two_vs_simple[0]["id"] == 1
    assert math.isclose(rrf_two_vs_simple[0]["rrf"], 2.0 / 61.0, rel_tol=1e-9)
    assert math.isclose(rrf_two_vs_simple[1]["rrf"], 1.3 / 61.0, rel_tol=1e-9)

    rrf_simple_wins_tie = geometria_semaforo.fondi_rrf(
        [{"id": 10, "similitudine": 0.9}],
        [],
        [{"id": 20, "similitudine": 0.9}],
        top_k=2,
    )
    assert rrf_simple_wins_tie[0]["id"] == 20
    assert rrf_simple_wins_tie[0]["rrf"] > rrf_simple_wins_tie[1]["rrf"]

    assert geometria_semaforo.valuta_semaforo([], s_dominio=0.9) == ("ROJO", 0.0)
    assert geometria_semaforo.valuta_semaforo([{"similitudine": 0.20}], s_dominio=0.10, ha_match_lessicale=False)[0] == "ROJO"
    assert geometria_semaforo.valuta_semaforo([{"similitudine": 0.50}], s_dominio=0.50, ha_match_lessicale=False)[0] == "AMBAR"
    assert geometria_semaforo.valuta_semaforo([{"similitudine": 0.70}], s_dominio=0.50, ha_match_lessicale=False)[0] == "AMBAR"
    assert geometria_semaforo.valuta_semaforo(
        [{"similitudine": 0.70}, {"similitudine": 0.50}], s_dominio=0.50, ha_match_lessicale=False
    )[0] == "VERDE"
    assert geometria_semaforo.valuta_semaforo([{"similitudine": 0.65}], s_dominio=0.10, ha_match_lessicale=True)[0] == "VERDE"


def test_geometria_dag_3mode_router_all_states():
    assert geometria_semaforo.richiede_azione_mutativa_testo("") is False
    assert geometria_semaforo.richiede_azione_mutativa_testo("What is the max pressure?") is False
    assert geometria_semaforo.richiede_azione_mutativa_testo("Modify config.py and apply patch") is True
    assert geometria_semaforo.richiede_azione_mutativa_testo("Esegui migrazione database") is True

    assert geometria_semaforo.classifica_modalita_metodo(
        "What is the pressure?", semaforo="VERDE", stato_epistemico="VERIFICATO", colore_nodo="NERO"
    ) == "RISPOSTA_DIRETTA"
    assert geometria_semaforo.classifica_modalita_metodo(
        "What is the pressure?", semaforo="AMBAR", stato_epistemico="VERIFICATO", colore_nodo="NERO"
    ) == "VERIFICA_MIRATA"
    assert geometria_semaforo.classifica_modalita_metodo(
        "What is the pressure?", semaforo="VERDE", stato_epistemico="ERRORE_STRUMENTO", colore_nodo="NERO"
    ) == "VERIFICA_MIRATA"
    assert geometria_semaforo.classifica_modalita_metodo(
        "What is the pressure?", semaforo="VERDE", ha_cause_multiple=True, stato_epistemico="VERIFICATO", colore_nodo="NERO"
    ) == "VERIFICA_MIRATA"
    assert geometria_semaforo.classifica_modalita_metodo(
        "Delete from table users", semaforo="VERDE", stato_epistemico="VERIFICATO", colore_nodo="NERO"
    ) == "PIANO_REVERSIBILE"


def test_grounding_decimal_rounding_signs_units_ranges_and_traceability():
    assert grounding_numerico.arrotonda_esatto_el_x8("0.005", 2) == Decimal("0.01")
    assert grounding_numerico.arrotonda_esatto_el_x8("-0.00", 2) == Decimal("0.00")
    assert grounding_numerico.arrotonda_esatto_el_x8("1234.565", 2) == Decimal("1234.57")

    assert grounding_numerico.verifica_grounding_numerico("Valore 14.400 EUR.", "Totale 14.400 EUR.") == []
    assert grounding_numerico.verifica_grounding_numerico("Valore 14,4 EUR.", "Totale 14.400 EUR.") != []
    assert grounding_numerico.verifica_grounding_numerico("Total 1,234.56 EUR.", "Amount 1,234.56 EUR.") == []

    sign_err = grounding_numerico.verifica_grounding_numerico("Variazione +37,44%.", "Variazione -37,44%.")
    assert sign_err != []

    unit_err = grounding_numerico.verifica_grounding_numerico("Prezzo 12,50 EUR/t.", "Prezzo 12,50 EUR/kg.")
    assert unit_err != []
    assert grounding_numerico.verifica_grounding_numerico("Prezzo 12,50 EUR/kg.", "Prezzo 12,50 EUR/kg.") == []

    assert grounding_numerico.verifica_grounding_numerico(
        "1. Codice P-10 intervallo 15-20 anni 2024-2026 pressione 12,5 bar.\n2. Codice ERR-42 temperatura 85 °C.",
        "Codice P-10 intervallo 15-20 anni 2024-2026 pressione 12,5 bar. Codice ERR-42 temperatura 85 °C.",
    ) == []

    ctx_table = "Modello Alpha: pressione 12,5 bar, portata 40 l/h.\nModello Beta: pressione 18,0 bar, portata 65 l/h."
    col_swap, errs_swap = grounding_numerico.classifica_nodo_tricolore(
        "Il Modello Alpha lavora a 18,0 bar.", ctx_table, domanda="Qual e la pressione del Modello Alpha?"
    )
    assert col_swap == "GRIGIO"
    assert "18,0" in errs_swap or "18.0" in errs_swap

    ctx_calc = "Lotto: 4 pezzi a 35,00 EUR ciascuno."
    out_calc = "Il totale per 4 pezzi a 35,00 EUR e' 140,00 EUR (non 999,00 EUR)."
    rows = grounding_numerico.costruisci_tabella_tracciabilita_cifre(
        out_calc, ctx_calc, frammenti=[{"titolo": "listino.txt", "testo": ctx_calc}]
    )
    stati = {r["valore"]: r["stato"] for r in rows}
    assert any(st == "trovato" for st in stati.values())
    assert any(st == "calcolato" for st in stati.values())
    assert any(st == "non_verificato" for st in stati.values())

    assert grounding_numerico.classifica_nodo_tricolore("", "contesto") == ("BIANCO", [])
    assert grounding_numerico._converti_stringa_in_decimal_audit("NaN") is None
    assert grounding_numerico._converti_stringa_in_decimal_audit("Infinity") is None
    assert grounding_numerico._converti_stringa_in_decimal_audit("") is None

    assert grounding_numerico.verifica_conservazione_percentuali_decimal("Aliquota 22,00%", "Aliquota ufficiale 22%") is True
    assert grounding_numerico.verifica_conservazione_percentuali_decimal("Aliquota 10%", "Aliquota ufficiale 22%") is False


def test_ispezione_moduli_ewd196_and_radon_integration():
    root = pathlib.Path(config.__file__).resolve().parent
    for mod_name in config.GERARCHIA_LIVELLI_THE:
        res = ispezione_moduli.ispezione_completa(str(root / f"{mod_name}.py"))
        assert res["violazioni_gerarchia_the"] == [], f"Unexpected violation in {mod_name}"

    violations_upward = ispezione_moduli.verifica_gerarchia_the("config", codice="import store_pgvector\n")
    assert len(violations_upward) == 1
    assert "Violazione THE" in violations_upward[0]

    violations_same_ring = ispezione_moduli.verifica_gerarchia_the("geometria_semaforo", codice="import grounding_numerico\n")
    assert len(violations_same_ring) == 1

    assert ispezione_moduli.verifica_gerarchia_the("unknown_external_module", codice="import app\n") == []
    with pytest.raises(ValueError):
        ispezione_moduli.verifica_gerarchia_the("config", codice=None, import_rilevati=None)

    with tempfile.TemporaryDirectory() as tmp_dir:
        sample_file = pathlib.Path(tmp_dir) / "geometria_semaforo.py"
        sample_file.write_text("import app\ndef f(x):\n    return 1 if x > 0 else 0\n", encoding="utf-8")
        insp = ispezione_moduli.ispezione_completa(str(sample_file))
        assert len(insp["violazioni_gerarchia_the"]) == 1
        assert insp["funzioni"][0]["complessita_ciclomatica"] >= 2


def test_presidio_concorrenza_banker_multithread_and_base_exception_release():
    with pytest.raises(ValueError):
        presidio_concorrenza.verifica_stato_sicuro_banchiere(4, [1], [1, 2])
    with pytest.raises(ValueError):
        presidio_concorrenza.verifica_stato_sicuro_banchiere(-1, [], [])
    assert presidio_concorrenza.verifica_stato_sicuro_banchiere(4, [-1], [2]) is False
    assert presidio_concorrenza.verifica_stato_sicuro_banchiere(4, [3], [2]) is False
    assert presidio_concorrenza.verifica_stato_sicuro_banchiere(4, [3, 2], [3, 2]) is False
    assert presidio_concorrenza.verifica_stato_sicuro_banchiere(4, [1, 1], [2, 3]) is True
    assert presidio_concorrenza.verifica_stato_sicuro_banchiere(4, [2, 2], [3, 3]) is False

    guard = presidio_concorrenza.PresidioConcorrenzaTHE(capitale_slot=4)
    with pytest.raises(ValueError):
        with guard.sezione_sacra("dom", fabbisogno_massimo=0):
            pass

    def worker(idx: int) -> bool:
        with guard.sezione_sacra(f"dom_{idx % 2}", fabbisogno_massimo=1):
            assert guard.puo_essere_vittima(f"dom_{idx % 2}") is False
            return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(worker, range(32)))
    assert all(results)
    assert guard.holyness_di("dom_0") == 0
    assert guard.holyness_di("dom_1") == 0
    assert guard.puo_essere_vittima("dom_0") is True

    with pytest.raises(GeneratorExit):
        with guard.sezione_sacra("dom_base_exc", fabbisogno_massimo=1):
            assert guard.holyness_di("dom_base_exc") == 1
            raise GeneratorExit("simulated generator close")
    assert guard.holyness_di("dom_base_exc") == 0
    assert guard.puo_essere_vittima("dom_base_exc") is True
