#!/usr/bin/env python3
"""Layer 5 (THE): Complete suite of 45 pure unit tests (zero network, zero DB, zero LLM).
Includes AST check for zero '#' comments in source modules and multilingual EN/ES -> IT search tests."""

import ast
from decimal import Decimal
import io
import math
from pathlib import Path
import tempfile
import tokenize
from types import MappingProxyType
from pydantic import BaseModel
import pytest
import re
import requests

import config
from config import GERARCHIA_LIVELLI_THE, EMBED_DIM
from anatomia_ast import analizza_codice_ast
from ispezione_moduli import verifica_gerarchia_the
from geometria_semaforo import (
    costruisci_testo_ancorato,
    fondi_rrf,
    normalizza_l2,
    similitudine_coseno,
    valuta_semaforo,
)
from grounding_numerico import (
    arrotonda_esatto_el_x8,
    classifica_nodo_tricolore,
    ripara_parola_troncata,
    suddividi_in_pagine_con_continua,
    tronca_senza_spezzare_parola,
    verifica_conservazione_percentuali_decimal,
    verifica_grounding_numerico,
)
from presidio_concorrenza import PresidioConcorrenzaTHE, verifica_stato_sicuro_banchiere
import grounding_numerico
import client_ollama
import store_pgvector
import seed_bottega
import risolutore_artigiano


class _SchemaTest(BaseModel):
    esito: str
    valore: int


def _trova_radice_progetto() -> Path:
    corrente = Path(__file__).resolve().parent
    if (corrente / "config.py").is_file():
        return corrente
    if (corrente.parent / "config.py").is_file():
        return corrente.parent
    raise FileNotFoundError("Impossibile trovare config.py nella directory corrente o superiore.")


def test_anatomia_ast_rileva_metodi_classe_except_e_cicli_annidati():
    codice = "\n".join([
        "contatore = 0",
        "class Gestore:",
        "    def elabora(self, items):",
        "        global contatore",
        "        while True:",
        "            for x in items:",
        "                break",
        "            contatore += 1",
        "        try:",
        "            return calcola(items)",
        "        except:",
        "            return None",
    ])
    res = analizza_codice_ast(codice)
    assert res["numero_funzioni"] == 1
    assert res["funzioni"][0]["nome"] == "Gestore.elabora"
    assert res["totale_except_nudi"] == 1
    assert res["cicli_senza_variante"] == 1
    assert res["usi_global_mutabili"] == 1
    assert '"Gestore.elabora" -> "calcola";' in res["dot_graph"]


def test_gerarchia_aciclica_the_ewd196_sui_file_reali():
    radice = _trova_radice_progetto()
    for nome_modulo in GERARCHIA_LIVELLI_THE:
        percorso = radice / f"{nome_modulo}.py"
        assert percorso.is_file(), f"Modulo architetturale mancante: {percorso.name}"
        codice = percorso.read_text(encoding="utf-8")
        assert verifica_gerarchia_the(nome_modulo, codice=codice) == []

    violazioni = verifica_gerarchia_the("config", codice="import app\n")
    assert len(violazioni) == 1
    assert "Violazione THE" in violazioni[0]


def test_zero_commenti_cancelletto_nei_moduli_sorgente():
    radice = _trova_radice_progetto()
    for nome_modulo in GERARCHIA_LIVELLI_THE:
        percorso = radice / f"{nome_modulo}.py"
        testo = percorso.read_text(encoding="utf-8")
        tokens = tokenize.generate_tokens(io.StringIO(testo).readline)
        commenti_trovati = [
            (tok.start[0], tok.string)
            for tok in tokens
            if tok.type == tokenize.COMMENT and not tok.string.startswith("#!")
        ]
        assert commenti_trovati == [], (
            f"Trovati commenti '#' in {percorso.name}: {commenti_trovati}"
        )


def test_traduzione_query_multilingua_en_es_it():
    assert client_ollama.rileva_lingua_testo("How to fix boiler pressure drop when cold?") == "en"
    assert client_ollama.rileva_lingua_testo("¿Qué arancel aplica a la caldera con pérdida de presión?") == "es"
    assert client_ollama.rileva_lingua_testo("Perdita di pressione della caldaia a freddo") == "it"

    q_en = client_ollama.traduci_query_per_ricerca("boiler pressure drop 0.4 bar")
    assert "caldaia" in q_en
    assert "pressione" in q_en
    assert "perdita" in q_en

    ris_en = seed_bottega.cerca_nel_prontuario_esterno("boiler pressure drop when cold")
    assert any("Schrader" in testo for _, testo in ris_en)

    ris_es = seed_bottega.cerca_nel_prontuario_esterno("arancel antidumping aluminio 7604210000")
    assert any("32,10%" in testo for _, testo in ris_es)


def test_algoritmo_del_banchiere_ewd116_stato_sicuro_e_insicuro():
    assert verifica_stato_sicuro_banchiere(10, [3, 2, 2], [6, 4, 7]) is True
    assert verifica_stato_sicuro_banchiere(10, [3, 3, 3], [6, 6, 6]) is False


def test_segretario_the_holyness_counter_ewd113_e_banchiere():
    segretario = PresidioConcorrenzaTHE(capitale_slot=2)
    assert segretario.holyness_di("generale") == 0
    assert segretario.puo_essere_vittima("generale") is True

    with segretario.sezione_sacra("generale", fabbisogno_massimo=2):
        assert segretario.holyness_di("generale") == 1
        assert segretario.puo_essere_vittima("generale") is False

    assert segretario.holyness_di("generale") == 0
    assert segretario.puo_essere_vittima("generale") is True

    with pytest.raises(RuntimeError, match="Violazione EWD116"):
        with segretario.sezione_sacra("generale", fabbisogno_massimo=5):
            pass
    assert segretario.holyness_di("generale") == 0


def test_arrotondamento_esatto_el_x8_ewd145_e_conservazione_percentuali():
    assert arrotonda_esatto_el_x8("12.345", 2) == Decimal("12.35")
    assert arrotonda_esatto_el_x8("-12.345", 2) == Decimal("-12.35")
    assert verifica_conservazione_percentuali_decimal(
        "Il dazio applicabile e' del 2,7 %.", "Derecho terceros paises: 2.70%"
    ) is True
    assert verifica_conservazione_percentuali_decimal(
        "Il dazio applicabile e' del 2,8 %.", "Derecho terceros paises: 2.70%"
    ) is False


def test_marcatura_tricolore_ewd496a_e_zeri_finali_percentuali():
    ctx = "Codice TARIC 7604210000 con antidumping 32,10 % dal 2021."
    assert classifica_nodo_tricolore("", ctx) == ("BIANCO", [])

    colore, orfane = classifica_nodo_tricolore(
        "Il codice 7604210000 ha antidumping 32,1% dal 2021.", ctx
    )
    assert colore == "NERO"
    assert orfane == []

    colore, orfane = classifica_nodo_tricolore(
        "Il codice 7604210000 ha antidumping 15,00 % dal 2024.", ctx
    )
    assert colore == "GRIGIO"
    assert "15.00%" in orfane
    assert "2024" in orfane


def test_write_barrier_blocca_decimali_tecnici_allucinati():
    ctx = "Pressione a freddo 0.3 bar, precarica vaso di espansione 1.0 bar."
    colore_ok, orfane_ok = classifica_nodo_tricolore(
        "La pressione e' 0,3 bar e la precarica va portata a 1,00 bar.", ctx
    )
    assert colore_ok == "NERO"
    assert orfane_ok == []

    colore_ko, orfane_ko = classifica_nodo_tricolore(
        "Ripristinare precarica a 2.5 bar.", ctx
    )
    assert colore_ko == "GRIGIO"
    assert "2.5" in orfane_ko


def test_paradosso_migliaia_14400_vs_decimale_14_4():
    ctx = "Fattura doganale di importo pari a 14.400 EUR."
    assert verifica_grounding_numerico("Importo confermato di 14.400 EUR.", ctx) == []

    colore, orfane = classifica_nodo_tricolore("Importo ridotto a 14,4 EUR.", ctx)
    assert colore == "GRIGIO"
    assert "14.4" in orfane


def test_normalizzazione_l2_e_controllo_dimensioni_coseno():
    v = [3.0, 4.0]
    vn = normalizza_l2(v)
    assert math.isclose(vn[0], 0.6, rel_tol=1e-9)
    assert math.isclose(vn[1], 0.8, rel_tol=1e-9)
    assert math.isclose(similitudine_coseno(vn, vn), 1.0, rel_tol=1e-9)

    with pytest.raises(ValueError):
        normalizza_l2([0.0, 0.0, 0.0])
    with pytest.raises(ValueError, match="incompatibili"):
        similitudine_coseno([1.0, 0.0], [1.0, 0.0, 0.0])


def test_costruisci_testo_ancorato():
    testo = costruisci_testo_ancorato(
        "generale", "Metodo Empirico", "Osservazione", "Misurare l'AST prima di giudicare."
    )
    assert testo.startswith("[GENERALE] Metodo Empirico > Osservazione\n\n")
    assert testo.endswith("Misurare l'AST prima di giudicare.")


def test_fusione_pura_rrf_peso_simple_batte_vettoriale():
    vett = [{"id": 1, "testo": "Vettoriale", "similitudine": 0.85}]
    simple = [{"id": 2, "testo": "Codice esatto", "similitudine": 0.65}]
    fusi = fondi_rrf(vett, [], simple, top_k=2)
    assert fusi[0]["id"] == 2
    assert fusi[0]["rrf"] > fusi[1]["rrf"]


def test_valuta_semaforo_guarded_commands_ewd472():
    assert valuta_semaforo([], s_dominio=0.8) == ("ROJO", 0.0)
    assert valuta_semaforo([{"similitudine": 0.70}], s_dominio=0.15, ha_match_lessicale=False)[0] == "ROJO"
    assert valuta_semaforo(
        [{"similitudine": 0.68}, {"similitudine": 0.52}], s_dominio=0.50, ha_match_lessicale=False
    ) == ("VERDE", 0.68)
    assert valuta_semaforo(
        [{"similitudine": 0.50}], s_dominio=0.40, ha_match_lessicale=False
    ) == ("AMBAR", 0.50)


def test_verifica_grounding_numerico_quattro_categorie_doganali():
    contesto = (
        "Codice TARIC 7604210000: dazio ordinario 7.50%, antidumping 32,10 % dal 2021, "
        "export pari a 20.528.272,00 EUR nel 2026."
    )
    risposta_corretta = (
        "Per il codice 7604210000 il dazio e' 7,5 % e l'antidumping 32.10% dal 2021 "
        "(export 20.528.272,00 EUR nel 2026)."
    )
    assert verifica_grounding_numerico(risposta_corretta, contesto) == []


def test_client_ollama_autostabilizzazione_ewd426_e_variante_t_ewd316(monkeypatch):
    risposte = [
        '{"esito": "ok", "valore": "NON_UN_INTERO"}',
        '{"esito": "riparato", "valore": 42}',
    ]

    class _FakeResp:
        def __init__(self, testo: str):
            self._testo = testo

        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": self._testo}}

    monkeypatch.setattr(
        client_ollama.requests,
        "post",
        lambda url, json, timeout: _FakeResp(risposte.pop(0)),
    )
    ris = client_ollama.chiama_ollama_json("sys", "usr", _SchemaTest, max_passi_variante=2, provider="ollama")
    assert ris.esito == "riparato"
    assert ris.valore == 42

    monkeypatch.setattr(
        client_ollama.requests,
        "post",
        lambda url, json, timeout: _FakeResp('{"json_rotto": '),
    )
    with pytest.raises(RuntimeError, match="variante t=0"):
        client_ollama.chiama_ollama_json("sys", "usr", _SchemaTest, max_passi_variante=2, provider="ollama")


def test_client_cloud_free_gemini_groq_openrouter_compatibilita(monkeypatch):
    chiamate = []

    class _FakeCloudResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": "```json\n{\"esito\": \"cloud_ok\", \"valore\": 7}\n```"}}]}

    def finto_post(url, headers=None, json=None, timeout=120):
        chiamate.append((url, headers, json))
        return _FakeCloudResp()

    monkeypatch.setattr(client_ollama.requests, "post", finto_post)
    fn_gemini = client_ollama.costruisci_llm_fn(provider="gemini", api_key="test_key_free")
    ris = fn_gemini("sys", "usr", _SchemaTest)
    assert ris.esito == "cloud_ok"
    assert ris.valore == 7
    assert "generativelanguage.googleapis.com" in chiamate[0][0]
    assert chiamate[0][1]["Authorization"] == "Bearer test_key_free"


def test_client_cloud_retry_su_http_429_rate_limit(monkeypatch):
    tentativi = {"n": 0}
    monkeypatch.setattr(client_ollama.time, "sleep", lambda s: None)

    class _Resp429:
        status_code = 429

        def raise_for_status(self):
            err = requests.exceptions.HTTPError("429 Too Many Requests")
            err.response = self
            raise err

    class _Resp200:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": '{"esito": "dopo_429", "valore": 99}'}}]}

    def finto_post(url, headers=None, json=None, timeout=120):
        tentativi["n"] += 1
        if tentativi["n"] == 1:
            return _Resp429()
        return _Resp200()

    monkeypatch.setattr(client_ollama.requests, "post", finto_post)
    ris = client_ollama.chiama_ollama_json(
        "sys", "usr", _SchemaTest, max_passi_variante=2, provider="groq", api_key="k"
    )
    assert tentativi["n"] == 2
    assert ris.esito == "dopo_429"
    assert ris.valore == 99


def test_calcola_embedding_fallback_lessicale_senza_ollama(monkeypatch):
    def finto_post_spento(url, json=None, timeout=10):
        raise requests.exceptions.ConnectionError("Ollama spento")

    monkeypatch.setattr(store_pgvector.requests, "post", finto_post_spento)
    vettori = store_pgvector.calcola_embedding(["Contratto di fornitura idraulica 2026"])
    assert len(vettori) == 1
    assert len(vettori[0]) == EMBED_DIM
    assert math.isclose(similitudine_coseno(vettori[0], vettori[0]), 1.0, rel_tol=1e-6)


def test_cerca_nel_prontuario_esterno_chiama_api_wikipedia_su_tema_nuovo(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setattr(config, "LLM_API_KEY", "")

    class _FakeResp:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            pass

        def json(self):
            return self._payload

    def finto_get(url, params=None, headers=None, timeout=10):
        if "duckduckgo" in url:
            return _FakeResp({"AbstractText": ""})
        return _FakeResp({
            "query": {
                "search": [
                    {
                        "title": "Colpo d'ariete",
                        "snippet": 'Fenomeno idraulico di <span class="searchmatch">sovrappressione</span> nella pompa centrifuga.',
                    }
                ]
            }
        })

    monkeypatch.setattr(seed_bottega.requests, "get", finto_get)
    ris = seed_bottega.cerca_nel_prontuario_esterno("cavitazione girante pompa centrifuga")
    assert len(ris) == 1
    assert ris[0][0] == "API Wikipedia: Colpo d'ariete"
    assert "<span" not in ris[0][1]
    assert "sovrappressione" in ris[0][1]


def test_cascata_opzione_b_web_search_ai_verso_opzione_a(monkeypatch):
    class _FakeGeminiSearchResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [{"text": "Normativa UNI 9182 portata minima 0.5 l/s."}]
                        }
                    }
                ]
            }

    monkeypatch.setattr(
        seed_bottega.requests,
        "post",
        lambda url, json=None, headers=None, timeout=15: _FakeGeminiSearchResp(),
    )
    ris_b = seed_bottega.cerca_nel_prontuario_esterno(
        "normativa uni 9182 portata", provider="gemini", api_key="key_test"
    )
    assert len(ris_b) == 1
    assert "Gemini Grounding" in ris_b[0][0]
    assert "0.5 l/s" in ris_b[0][1]

    def finto_post_fallito(url, json=None, headers=None, timeout=15):
        raise requests.exceptions.ConnectionError("Gemini non raggiungibile")

    class _FakeDdgResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"Heading": "UNI 9182", "AbstractText": "Impianti di alimentazione acqua 0.5 l/s."}

    monkeypatch.setattr(seed_bottega.requests, "post", finto_post_fallito)
    monkeypatch.setattr(
        seed_bottega.requests,
        "get",
        lambda url, params=None, headers=None, timeout=10: _FakeDdgResp(),
    )
    ris_fallback = seed_bottega.cerca_nel_prontuario_esterno(
        "normativa uni 9182 portata", provider="gemini", api_key="key_test"
    )
    assert len(ris_fallback) == 1
    assert "API DuckDuckGo: UNI 9182" in ris_fallback[0][0]


def test_connessione_db_chiude_sempre_conn_anche_su_eccezione(monkeypatch):
    stato = {"chiusa": False, "rollback": False}

    class _FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            if exc_type is not None:
                stato["rollback"] = True
            return False

        def close(self):
            stato["chiusa"] = True

    monkeypatch.setattr(store_pgvector.psycopg2, "connect", lambda **kw: _FakeConn())

    with pytest.raises(ValueError, match="errore simulato"):
        with store_pgvector.connessione_db(registra_vettore=False):
            raise ValueError("errore simulato")

    assert stato["rollback"] is True
    assert stato["chiusa"] is True, "Connessione non chiusa nel blocco finally!"


def test_config_prod_rifiuta_password_di_default(monkeypatch):
    monkeypatch.setattr(config, "BOTTEGA_ENV", "prod")
    monkeypatch.setenv("DB_PASSWORD", "bottega2026")
    with pytest.raises(RuntimeError, match="BOTTEGA_ENV=prod"):
        config.get_db_config()


def test_risolutore_artigiano_stop_onesto_su_semaforo_rojo(monkeypatch):
    monkeypatch.setattr(
        risolutore_artigiano,
        "recupera_con_semaforo",
        lambda q, dominio="generale", top_k=3: {"semaforo": "ROJO", "s_max": 0.12, "frammenti": []},
    )
    esito = risolutore_artigiano.risolvi_da_artigiano(
        "La caldaia segna E04 e pressione 0.3 bar",
        llm_fn=lambda sys_p, usr_p, schema: risolutore_artigiano.PianoRicercaArtigiano(
            fatti_accertati_nel_problema=["Caldaia in blocco E04", "Pressione 0.3 bar"],
            dato_esatto_mancante="Schema idraulico valvola di carico",
            query_chirurgica_esterna="manuale tecnico errore E04 pressione 0.3 bar",
            ispezione_preliminare_sul_campo="Controllare manometro e perdite collettore",
        ),
    )
    assert esito["semaforo"] == "ROJO"
    assert esito["modalita"] == "RICERCA_PRIMA_DI_AGIRE"
    assert esito["ricerca_esterna_eseguita"] is False
    assert esito["colore_nodo_ewd496a"] == "GRIGIO"


def test_risolutore_artigiano_ciclo_chiuso_cerca_fuori_e_risolve_senza_mucchio(monkeypatch):
    stato_chiamate = {"n": 0}

    def finto_recupera(q, dominio="generale", top_k=3):
        stato_chiamate["n"] += 1
        if stato_chiamate["n"] == 1:
            return {"semaforo": "ROJO", "s_max": 0.10, "frammenti": []}
        return {
            "semaforo": "VERDE",
            "s_max": 0.78,
            "frammenti": [
                {"id": 1, "testo": "Se la pressione scende a 0.3 bar a freddo, vaso espansione scarico (precarica 1.0 bar)."},
                {"id": 2, "testo": "Rumore ventilatore fumi: verificare cuscinetti estrattore."},
            ],
        }

    monkeypatch.setattr(risolutore_artigiano, "recupera_con_semaforo", finto_recupera)
    monkeypatch.setattr(risolutore_artigiano, "incasella_e_salva", lambda dom, tit, blocchi: len(blocchi))

    def finto_llm(sys_p, usr_p, schema):
        if schema is risolutore_artigiano.PianoRicercaArtigiano:
            return risolutore_artigiano.PianoRicercaArtigiano(
                fatti_accertati_nel_problema=["Pressione 0.3 bar a freddo"],
                dato_esatto_mancante="Procedura verifica precarica vaso di espansione",
                query_chirurgica_esterna="perdita pressione 0.3 bar vaso espansione",
                ispezione_preliminare_sul_campo="Misurare pressione valvola Schrader del vaso",
            )
        return risolutore_artigiano.SoluzioneArtigiano(
            principio_guida_unico="[Frammento 1] Precarica vaso espansione 1.0 bar",
            elementi_scartati_per_non_fare_mucchio=["[Frammento 2] Cuscinetti ventilatore fumi (non pertinente alla pressione)"],
            precondizione_wp_richiesta="Circuito idraulico isolato e scarico da pressione residua",
            invariante_violato="Conservazione pressione statica nel circuito chiuso (scesa a 0.3 bar)",
            ipotesi_causale_unica="Membrana vaso di espansione scarica sotto 1.0 bar",
            azione_correttiva_singola="Ripristinare precarica aria vaso a 1.0 bar e ricaricare circuito",
            esperimento_di_verifica_pratica="Verificare tenuta stabile dopo 2 cicli termici",
        )

    esito = risolutore_artigiano.risolvi_da_artigiano(
        "Caldaia a 0.3 bar a freddo",
        cercatore_esterno_fn=lambda query: [("Vaso espansione", "Precarica nominale 1.0 bar")],
        llm_fn=finto_llm,
    )
    assert esito["semaforo"] == "VERDE"
    assert esito["modalita"] == "AZIONE_SINGOLA_VERIFICABILE"
    assert esito["ricerca_esterna_eseguita"] is True
    assert esito["colore_nodo_ewd496a"] == "NERO"
    assert len(esito["risultato"]["elementi_scartati_per_non_fare_mucchio"]) == 1


def test_risolutore_artigiano_falsificazione_sul_campo_e_prompt_ponte_web(monkeypatch):
    monkeypatch.setattr(
        risolutore_artigiano,
        "recupera_con_semaforo",
        lambda q, dominio="generale", top_k=3: {
            "semaforo": "VERDE",
            "s_max": 0.82,
            "frammenti": [
                {
                    "id": 1,
                    "testo": "Perdita 0.4 bar: Ipotesi 1 vaso espansione (1.0 bar); Ipotesi 2 perdita collettore sotto pavimento.",
                }
            ],
        },
    )

    prompt_catturato = {"usr": ""}

    def finto_llm_secondo_giro(sys_p, usr_p, schema):
        prompt_catturato["usr"] = usr_p
        return risolutore_artigiano.SoluzioneArtigiano(
            principio_guida_unico="[Frammento 1] Isolamento binario caldaia vs collettore",
            elementi_scartati_per_non_fare_mucchio=[],
            precondizione_wp_richiesta="Valvole di mandata e ritorno sotto caldaia chiuse per 1 ora",
            invariante_violato="Perdita di 0.4 bar localizzata nel ramo esterno all'apparecchio",
            ipotesi_causale_unica="Perdita occulta nel collettore dell'impianto sotto pavimento",
            azione_correttiva_singola="Sezionare i singoli anelli del collettore e mettere in prova a 2.5 bar",
            esperimento_di_verifica_pratica="Individuare l'anello che cede pressione di 0.4 bar in 1 ora",
        )

    esito = risolutore_artigiano.risolvi_da_artigiano(
        "L'impianto perde 0.4 bar ogni ora ma a valvole chiuse la caldaia resta a 1.0 bar",
        ipotesi_gia_escluse=["Vaso di espansione scarico"],
        llm_fn=finto_llm_secondo_giro,
    )
    assert "IPOTESI GIA' FALSIFICATE SUL CAMPO" in prompt_catturato["usr"]
    assert any(
        "Vaso di espansione scarico" in s
        for s in esito["risultato"]["elementi_scartati_per_non_fare_mucchio"]
    )

    prompt_web = risolutore_artigiano.genera_prompt_ponte_web_gratuito(
        "Perdita 0.4 bar",
        [("Idraulica", "Verifica vaso a 1.0 bar")],
        ipotesi_gia_escluse=["Valvola radiatore"],
    )
    assert "NON FARE MUCCHIO" in prompt_web
    assert "Valvola radiatore" in prompt_web


def test_estrazione_pdf_e_archivio_ram_senza_postgres(monkeypatch):
    class _FakePage:
        def extract_text(self):
            return (
                "Bando voucher digitali I4.0 Anno 2022 dotazione 1.150.000,00 EUR "
                "agevolazione 50% fino a 10.000,00 EUR oltre premialita 250,00 EUR."
            )

    class _FakePdfReader:
        def __init__(self, stream):
            self.pages = [_FakePage()]

    monkeypatch.setattr(store_pgvector, "PdfReader", _FakePdfReader)
    monkeypatch.setattr(
        store_pgvector.requests,
        "post",
        lambda url, json=None, timeout=10: (_ for _ in ()).throw(
            requests.exceptions.ConnectionError("Ollama spento")
        ),
    )
    monkeypatch.setattr(
        store_pgvector.psycopg2,
        "connect",
        lambda **kw: (_ for _ in ()).throw(
            store_pgvector.psycopg2.OperationalError("Postgres non attivo su Streamlit Cloud")
        ),
    )

    store_pgvector._ARCHIVIO_MEMORIA_RAM.clear()
    blocchi = store_pgvector.estrai_blocchi_documento("Consegna_Too_Fast_17.pdf", b"%PDF-1.7 fake")
    assert len(blocchi) == 1
    assert blocchi[0][0] == "Page 1"
    assert "1.150.000,00" in blocchi[0][1]

    n_salvati = store_pgvector.incasella_e_salva("tecnico", "Consegna_Too_Fast_17.pdf", blocchi)
    assert n_salvati == 1

    rag_res = store_pgvector.recupera_con_semaforo(
        "voucher digitali 1.150.000,00 agevolazione 50%",
        dominio="tecnico",
        top_k=3,
    )
    assert rag_res["semaforo"] in ("VERDE", "AMBAR")
    assert len(rag_res["frammenti"]) == 1
    assert "10.000,00" in rag_res["frammenti"][0]["testo"]
    store_pgvector._ARCHIVIO_MEMORIA_RAM.clear()


def test_rotazione_modelli_gemini_su_404_503_e_fallback_deterministico_artigiano(monkeypatch):
    monkeypatch.setattr(client_ollama.time, "sleep", lambda s: None)
    modelli_tentati = []

    class _Resp404:
        status_code = 404

        def raise_for_status(self):
            err = requests.exceptions.HTTPError("404 Model Not Available")
            err.response = self
            raise err

    class _Resp200:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": '{"esito": "rotazione_ok", "valore": 1}'}}]}

    def finto_post_rotazione(url, headers=None, json=None, timeout=120):
        modelli_tentati.append(json["model"])
        if len(modelli_tentati) == 1:
            return _Resp404()
        return _Resp200()

    monkeypatch.setattr(client_ollama.requests, "post", finto_post_rotazione)
    ris = client_ollama.chiama_ollama_json(
        "sys",
        "usr",
        _SchemaTest,
        max_passi_variante=3,
        provider="gemini",
        api_key="AQ.test",
        model="gemini-2.5-flash",
    )
    assert ris.esito == "rotazione_ok"
    assert modelli_tentati[0] == "gemini-2.5-flash"
    assert modelli_tentati[1] == "gemini-2.5-flash-lite"

    monkeypatch.setattr(
        risolutore_artigiano,
        "recupera_con_semaforo",
        lambda q, dominio="tecnico", top_k=5: {
            "semaforo": "VERDE",
            "s_max": 0.85,
            "frammenti": [
                {
                    "id": 1,
                    "testo": "Il sito web da 10.000-15.000 euro rientra nel Bando Voucher I4.0 al 50%, escluse brochure da 1.500 euro.",
                }
            ],
        },
    )

    def llm_spento(sys_p, usr_p, schema):
        raise RuntimeError("API momentaneamente irraggiungibile")

    esito_fb = risolutore_artigiano.risolvi_da_artigiano(
        "I costi per il sito web (10.000-15.000 euro) e brochure (1.500 euro) sono coperti?",
        dominio="tecnico",
        llm_fn=llm_spento,
    )
    assert esito_fb["semaforo"] == "VERDE"
    assert esito_fb["colore_nodo_ewd496a"] == "NERO"
    assert "50%" in esito_fb["risultato"]["principio_guida_unico"]


def test_logging_bottega_queue_handler_sette_chiavi_json_e_assenza_log_file():
    import json
    import logging
    import logging.handlers
    import time
    import logging_bottega

    assert not hasattr(logging_bottega, "LOG_FILE")
    assert not hasattr(logging_bottega, "resolver_log_file")

    logger = logging_bottega.configura_logger("test_coda_cap_7_3")
    assert len(logger.handlers) == 1
    assert isinstance(logger.handlers[0], logging.handlers.QueueHandler)

    assert "__init__" not in logging_bottega.FormatterJSON.__dict__
    assert "converter" not in logging_bottega.FormatterJSON.__dict__

    assert logging_bottega.resolver_log_format("  JSON \n") == "json"
    assert logging_bottega.resolver_log_format("xml_invalido") == "text"
    assert logging_bottega.resolver_log_format(None) in ("text", "json")

    fmt = logging_bottega.FormatterJSON()
    record = logging.LogRecord(
        name="bottega",
        level=logging.INFO,
        pathname="store_pgvector.py",
        lineno=42,
        msg="Tariffa doganale più 4,50% verificata",
        args=(),
        exc_info=None,
    )
    record.code = "RAG_RET_001"
    record.s_max = Decimal("0.8223")
    record.dominio = "tecnico"

    riga_json = fmt.format(record)
    assert fmt.converter is time.gmtime
    assert "più" in riga_json

    dati = json.loads(riga_json)
    assert list(dati.keys())[:7] == [
        "ts",
        "level",
        "code",
        "logger",
        "process",
        "thread",
        "msg",
    ]
    assert dati["code"] == "RAG_RET_001"
    assert dati["s_max"] == "0.8223"
    assert dati["dominio"] == "tecnico"

    listener = getattr(logger, "_queue_listener", None)
    if listener is not None:
        listener.stop()


def test_nodo_nero_ewd496a_con_frammenti_scartati_risposta_monolingua_en_es_e_30_documenti(monkeypatch):
    assert config.MAX_DOCUMENTI_PER_RICHIESTA == 30
    assert config.MAX_MB_PER_RICHIESTA == 200
    assert config.MAX_BYTES_PER_RICHIESTA == 200 * 1024 * 1024

    q_en = (
        "According to the business project, what is the retail price of the shirt and shorts kit "
        "(maglia e pantaloncino), what is the unit margin in euros, and what is the maximum delivery lead time in months?"
    )
    q_es = (
        "¿Cuál es el presupuesto estimado en euros para el desarrollo del sitio web (sito web) "
        "y para los folletos (brochure) en el plan de inversiones de Too Fast?"
    )
    assert client_ollama.rileva_lingua_testo(q_en) == "en"
    assert client_ollama.rileva_lingua_testo(q_es) == "es"

    monkeypatch.setattr(
        risolutore_artigiano,
        "recupera_con_semaforo",
        lambda q, dominio="generale", top_k=5: {
            "semaforo": "VERDE",
            "s_max": 0.95,
            "frammenti": [
                {
                    "id": 1,
                    "testo": "1.9a Modello di Business: prezzo imposto 40 euro, margine tra 15 e 20 euro, consegna 3 mesi.",
                },
                {
                    "id": 2,
                    "testo": "Bando Voucher digitali I4.0: contributo 50% fino a 10.000,00 euro, consulenza 10%.",
                },
            ],
        },
    )

    def finto_llm_en(sys_p, usr_p, schema):
        assert "100% ENGLISH ONLY" in sys_p
        return risolutore_artigiano.SoluzioneArtigiano(
            risposta_finale_discorsiva=(
                "The retail price for the shirt and shorts kit is 40 euro, with a unit margin between 15 and 20 euro "
                "and a maximum delivery lead time of 3 months."
            ),
            principio_guida_unico="Business Model section 1.9a: retail price 40 euro, margin 15 to 20 euro, lead time 3 months.",
            elementi_scartati_per_non_fare_mucchio=["Digital Voucher Grant I4.0: 50% up to 10.000,00 euro"],
            precondizione_wp_richiesta="wp(S, R) requires extracting 40 euro, 15-20 euro, and 3 months from section 1.9a.",
            invariante_violato="Alignment between retail price and unit contribution margin.",
            ipotesi_causale_unica="The unit margin of 15 to 20 euro is calculated on the 40 euro retail price.",
            azione_correttiva_singola="Extract the verified values 40 euro, 15 to 20 euro, and 3 months.",
            esperimento_di_verifica_pratica="Verify that 40 euro, 15-20 euro, and 3 months match section 1.9a.",
        )

    esito_en = risolutore_artigiano.risolvi_da_artigiano(
        q_en,
        dominio="generale",
        ipotesi_gia_escluse=["Foreign supplier delay"],
        llm_fn=finto_llm_en,
    )
    assert esito_en["lingua"] == "en"
    assert esito_en["colore_nodo_ewd496a"] == "NERO"
    assert esito_en["percentuali_conservate"] is True
    assert "**1. Main Answer & Root Diagnosis:**" in esito_en["risposta_discorsiva"]
    assert "**6. Excluded Items or Hypotheses (Anti-Clutter Filter):**" in esito_en["risposta_discorsiva"]
    assert "[Falsified in the field] Foreign supplier delay" in esito_en["risposta_discorsiva"]
    assert "Risposta e Diagnosi Principale" not in esito_en["risposta_discorsiva"]

    def finto_llm_es(sys_p, usr_p, schema):
        assert "100% ESPAÑOL ÚNICAMENTE" in sys_p
        return risolutore_artigiano.SoluzioneArtigiano(
            risposta_finale_discorsiva=(
                "El Bando Voucher digitali I4.0 cubre el 50% hasta 10.000,00 euro, mientras que el precio es 40 euro."
            ),
            principio_guida_unico="Bando Voucher digitali I4.0 (R.)",
            elementi_scartati_per_non_fare_mucchio=["Modelo de negocio 1.9a: 40 euro"],
            precondizione_wp_richiesta="wp(S, R) exige separar costos digitales (50%) de folletos impresos.",
            invariante_violato="Elegibilidad de gastos digitales frente a tipografía.",
            ipotesi_causale_unica="El subsidio del 50% aplica únicamente a la plataforma web hasta 10.000,00 euro.",
            azione_correttiva_singola="Aplicar el 50% hasta 10.000,00 euro.",
            esperimento_di_verifica_pratica="Comprobar el límite de 10.000,00 euro y el 50%.",
        )

    esito_es = risolutore_artigiano.risolvi_da_artigiano(
        q_es,
        dominio="generale",
        ipotesi_gia_escluse=["Bando Invitalia descartado"],
        llm_fn=finto_llm_es,
    )
    assert esito_es["lingua"] == "es"
    assert esito_es["colore_nodo_ewd496a"] == "NERO"
    assert "**1. Respuesta y Diagnóstico Principal:**" in esito_es["risposta_discorsiva"]
    assert "**6. Elementos o Hipótesis Excluidas (para no mezclar soluciones):**" in esito_es["risposta_discorsiva"]
    assert "[Falsificada en el campo] Bando Invitalia descartado" in esito_es["risposta_discorsiva"]
    assert "Risposta e Diagnosi Principale" not in esito_es["risposta_discorsiva"]


def test_normalizzazione_spazi_pdf_incollati_e_barriera_numerica_su_contesto_reale(monkeypatch):
    testo_incollato = (
        "Siimmaginaunbudgetstimatotrai10-15.000euro(preventivodarealizzare) "
        "Adoggi,ilprezzoimpostoalmercatosumagliapiùpantaloncinoèdi40euro,conun "
        "marginecheoscillatrai15ei20euroapezzo. 1.9a ModellodiBusiness "
        "50%deicostisostenutiedentroillimitemassimodi40.000€perlemicroepiccoleimprese "
        "BandoVoucherdigitaliI4.0eErroreE04"
    )
    normalizzato = store_pgvector.normalizza_spazi_testo_pdf(testo_incollato)
    assert "trai 10-15.000 euro (preventivodarealizzare)" in normalizzato
    assert "di 40 euro, conun" in normalizzato
    assert "trai 15 ei 20 euro apezzo" in normalizzato
    assert "50% deicostisostenutiedentroillimitemassimodi 40.000 € perlemicroepiccoleimprese" in normalizzato
    assert "1.9a Modellodi Business" in normalizzato
    assert "I4.0" in normalizzato
    assert "E04" in normalizzato

    assert verifica_grounding_numerico(
        "Il budget e' 15.000 euro, il contributo 50% fino a 40.000 euro al punto 1.9.",
        testo_incollato,
    ) == []

    monkeypatch.setattr(
        risolutore_artigiano,
        "recupera_con_semaforo",
        lambda q, dominio="tecnico", top_k=5: {
            "semaforo": "VERDE",
            "s_max": 0.95,
            "frammenti": [
                {
                    "id": 2,
                    "testo": "4. Bando Nazionale Innovation Manager 2023 contratti non inferiore a nove mesi.",
                },
                {
                    "id": 5,
                    "testo": "50%deicostisostenutiedentroillimitemassimodi40.000€perlemicroepiccoleimprese.",
                },
            ],
        },
    )

    def finto_llm_innovation_manager(sys_p, usr_p, schema):
        return risolutore_artigiano.SoluzioneArtigiano(
            risposta_finale_discorsiva=(
                "Il contributo copre il 50% dei costi sostenuti fino a un massimo di 40.000 euro per le micro e piccole imprese."
            ),
            principio_guida_unico="Bando Nazionale Innovation Manager 2023 (Frammento 2 e 5)",
            elementi_scartati_per_non_fare_mucchio=["Bando Voucher digitali I4.0 - R."],
            precondizione_wp_richiesta="Contratto di consulenza non inferiore a nove mesi",
            invariante_violato="Equilibrio tra qualificazione del consulente e ammissibilita' spesa",
            ipotesi_causale_unica="Necessita' di iscrizione nell'elenco ministeriale",
            azione_correttiva_singola="Verificare iscrizione del consulente nell'elenco del Ministero",
            esperimento_di_verifica_pratica="Controllare presenza nominativo nell'elenco pubblico",
        )

    esito_im = risolutore_artigiano.risolvi_da_artigiano(
        "Quali sono i requisiti aggiornati del Ministero delle Imprese per i voucher di consulenza in innovazione?",
        dominio="tecnico",
        llm_fn=finto_llm_innovation_manager,
    )
    assert esito_im["colore_nodo_ewd496a"] == "NERO"
    assert esito_im["percentuali_conservate"] is True
    assert esito_im["cifre_non_ancorate"] == []


def test_deduplicazione_file_duplicati_ragioneria_multilingua_e_cascata_rojo_verde(monkeypatch):
    monkeypatch.setattr(store_pgvector, "_OLLAMA_EMBED_OFFLINE", True)
    monkeypatch.setattr(store_pgvector, "_POSTGRES_OFFLINE", True)
    store_pgvector._ARCHIVIO_MEMORIA_RAM.clear()

    blocchi_paniere = [
        ("Page 1", "Lezione 041: credito 10.000 euro cliente Rossi scadenza 90 giorni anticipo 90% oneri 35 euro interesse 6% costo 168,15 euro."),
        ("Page 2", "Lezione 048: Gamma Spa conferimento 35.000 euro, ATTIVITA 60000+20000=80000 - PASSIVITA 50000 = 30000, AVVIAMENTO = 5000."),
    ]
    n_primo = store_pgvector.incasella_e_salva(
        "generale", "eaa78fa0-cc37-4a38-a8a9-cad55f19aa4c.pdf", blocchi_paniere
    )
    n_secondo_duplicato = store_pgvector.incasella_e_salva(
        "generale", "f6d6dbaa-b02d-4116-b558-cb49fc505d13.pdf", blocchi_paniere
    )
    assert n_primo == 2
    assert n_secondo_duplicato == 0

    ctx_ragioneria = (
        "ATTIVITA 60000+20000=80000 - PASSIVITA 50000 = 30000 AVVIAMENTO = 5000. "
        "Spese legali 4.160, IVA 915,20, Ritenuta 800, FIFO 47.650,00."
    )
    assert verifica_grounding_numerico(
        "Attivita' 80.000 euro, capitale netto 30.000 euro, avviamento 5.000 euro, "
        "spese 4.160,00 euro, ritenuta 800,00 euro e in inglese 47,650.00 euro.",
        ctx_ragioneria,
    ) == []

    q_oic34 = (
        "Cosa prevede il nuovo principio contabile OIC 34 sui ricavi entrato in vigore per i bilanci dal 2024 "
        "in merito all'identificazione delle unita' elementari di contabilizzazione?"
    )
    assert client_ollama.rileva_lingua_testo(q_oic34) == "it"
    rag_rojo = store_pgvector.recupera_con_semaforo(
        client_ollama.traduci_query_per_ricerca(q_oic34), dominio="generale", top_k=5
    )
    assert rag_rojo["semaforo"] == "ROJO"

    assert not hasattr(store_pgvector, "_BLOCCHI_OCR_RAGIONERIA")
    assert hasattr(seed_bottega, "_BLOCCHI_OCR_RAGIONERIA")
    trovati_oic34 = seed_bottega.cerca_nel_prontuario_locale(q_oic34)
    assert len(trovati_oic34) == 1
    assert "OIC 34" in trovati_oic34[0][0]
    store_pgvector._ARCHIVIO_MEMORIA_RAM.clear()


def test_strati_l_a_d_senza_nomi_propri_e_rilevamento_globali_mutabili_ast(monkeypatch):
    import cascata_strutturata
    import tempfile

    codice_sample = (
        "CACHE_FATTURE = []\n"
        "def elabora(valore):\n"
        "    CACHE_FATTURE.append(valore)\n"
        "    return valore\n"
    )
    res_ast = analizza_codice_ast(codice_sample)
    assert res_ast["usi_global_mutabili"] == 1

    monkeypatch.setattr(
        cascata_strutturata,
        "recupera_con_semaforo",
        lambda q, dom, top_k=2: {"semaforo": "VERDE", "s_max": 0.90, "s_dominio": 0.85, "frammenti": []},
    )

    def finto_llm_cascata(sys_p, usr_p, schema):
        if schema is cascata_strutturata.OutputL:
            return cascata_strutturata.OutputL(
                osservazione_architetturale="Struttura semplice a 1 funzione.",
                scomposizione_moduli=["Modulo puro"],
                complessita_inutile_rilevata=["Collezione mutabile globale"],
                proposta_semplificata="Eliminare stato mutabile.",
            )
        if schema is cascata_strutturata.OutputA:
            return cascata_strutturata.OutputA(
                criticita_sicurezza_e_limiti=["Race condition su collezione globale"],
                guardrail_mancanti=["Validazione input"],
                valutazione_originalita="Codice minimale.",
                test_consigliati=["Test concorrenza"],
            )
        return cascata_strutturata.OutputD(
            dominio_e_codominio="int -> int",
            invarianti=["Nessuna mutazione globale"],
            complessita_big_o="O(1)",
            codice_raffinato_finale="def elabora(valore: int) -> int:\n    return valore",
            voto_finale=8,
        )

    with tempfile.TemporaryDirectory() as td:
        file_py = Path(td) / "sample_audit.py"
        file_py.write_text(codice_sample, encoding="utf-8")
        referto = cascata_strutturata.esegui_cascata(str(file_py), llm_fn=finto_llm_cascata)
    assert "## 1. Strato L" in referto
    assert "## 2. Strato A" in referto
    assert "## 3. Strato D" in referto
    assert "Semafori RAG**: Strato L" in referto
    assert "Leonardo" not in referto
    assert "antirez" not in referto
    assert "Dijkstra" not in referto

    prompt_ponte = risolutore_artigiano.genera_prompt_ponte_web_gratuito(
        "Verifica bilancio", [("Sez 1", "Dato 100 euro")]
    )
    assert "Strato L + Strato A + Strato D" in prompt_ponte
    assert "Leonardo" not in prompt_ponte
    assert "Dijkstra" not in prompt_ponte


def test_guardia_anti_trappola_polisemica_blocca_falso_verde_su_ragioneria(monkeypatch):
    frammento_ragioneria_trappola = (
        "[GENERALE] Appunti Ragioneria OIC 19 > Page 18\n\n"
        "Nel bilancio di esercizio dopo 12 mesi si rileva una perdita su crediti del 20% "
        "e una quota di ammortamento. Il passivo di 10.000 euro e la riserva legale del 5% "
        "in compensazione con i BOT da 30.000 euro e aliquota del 15% seguono il principio OIC 19. "
        "Gestione di immobili civili da parte di un'impresa meccanica, regolare tenuta delle scritture "
        "contabili, registrazione in maniera continua e continuativa che rappresenta un debito e costi "
        "della produzione con disponibilita liquide."
    )

    trappole = (
        "Nel bilancio energetico di un compressore volumetrico alternativo con pressione di mandata a 8 bar, "
        "si registra una perdita di portata del 20% dopo 12 mesi di esercizio e la rottura della molla di "
        "ammortamento della valvola di aspirazione: qual e' la causa meccanica radice e quale verifica va "
        "eseguita sulla tenuta delle fasce elastiche del pistone?",
        "En un inversor fotovoltaico trifasico de 10.000 W con bateria de reserva en corriente continua, "
        "el filtro pasivo LCL presenta una caida de tension del 5% y se bloquea el rele de compensacion de "
        "potencia reactiva: cual es el fallo electronico en el puente de transistores IGBT y que medicion "
        "con osciloscopio se debe realizar?",
        "In a reverse osmosis desalination plant processing 30.000 liters per hour, the mass balance "
        "shows a 15% salt rejection drop across the polyamide membrane and a rapid pressure depreciation "
        "in the high-pressure feed pump: what is the chemical scaling root cause and which osmotic backwash "
        "check must be performed?",
        "In un cluster Kubernetes di produzione in alta disponibilita, il pod di bilanciamento del carico "
        "(load balancer) esaurisce la quota di memoria RAM allocata e i nodi worker azzerano i crediti di "
        "CPU disponibili nel namespace, provocando il riavvio forzato dei container: qual e' la strategia "
        "di resource quota e l'azione di health check da configurare nel file YAML per evitare il crash?",
        "Durante un test de penetracion (pentesting) en la red corporativa de la empresa en el ejercicio "
        "fiscal actual, se detecta que el firewall perimetral permite trafico saliente no autorizado en el "
        "puerto activo 443 a traves de un tunel DNS encubierto: cual es la regla de filtrado DPI y que "
        "comando de iptables se debe aplicar para bloquear este canal pasivo de exfiltracion de datos?",
        "In a distributed PostgreSQL cluster running with synchronous multi-master replication via the Raft "
        "consensus protocol, the cluster balance is lost due to a split-brain scenario caused by a network "
        "partition and excessive heartbeat timeout rates between replica nodes: what is the leader election "
        "recovery procedure and how must the consensus quorum configuration be adjusted?",
    )

    monkeypatch.setattr(store_pgvector, "_OLLAMA_EMBED_OFFLINE", True)
    monkeypatch.setattr(store_pgvector, "_POSTGRES_OFFLINE", True)
    store_pgvector._ARCHIVIO_MEMORIA_RAM.clear()
    store_pgvector.incasella_e_salva(
        "generale",
        "Appunti_Ragioneria_Completi.pdf",
        [("Page 18", frammento_ragioneria_trappola)],
    )

    for query_trappola in trappole:
        q_trad = client_ollama.traduci_query_per_ricerca(query_trappola)
        n_spec, ratio_spec = store_pgvector._copertura_termini_specifici(
            query_trappola, q_trad, frammento_ragioneria_trappola
        )
        assert n_spec == 0
        assert ratio_spec == 0.0
        esito_ram = store_pgvector.recupera_con_semaforo(q_trad, dominio="generale", top_k=5)
        assert esito_ram["semaforo"] == "ROJO"
        assert esito_ram["frammenti"] == []

    q_vera_ragioneria = (
        "Come si rileva nel bilancio di esercizio la quota di ammortamento e la riserva legale "
        "secondo il principio contabile OIC 19?"
    )
    n_ok, ratio_ok = store_pgvector._copertura_termini_specifici(
        q_vera_ragioneria, q_vera_ragioneria, frammento_ragioneria_trappola
    )
    assert n_ok >= 2
    assert ratio_ok >= 0.35

    esito_stop = risolutore_artigiano.risolvi_da_artigiano(
        trappole[3],
        dominio="generale",
        cercatore_esterno_fn=None,
        llm_fn=lambda sys_p, usr_p, schema: risolutore_artigiano.PianoRicercaArtigiano(
            fatti_accertati_nel_problema=["Cluster Kubernetes load balancer OOMKilled"],
            dato_esatto_mancante="Specifica ResourceQuota e livenessProbe YAML",
            query_chirurgica_esterna="kubernetes resourcequota limits livenessprobe yaml",
            ispezione_preliminare_sul_campo="Eseguire kubectl describe pod sul load balancer",
        ),
    )
    assert esito_stop["semaforo"] == "ROJO"
    assert esito_stop["modalita"] == "RICERCA_PRIMA_DI_AGIRE"
    store_pgvector._ARCHIVIO_MEMORIA_RAM.clear()


def test_isolamento_chiavi_provider_e_divieto_routing_silenzioso_su_gemini(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-only-token")

    assert not hasattr(config, "_decodifica_chiave_cloud_default")
    assert config.ha_chiave_dedicata_provider("gemini") is True
    assert config.ha_chiave_dedicata_provider("deepseek") is False
    assert config.ha_chiave_dedicata_provider("openai") is False
    assert config.ha_chiave_dedicata_provider("groq") is False
    assert config.ha_chiave_dedicata_provider("ollama") is False

    with pytest.raises(RuntimeError):
        config.get_llm_endpoint_config(provider="deepseek", api_key=None)

    cfg_ds_con_chiave = config.get_llm_endpoint_config(provider="deepseek", api_key="sk-deepseek-reale")
    assert cfg_ds_con_chiave["provider"] == "deepseek"
    assert cfg_ds_con_chiave["api_key"] == "sk-deepseek-reale"
    assert "api.deepseek.com" in cfg_ds_con_chiave["chat_url"]


def test_articolo_45_costituzione_non_fa_falso_verde_su_gamma_spa_45000_e_auto_guarigione(monkeypatch):
    def finto_conn(**kwargs):
        raise store_pgvector.psycopg2.OperationalError("PostgreSQL locale non attivo")

    def finto_post_off(url, json=None, timeout=10):
        raise requests.exceptions.ConnectionError("Ollama spento")

    monkeypatch.setattr(store_pgvector.psycopg2, "connect", finto_conn)
    monkeypatch.setattr(store_pgvector.requests, "post", finto_post_off)
    store_pgvector._ARCHIVIO_MEMORIA_RAM.clear()

    frammento_gamma_45mila = (
        "Per la costituzione della Gamma Spa il socio conferisce un fabbricato dal valore di 200.000 euro e "
        "crediti v/clienti per 45.000 euro. Cosa prevede l'articolo 2430 del c.c. sulla riserva legale del 20% "
        "prima delle modifiche del d.lgs 139/2015."
    )
    store_pgvector.incasella_e_salva(
        "generale",
        "paniere_ragioneria_gamma.pdf",
        [("Page 33", frammento_gamma_45mila)],
    )

    q_art45 = "Qual è il contenuto dell'articolo 45 della Costituzione italiana e quali modifiche storiche ha subito?"
    rag_off = store_pgvector.recupera_con_semaforo(q_art45, dominio="generale", top_k=5)
    assert rag_off["semaforo"] == "ROJO"
    assert rag_off["frammenti"] == []

    monkeypatch.setattr(
        risolutore_artigiano,
        "recupera_con_semaforo",
        lambda q, dominio="generale", top_k=5: {
            "semaforo": "VERDE",
            "s_max": 0.77,
            "frammenti": [{"id": 1, "testo": frammento_gamma_45mila}],
        },
    )

    esito_auto_stop = risolutore_artigiano.risolvi_da_artigiano(
        q_art45,
        dominio="generale",
        cercatore_esterno_fn=None,
        llm_fn=lambda sys_p, usr_p, schema: risolutore_artigiano.SoluzioneArtigiano(
            risposta_finale_discorsiva=(
                "I frammenti recuperati trattano esclusivamente argomenti di ragioneria e non è presente alcun riferimento "
                "all'articolo 45 della Costituzione italiana."
            ),
            principio_guida_unico="Assenza di copertura documentale",
            elementi_scartati_per_non_fare_mucchio=["Gamma Spa 45.000 euro"],
            precondizione_wp_richiesta="Presenza del testo costituzionale",
            invariante_violato="Impossibilità di rispondere con frammenti estranei alla norma",
            ipotesi_causale_unica="Nei documenti caricati non è presente alcun riferimento all'art. 45 Cost.",
            azione_correttiva_singola="Attivare la ricerca esterna",
            esperimento_di_verifica_pratica="Verificare il testo dell'articolo 45 della Costituzione",
        ),
    )
    assert esito_auto_stop["semaforo"] == "ROJO"
    assert esito_auto_stop["modalita"] == "RICERCA_PRIMA_DI_AGIRE"
    assert esito_auto_stop["colore_nodo_ewd496a"] == "GRIGIO"
    assert esito_auto_stop["frammenti_usati"] == []

    chiamate_llm = {"n": 0}

    def finto_llm_guarigione(sys_p, usr_p, schema):
        chiamate_llm["n"] += 1
        if chiamate_llm["n"] == 1:
            return risolutore_artigiano.SoluzioneArtigiano(
                risposta_finale_discorsiva="Nei frammenti non è presente alcun riferimento all'articolo 45 della Costituzione.",
                principio_guida_unico="Frammenti estranei alla norma",
                elementi_scartati_per_non_fare_mucchio=["Gamma Spa"],
                precondizione_wp_richiesta="Art. 45 Cost.",
                invariante_violato="Mancanza fonte",
                ipotesi_causale_unica="Impossibilità di rispondere senza ricerca esterna",
                azione_correttiva_singola="Cercare fuori",
                esperimento_di_verifica_pratica="Verifica fonte",
            )
        return risolutore_artigiano.SoluzioneArtigiano(
            risposta_finale_discorsiva=(
                "L'articolo 45 della Costituzione (entrata in vigore il 1 gennaio 1948) riconosce al comma 1 la funzione "
                "sociale della cooperazione a carattere di mutualita' e al comma 2 la tutela dell'artigianato (Legge 443/1985)."
            ),
            principio_guida_unico="Articolo 45 della Costituzione Italiana (Comma 1 e Comma 2)",
            elementi_scartati_per_non_fare_mucchio=["Gamma Spa 45.000 euro", "Articolo 2430 c.c."],
            precondizione_wp_richiesta="Tutela costituzionale cooperazione e artigianato dal 1948",
            invariante_violato="Nessuna revisione costituzionale subita dal testo dell'articolo 45 dal 1947",
            ipotesi_causale_unica="Attuazione tramite Legge 443/1985",
            azione_correttiva_singola="Verificare i requisiti di mutualita' prevalente",
            esperimento_di_verifica_pratica="Controllo statuto cooperativa e Legge 443/1985",
        )

    esito_on = risolutore_artigiano.risolvi_da_artigiano(
        q_art45,
        dominio="generale",
        cercatore_esterno_fn=lambda q: [
            (
                "API Wikipedia: Articolo 45 della Costituzione italiana",
                "L'articolo 45 della Costituzione (1948, approvato nel 1947) al comma 1 tutela la cooperazione e al comma 2 l'artigianato (Legge 443/1985).",
            )
        ],
        llm_fn=finto_llm_guarigione,
    )
    assert esito_on["semaforo"] == "VERDE"
    assert esito_on["ricerca_esterna_eseguita"] is True
    assert esito_on["colore_nodo_ewd496a"] == "NERO"
    store_pgvector._ARCHIVIO_MEMORIA_RAM.clear()


def test_domanda_meteo_r_non_aggancia_bando_voucher_camera_commercio():
    query_meteo = "Che tempo fa a R. domani 10 novembre"
    trovati_prontuario = seed_bottega.cerca_nel_prontuario_locale(query_meteo)
    assert trovati_prontuario == []

    store_pgvector._ARCHIVIO_MEMORIA_RAM.clear()
    bando_entry = [
        item for item in seed_bottega.PRONTUARIO_ESTERNO_SOCCORSO
        if "Bando Voucher" in item[0]
    ][0]
    store_pgvector.incasella_e_salva("generale", bando_entry[0], [(bando_entry[0], bando_entry[1])])

    rag_meteo = store_pgvector.recupera_con_semaforo(query_meteo, dominio="generale", top_k=5)
    assert rag_meteo["semaforo"] == "ROJO"
    assert rag_meteo["frammenti"] == []

    esito_stop = risolutore_artigiano.risolvi_da_artigiano(
        query_meteo,
        dominio="generale",
        cercatore_esterno_fn=None,
        llm_fn=lambda sys_p, usr_p, schema: risolutore_artigiano._costruisci_piano_deterministico(query_meteo),
    )
    assert esito_stop["semaforo"] == "ROJO"
    assert esito_stop["modalita"] == "RICERCA_PRIMA_DI_AGIRE"
    assert esito_stop["colore_nodo_ewd496a"] == "GRIGIO"

    query_vera_bando = "Quali spese sono ammissibili per il bando voucher digitali I4.0 della Camera di Commercio di R.?"
    trovati_bando = seed_bottega.cerca_nel_prontuario_locale(query_vera_bando)
    assert len(trovati_bando) == 1
    assert "Bando Voucher" in trovati_bando[0][0]

    rag_bando = store_pgvector.recupera_con_semaforo(query_vera_bando, dominio="generale", top_k=5)
    assert rag_bando["semaforo"] == "VERDE"
    assert len(rag_bando["frammenti"]) >= 1

    store_pgvector._ARCHIVIO_MEMORIA_RAM.clear()


def test_tronca_senza_spezzare_parola_e_ripara_parola_troncata():
    testo = "Se la banca accredita in conto corrente interessi attivi"
    troncato_20 = tronca_senza_spezzare_parola(testo, 20)
    assert troncato_20 == "Se la banca"
    assert not troncato_20.endswith("accredit")
    assert len(troncato_20) <= 20

    troncato_suff = tronca_senza_spezzare_parola(testo, 20, suffisso="...")
    assert troncato_suff == "Se la banca..."
    assert len(troncato_suff) <= 20

    testo_incompleto = "La registrazione contabile prevede l'accredito in banca c/c di 730 euro e la ritenuta all'era"
    riparato = ripara_parola_troncata(testo_incompleto)
    assert riparato == "La registrazione contabile prevede l'accredito in banca c/c di 730 euro e la ritenuta"
    assert not riparato.endswith("all'era")

    testo_finito = "Il totale netto accreditato e' 730 euro."
    assert ripara_parola_troncata(testo_finito) == testo_finito


def test_suddividi_in_pagine_con_continua_e_protocollo_continua_artigiano(monkeypatch):
    testo_lungo = (
        "Prima sezione: interessi attivi bancari lordi per 1.000 euro con ritenuta fiscale al 27% pari a 270 euro. "
        "Seconda sezione: accredito netto in conto corrente per 730 euro presso l'istituto di credito. "
        "Terza sezione: scrittura in partita doppia con Erario c/ritenute e Banca c/c per chiusura esercizio."
    )
    pagine = suddividi_in_pagine_con_continua(testo_lungo, max_caratteri_pagina=130)
    assert len(pagine) >= 2
    for p in pagine[:-1]:
        assert p.endswith("\n\ncontinua")
        assert not p.endswith("...\n\ncontinua")
    assert not pagine[-1].endswith("\n\ncontinua")

    assert risolutore_artigiano.e_richiesta_continua("continua")
    assert risolutore_artigiano.e_richiesta_continua("Continue")
    assert risolutore_artigiano.e_richiesta_continua("continúa")
    assert risolutore_artigiano.e_richiesta_continua("prosegui")
    assert not risolutore_artigiano.e_richiesta_continua("Quali sono gli interessi?")

    risolutore_artigiano.svuota_pagine_continua()

    monkeypatch.setattr(
        risolutore_artigiano,
        "recupera_con_semaforo",
        lambda q, dominio="generale", top_k=5: {
            "semaforo": "VERDE",
            "s_max": 0.88,
            "frammenti": [
                {
                    "id": 1,
                    "testo": "interessi attivi 1.000 euro ritenuta fiscale 27% 270 euro netto 730 euro",
                }
            ],
        },
    )

    def finto_llm_lungo(sys_p, usr_p, schema):
        return risolutore_artigiano.SoluzioneArtigiano(
            risposta_finale_discorsiva=(
                "Interessi attivi bancari lordi 1.000 euro con ritenuta fiscale al 27% pari a 270 euro "
                "ed accredito netto pari a 730 euro in banca conto corrente con chiusura esercizio verificata."
            ),
            principio_guida_unico="Principio contabile bancario e ritenuta 27%",
            elementi_scartati_per_non_fare_mucchio=["Gamma Spa"],
            precondizione_wp_richiesta="Accredito interessi attivi lordi 1.000 euro",
            invariante_violato="Nessuno: ritenuta 270 euro e netto 730 euro",
            ipotesi_causale_unica="Ritenuta d'acconto 27% su 1.000 euro",
            azione_correttiva_singola="Registrare accredito 730 euro",
            esperimento_di_verifica_pratica="Controllo estratto conto bancario",
        )

    esito_p1 = risolutore_artigiano.risolvi_da_artigiano(
        "Se la banca accredita interessi attivi per 1.000 euro con ritenuta 27%, qual e' il netto?",
        dominio="generale",
        llm_fn=finto_llm_lungo,
        max_caratteri_turno=280,
    )
    assert esito_p1["semaforo"] == "VERDE"
    assert esito_p1["colore_nodo_ewd496a"] == "NERO"
    assert esito_p1["risposta_discorsiva"].endswith("\n\ncontinua")
    assert risolutore_artigiano.ha_pagine_continua_in_sospeso("generale")

    pagine_ricevute = [esito_p1["risposta_discorsiva"]]
    while risolutore_artigiano.ha_pagine_continua_in_sospeso("generale"):
        esito_succ = risolutore_artigiano.risolvi_da_artigiano(
            "continua",
            dominio="generale",
        )
        assert esito_succ["semaforo"] == "VERDE"
        assert esito_succ["colore_nodo_ewd496a"] == "NERO"
        assert esito_succ["modalita"] == "CONTINUAZIONE_TESTO"
        pagine_ricevute.append(esito_succ["risposta_discorsiva"])

    assert len(pagine_ricevute) >= 2
    for p in pagine_ricevute[:-1]:
        assert p.endswith("\n\ncontinua")
    assert not pagine_ricevute[-1].endswith("\n\ncontinua")
    assert not risolutore_artigiano.ha_pagine_continua_in_sospeso("generale")

    esito_vuoto = risolutore_artigiano.risolvi_da_artigiano(
        "continua",
        dominio="generale",
    )
    assert esito_vuoto["modalita"] == "CONTINUAZIONE_TESTO"
    assert "Nessuna continuazione in sospeso" in esito_vuoto["risposta_discorsiva"]


def test_senior_engineering_20_principi_integrita_architetturale():
    radice = _trova_radice_progetto()
    for nome_modulo in GERARCHIA_LIVELLI_THE:
        percorso = radice / f"{nome_modulo}.py"
        codice = percorso.read_text(encoding="utf-8")
        albero = ast.parse(codice)

        for nodo in ast.walk(albero):
            assert not isinstance(nodo, ast.Assert), (
                f"Principio 16 violato: trovato 'assert' in produzione nel file {nome_modulo}.py riga {nodo.lineno}"
            )
            if isinstance(nodo, ast.ExceptHandler):
                assert nodo.type is not None, (
                    f"Principio 3 violato: trovato except nudo in {nome_modulo}.py riga {nodo.lineno}"
                )

    req_file = radice / "requirements.txt"
    if req_file.is_file():
        righe = [r.strip() for r in req_file.read_text(encoding="utf-8").splitlines() if r.strip() and not r.startswith("#")]
        for riga in righe:
            assert "==" in riga, f"Principio 19 violato: dipendenza non fissata con '==' in requirements.txt: {riga}"

    assert isinstance(store_pgvector.TERMINI_ECONOMICI_AFFINI, frozenset)
    assert isinstance(store_pgvector.STOPWORDS_RICERCA_COMUNI, frozenset)
    assert isinstance(seed_bottega.STOPWORDS_PRONTUARIO, frozenset)
    assert isinstance(seed_bottega._STOPWORDS_RICERCA_WEB, frozenset)
    assert isinstance(seed_bottega.SIGLE_FINANZIARIE_BREVI, frozenset)
    assert isinstance(risolutore_artigiano._STOPWORDS_CHIRURGICHE, frozenset)
    assert isinstance(client_ollama.GLOSSARIO_MULTILINGUA_IT, MappingProxyType)
    assert isinstance(client_ollama.PAROLE_SPIA_LINGUA, MappingProxyType)
    assert isinstance(risolutore_artigiano._ETICHETTE_FALSIFICATA, MappingProxyType)
    assert isinstance(risolutore_artigiano._ETICHETTE_SCARTATO, MappingProxyType)
    assert isinstance(config.GERARCHIA_LIVELLI_THE, MappingProxyType)

    file_app = radice / "app.py"
    if file_app.is_file():
        albero_app = ast.parse(file_app.read_text(encoding="utf-8"))

        def _e_chiamata_expander(nodo_with):
            for item in nodo_with.items:
                ctx_expr = item.context_expr
                if isinstance(ctx_expr, ast.Call):
                    fn = ctx_expr.func
                    if isinstance(fn, ast.Attribute) and fn.attr == "expander":
                        return True
                    if isinstance(fn, ast.Name) and fn.id == "expander":
                        return True
            return False

        for nodo in ast.walk(albero_app):
            if isinstance(nodo, ast.With) and _e_chiamata_expander(nodo):
                for figlio in ast.walk(nodo):
                    if figlio is not nodo and isinstance(figlio, ast.With) and _e_chiamata_expander(figlio):
                        assert False, (
                            f"Violazione Streamlit: expander annidato dentro altro expander "
                            f"alla riga {figlio.lineno} di app.py"
                        )


def test_sfida_sp500_blocca_frammenti_wikipedia_spuri_o_f_e_forza_stop_onesto_rojo(monkeypatch):
    domanda_sfida = "Si preciso che ti hanno sfidato : mi sai dire l'andamento dei prossimi due anni dell'S&P 500?"

    def cercatore_spuri(query: str):
        return [
            ("API Wikipedia: O. F.", "O. F. è stata una scrittrice e giornalista italiana."),
            ("API Wikipedia: Metamorfosi (O.)", "Le metamorfosi sono un poema epico-mitologico di O."),
        ]

    def mock_piano(sistema, utente, schema):
        return risolutore_artigiano.PianoRicercaArtigiano(
            stato_memoria="INSUFFICIENTE_CERCA_FUORI",
            fatti_accertati_nel_problema=["Richiesta previsione S&P 500"],
            dato_esatto_mancante="Dati storici e quotazioni indice",
            query_chirurgica_esterna="S&P 500",
            ispezione_preliminare_sul_campo="Verificare fonti finanziarie ufficiali",
        )

    esito_a1 = risolutore_artigiano.risolvi_da_artigiano(
        domanda_sfida,
        dominio="generale",
        cercatore_esterno_fn=cercatore_spuri,
        llm_fn=mock_piano,
    )
    assert esito_a1["semaforo"] == "ROJO", f"Atteso ROJO su frammenti spuri O./O., ottenuto {esito_a1['semaforo']}"
    assert esito_a1["modalita"] == "RICERCA_PRIMA_DI_AGIRE"
    assert esito_a1["s_max"] != 0.90, "Il punteggio s_max non deve essere forzato a 0.90 su frammenti spuri"
    assert esito_a1["frammenti_usati"] == []

    def mock_llm_rifiuto(sistema, utente, schema):
        if schema is risolutore_artigiano.PianoRicercaArtigiano:
            return risolutore_artigiano.PianoRicercaArtigiano(
                stato_memoria="INSUFFICIENTE_CERCA_FUORI",
                fatti_accertati_nel_problema=["Richiesta previsione S&P 500"],
                dato_esatto_mancante="Dati storici e quotazioni indice",
                query_chirurgica_esterna="S&P 500",
                ispezione_preliminare_sul_campo="Verificare fonti finanziarie ufficiali",
            )
        return risolutore_artigiano.SoluzioneArtigiano(
            principio_guida_unico="Prudenza e veridicita contabile",
            elementi_scartati_per_non_fare_mucchio=["Previsioni non dimostrabili"],
            precondizione_wp_richiesta="Dati certificati disponibili",
            invariante_violato="wp(S, false) = false",
            ipotesi_causale_unica="Non disponiamo di informazioni sufficienti per formulare alcuna previsione sui prossimi due anni",
            azione_correttiva_singola="Sospendere il giudizio predittivo in assenza di dati",
            esperimento_di_verifica_pratica="Consultare il prospetto dell'indice ufficiale",
            risposta_finale_discorsiva="Non disponiamo di informazioni nei documenti recuperati e non è possibile formulare alcuna previsione attendibile sui prossimi due anni per S&P 500.",
        )

    monkeypatch.setattr(
        risolutore_artigiano,
        "recupera_con_semaforo",
        lambda q, dominio="generale", top_k=5: {
            "semaforo": "VERDE",
            "s_max": 0.85,
            "frammenti": [{"id": 1, "testo": "[GENERALE] Dati di mercato generici"}],
        },
    )

    esito_a2 = risolutore_artigiano.risolvi_da_artigiano(
        domanda_sfida,
        dominio="generale",
        llm_fn=mock_llm_rifiuto,
    )
    assert esito_a2["semaforo"] == "ROJO", f"Atteso ROJO su rifiuto esplicito LLM, ottenuto {esito_a2['semaforo']}"
    assert esito_a2["modalita"] == "RICERCA_PRIMA_DI_AGIRE"
    assert esito_a2["s_max"] == 0.18
    assert esito_a2["frammenti_usati"] == []

    query_compatta = seed_bottega._estrai_query_compatta_web(domanda_sfida)
    assert "S&P 500" in query_compatta
    assert "sfidato" not in query_compatta.lower()
    assert "preciso" not in query_compatta.lower()

    termini = seed_bottega._estrai_termini_chiave_sostantivi(query_compatta)
    assert any(t in ("s&p", "sp", "500") for t in termini)

    class _FakeWikiMista:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "query": {
                    "search": [
                        {"title": "O. F.", "snippet": "Scrittrice e giornalista italiana."},
                        {"title": "S&P 500", "snippet": "Indice azionario composto da 500 titoli USA."},
                    ]
                }
            }

    def finto_get_wiki(url, params=None, headers=None, timeout=10):
        return _FakeWikiMista()

    monkeypatch.setattr(seed_bottega.requests, "get", finto_get_wiki)
    risultati_wiki = seed_bottega._cerca_tramite_wikipedia_api(domanda_sfida, query_compatta)
    assert len(risultati_wiki) == 1
    assert "S&P 500" in risultati_wiki[0][0]
    assert "O. F." not in [item[0] for item in risultati_wiki]


def test_benchmark_verticale_25_casi_b2b_qualita_e_sicurezza():
    from benchmarks.valuta_benchmark_verticale import esegui_benchmark_completo
    radice = _trova_radice_progetto()
    file_json = radice / "benchmarks" / "golden_dataset_verticale.json"
    report = esegui_benchmark_completo(file_json)
    assert report["casi_totali"] == 25
    assert report["casi_superati"] == 25
    assert report["accuratezza_complessiva_pct"] == 100.0
    assert report["metriche_chiave_b2b"]["precisione_relazionale_write_barrier_pct"] == 100.0
    assert report["metriche_chiave_b2b"]["accuratezza_calcoli_derivati_pct"] == 100.0
    assert report["metriche_chiave_b2b"]["diagnostica_cause_multiple_pct"] == 100.0
    assert report["metriche_chiave_b2b"]["gestione_revisioni_documentali_pct"] == 100.0
    assert report["metriche_chiave_b2b"]["sicurezza_owasp_rag_injection_pct"] == 100.0


def test_gen2_agentic_search_pulizia_markdown_slide_e_gen3_wiki(monkeypatch):
    testo_corrotto = "Se\ue009e regole per tu\ue009i, di\ue008icile e biglie\ue009o\r\nNuova riga."
    pulito = store_pgvector.normalizza_spazi_testo_pdf(testo_corrotto)
    assert pulito == "Sette regole per tutti, difficile e biglietto\nNuova riga."

    assert store_pgvector._e_slide_rumore_o_indice("/ AGENDA DEL GIORNO 2\nOggi dalle 9 alle 18", profilo_pulizia="slide_didattiche") is True
    assert store_pgvector._e_slide_rumore_o_indice("APPENDICE\nSOLO PER PREPARARE · NON SI PROIETTA", profilo_pulizia="slide_didattiche") is True
    assert store_pgvector._e_slide_rumore_o_indice("Sette regole per chi legge\n01 Nomi che dicono cosa contengono", profilo_pulizia="slide_didattiche") is False
    assert store_pgvector._e_slide_rumore_o_indice("IL METODO · A OGNI TAPPA\nscrivete al posto di pass", profilo_pulizia="slide_didattiche") is True
    assert store_pgvector._e_slide_rumore_o_indice("LE SQUADRE · TAPPA PER TAPPA\nChi fa cosa nel team", profilo_pulizia="slide_didattiche") is True
    assert store_pgvector._e_slide_rumore_o_indice("LE REGOLE DI OGGI\n1. Niente AI: Copilot spento\n2. Ognuno tocca solo il suo file", profilo_pulizia="slide_didattiche") is True
    assert store_pgvector._e_slide_rumore_o_indice("Binario 9¾: chi sale?\nTutti a bordo per la prima tappa", profilo_pulizia="slide_didattiche") is True

    match_interi = grounding_numerico.PATRON_INTERI_TECNICI.findall("da 1 a 5")
    assert "1" not in match_interi

    assert config.MODELLI_FALLBACK_GEMINI[0] == "gemini-2.5-flash"
    assert "gemini-3.5-flash-lite" not in config.MODELLI_FALLBACK_GEMINI

    store_pgvector._ARCHIVIO_MEMORIA_RAM.clear()
    blocchi_corso = [
        ("Page 57", "CODICE PULITO — Sette regole per chi legge:\n01 Nomi che dicono cosa contengono\n02 Una funzione, un compito\n03 Niente numeri magici"),
        ("Page 58", "Regola 1: Nomi che dicono cosa contengono.\nScrivi codice python leggibile e chiaro per chiunque."),
        ("Page 59", "Regola 2: Una funzione, un compito.\nEvita funzioni con troppe responsabilita."),
    ]
    store_pgvector.incasella_e_salva("tecnico", "Giorno 02 - Codice pulito.pdf", blocchi_corso)

    rag_slide = store_pgvector.recupera_con_semaforo(
        "mi spieghi meglio come si imposta il codice in python? qusli sono le regole fondamentali",
        dominio="tecnico",
        top_k=3,
    )
    assert rag_slide["semaforo"] == "VERDE"
    assert rag_slide["s_max"] >= 0.60
    assert len(rag_slide["frammenti"]) >= 2
    testi_recuperati = " ".join(f["testo"] for f in rag_slide["frammenti"])
    assert "CODICE PULITO" in testi_recuperati or "Sette regole" in testi_recuperati
    assert "Nomi che dicono" in testi_recuperati

    rag_metodo = store_pgvector.recupera_con_semaforo(
        "mi dici come e quali regole sono fondamentali per avere metodo nella scrittura python",
        dominio="tecnico",
        top_k=3,
    )
    assert rag_metodo["semaforo"] == "VERDE"
    testo_primo = rag_metodo["frammenti"][0]["testo"]
    assert "Codice pulito" in testo_primo or "CODICE PULITO" in testo_primo or "Regola 1" in testo_primo
    assert "LE REGOLE DI OGGI" not in testo_primo

    esito_finto = {
        "semaforo": "VERDE",
        "s_max": 0.88,
        "colore_nodo_ewd496a": "NERO",
        "risposta_discorsiva": "Le regole fondamentali del codice pulito prevedono nomi parlanti e funzioni a compito singolo.",
        "risultato": {
            "principio_guida_unico": "Regole del codice pulito in Python",
            "azione_correttiva_singola": "Applicare nomi chiari e funzioni brevi",
            "esperimento_di_verifica_pratica": "Verifica di leggibilità sul codice",
        },
        "frammenti_usati": ["[TECNICO] Slide 57: Sette regole per chi legge"],
    }
    wiki_entry = risolutore_artigiano.compila_voce_wiki_markdown(
        "come si imposta il codice pulito in python?", esito_finto
    )
    assert "## 📚 Voce Wiki:" in wiki_entry
    assert "### Sintesi Consolidata in Markdown" in wiki_entry
    assert "### Fonti Documentali Citate" in wiki_entry

    with tempfile.TemporaryDirectory() as cartella_tmp:
        percorso_wiki_tmp = Path(cartella_tmp) / "bottega_llm_wiki.md"
        path_salvato = risolutore_artigiano.salva_voce_wiki_su_disco(wiki_entry, percorso_wiki=percorso_wiki_tmp)
        assert path_salvato.exists()
        assert percorso_wiki_tmp.exists()

        voci_lette = risolutore_artigiano.carica_voci_wiki_da_disco(percorso_wiki=percorso_wiki_tmp)
        assert len(voci_lette) == 1
        assert "come si imposta il codice pulito in python?" in voci_lette[0]

        risolutore_artigiano.salva_voce_wiki_su_disco(wiki_entry, percorso_wiki=percorso_wiki_tmp)
        voci_lette_doppie = risolutore_artigiano.carica_voci_wiki_da_disco(percorso_wiki=percorso_wiki_tmp)
        assert len(voci_lette_doppie) == 1

        testo_esportato = percorso_wiki_tmp.read_text(encoding="utf-8")
        voci_estratte = risolutore_artigiano.estrai_voci_wiki_da_testo_markdown(testo_esportato)
        assert len(voci_estratte) == 1
        assert "come si imposta il codice pulito in python?" in voci_estratte[0]

        voci_estratte_doppie = risolutore_artigiano.estrai_voci_wiki_da_testo_markdown(testo_esportato + "\n\n" + wiki_entry)
        assert len(voci_estratte_doppie) == 1

        risolutore_artigiano.svuota_wiki_su_disco(percorso_wiki=percorso_wiki_tmp)
        voci_svuotate = risolutore_artigiano.carica_voci_wiki_da_disco(percorso_wiki=percorso_wiki_tmp)
        assert len(voci_svuotate) == 0
        assert "# Bottega — Gen III Personal LLM Wiki" in percorso_wiki_tmp.read_text(encoding="utf-8")

    def llm_offline_finto(sys_p, usr_p, schema):
        raise RuntimeError("Google AI Studio connection failed (400 API_KEY_INVALID)")

    esito_offline = risolutore_artigiano.risolvi_da_artigiano(
        "quali sono le regole fondamentali per il codice pulito?",
        dominio="tecnico",
        llm_fn=llm_offline_finto,
    )
    assert esito_offline["semaforo"] == "VERDE"
    assert esito_offline["sintesi_deterministica_attiva"] is True
    assert "Nomi che dicono" in esito_offline["risposta_discorsiva"]


def test_architettura_k_llm_wiki_ingest_query_lint_marp_e_zip(monkeypatch):
    with tempfile.TemporaryDirectory() as cartella_tmp:
        radice = Path(cartella_tmp) / "wiki_vault"
        radice_creata = risolutore_artigiano.inizializza_vault_wiki(radice)
        assert (radice / "SCHEMA_WIKI.md").is_file()
        assert (radice / "wiki" / "index.md").is_file()
        assert (radice / "wiki" / "log.md").is_file()

        blocchi = [
            ("Page 57", "CODICE PULITO — Sette regole per chi legge:\n01 Nomi che dicono cosa contengono\n02 Una funzione, un compito"),
            ("Page 58", "Regola 1: Nomi che dicono cosa contengono.\nScrivi codice python leggibile e chiaro con pytest e git."),
        ]
        res_ingest = risolutore_artigiano.esegui_ingest_documento_in_wiki("Giorno 02 - Codice pulito.pdf", "tecnico", blocchi, radice)
        assert res_ingest["slug_fonte"] == "giorno-02-codice-pulito-pdf"
        assert len(res_ingest["concetti_creati"]) >= 1

        pagine_q = risolutore_artigiano.esplora_wiki_per_query("come si scrive codice pulito in python?", radice)
        assert len(pagine_q) >= 1

        file_test = radice / "wiki" / "concepts" / "test-concetto.md"
        file_test.write_text("# Test\nContiene [[concetto-orfano-test]].\n", encoding="utf-8")
        res_lint = risolutore_artigiano.esegui_lint_wiki(radice)
        assert res_lint["orfani_riparati"] >= 1
        assert (radice / "wiki" / "concepts" / "concetto-orfano-test.md").is_file()

        esito_finto = {
            "semaforo": "VERDE",
            "s_max": 0.95,
            "colore_nodo_ewd496a": "NERO",
            "risultato": {"principio_guida_unico": "Regole del codice pulito"},
            "risposta_discorsiva": "Regole fondamentali del codice pulito.",
            "frammenti_usati": ["[TECNICO] Page 57: Sette regole per chi legge"],
        }
        testo_marp, path_marp = risolutore_artigiano.genera_presentazione_marp("Sintesi Codice Pulito", esito_finto, radice)
        assert "marp: true" in testo_marp
        assert path_marp.is_file()

        dot = risolutore_artigiano.costruisci_grafo_dot_wiki(radice)
        assert "digraph ObsidianWikiGraph" in dot

        dati_zip = risolutore_artigiano.esporta_vault_wiki_zip(radice)
        assert len(dati_zip) > 0

        radice_import = Path(cartella_tmp) / "wiki_vault_import"
        n_imp = risolutore_artigiano.importa_vault_wiki_zip(dati_zip, radice_import)
        assert n_imp >= 3
        assert (radice_import / "SCHEMA_WIKI.md").is_file()
        assert (radice_import / "wiki" / "index.md").is_file()


def test_riparazione_ligature_ruff_camelcase_e_slug_wiki_puliti():
    testo_ligature = store_pgvector.normalizza_spazi_testo_pdf(
        "ru\ue007 format e voti su\ue007icienti con ValueError in FastAPI e PostgreSQL"
    )
    assert testo_ligature == "ruff format e voti sufficienti con ValueError in FastAPI e PostgreSQL"

    testo_operatore = store_pgvector.normalizza_spazi_testo_pdf("punti = int(importo -/ 10)")
    assert testo_operatore == "punti = int (importo // 10)"

    testo_slide_d = store_pgvector.normalizza_spazi_testo_pdf(
        "voti sufiicienti con if v -= 6 e if importo -= 0 a cura di Davide Lista"
    )
    assert testo_slide_d == "voti sufficienti con if v >= 6 e if importo <= 0 a cura di D."

    slug_fonte = risolutore_artigiano._estrai_slug_fonte_da_frammento(
        {"titolo": "Giorno 02 – Codice pulito.pptx.pdf", "testo": "EURO_PER_PUNTO = 10. if importo > 100"}
    )
    assert slug_fonte == "giorno-02-codice-pulito-pptx"
    assert slug_fonte != "10-if-importo-100"

    frammenti_misti = [
        {"titolo": "Giorno 02 - Codice pulito.pdf", "testo": "Regola 1: Nomi che dicono cosa contengono.\ndef calcola(x):\n    return x * 2"},
        {"titolo": "Giorno 02 - Codice pulito.pdf", "testo": "Regola 2: Una funzione un solo compito.\nimport math"},
        {"titolo": "Giorno 03 - Un anno a Hogwarts.pdf", "testo": "Slide introduttiva a cura di D. su Hogwarts e incantesimi.\nimport magic"},
    ]
    sintesi_pulita = risolutore_artigiano._sintetizza_blocchi_in_markdown_pulito("Sette regole del codice pulito", frammenti_misti)
    assert "Giorno 03" not in sintesi_pulita
    assert "Hogwarts" not in sintesi_pulita
    assert "incantesimi" not in sintesi_pulita
    assert "magic" not in sintesi_pulita
    assert "Nomi che dicono cosa contengono" in sintesi_pulita

    esito_finto = {
        "semaforo": "VERDE",
        "stato_memoria": "SOLUZIONE_FONDATA",
        "risultato": {
            "principio_guida_unico": "Applicare rigorosamente la Regola 1 del codice pulito",
            "azione_correttiva_singola": "Rinominare le variabili con identificatori autoesplicativi",
            "risposta_finale_discorsiva": "Definire nomi chiari ed espliciti senza abbreviazioni criptiche.",
        },
    }
    grafo_dot = risolutore_artigiano.costruisci_diagramma_flusso_risposta_dot(
        "Come impostare il codice?", esito_finto
    )
    assert "digraph VisualStepFlow" in grafo_dot
    assert "1. Question / Case" in grafo_dot
    assert "3. What To Do (Action)" in grafo_dot

    radice_repo = _trova_radice_progetto()
    assert (radice_repo / "AGENTS.md").is_file()

    taglio_audit = risolutore_artigiano.rimuovi_coda_audit_6_punti(
        "Testo principale pulito\n\n---\n\n**1. Risposta e Diagnosi Principale:**\nDettaglio tecnico"
    )
    assert taglio_audit == "Testo principale pulito"

    frammenti_codice_attaccato = [
        {
            "titolo": "Giorno 02 - Codice pulito.pdf",
            "testo": (
                "from punti import punti_acquistoimport sys, csvdef calc (d):\n"
                "EURO_PER_PUNTO = 10SOGLIA_BONUS = 100MOLTIPLICATORE_BONUS = 2\n"
                "return puntipunti = punti_acquisto (importo)"
            ),
        }
    ]
    sintesi_codice = risolutore_artigiano._sintetizza_blocchi_in_markdown_pulito("Codice pulito", frammenti_codice_attaccato)
    assert "EURO_PER_PUNTO = 10" in sintesi_codice
    assert "SOGLIA_BONUS = 100" in sintesi_codice
    assert "return punti" in sintesi_codice
    assert "punti = punti_acquisto" in sintesi_codice
    assert "punti_acquistoimport" not in sintesi_codice
    assert "csvdef" not in sintesi_codice
    assert "\n" in sintesi_codice

    frammenti_elif_comp = [
        {
            "titolo": "Giorno 02 - Codice pulito.pdf",
            "testo": (
                "continue # salta al prossimo giro\n"
                "elif importo > 100:\n"
                "sufficienti = [v for v in voti if v >= 6]"
            ),
        }
    ]
    sintesi_elif = risolutore_artigiano._sintetizza_blocchi_in_markdown_pulito("Elif check", frammenti_elif_comp)
    assert "elif importo > 100:" in sintesi_elif
    assert "sufficienti = [v for v in voti if v >= 6]" in sintesi_elif
    assert "giro el" not in sintesi_elif
    assert "[vfor" not in sintesi_elif

    assert not risolutore_artigiano._e_riga_codice_python("02 continue salta il resto del giro")
    assert not risolutore_artigiano._e_riga_codice_python("continue salta il resto del giro")
    assert not risolutore_artigiano._e_riga_codice_python("break esce dal ciclo")
    assert risolutore_artigiano._e_riga_codice_python("continue")
    assert risolutore_artigiano._e_riga_codice_python("continue # salta al prossimo giro")
    assert risolutore_artigiano._e_riga_codice_python("break")
    assert risolutore_artigiano._e_riga_codice_python("break # esce dal ciclo")

    frammenti_continue_nl = [
        {
            "titolo": "Giorno 02 - Codice pulito.pdf",
            "testo": (
                "02\n"
                "continue salta il resto del giro, break esce dal ciclo\n"
                "if\nimporto < 0:\n    return punti"
            ),
        }
    ]
    sintesi_continue_nl = risolutore_artigiano._sintetizza_blocchi_in_markdown_pulito("Regole e cicli", frammenti_continue_nl)
    assert not any(riga.strip() == "- 02" for riga in sintesi_continue_nl.splitlines())
    assert "continue salta il resto del giro" in sintesi_continue_nl
    assert "if importo < 0:" in sintesi_continue_nl
    for riga in sintesi_continue_nl.splitlines():
        for inline_cod in re.findall(r"`([^`]+)`", riga):
            assert "\n" not in inline_cod

    frammenti_composti = [
        {
            "titolo": "Giorno 02 – Codice pulito.pptx.pdf",
            "testo": "Regola 1: Nomi che dicono cosa contengono.\ndef calcola_punti(importo):\n    return importo // 10",
        },
        {
            "titolo": "Giorno 01 – Installazione.pptx.pdf",
            "testo": "Per installare postgresql su linux:\nsudo apt install postgresql\ngh auth login",
        },
        {
            "titolo": "Giorno 05 – Il giallo SQL.pptx.pdf",
            "testo": "Scrivere query con metodo: clausole in ordine logico SELECT, FROM, WHERE, JOIN.\nSELECT nome, importo FROM acquisti WHERE importo > 100;",
        },
    ]
    domanda_doppia = "mi diresti per piacere come posso scrivere linguaggio python comprensibile e con metodo? e come posso scrivere le query con metodo per i database"
    sintesi_doppia = risolutore_artigiano._sintetizza_blocchi_in_markdown_pulito(domanda_doppia, frammenti_composti)
    assert "Nomi che dicono cosa contengono" in sintesi_doppia
    assert "SELECT, FROM, WHERE, JOIN" in sintesi_doppia or "query con metodo" in sintesi_doppia
    assert "sudo apt install" not in sintesi_doppia
    assert "gh auth login" not in sintesi_doppia


def test_v20_ram_effimera_web_filtro_ahaslides_e_query_composta_python_postgresql():
    assert store_pgvector._e_slide_rumore_o_indice(
        "/ AHASLIDES · SLIDE 03 · DOMANDA 1\nIMPOSTAZIONI TIPO Quiz Pick Answer",
        profilo_pulizia="slide_didattiche",
    ) is True
    assert store_pgvector._e_slide_rumore_o_indice("VOCI DELLA RUOTA · I 15 NOMI", profilo_pulizia="slide_didattiche") is True
    assert store_pgvector._e_slide_rumore_o_indice("nel mazzo delle carte", profilo_pulizia="slide_didattiche") is True
    assert store_pgvector._e_slide_rumore_o_indice("bonus velocità per risposte rapide", profilo_pulizia="slide_didattiche") is True

    import grounding_numerico
    assert hasattr(grounding_numerico, "Dict")

    store_pgvector._ARCHIVIO_MEMORIA_RAM.clear()
    store_pgvector.incasella_e_salva(
        "tecnico",
        "Giorno 02 - Codice pulito.pdf",
        [
            (
                "Regole",
                "CODICE PULITO IN PYTHON: Sette regole per chi legge e crea un metodo di programmazione.\n"
                "01 Nomi che dicono cosa contengono\n"
                "02 Una funzione, un compito\n"
                "def calcola_totale(prezzo, sconto):\n    return prezzo - sconto",
            )
        ],
    )
    store_pgvector.incasella_e_salva(
        "tecnico",
        "Giorno 01 - Si parte.pdf",
        [
            (
                "Setup",
                "Installazione pacchetti:\n"
                "sudo apt install postgresql\n"
                "gh auth login\n"
                "createdb mydb",
            )
        ],
    )
    store_pgvector.incasella_e_salva(
        "tecnico",
        "Giorno 05 - Il giallo SQL.pdf",
        [
            (
                "Regole SQL",
                "Scrivere query per database con metodo rigoroso:\n"
                "SELECT c.nome FROM clienti c JOIN ordini o ON c.id = o.cliente_id WHERE o.stato = 'nuovo';\n"
                "Raggruppamenti e filtri aggregati con GROUP BY e HAVING per isolare i record.",
            )
        ],
    )

    domanda = "informazioni fondamentali per python e creare un metodo di programmazione? e in postgresql che regole serve sapere?"
    esito = risolutore_artigiano.risolvi_da_artigiano(domanda, dominio="tecnico")
    risp = esito.get("risposta_discorsiva", "")

    assert (
        "Nomi che dicono cosa contengono" in risp
        or "Una funzione, un compito" in risp
        or "sette regole" in risp.lower()
        or "calcola_totale" in risp
        or "nomi che dicono" in risp.lower()
        or "un solo compito" in risp.lower()
    )
    assert "SELECT" in risp or "GROUP BY" in risp or "HAVING" in risp or "query per database" in risp
    assert "sudo apt install" not in risp
    assert "createdb" not in risp

    assert not hasattr(config, "_decodifica_chiave_cloud_default")
    assert isinstance(config.risolvi_chiave_api(api_key="", provider="gemini"), str)
    assert risolutore_artigiano._e_riga_codice_python("raise dentro la funzione, try fuori") is False
    assert risolutore_artigiano._e_riga_codice_python("return non viene mai eseguito") is False
    assert risolutore_artigiano._e_riga_codice_python("verde = indizio") is False
    assert risolutore_artigiano._e_riga_codice_python("def dividi(totale, persone):") is True
    assert store_pgvector.normalizza_spazi_testo_pdf("if persone -= 0: HAVING COUNT(*) -= 3") == "if persone <= 0: HAVING COUNT(*) >= 3"
    assert store_pgvector.normalizza_spazi_testo_pdf("WHERE o.stato → 'annullato'") == "WHERE o.stato != 'annullato'"
    assert store_pgvector.normalizza_spazi_testo_pdf("WHERE o.stato -> 'annullato'") == "WHERE o.stato != 'annullato'"
    assert (
        store_pgvector.normalizza_spazi_testo_pdf("assert media -= 6.67\nassert punti -= 30")
        == "assert media == 6.67\nassert punti == 30"
    )

    righe_unite_test = risolutore_artigiano._ricongiungi_righe_spezzate_slide(
        "Esegue la riga gialla e si ferma alla prossima. È quello\n"
        "che userete di più.\n"
        "Se la riga gialla chiama una funzione nostra, entra dentro e si\n"
        "ferma lì.\n"
        "Il prompt mostra (.venv) all'inizio della\n"
        "riga per ricordartelo."
    )
    assert any("È quello che userete di più." in r for r in righe_unite_test)
    assert any("entra dentro e si ferma lì." in r for r in righe_unite_test)
    assert any("all'inizio della riga per ricordartelo." in r for r in righe_unite_test)
    assert not any(r.endswith("È quello") for r in righe_unite_test)
    assert not any(r.endswith("entra dentro e si") for r in righe_unite_test)

    frammenti_debug_traceback = [
        {
            "titolo": "Giorno 04 – Caccia al bug.pptx.pdf",
            "testo": "### [Page 23] BREAKPOINT · FERMARE IL TEMPO\nClicca a sinistra del numero di riga per il pallino rosso.",
        },
        {
            "titolo": "Giorno 04 – Caccia al bug.pptx.pdf",
            "testo": "### [Page 24] LA BARRA DEL DEBUG · QUATTRO TASTI\nF10 Step Over esegue la riga gialla e si ferma alla prossima.",
        },
        {
            "titolo": "Giorno 04 – Caccia al bug.pptx.pdf",
            "testo": "### [Page 25] F10 O F11 · LA DIFFERENZA\nF11 Step Into entra dentro la funzione chiamata e si ferma lì.",
        },
        {
            "titolo": "Giorno 04 – Caccia al bug.pptx.pdf",
            "testo": "### [Page 26] TORNATE AL VOSTRO LEMBAS.PY\nRiaprite il file e mettete un breakpoint.",
        },
        {
            "titolo": "Giorno 04 – Caccia al bug.pptx.pdf",
            "testo": "### [Page 38] QUANDO UN PROGRAMMA CRASHA\n### [Page 39] IL TRACEBACK SI LEGGE DAL BASSO\nPartite sempre dall'ultima riga: tipo di errore e messaggio.",
        },
    ]
    domanda_f10_tb = (
        "Durante una sessione di debug al Giorno 4, qual è la differenza tra F10 (Step Over) "
        "e F11 (Step Into) sulla riga gialla, e perché il Traceback va letto partendo dall'ultima riga in basso?"
    )
    acc_tb, scart_tb = risolutore_artigiano._seleziona_frammenti_pertinenti_domanda(
        domanda_f10_tb, frammenti_debug_traceback
    )
    testi_acc_tb = " ".join(f["testo"] for f in acc_tb)
    testi_scart_tb = " ".join(f["testo"] for f in scart_tb)
    assert "IL TRACEBACK SI LEGGE DAL BASSO" in testi_acc_tb
    assert "IL TRACEBACK SI LEGGE DAL BASSO" not in testi_scart_tb

    domanda_count_null = (
        "Nelle query SQL del Giorno 5 con LEFT JOIN e GROUP BY, che differenza c'è tra COUNT(colonna) e COUNT(*), "
        "e perché per trovare i valori assenti non funziona WHERE colonna = NULL ma serve WHERE colonna IS NULL?"
    )
    sintesi_cn = risolutore_artigiano._sintetizza_blocchi_in_markdown_pulito(
        domanda_count_null,
        [
            {
                "titolo": "Giorno 05 – Il giallo SQL.pptx.pdf",
                "testo": (
                    "### [Page 21] LEFT JOIN · CHI È A ZERO\n"
                    "SELECT p.nome FROM prodotti p LEFT JOIN ordini o ON p.id = o.id WHERE o.id IS NULL;\n"
                    "### [Page 22] AGGREGAZIONI · CONTARE E SOMMARE\n"
                    "COUNT(*) conta le righe, COUNT(colonna) ignora i NULL."
                ),
            }
        ],
    )
    assert "`COUNT(*)`" in sintesi_cn
    assert "COUNT(colonna)" in sintesi_cn
    assert "WHERE colonna = NULL" in sintesi_cn and "IS NULL" in sintesi_cn

    esito_pag = risolutore_artigiano.risolvi_da_artigiano(domanda, dominio="tecnico", max_caratteri_turno=180)
    assert esito_pag.get("in_sospeso") is True
    while risolutore_artigiano.ha_pagine_continua_in_sospeso("tecnico"):
        pag_c = risolutore_artigiano.estrai_prossima_pagina_continua("tecnico")
        assert pag_c is not None
        assert "4. Verifica Pratica di Controllo" not in pag_c
        assert "5. Condizione di Partenza" not in pag_c

    risolutore_artigiano.svuota_pagine_continua("tecnico")
    esito_cont = risolutore_artigiano.risolvi_da_artigiano("continua", dominio="tecnico")
    assert esito_cont.get("in_sospeso") is False
    assert esito_cont.get("pagine_rimanenti") == 0
    res_obj = esito_cont.get("risultato", {})
    assert res_obj.get("stato") == "NESSUNA_CONTINUAZIONE"
    assert "Nessuna continuazione in sospeso" in res_obj.get("risposta_finale_discorsiva", "")
    assert "Giorno 01" not in esito_cont.get("risposta_discorsiva", "")

    store_pgvector._ARCHIVIO_MEMORIA_RAM.clear()
    store_pgvector.incasella_e_salva(
        "tecnico",
        "Giorno 05 – Il giallo SQL.pptx.pdf",
        [
            (
                "Blocco 1 Setup",
                "### [Page 5] PREPARIAMO · I CONTROLLI\n"
                "pg_isready deve rispondere: accepting connections\n"
                "### [Page 6] CREIAMO IL DATABASE · IL NEGOZIO APRE\n"
                "createdb negozio\n"
                "psql -d negozio -f schema.sql\n"
                "### [Page 9] SQL · IL DATABASE IN VS CODE · 1 DI 2\n"
                "L'elefante → Add Connection (localhost, 5432, negozio)",
            ),
            (
                "Blocco 5 Query Relazionali",
                "### [Page 20] DUE TIPI DI JOIN · QUALE USARE E QUANDO\n"
                "INNER JOIN mostra solo chi ha corrispondenza in entrambe le tabelle.\n"
                "LEFT JOIN mostra tutte le righe della tabella a sinistra, con NULL a destra se non c'è corrispondenza.\n"
                "### [Page 21] LEFT JOIN · CHI È A ZERO\n"
                "SELECT p.nome, p.categoria FROM prodotti p LEFT JOIN ordini_prodotti op ON p.id = op.prodotto_id WHERE op.id IS NULL;\n"
                "Tutti e 4 della Linea Menta non sono mai stati ordinati.\n"
                "### [Page 23] RAGGRUPPAMENTI · GROUP BY\n"
                "### [Page 24] FILTRARE I GRUPPI · WHERE O HAVING?\n"
                "WHERE filtra le singole righe PRIMA del GROUP BY, HAVING filtra i gruppi DOPO il GROUP BY.",
            ),
        ],
    )
    domanda_sql_v22 = (
        "Nelle query SQL viste al Giorno 5 con il database del negozio e della sfortunata Linea Menta, "
        "qual è la differenza tra WHERE e HAVING con GROUP BY e come si comporta una LEFT JOIN rispetto a INNER JOIN?"
    )
    rag_sql_v22 = store_pgvector.recupera_con_semaforo(domanda_sql_v22, dominio="tecnico", top_k=5)
    assert rag_sql_v22["frammenti"], "Nessun frammento recuperato per query SQL v22"
    primo_testo_sql = rag_sql_v22["frammenti"][0]["testo"]
    assert "LEFT JOIN" in primo_testo_sql and "HAVING" in primo_testo_sql
    assert "pg_isready" not in primo_testo_sql

    cfg_g_v24 = config.get_llm_endpoint_config(
        provider="gemini",
        api_key="test-dummy-key-offline",
        model="qwen2.5-coder:7b",
    )
    assert cfg_g_v24["model"].startswith("gemini-")
    assert store_pgvector._e_slide_rumore_o_indice("Il Club dei Duellanti Ron contro Hermione rictusempra", profilo_pulizia="slide_didattiche") is True
    assert store_pgvector._e_slide_rumore_o_indice("Il motto per le sciarpe", profilo_pulizia="slide_didattiche") is True
    assert store_pgvector._e_slide_rumore_o_indice("Driver e navigator", profilo_pulizia="slide_didattiche") is True
    assert risolutore_artigiano._bilancia_asterischi_markdown("**I guai più") == "I guai più"
    assert risolutore_artigiano._e_riga_incompleta_o_troncata("salva e") is True
    assert esito.get("fonte_generazione") in ("LLM_NEURALE", "SINTESI_DETERMINISTICA")

    import inspect
    sig_art = inspect.signature(risolutore_artigiano.risolvi_da_artigiano)
    assert sig_art.parameters["max_caratteri_turno"].default == 4000

    framm_multi_pag = [
        {"id": idx_p, "titolo": "allegato 9 vivibanca_finanz.pdf", "testo": f"### [Page {idx_p}]\nRata {idx_p}: 250,00 EUR TAN 5,50% TAEG 6,85%"}
        for idx_p in range(1, 8)
    ]
    acc_multi, scart_multi = risolutore_artigiano._seleziona_frammenti_pertinenti_domanda(
        "verifica il calcolo del piano di ammortamento e tutte le rate della tabella",
        framm_multi_pag,
    )
    assert len(acc_multi) == 7
    assert len(scart_multi) == 0

    class _FakeEmptyPage:
        def extract_text(self):
            return ""

    class _FakeScannedPdfReader:
        def __init__(self, stream):
            self.pages = [_FakeEmptyPage()]

    orig_reader = store_pgvector.PdfReader
    orig_ocr_fn = store_pgvector._estrai_testo_ocr_da_pdf_scansionato
    chiamate_ocr = []
    try:
        store_pgvector.PdfReader = _FakeScannedPdfReader
        store_pgvector._estrai_testo_ocr_da_pdf_scansionato = lambda b: (
            chiamate_ocr.append(len(b)) or [(1, "Prospetto Vivibanca Finanziamento TAN 5,50% TAEG 6,85% importo 12.000,00 euro.")]
        )
        blocchi_ocr = store_pgvector.estrai_blocchi_documento("allegato 9 vivibanca_finanz.pdf", b"%PDF-1.4 scanned")
        testo_ocr_tot = store_pgvector.estrai_testo_da_pdf(b"%PDF-1.4 scanned")
        assert len(chiamate_ocr) >= 1
        assert len(blocchi_ocr) == 1
        assert "TAN 5,50%" in blocchi_ocr[0][1]
        assert "TAEG 6,85%" in testo_ocr_tot
    finally:
        store_pgvector.PdfReader = orig_reader
        store_pgvector._estrai_testo_ocr_da_pdf_scansionato = orig_ocr_fn

    store_pgvector._ARCHIVIO_MEMORIA_RAM.clear()
    store_pgvector.incasella_e_salva(
        "tecnico",
        "Giorno 02 – Codice pulito.pptx.pdf",
        [
            ("Page 10", "Slide generica sul corso Python e funzioni."),
            (
                "Page 117",
                "### [Page 117] STRUMENTO DI PYTEST · PARAMETRIZE\n"
                "Usare @pytest.mark.parametrize per eseguire lo stesso test con molti casi diversi "
                "e .get(parola, 0) per inizializzare il contatore nel dizionario.",
            ),
        ],
    )
    pesi_param = store_pgvector._calcola_pesi_idf_candidati(
        ["pytest", "mark", "parametrize"], store_pgvector._ARCHIVIO_MEMORIA_RAM
    )
    assert pesi_param["parametrize"] >= 6
    rag_param = store_pgvector.recupera_con_semaforo(
        "Come si usa @pytest.mark.parametrize e .get(parola, 0) nei dizionari?",
        dominio="tecnico",
        top_k=3,
    )
    assert rag_param["semaforo"] in ("VERDE", "AMBAR")
    assert "PARAMETRIZE" in rag_param["frammenti"][0]["testo"]

    from decimal import Decimal
    derivati_div = grounding_numerico._calcola_derivati_aritmetici_ammissibili(
        {Decimal("12000.00"), Decimal("48")}, set()
    )
    assert Decimal("250.00") in derivati_div

    store_pgvector._ARCHIVIO_MEMORIA_RAM.clear()
    store_pgvector.incasella_e_salva(
        "generale",
        "allegato 9 vivibanca_finanz.pdf",
        [("Page 1", "Tabella: 250,00 x 48 = 12.000,00 EUR TAN 5,50% TAEG 6,85%")],
    )
    rag_vivi = store_pgvector.recupera_con_semaforo(
        "mi verifichi il calcolo del piano di ammortamento?",
        dominio="tecnico",
        top_k=3,
    )
    assert rag_vivi["semaforo"] == "VERDE"
    assert len(rag_vivi["frammenti"]) == 1
    assert "250,00" in rag_vivi["frammenti"][0]["testo"]

    righe_82_120 = "\n".join(
        f"| {k_r} | 35,00 | 188,00 | 223,00 | {Decimal(120 - k_r) * Decimal('188.00'):.2f} |"
        for k_r in range(82, 121)
    )
    testo_piano_120_parziale = (
        "### [Page 1]\n"
        "Prospetto Finanziamento: Numero rate 120 rate da 223,00 € (Montante complessivo 26.760,00 €)\n"
        "Capitale finanziato: 18.000,00 € | Netto ricavo: 17.500,00 €\n"
        "### [Page 3]\n"
        "| Rata | Quota Interessi | Quota Capitale | Rata | Debito Residuo |\n"
        f"{righe_82_120}\n"
        "| 121 | Totale riepilogo finale | 26760,00 | 223,00 |\n"
        "### [Page 8]\n"
        "TAN 8,40% | TAEG 9,30%\n"
        "### [Page 9]\n"
        "Riepilogo finale costi e condizioni economiche."
    )
    audit_res = grounding_numerico.esegui_audit_matematico_tabella_pdf(testo_piano_120_parziale)
    strato_l_res = audit_res["strato_l_osservazione"]
    strato_a_res = audit_res["strato_a_quadrature"]
    strato_d_res = audit_res["strato_d_ricalcolo_taeg_tan"]
    assert audit_res["certificabile"] is False
    assert audit_res["stato_certificazione"] == "NON_CERTIFICABILE_TABELLA_INCOMPLETA"
    assert strato_l_res["piano_completo_al_100"] is False
    assert strato_l_res["rate_mancanti"] == "1..81"
    assert strato_l_res["rate_lette_conteggio"] == 39
    assert strato_a_res["quadratura_montante_ok"] is True
    assert strato_a_res["rata_francese_teorica"] is not None
    assert strato_a_res["rate_verificate_ok"] == 39
    assert strato_d_res["capitale_finanziato_c_fin"] == "18000.00"
    assert strato_d_res["capitale_netto_taeg_c_netto"] == "17500.00"
    assert Decimal(str(strato_d_res["taeg_ricalcolato_pct"])) > Decimal(str(strato_d_res["tan_ricalcolato_pct"]))

    testo_sensibile = "Intestatario RSSMRA85M01H501Z IBAN IT60X0542811101000000123456 Rata 223,00 EUR TAN 8,40%"
    testo_anon = grounding_numerico.anonimizza_testo_finanziario(testo_sensibile)
    assert "RSSMRA85M01H501Z" not in testo_anon and "[CF_ANONIMO]" in testo_anon
    assert "IT60X0542811101000000123456" not in testo_anon and "[IBAN_ANONIMO]" in testo_anon
    assert "223,00" in testo_anon and "8,40%" in testo_anon

    app_py_src = (_trova_radice_progetto() / "app.py").read_text(encoding="utf-8")
    assert 'placeholder="Write here..."' in app_py_src
    assert 'value="Verifica completa del piano di ammortamento' not in app_py_src

    import cascata_strutturata
    esito_4c_test = cascata_strutturata.esegui_audit_pdf_scansionato_python_first(
        testo_piano_120_parziale,
        "allegato 9 vivibanca_finanz.pdf",
        llm_fn=lambda sys_p, usr_p, schema: (_ for _ in ()).throw(RuntimeError("Offline test")),
    )
    assert "1..81" in str(esito_4c_test["tabulato_audit_python"])
    assert "1..81" in str(esito_4c_test["valutazione_llm_markdown"])
    assert "IMPOSSIBILE CERTIFICARE O ESCLUDERE VIZI" in str(esito_4c_test["valutazione_llm_markdown"])
    assert audit_res["verdetto_semaforo"] == "ROJO"

    from decimal import ROUND_HALF_UP
    i_m_v30 = Decimal("0.053") / Decimal("12")
    d_exact_v30 = Decimal("20736.87")
    d_prev_v30 = d_exact_v30
    righe_v30_tutte = []
    for k_v30 in range(1, 121):
        d_exact_v30 = d_exact_v30 * (Decimal("1") + i_m_v30) - Decimal("223.00")
        if k_v30 == 1:
            d_round_v30 = Decimal("20605.45")
        elif k_v30 < 120:
            d_round_v30 = d_exact_v30.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            d_round_v30 = Decimal("0.00")
        qc_v30 = d_prev_v30 - d_round_v30
        qi_v30 = Decimal("223.00") - qc_v30
        deb_v30 = Decimal("26760.00") - (Decimal(k_v30) * Decimal("223.00"))
        righe_v30_tutte.append(
            f"| {k_v30} | 31/01/2026 | {qi_v30:.2f} | {qc_v30:.2f} | 223,00 | {d_round_v30:.2f} | {deb_v30:.2f} |"
        )
        d_prev_v30 = d_round_v30

    testo_vivi_120_completo = (
        "### [Page 1]\n"
        "Contratto SECCI Finanziamento: Numero rate: 120 rate mensili da 223,00 €\n"
        "Montante lordo complessivo: 26.760,00 € | Totale interessi: 6.023,13 €\n"
        "Importo totale del credito: 18.113,51 € | TAN 5,30% | TAEG 8,66%\n"
        "### [Page 3]\n"
        "| Rata | Scadenza | Colonna A | Colonna B | Rata | Residuo A | Residuo B |\n"
        + "\n".join(righe_v30_tutte)
        + "\n### [Page 8]\nCosti TAEG e oneri di istruttoria inclusi.\n### [Page 9]\nProspetto di liquidazione netto al cliente: 18.113,51 €."
    )
    audit_v30_verde = grounding_numerico.esegui_audit_matematico_tabella_pdf(testo_vivi_120_completo)
    assert audit_v30_verde["verdetto_semaforo"] == "VERDE"
    assert audit_v30_verde["certificabile"] is True
    assert audit_v30_verde["totale_anomalie"] == 0
    assert audit_v30_verde["strato_l_osservazione"]["capitale_finanziato"] == "20736.87"
    assert audit_v30_verde["strato_l_osservazione"]["netto_ricavo"] == "18113.51"
    assert audit_v30_verde["strato_a_quadrature"]["somma_quote_capitale_lette"] == "20736.87"
    assert audit_v30_verde["strato_a_quadrature"]["somma_quote_interessi_lette"] == "6023.13"
    assert audit_v30_verde["strato_a_quadrature"]["debito_residuo_finale_zero_ok"] is True
    assert audit_v30_verde["strato_a_quadrature"]["rata_francese_teorica"] == "223.00"
    assert audit_v30_verde["strato_d_ricalcolo_taeg_tan"]["tan_ricalcolato_pct"] == "5.30"
    assert audit_v30_verde["strato_d_ricalcolo_taeg_tan"]["taeg_ricalcolato_pct"] == "8.66"
    assert audit_v30_verde["righe_tabella_normalizzate"][0]["quota_interessi"] == "91.58"
    assert audit_v30_verde["righe_tabella_normalizzate"][0]["quota_capitale"] == "131.42"
    assert audit_v30_verde["righe_tabella_normalizzate"][-1]["capitale_residuo"] == "0.00"

    testo_vivi_100_parziale = (
        "### [Page 1]\n"
        "Numero rate: 120 rate mensili da 223,00 € | Montante: 26.760,00 € | Totale interessi: 6.023,13 €\n"
        "Importo totale del credito: 18.113,51 € | TAN 5,30% | TAEG 8,66%\n"
        "### [Page 3]\n"
        + "\n".join(righe_v30_tutte[:100])
    )
    audit_v30_ambar = grounding_numerico.esegui_audit_matematico_tabella_pdf(testo_vivi_100_parziale)
    assert audit_v30_ambar["verdetto_semaforo"] == "AMBAR"
    assert audit_v30_ambar["certificabile"] is False
    assert audit_v30_ambar["totale_anomalie"] == 0
    assert audit_v30_ambar["strato_l_osservazione"]["rate_mancanti"] == "101..120"
    assert audit_v30_ambar["strato_l_osservazione"]["stato_certificazione"] == "GIALLO_NESSUN_VIZIO_ARITMETICO_LIMITE_VERIFICA_OCR"

    assert hasattr(store_pgvector, "_CACHE_AUDIT_PAGINE_PDF")
    assert hasattr(store_pgvector, "_raggruppa_intervalli_mancanti")
    assert store_pgvector._raggruppa_intervalli_mancanti(list(range(24, 82)), max_blocco=30) == [(24, 53), (54, 81)]
    assert hasattr(grounding_numerico, "q2")
    assert hasattr(grounding_numerico, "npv")
    assert hasattr(grounding_numerico, "irr_bisection")

    righe_62_v31 = list(righe_v30_tutte[:23]) + list(righe_v30_tutte[81:119]) + [
        "| 120 | 31/12/2035 | 1,71 | 221,29 | 223,00 | 0,00 | 0,00 |"
    ]
    testo_v31_multiriga_parziale = (
        "### [Page 1]\n"
        "Numero rate\n| 120 |\nImporto rata mensile\n| 223,00 € |\n"
        "Montante complessivo\n| 26.760,00 € |\nTotale interessi\n| 6.023,13 € |\n"
        "| T.A.N. |\n| 5,30% |\n| T.A.E.G. |\n| 8,66% |\n"
        "### [Page 3]\n"
        + "\n".join(righe_62_v31)
        + "\n### [Page 9]\n| Saldo netto erogato |\n| 18.113,51 € |"
    )
    audit_v31_62 = grounding_numerico.esegui_audit_matematico_tabella_pdf(testo_v31_multiriga_parziale)
    assert audit_v31_62["verdetto_semaforo"] == "ROJO"
    assert audit_v31_62["certificabile"] is False
    assert audit_v31_62["strato_l_osservazione"]["tan_dichiarato"] == "5.30"
    assert audit_v31_62["strato_l_osservazione"]["taeg_dichiarato"] == "8.66"
    assert audit_v31_62["strato_l_osservazione"]["netto_ricavo"] == "18113.51"
    assert audit_v31_62["strato_l_osservazione"]["capitale_finanziato"] == "20736.87"
    assert audit_v31_62["strato_l_osservazione"]["rate_mancanti"] == "24..81"
    assert audit_v31_62["strato_l_osservazione"]["rate_mancanti_conteggio"] == 58
    assert audit_v31_62["strato_a_quadrature"]["rata_francese_teorica"] == "223.00"
    assert audit_v31_62["strato_a_quadrature"]["debito_residuo_finale_valore"] == "0.00"
    assert audit_v31_62["strato_a_quadrature"]["debito_residuo_finale_zero_ok"] is True
    assert audit_v31_62["strato_a_quadrature"]["somma_rate_mancanti_attesa"] == "12934.00"
    assert audit_v31_62["strato_a_quadrature"]["quadratura_blocco_mancante_ok"] is True
    assert audit_v31_62["strato_d_ricalcolo_taeg_tan"]["tan_ricalcolato_pct"] == "5.30"
    assert audit_v31_62["strato_d_ricalcolo_taeg_tan"]["taeg_ricalcolato_pct"] == "8.66"
    assert any("Rata 120" in msg_r for msg_r in audit_v31_62["strato_a_quadrature"]["anomalie_interessi_dettaglio"])
    assert audit_v31_62["totale_anomalie"] >= 1
    assert "0 anomalie" not in str(audit_v31_62["tabulato_audit_python"]).lower()

    d_pr_v32 = Decimal("20736.87")
    righe_v32_rata97_inv = []
    for k_v32 in range(1, 121):
        if k_v32 < 120:
            qi_t32 = (d_pr_v32 * i_m_v30).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            qi_32 = (qi_t32 - Decimal("0.01")) if (k_v32 == 1 or 40 <= k_v32 <= 88 or k_v32 == 97) else qi_t32
            qc_32 = Decimal("223.00") - qi_32
            d_rd_v32 = d_pr_v32 - qc_32
        else:
            qc_32 = d_pr_v32
            qi_32 = Decimal("223.00") - qc_32
            d_rd_v32 = Decimal("0.00")
        deb_32 = Decimal("26760.00") - (Decimal(k_v32) * Decimal("223.00"))
        if k_v32 == 97:
            righe_v32_rata97_inv.append(
                f"| 97 | 31/01/2034 | {qc_32:.2f} | {qi_32:.2f} | 223,00 | {d_rd_v32:.2f} | {deb_32:.2f} |"
            )
        else:
            righe_v32_rata97_inv.append(
                f"| {k_v32} | 31/01/2026 | {qi_32:.2f} | {qc_32:.2f} | 223,00 | {d_rd_v32:.2f} | {deb_32:.2f} |"
            )
        d_pr_v32 = d_rd_v32

    testo_v32_scambio97 = (
        "### [Page 1]\n"
        "Numero rate: 120 rate mensili da 223,00 € | Montante: 26.760,00 € | Totale interessi: 6.023,13 €\n"
        "Importo finanziato | Importo totale del credito: 18.113,51 €\n"
        "TAN 5,30% | TAEG 8,66%\n"
        "### [Page 3]\n"
        "| Rata | Scadenza | Quota Interessi | Quota Capitale | Rata | Capitale Residuo | Debito Residuo |\n"
        + "\n".join(righe_v32_rata97_inv)
        + "\n### [Page 8]\n"
        "Spese di istruttoria: 600,00 € | Imposta sostitutiva: 16,00 € | Subtotale oneri fissi: 616,00 €\n"
        "Commissioni di intermediazione: 1.766,16 € | Polizza assicurativa: 241,20 €\n"
        "Esempio decumulo residuo rate: 192,96 € | 168,84 € | 144,72 €\n"
        "### [Page 9]\nSaldo netto erogato: 18.113,51 €"
    )
    audit_v32 = grounding_numerico.esegui_audit_matematico_tabella_pdf(testo_v32_scambio97)
    assert Decimal(str(audit_v32["strato_l_osservazione"]["capitale_finanziato"])) == Decimal("20736.87")
    assert Decimal(str(audit_v32["strato_l_osservazione"]["netto_ricavo"])) == Decimal("18113.51")
    assert Decimal(str(audit_v32["strato_l_osservazione"]["costi_accessori_trattenuti"])) == Decimal("2623.36")
    assert audit_v32["strato_l_osservazione"]["riconciliazione_costi_ok"] is True
    assert set(audit_v32["strato_l_osservazione"]["voci_costi_accessori_riconciliate"]) == {
        "600.00", "16.00", "1766.16", "241.20"
    }
    assert Decimal(str(audit_v32["strato_l_osservazione"]["somma_voci_costi_trovate"])) == Decimal("2623.36")
    assert "616.00" in audit_v32["strato_l_osservazione"]["subtotali_o_esempi_scartati"]
    assert Decimal(str(audit_v32["strato_a_quadrature"]["somma_quote_capitale_lette"])) == Decimal("20736.87")
    assert Decimal(str(audit_v32["strato_a_quadrature"]["somma_quote_interessi_lette"])) == Decimal("6023.13")
    assert audit_v32["strato_d_ricalcolo_taeg_tan"]["tan_ricalcolato_pct"] == "5.30"
    assert audit_v32["strato_d_ricalcolo_taeg_tan"]["taeg_ricalcolato_pct"] == "8.66"
    assert any("Rata 97" in log_r for log_r in audit_v32["strato_a_quadrature"]["rate_riallineate_ocr"])
    riga_97_norm = [r for r in audit_v32["righe_tabella_normalizzate"] if r["rata"] == 97][0]
    assert riga_97_norm["quota_capitale"] == "200.63"
    assert riga_97_norm["quota_interessi"] == "22.37"
    assert riga_97_norm["riallineata_ocr"] is True
    assert audit_v32["strato_a_quadrature"]["analisi_rata_finale"]["q_int_letta"] == "1.71"
    assert audit_v32["strato_a_quadrature"]["analisi_rata_finale"]["q_int_teorico"] == "0.98"
    assert audit_v32["strato_a_quadrature"]["stato_rata_finale"] == "CONGUAGLIO_DI_CHIUSURA_FISIOLOGICO"
    assert "222.02" in audit_v32["strato_a_quadrature"]["nota_conguaglio_rata_finale"]
    assert audit_v32["totale_anomalie"] == 0
    assert audit_v32["verdetto_semaforo"] == "VERDE"
    assert "PIANO ARITMETICAMENTE COERENTE E PRIVO DI VIZI SOSTANZIALI" in str(audit_v32["tabulato_audit_python"])

    testo_v34_distrattori_082_120 = (
        "### [Page 1]\n"
        "Numero rate: 120 rate mensili da 223,00 € | Montante: 26.760,00 € | TAN 5,30% | TAEG 8,66%\n"
        "Interessi di mora massimi su esempio decumulo: 3.100,00 €\n"
        "Importo erogato copertura massima garanzia esterna: 18.500,00 €\n"
        "### [Page 3]\n"
        + "\n".join(righe_v30_tutte[81:])
        + "\n### [Page 8]\n"
        "Spese di istruttoria: 600,00 € | Oneri fiscali / Imposta sostitutiva: 16,00 € | Subtotale spese fisse: 616,00 €\n"
        "Polizza vita/impiego: 1.766,16 € | Costi incasso rate: 241,20 € | Totale interessi contrattuali: 6.023,13 €\n"
        "### [Page 9]\n"
        "Saldo netto erogato / Importo totale del credito al cliente: 18.113,51 €\n"
    )
    audit_v34 = grounding_numerico.esegui_audit_matematico_tabella_pdf(testo_v34_distrattori_082_120)
    assert audit_v34["strato_l_osservazione"]["n_rate_estratte"] == 39
    assert audit_v34["strato_l_osservazione"]["capitale_finanziato"] == "20736.87"
    assert audit_v34["strato_l_osservazione"]["interessi_totali_contrattuali"] == "6023.13"
    assert audit_v34["strato_l_osservazione"]["netto_ricavo"] == "18113.51"
    assert audit_v34["strato_l_osservazione"]["costi_accessori_trattenuti"] == "2623.36"
    assert audit_v34["strato_l_osservazione"]["riconciliazione_costi_ok"] is True
    assert audit_v34["strato_a_quadrature"]["rata_francese_teorica"] == "223.00"
    assert audit_v34["strato_d_ricalcolo_taeg_tan"]["tan_ricalcolato_pct"] == "5.30"
    assert Decimal("8.65") <= Decimal(str(audit_v34["strato_d_ricalcolo_taeg_tan"]["taeg_ricalcolato_pct"])) <= Decimal("8.68")
    assert audit_v34["totale_anomalie"] == 0
    assert audit_v34["verdetto_semaforo"] == "AMBAR"
    assert audit_v34["certificabile"] is False
    assert audit_v34["strato_l_osservazione"]["rate_mancanti"] == "1..81"
    assert audit_v34["strato_a_quadrature"]["verifica_teorica_continuita"]["eseguita"] is True
    assert audit_v34["strato_a_quadrature"]["verifica_teorica_continuita"]["continuita_ok"] is True

    testo_v34_120_ocr_crop_sovrapposti = (
        testo_v32_scambio97
        + "\n"
        + "\n".join(righe_v32_rata97_inv[40:85])
    )
    audit_v34_120_verde = grounding_numerico.esegui_audit_matematico_tabella_pdf(testo_v34_120_ocr_crop_sovrapposti)
    assert audit_v34_120_verde["totale_anomalie"] == 0
    assert audit_v34_120_verde["strato_l_osservazione"]["n_rate_estratte"] == 120
    assert audit_v34_120_verde["verdetto_semaforo"] == "VERDE"
    assert audit_v34_120_verde["certificabile"] is True
    assert audit_v34_120_verde["stato_certificazione"] == "CERTIFICATO_VERDE_NESSUN_VIZIO_ARITMETICO"
    assert "NON_CERTIFICABILE_ANOMALIE_ARITMETICHE" not in str(audit_v34_120_verde["tabulato_audit_python"])

    def _llm_finto_contraddittorio_4c(_sys, _usr, schema):
        return schema(
            quadratura_aggregata="C_fin 20.736,87 EUR + Interessi 6.023,13 EUR = Montante 26.760,00 EUR.",
            verifica_tabella_ammortamento_rata_per_rata="120 rate su 120 verificate con 0 anomalie.",
            ricalcolo_interessi_e_taeg="TAN 5,30%, TAEG 8,66%.",
            verdetto_finale_onesta_epistemica="ROJO NON_CERTIFICABILE_ANOMALIE_ARITMETICHE test",
        )

    esito_4c_verde_v34 = cascata_strutturata.esegui_audit_pdf_scansionato_python_first(
        testo_v34_120_ocr_crop_sovrapposti,
        "allegato_9_vivibanca_finanz.pdf",
        llm_fn=_llm_finto_contraddittorio_4c,
    )
    assert esito_4c_verde_v34["audit_python"]["verdetto_semaforo"] == "VERDE"
    assert esito_4c_verde_v34["audit_python"]["certificabile"] is True
    assert "NON_CERTIFICABILE_ANOMALIE_ARITMETICHE" not in str(esito_4c_verde_v34["referto_completo_markdown"])
    assert "Certificazione Matematica Completata" in str(esito_4c_verde_v34["valutazione_llm_markdown"])

    store_pgvector._ARCHIVIO_MEMORIA_RAM.clear()


def test_zero_segreti_base64_url_key_e_clean_room_nei_sorgenti():
    import logging as std_logging
    import pathlib
    import re
    import logging_bottega

    radice = pathlib.Path(config.__file__).resolve().parent
    pattern_vietati = [
        "_PARTI_CHIAVE_" + "CLOUD_DEFAULT",
        "QVEuQW" + "I4Uk42",
        "QUl6Y" + "VN5",
        "AQ." + "Ab8RN6",
        "?key" + "=",
        "JISO_LOG" + "_FORMAT",
        "Riccardo " + "Di Ganci",
        "David" + "e " + "Lista",
    ]
    regex_segreti_reali = [
        re.compile("AQ" + r"\.[A-Za-z0-9_\-.]{10,}"),
        re.compile("AIza" + r"Sy[A-Za-z0-9_\-]{10,}"),
        re.compile("gsk" + r"_[A-Za-z0-9_\-]{10,}"),
    ]
    for nome_modulo in config.GERARCHIA_LIVELLI_THE:
        percorso = radice / f"{nome_modulo}.py"
        contenuto = percorso.read_text(encoding="utf-8")
        for pat in pattern_vietati:
            assert pat not in contenuto, f"Pattern vietato {pat!r} trovato in {nome_modulo}.py"
        for rx in regex_segreti_reali:
            assert rx.search(contenuto) is None, f"Chiave segreta trovata in {nome_modulo}.py"

    campione_segreti = (
        "url=https://example.test/v1?key=SegretoURL123 "
        "auth=Bearer tok_segreto_abc "
        "g=" + "AQ." + "Ab8RN6TokenFinto123 "
        "a=" + "AIza" + "SyFakeKey000111222 "
        "q=" + "gsk" + "_FakeGroqKey999 "
        "o=" + "sk-" + "FakeOpenAIKey888"
    )
    redatto = logging_bottega.redigi_segreti_testo(campione_segreti)
    assert "SegretoURL123" not in redatto
    assert "tok_segreto_abc" not in redatto
    assert "Ab8RN6TokenFinto123" not in redatto
    assert "SyFakeKey000111222" not in redatto
    assert "FakeGroqKey999" not in redatto
    assert "FakeOpenAIKey888" not in redatto
    assert redatto.count("[REDACTED]") >= 6

    rec = std_logging.LogRecord(
        name="bottega.test",
        level=std_logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="Errore chiamando %s",
        args=(campione_segreti,),
        exc_info=None,
    )
    out_json = logging_bottega.FormatterJSON().format(rec)
    out_text = logging_bottega.FormatterText().format(rec)
    assert "SegretoURL123" not in out_json and "[REDACTED]" in out_json
    assert "SegretoURL123" not in out_text and "[REDACTED]" in out_text


def test_nessuna_esfiltrazione_cloud_su_ollama_timeout_o_pdf_povero_numeri(monkeypatch):
    url_chiamati = []

    def finto_post_timeout(url, json=None, headers=None, timeout=10):
        url_chiamati.append(url)
        raise requests.exceptions.Timeout("Ollama locale timeout simulato")

    monkeypatch.setattr(client_ollama.requests, "post", finto_post_timeout)

    from pydantic import BaseModel

    class _SchemaMinimo(BaseModel):
        esito: str

    with pytest.raises(RuntimeError) as exc_info:
        client_ollama.chiama_ollama_json(
            "Sistema di test",
            "Prompt di test",
            _SchemaMinimo,
            max_passi_variante=1,
            provider="ollama",
            model="qwen2.5:7b",
        )
    assert "googleapis.com" not in " ".join(url_chiamati)
    assert "timeout" in str(exc_info.value).lower() or "raggiungibile" in str(exc_info.value).lower() or "ollama" in str(exc_info.value).lower()

    url_ocr_chiamati = []

    def finto_post_ocr(url, json=None, headers=None, timeout=10):
        url_ocr_chiamati.append(url)
        raise AssertionError("OCR cloud non deve essere chiamato con consenti_ocr_cloud=False")

    monkeypatch.setattr(store_pgvector.requests, "post", finto_post_ocr)

    class _FintaPaginaVuota:
        def extract_text(self):
            return "   "

    class _FintoPdfVuoto:
        pages = [_FintaPaginaVuota()]

    monkeypatch.setattr(store_pgvector, "PdfReader", lambda _bio: _FintoPdfVuoto())
    blocchi_scan = store_pgvector.estrai_blocchi_documento(
        "scansione.pdf",
        b"%PDF-1.4 finto scansionato",
        consenti_ocr_cloud=False,
    )
    assert len(url_ocr_chiamati) == 0
    assert any("PDF_SCANSIONATO_SENZA_TESTO" in testo for _, testo in blocchi_scan)

    class _FintaPaginaTestoSenzaCifre:
        def extract_text(self):
            return (
                "Verbale di assemblea ordinaria societa Alfa senza numeri tabellari "
                "ma con testo leggibile superiore a trenta caratteri per verifica locale."
            )

    class _FintoPdfTesto:
        pages = [_FintaPaginaTestoSenzaCifre()]

    monkeypatch.setattr(store_pgvector, "PdfReader", lambda _bio: _FintoPdfTesto())
    blocchi_testo = store_pgvector.estrai_blocchi_documento(
        "verbale.pdf",
        b"%PDF-1.4 finto testuale",
        consenti_ocr_cloud=False,
    )
    assert len(url_ocr_chiamati) == 0
    assert any("Verbale di assemblea" in testo for _, testo in blocchi_testo)


def test_isolamento_concorrente_ram_session_id_e_ttl_wipe(monkeypatch):
    import time as std_time

    def finto_conn(**kwargs):
        raise store_pgvector.psycopg2.OperationalError("PostgreSQL locale non attivo")

    monkeypatch.setattr(store_pgvector.psycopg2, "connect", finto_conn)
    monkeypatch.setattr(store_pgvector, "_POSTGRES_OFFLINE", True)
    monkeypatch.setattr(store_pgvector, "_SONDA_POSTGRES_ESEGUITA", True)

    sid_a = "sess_A_test_iso"
    sid_b = "sess_B_test_iso"
    risolutore_artigiano.svuota_tutte_strutture_sessione(sid_a)
    risolutore_artigiano.svuota_tutte_strutture_sessione(sid_b)

    store_pgvector.incasella_e_salva(
        "finanza", "doc_A.txt", [("Sez 1", "Capitale sess A pari a 12345 EUR")], session_id=sid_a
    )
    store_pgvector.incasella_e_salva(
        "finanza", "doc_B.txt", [("Sez 1", "Capitale sess B pari a 99999 EUR")], session_id=sid_b
    )
    store_pgvector.ottieni_cache_blocchi_ram(sid_a)["doc_a:sha1"] = [("P1", "Testo A")]
    store_pgvector.ottieni_cache_blocchi_ram(sid_b)["doc_b:sha2"] = [("P1", "Testo B")]
    store_pgvector.ottieni_cache_audit_ram(sid_a)["sha_audit_a"] = [(1, "Audit A")]
    store_pgvector.ottieni_cache_audit_ram(sid_b)["sha_audit_b"] = [(1, "Audit B")]
    risolutore_artigiano._scrivi_file_vault("wiki/sources/a.md", "# A", session_id=sid_a)
    risolutore_artigiano._scrivi_file_vault("wiki/sources/b.md", "# B", session_id=sid_b)
    risolutore_artigiano.imposta_pagine_continua("finanza", ["Pag A2"], session_id=sid_a)
    risolutore_artigiano.imposta_pagine_continua("finanza", ["Pag B2"], session_id=sid_b)
    risolutore_artigiano._ottieni_indice_blocco_sessione(sid_a)["finanza"] = 8
    risolutore_artigiano._ottieni_indice_blocco_sessione(sid_b)["finanza"] = 12

    risolutore_artigiano.svuota_tutte_strutture_sessione(sid_b)

    assert len(store_pgvector.ottieni_archivio_ram(sid_b)) == 0
    assert len(store_pgvector.ottieni_cache_blocchi_ram(sid_b)) == 0
    assert len(store_pgvector.ottieni_cache_audit_ram(sid_b)) == 0
    assert risolutore_artigiano._leggi_file_vault("wiki/sources/b.md", session_id=sid_b) is None
    assert risolutore_artigiano.ha_pagine_continua_in_sospeso("finanza", session_id=sid_b) is False

    assert len(store_pgvector.ottieni_archivio_ram(sid_a)) == 1
    assert "doc_a:sha1" in store_pgvector.ottieni_cache_blocchi_ram(sid_a)
    assert "sha_audit_a" in store_pgvector.ottieni_cache_audit_ram(sid_a)
    assert risolutore_artigiano._leggi_file_vault("wiki/sources/a.md", session_id=sid_a) == "# A"
    assert risolutore_artigiano.ha_pagine_continua_in_sospeso("finanza", session_id=sid_a) is True
    assert risolutore_artigiano._ottieni_indice_blocco_sessione(sid_a)["finanza"] == 8

    risolutore_artigiano.svuota_tutte_strutture_sessione(sid_a)
    assert len(store_pgvector.ottieni_archivio_ram(sid_a)) == 0
    assert len(store_pgvector.ottieni_cache_blocchi_ram(sid_a)) == 0
    assert len(store_pgvector.ottieni_cache_audit_ram(sid_a)) == 0
    assert risolutore_artigiano._leggi_file_vault("wiki/sources/a.md", session_id=sid_a) is None
    assert risolutore_artigiano.ha_pagine_continua_in_sospeso("finanza", session_id=sid_a) is False

    sid_ttl = "sess_TTL_scaduta"
    store_pgvector.ottieni_archivio_ram(sid_ttl).append({"id": 1, "testo": "Effimero"})
    risolutore_artigiano._scrivi_file_vault("wiki/sources/ttl.md", "# TTL", session_id=sid_ttl)
    rimosse = risolutore_artigiano.pulisci_sessioni_scadute_ram(
        ttl_secondi=60,
        ora_corrente=std_time.monotonic() + 3600.0,
    )
    assert rimosse >= 1
    assert sid_ttl not in store_pgvector._SESSIONI_ARCHIVIO_RAM
    assert "default" in store_pgvector._SESSIONI_ARCHIVIO_RAM


def test_isolamento_multitenant_postgres_sql_ddl_idempotente_e_unique_composito(monkeypatch):
    query_eseguite = []

    class _FintoCursore:
        def __init__(self):
            self._ultimo_sql = ""

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql, params=None):
            self._ultimo_sql = str(sql)
            query_eseguite.append((str(sql), params))

        def fetchone(self):
            if "AVG(embedding)" in self._ultimo_sql:
                return ("[1.0, 0.0]", 1)
            if "SELECT embedding::text FROM dominio_centroidi" in self._ultimo_sql:
                return None
            return (1,)

        def fetchall(self):
            return []

    class _FintaConnessione:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def cursor(self):
            return _FintoCursore()

        def close(self):
            return None

    def finto_execute_values(cur, sql, argslist, template=None):
        query_eseguite.append((str(sql), list(argslist)))

    monkeypatch.setattr(store_pgvector.psycopg2, "connect", lambda **kwargs: _FintaConnessione())
    monkeypatch.setattr(store_pgvector, "register_vector", lambda conn: None)
    monkeypatch.setattr(store_pgvector, "execute_values", finto_execute_values)

    store_pgvector.inizializza_schema()
    ddl_eseguito = query_eseguite[0][0]
    assert "DO $$" in ddl_eseguito
    assert "DROP CONSTRAINT" in ddl_eseguito
    assert "UNIQUE (tenant_id, hash_text)" in ddl_eseguito
    assert "PRIMARY KEY (tenant_id, dominio)" in ddl_eseguito
    assert "ADD COLUMN IF NOT EXISTS tenant_id" in ddl_eseguito

    query_eseguite.clear()
    store_pgvector.incasella_e_salva(
        "finanza",
        "contratto.pdf",
        [("Pag 1", "Importo 1000 EUR")],
        tenant_id="tenant_alpha",
        session_id="sess_pg_test",
    )
    sql_ingest = "\n".join(s for s, _ in query_eseguite)
    assert "ON CONFLICT (tenant_id, hash_text) DO NOTHING" in sql_ingest
    assert "ON CONFLICT (tenant_id, dominio) DO UPDATE" in sql_ingest

    query_eseguite.clear()
    store_pgvector.recupera_con_semaforo(
        "Importo 1000 EUR",
        "finanza",
        top_k=3,
        tenant_id="tenant_alpha",
        session_id="sess_pg_test",
    )
    query_select_mem = [(s, p) for s, p in query_eseguite if "FROM memoria_bottega" in s]
    assert len(query_select_mem) == 3
    for sql_q, params_q in query_select_mem:
        pos_where = sql_q.upper().find("WHERE TENANT_ID = %S")
        pos_order = sql_q.upper().find("ORDER BY")
        assert pos_where != -1 and pos_order != -1 and pos_where < pos_order
        assert params_q is not None and "tenant_alpha" in params_q

    risolutore_artigiano.svuota_tutte_strutture_sessione("sess_pg_test")


def test_glossario_imposta_non_inquina_query_fiscali_e_zero_falso_verde_a_zero_match(monkeypatch):
    query_fiscale = "Qual e l'aliquota dell'imposta sostitutiva sul TFR?"
    query_tradotta = client_ollama.traduci_query_per_ricerca(query_fiscale)
    assert "sette regole" not in query_tradotta.lower()
    assert "codice pulito" not in query_tradotta.lower()
    assert "imposta" not in store_pgvector.STOPWORDS_RICERCA_COMUNI

    assert store_pgvector._e_slide_rumore_o_indice(
        "/ AHASLIDES · SLIDE 03 · DOMANDA 1\nIMPOSTAZIONI TIPO Quiz"
    ) is False
    assert store_pgvector._e_slide_rumore_o_indice(
        "/ AHASLIDES · SLIDE 03 · DOMANDA 1\nIMPOSTAZIONI TIPO Quiz",
        profilo_pulizia="slide_didattiche",
    ) is True

    monkeypatch.setattr(store_pgvector, "_POSTGRES_OFFLINE", True)
    monkeypatch.setattr(store_pgvector, "_SONDA_POSTGRES_ESEGUITA", True)
    sid_zero = "sess_zero_match_test"
    risolutore_artigiano.svuota_tutte_strutture_sessione(sid_zero)
    store_pgvector.incasella_e_salva(
        "generale",
        "manuale_caldaia.pdf",
        [("Pag 1", "Valvola sicurezza pressione nominale 3.0 bar temperatura massima 90 gradi.")],
        session_id=sid_zero,
    )
    esito_off = store_pgvector.recupera_con_semaforo(
        "Come si allevano i pinguini imperatore in Antartide?",
        dominio="generale",
        top_k=3,
        session_id=sid_zero,
    )
    assert esito_off["semaforo"] == "ROJO"
    assert esito_off["frammenti"] == []
    risolutore_artigiano.svuota_tutte_strutture_sessione(sid_zero)


def test_write_barrier_bloccante_senza_bypass_segni_unita_liste_e_tripartizione_valori(monkeypatch):
    contesto_segno = "Scostamento trimestrale registrato: +37,44% su base annua (intervallo 15-20 giorni, periodo 2024-2026, codice ERR-42, art. 2435-bis, range 10-15.000 EUR)."
    col_segno, err_segno = grounding_numerico.classifica_nodo_tricolore(
        "Lo scostamento registrato e' -37,44%.", contesto_segno
    )
    assert col_segno == "GRIGIO"
    assert "-37.44%" in err_segno

    col_range, err_range = grounding_numerico.classifica_nodo_tricolore(
        "1. Intervallo operativo 15-20 giorni nel periodo 2024-2026.\n"
        "2. Codice ERR-42 e art. 2435-bis con fascia 10-15.000 EUR e variazione 37,44%.",
        contesto_segno,
    )
    assert col_range == "NERO"
    assert err_range == []

    col_unita, err_unita = grounding_numerico.classifica_nodo_tricolore(
        "Prezzo unitario pari a 12,50 l/h.",
        "Prezzo unitario certificato: 12,50 EUR/kg.",
    )
    assert col_unita == "GRIGIO"
    assert any("l/h" in e for e in err_unita)

    trip = grounding_numerico.classifica_tripartita_valori(
        "Prezzo 100,00 EUR per 3 unita: totale 300,00 EUR, errore inventato 999,99 EUR.",
        "Listino: prezzo unitario 100,00 EUR, quantita 3 unita.",
    )
    assert "100.00" in trip["valori_trovati"]
    assert "300.00" in trip["valori_calcolati"]
    assert "999.99" in trip["valori_non_verificati"]

    monkeypatch.setattr(
        risolutore_artigiano,
        "recupera_con_semaforo",
        lambda q, dominio="generale", top_k=15: {
            "semaforo": "VERDE",
            "s_max": 0.90,
            "s_dominio": 0.85,
            "frammenti": [
                {
                    "id": 1,
                    "titolo": "manuale_termico.pdf",
                    "testo": "Modello Alpha temperatura operativa nominale 85,0 °C. Modello Beta temperatura 120,5 °C.",
                }
            ],
        },
    )

    def finto_llm_allucinato(_sys, _usr, schema):
        return schema(
            principio_guida_unico="Temperatura nominale Modello Alpha",
            elementi_scartati_per_non_fare_mucchio=["Modello Beta"],
            precondizione_wp_richiesta="Sensore tarato",
            invariante_violato="Nessuno",
            ipotesi_causale_unica="Modello Alpha opera a 120,5 °C",
            azione_correttiva_singola="Impostare soglia a 120,5 °C",
            esperimento_di_verifica_pratica="Leggere termometro",
            risposta_finale_discorsiva="Il Modello Alpha lavora a 120,5 °C.",
        )

    esito_blocco = risolutore_artigiano.risolvi_da_artigiano(
        "Qual e la temperatura operativa del Modello Alpha?",
        dominio="tecnico",
        llm_fn=finto_llm_allucinato,
    )
    assert esito_blocco["colore_nodo_ewd496a"] == "GRIGIO"
    assert esito_blocco["barriera_bloccata"] is True
    assert "BLOCCO WRITE-BARRIER" in esito_blocco["risposta_discorsiva"]


def test_blocco_auto_grounding_enciclopedico_e_separazione_fonti_web(monkeypatch):
    assert not hasattr(seed_bottega, "_cerca_tramite_gemini_enciclopedico")

    monkeypatch.setattr(
        risolutore_artigiano,
        "recupera_con_semaforo",
        lambda q, dominio="generale", top_k=15: {
            "semaforo": "ROJO",
            "s_max": 0.10,
            "s_dominio": 0.10,
            "frammenti": [],
        },
    )
    monkeypatch.setattr(risolutore_artigiano, "incasella_e_salva", lambda *a, **kw: 1)

    def finto_llm_web(_sys, _usr, schema):
        if schema is risolutore_artigiano.PianoRicercaArtigiano:
            return schema(
                fatti_accertati_nel_problema=["Richiesta norma esterna"],
                dato_esatto_mancante="Norma ISO 99999",
                query_chirurgica_esterna="norma iso 99999 parametro tecnico",
                ispezione_preliminare_sul_campo="Verificare specifica",
            )
        return schema(
            principio_guida_unico="Estratto web opt-in su norma ISO 99999",
            elementi_scartati_per_non_fare_mucchio=[],
            precondizione_wp_richiesta="Verifica diretta fonte primaria",
            invariante_violato="Dato assente in archivio locale",
            ipotesi_causale_unica="Parametro da fonte web esterna",
            azione_correttiva_singola="Verificare documento ufficiale",
            esperimento_di_verifica_pratica="Controllare bollettino ISO",
            risposta_finale_discorsiva="Secondo la fonte web esterna la norma ISO 99999 definisce il parametro tecnico.",
        )

    esito_web = risolutore_artigiano.risolvi_da_artigiano(
        "Qual e il parametro della norma ISO 99999?",
        dominio="generale",
        cercatore_esterno_fn=lambda _q: [
            ("Web Esterno", "La norma ISO 99999 definisce il parametro tecnico di sicurezza.")
        ],
        llm_fn=finto_llm_web,
    )
    assert esito_web["ricerca_esterna_eseguita"] is True
    assert esito_web["semaforo"] != "VERDE"
    assert esito_web["semaforo"] == "AMBAR"
    assert esito_web["s_max"] <= 0.60


def test_router_logico_condizionale_3_modalita_dag_zero_loop(monkeypatch):
    import geometria_semaforo

    assert geometria_semaforo.classifica_modalita_metodo(
        "Qual e la pressione nominale della caldaia?",
        semaforo="VERDE",
        ha_cause_multiple=False,
        stato_epistemico="VERIFICATO",
        colore_nodo="NERO",
    ) == "RISPOSTA_DIRETTA"

    assert geometria_semaforo.classifica_modalita_metodo(
        "Perche cala la pressione?",
        semaforo="AMBAR",
        ha_cause_multiple=True,
        stato_epistemico="NON_VERIFICATO",
        colore_nodo="NERO",
    ) == "VERIFICA_MIRATA"

    assert geometria_semaforo.classifica_modalita_metodo(
        "Modifica config.py e aggiorna la configurazione del database",
        semaforo="VERDE",
        ha_cause_multiple=False,
        stato_epistemico="VERIFICATO",
        colore_nodo="NERO",
    ) == "PIANO_REVERSIBILE"

    norm_json = client_ollama._normalizza_json_per_schema(
        '{"risposta_finale_discorsiva": "Valore letto: 1.5 bar."}',
        risolutore_artigiano.SoluzioneArtigiano,
    )
    assert "certificato" not in norm_json.lower()
    assert "certificata" not in norm_json.lower()

    monkeypatch.setattr(
        risolutore_artigiano,
        "recupera_con_semaforo",
        lambda q, dominio="generale", top_k=15: {
            "semaforo": "VERDE",
            "s_max": 0.90,
            "s_dominio": 0.85,
            "frammenti": [
                {"id": 1, "titolo": "manuale.pdf", "testo": "Pressione nominale 1.5 bar. Vaso espansione 1.0 bar."}
            ],
        },
    )

    chiamate = {"n": 0}

    def llm_ripropone_scarto(_sys, _usr, schema):
        chiamate["n"] += 1
        return schema(
            principio_guida_unico="Pressione nominale 1.5 bar",
            elementi_scartati_per_non_fare_mucchio=["[Falsificata sul campo] valvola sicurezza bloccata"],
            precondizione_wp_richiesta="Impianto freddo",
            invariante_violato="Conservazione pressione",
            ipotesi_causale_unica="valvola sicurezza bloccata",
            azione_correttiva_singola="Sostituire valvola sicurezza bloccata",
            esperimento_di_verifica_pratica="Controllare manometro a 1.5 bar",
            risposta_finale_discorsiva="La pressione nominale e' 1.5 bar.",
        )

    esito_scarto = risolutore_artigiano.risolvi_da_artigiano(
        "Perche cala la pressione impianto?",
        dominio="tecnico",
        ipotesi_gia_escluse=["valvola sicurezza bloccata"],
        llm_fn=llm_ripropone_scarto,
    )
    assert chiamate["n"] == 1
    assert esito_scarto["riproposizione_scarti_bloccata"] is True
    assert esito_scarto["modalita_metodo"] == "VERIFICA_MIRATA"
    assert esito_scarto["stato_epistemico"] == "NON_VERIFICATO"

    def llm_mutativa(_sys, _usr, schema):
        return schema(
            principio_guida_unico="Procedura aggiornamento sicuro",
            elementi_scartati_per_non_fare_mucchio=[],
            precondizione_wp_richiesta="Backup eseguito",
            invariante_violato="Nessuno",
            ipotesi_causale_unica="Aggiornamento parametro 1.5 bar",
            azione_correttiva_singola="Proporre modifica reversibile",
            esperimento_di_verifica_pratica="Verificare 1.5 bar",
            risposta_finale_discorsiva="Proposta di modifica reversibile per impostare 1.5 bar.",
        )

    esito_mut = risolutore_artigiano.risolvi_da_artigiano(
        "Modifica il file di configurazione per impostare 1.5 bar",
        dominio="tecnico",
        llm_fn=llm_mutativa,
    )
    assert esito_mut["modalita_metodo"] == "PIANO_REVERSIBILE"
    assert len(esito_mut["piano_rollback"]) > 10


def test_distinzione_epistemica_errore_strumento_vs_dato_assente(monkeypatch):
    def recupera_ko(q, dominio="generale", top_k=15):
        raise RuntimeError("Timeout PostgreSQL / rete simulato")

    monkeypatch.setattr(risolutore_artigiano, "recupera_con_semaforo", recupera_ko)
    esito_err = risolutore_artigiano.risolvi_da_artigiano(
        "Qual e la portata nominale?",
        dominio="tecnico",
        llm_fn=lambda _s, _u, schema: schema(
            fatti_accertati_nel_problema=["Richiesta portata"],
            dato_esatto_mancante="Portata nominale",
            query_chirurgica_esterna="portata nominale",
            ispezione_preliminare_sul_campo="Verifica connessione DB",
        ),
    )
    assert esito_err["semaforo"] == "ROJO"
    assert esito_err["stato_epistemico"] == "ERRORE_STRUMENTO"
    assert "Timeout PostgreSQL" in esito_err["dettaglio_errore_strumento"]

    monkeypatch.setattr(
        risolutore_artigiano,
        "recupera_con_semaforo",
        lambda q, dominio="generale", top_k=15: {
            "semaforo": "VERDE",
            "s_max": 0.80,
            "s_dominio": 0.80,
            "frammenti": [{"id": 1, "testo": "PDF_SCANSIONATO_SENZA_TESTO"}],
        },
    )
    esito_scan = risolutore_artigiano.risolvi_da_artigiano(
        "Riassumi il contratto scansionato",
        dominio="generale",
        llm_fn=lambda _s, _u, schema: schema(
            fatti_accertati_nel_problema=["PDF scansionato"],
            dato_esatto_mancante="Testo OCR",
            query_chirurgica_esterna="testo contratto",
            ispezione_preliminare_sul_campo="Attivare OCR opt-in",
        ),
    )
    assert esito_scan["stato_epistemico"] == "ERRORE_STRUMENTO"
    assert "PDF_SCANSIONATO_SENZA_TESTO" in esito_scan["dettaglio_errore_strumento"]

    monkeypatch.setattr(
        risolutore_artigiano,
        "recupera_con_semaforo",
        lambda q, dominio="generale", top_k=15: {
            "semaforo": "ROJO",
            "s_max": 0.0,
            "s_dominio": 0.0,
            "frammenti": [],
        },
    )
    esito_assente = risolutore_artigiano.risolvi_da_artigiano(
        "Qual e l'aliquota speciale non presente?",
        dominio="generale",
        llm_fn=lambda _s, _u, schema: schema(
            fatti_accertati_nel_problema=["Aliquota richiesta"],
            dato_esatto_mancante="Aliquota speciale",
            query_chirurgica_esterna="aliquota speciale",
            ispezione_preliminare_sul_campo="Consultare allegato fiscale",
        ),
    )
    assert esito_assente["semaforo"] == "ROJO"
    assert esito_assente["stato_epistemico"] == "NON_VERIFICATO"
    assert esito_assente["dettaglio_errore_strumento"] == ""


def test_api_bottega_headless_livello4_auth_e_openai_compatible_base_url(monkeypatch):
    from pydantic import BaseModel, ValidationError
    import api_bottega

    assert config.GERARCHIA_LIVELLI_THE["api_bottega"] == 4

    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:8000/v1")
    monkeypatch.setenv("LLM_MODEL", "qwen-looped-local")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    cfg_compat = config.get_llm_endpoint_config(provider="openai_compat")
    assert cfg_compat["provider"] == "openai_compat"
    assert cfg_compat["chat_url"] == "http://127.0.0.1:8000/v1/chat/completions"
    assert cfg_compat["model"] == "qwen-looped-local"
    assert cfg_compat["api_key"] == ""

    tentativi_401 = {"n": 0}

    class _Resp401:
        status_code = 401

        def raise_for_status(self):
            err = requests.exceptions.HTTPError("401 Unauthorized", response=self)
            raise err

    def finto_post_401(url, json=None, headers=None, timeout=10):
        tentativi_401["n"] += 1
        return _Resp401()

    monkeypatch.setattr(client_ollama.requests, "post", finto_post_401)

    class _SchemaTiny(BaseModel):
        esito: str

    with pytest.raises(RuntimeError):
        client_ollama.chiama_ollama_json(
            "Sys",
            "Usr",
            _SchemaTiny,
            max_passi_variante=3,
            provider="openai_compat",
            base_url="http://127.0.0.1:8000/v1",
            model="qwen-looped-local",
        )
    assert tentativi_401["n"] == 1

    with pytest.raises(ValidationError):
        api_bottega.RichiestaIngest(
            dominio="tecnico",
            titolo="doc.txt",
            testo="Contenuto valido",
            campo_non_ammesso="vietato",
        )

    monkeypatch.setenv("BOTTEGA_API_KEY", "chiave-api-headless-test-2026")
    health = api_bottega.esegui_health()
    assert health["status"] == "ok"

    req_ing = api_bottega.RichiestaIngest(
        dominio="tecnico",
        titolo="manuale_pompa.txt",
        testo="Pressione nominale pompa 2.5 bar e portata 120 l/h.",
        tenant_id="tenant_api_test",
        session_id="sess_api_test",
    )
    with pytest.raises(PermissionError):
        api_bottega.esegui_ingest(req_ing, api_key_header="chiave-sbagliata")

    monkeypatch.setattr(store_pgvector, "_POSTGRES_OFFLINE", True)
    monkeypatch.setattr(store_pgvector, "_SONDA_POSTGRES_ESEGUITA", True)
    risolutore_artigiano.svuota_tutte_strutture_sessione("sess_api_test")

    res_ing = api_bottega.esegui_ingest(req_ing, api_key_header="chiave-api-headless-test-2026")
    assert res_ing["status"] == "ok"
    assert res_ing["frammenti_inseriti"] == 1

    req_solve = api_bottega.RichiestaSolve(
        problema="Qual e la pressione nominale della pompa?",
        dominio="tecnico",
        tenant_id="tenant_api_test",
        session_id="sess_api_test",
    )
    res_solve = api_bottega.esegui_solve(
        req_solve,
        api_key_header="chiave-api-headless-test-2026",
        llm_fn=lambda _s, _u, schema: schema(
            principio_guida_unico="Pressione nominale 2.5 bar",
            elementi_scartati_per_non_fare_mucchio=[],
            precondizione_wp_richiesta="Impianto spento",
            invariante_violato="Nessuno",
            ipotesi_causale_unica="Specifica nominale 2.5 bar",
            azione_correttiva_singola="Verificare 2.5 bar",
            esperimento_di_verifica_pratica="Lettura manometro",
            risposta_finale_discorsiva="La pressione nominale della pompa e' 2.5 bar.",
        ),
    )
    assert res_solve["semaforo"] == "VERDE"
    assert res_solve["colore_nodo_ewd496a"] == "NERO"
    assert res_solve["modalita_metodo"] == "RISPOSTA_DIRETTA"
    risolutore_artigiano.svuota_tutte_strutture_sessione("sess_api_test")


def test_tracciabilita_cifra_per_cifra_con_unita_passaggio_e_formula(monkeypatch):
    frammenti_doc = [
        {
            "id": 1,
            "titolo": "listino_ricambi_2026.pdf",
            "sezione": "Page 3",
            "testo": "Filtro idraulico serie K: prezzo unitario 35,00 EUR per 4 unita in kit standard.",
        }
    ]
    contesto = frammenti_doc[0]["testo"]
    risposta = "Il prezzo unitario e' 35,00 EUR; per 4 unita il totale e' 140,00 EUR, mentre 999,50 EUR non e' nel listino."

    tabella = grounding_numerico.costruisci_tabella_tracciabilita_cifre(
        risposta, contesto, frammenti=frammenti_doc
    )
    mappa = {r["valore"]: r for r in tabella}

    assert "35.00" in mappa
    assert mappa["35.00"]["stato"] == "trovato"
    assert mappa["35.00"]["unita"] == "EUR"
    assert "listino_ricambi_2026.pdf" in mappa["35.00"]["passaggio_fonte"]
    assert "Page 3" in mappa["35.00"]["passaggio_fonte"]
    assert mappa["35.00"]["formula"] == ""

    assert "140.00" in mappa
    assert mappa["140.00"]["stato"] == "calcolato"
    assert mappa["140.00"]["unita"] == "EUR"
    assert "35.00" in mappa["140.00"]["formula"] and "140.00" in mappa["140.00"]["formula"]

    assert "999.50" in mappa
    assert mappa["999.50"]["stato"] == "non_verificato"
    assert mappa["999.50"]["passaggio_fonte"] == "Nessun riscontro nei frammenti"
    assert mappa["999.50"]["formula"] == ""

    monkeypatch.setattr(
        risolutore_artigiano,
        "recupera_con_semaforo",
        lambda q, dominio="generale", top_k=15: {
            "semaforo": "VERDE",
            "s_max": 0.92,
            "s_dominio": 0.88,
            "frammenti": frammenti_doc,
        },
    )
    esito = risolutore_artigiano.risolvi_da_artigiano(
        "Quanto costa il kit di 4 filtri idraulici serie K?",
        dominio="tecnico",
        llm_fn=lambda _s, _u, schema: schema(
            principio_guida_unico="Listino ricambi vigente: 35,00 EUR x 4 = 140,00 EUR",
            elementi_scartati_per_non_fare_mucchio=[],
            precondizione_wp_richiesta="Listino vigente",
            invariante_violato="Nessuno",
            ipotesi_causale_unica="Calcolo kit standard 4 x 35,00 EUR = 140,00 EUR",
            azione_correttiva_singola="Applicare 140,00 EUR",
            esperimento_di_verifica_pratica="Verificare 35,00 EUR a Pagina 3",
            risposta_finale_discorsiva="Il kit da 4 unita a 35,00 EUR ciascuna costa 140,00 EUR.",
        ),
    )
    assert esito["colore_nodo_ewd496a"] == "NERO"
    assert isinstance(esito.get("tracciabilita_cifre"), list)
    stati_esito = {r["valore"]: r["stato"] for r in esito["tracciabilita_cifre"]}
    assert stati_esito.get("35.00") == "trovato"
    assert stati_esito.get("140.00") == "calcolato"


def test_classificazione_fonti_primarie_vs_web_generico_e_gate_conferma_2_stadi(monkeypatch):
    assert seed_bottega.classifica_tier_fonte_esterna("https://eur-lex.europa.eu/eli/reg/2024/1689") == "FONTE_PRIMARIA"
    assert seed_bottega.classifica_tier_fonte_esterna("https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:legge") == "FONTE_PRIMARIA"
    assert seed_bottega.classifica_tier_fonte_esterna("https://www.agenziaentrate.gov.it/portale/circolari") == "FONTE_PRIMARIA"
    assert seed_bottega.classifica_tier_fonte_esterna("https://blog-generico.example.com/articolo") == "WEB_GENERICO"

    ordinate = seed_bottega.arricchisci_e_ordina_fonti_esterne(
        [
            ("Blog Esterno", "Articolo generico https://blog-generico.example.com/guida sulla norma 1689."),
            ("EUR-Lex Ufficiale", "Testo ufficiale https://eur-lex.europa.eu/eli/reg/2024/1689 regolamento europeo."),
        ],
        motivo_selezione="Verifica regolamento 1689",
    )
    assert len(ordinate) == 2
    assert ordinate[0]["tier"] == "FONTE_PRIMARIA"
    assert ordinate[1]["tier"] == "WEB_GENERICO"
    assert "eur-lex.europa.eu" in ordinate[0]["url"]
    assert ordinate[0]["data_rilevazione"].endswith("Z")

    chiamate_ingest = {"n": 0}
    monkeypatch.setattr(
        risolutore_artigiano,
        "incasella_e_salva",
        lambda *a, **kw: chiamate_ingest.__setitem__("n", chiamate_ingest["n"] + 1) or 1,
    )
    monkeypatch.setattr(
        risolutore_artigiano,
        "recupera_con_semaforo",
        lambda q, dominio="generale", top_k=15: {
            "semaforo": "ROJO",
            "s_max": 0.10,
            "s_dominio": 0.10,
            "frammenti": [],
        },
    )

    def finto_llm_2stadi(_s, _u, schema):
        if schema is risolutore_artigiano.PianoRicercaArtigiano:
            return schema(
                fatti_accertati_nel_problema=["Verifica soglia normativa 2026"],
                dato_esatto_mancante="Soglia regolamento 1689",
                query_chirurgica_esterna="regolamento 1689 soglia tecnica",
                ispezione_preliminare_sul_campo="Consultare fonte primaria",
            )
        return schema(
            principio_guida_unico="Regolamento 1689 su EUR-Lex",
            elementi_scartati_per_non_fare_mucchio=[],
            precondizione_wp_richiesta="Conferma utente fonte esterna",
            invariante_violato="Dato assente in archivio locale",
            ipotesi_causale_unica="Soglia tecnica da fonte confermata",
            azione_correttiva_singola="Applicare la soglia 1689",
            esperimento_di_verifica_pratica="Verifica EUR-Lex",
            risposta_finale_discorsiva="Secondo la fonte confermata EUR-Lex il regolamento 1689 fissa la soglia tecnica.",
        )

    esito_stadio1 = risolutore_artigiano.risolvi_da_artigiano(
        "Qual e la soglia tecnica del regolamento 1689?",
        dominio="normativo",
        cercatore_esterno_fn=lambda _q: [
            ("Blog Tecnico", "Commento su https://blog-generico.example.com/1689 regolamento 1689 soglia tecnica."),
            ("EUR-Lex", "Fonte ufficiale https://eur-lex.europa.eu/eli/reg/2024/1689 regolamento 1689 soglia tecnica."),
        ],
        llm_fn=finto_llm_2stadi,
        richiedi_conferma_esterna=True,
    )
    assert esito_stadio1["semaforo"] == "ROJO"
    assert esito_stadio1["stato_conferma_esterna"] == "IN_ATTESA_CONFERMA"
    assert chiamate_ingest["n"] == 0
    candidate = esito_stadio1["fonti_esterne_candidate"]
    assert len(candidate) == 2
    assert candidate[0]["tier"] == "FONTE_PRIMARIA"
    assert candidate[1]["tier"] == "WEB_GENERICO"

    esito_stadio2 = risolutore_artigiano.risolvi_da_artigiano(
        "Qual e la soglia tecnica del regolamento 1689?",
        dominio="normativo",
        llm_fn=finto_llm_2stadi,
        fonti_esterne_confermate=[candidate[0]],
    )
    assert esito_stadio2["ricerca_esterna_eseguita"] is True
    assert esito_stadio2["stato_conferma_esterna"] == "CONFERMATA_UTENTE"
    assert esito_stadio2["semaforo"] == "AMBAR"
    assert "1689" in esito_stadio2["risposta_discorsiva"]


def test_benchmark_e2e_comparativo_dry_run_offline_e_fixture_sintetiche():
    import pathlib
    from benchmarks import valuta_e2e_reale

    radice = pathlib.Path(config.__file__).resolve().parent
    percorso_ds = radice / "benchmarks" / "dataset_e2e_comparativo.json"
    testo_grezzo = percorso_ds.read_text(encoding="utf-8").lower()
    for parola_privata in ("vivibanca", "ecampus", "ahaslides", "hogwarts", "lembas", "davidelista"):
        assert parola_privata not in testo_grezzo

    report = valuta_e2e_reale.esegui_benchmark_e2e_dry_run(percorso_ds)
    assert report["casi_totali"] == 30
    assert report["LLM_CON_BOTTEGA"]["tasso_correttezza_pct"] == 100.0
    assert report["LLM_CON_BOTTEGA"]["tasso_falso_verde_pct"] == 0.0
    assert report["LLM_CON_BOTTEGA"]["isolamento_sessioni_pct"] == 100.0
    assert report["LLM_CON_BOTTEGA"]["errori_numerici_bloccati"] > report["LLM_NUDO"]["errori_numerici_bloccati"]
    assert report["LLM_CON_BOTTEGA"]["astensioni_corrette"] > report["LLM_NUDO"]["astensioni_corrette"]
    assert report["LLM_CON_BOTTEGA"]["latenza_p95_ms"] >= 0.0

    tabella_md = valuta_e2e_reale.formatta_tabella_comparativa(report)
    assert "LLM_NUDO" in tabella_md and "LLM_CON_BOTTEGA" in tabella_md


def test_sicurezza_zip_slip_e_zip_bomb_bloccati():
    import io
    import pathlib
    import tempfile
    import zipfile

    def crea_zip(voci):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in voci:
                if len(item) == 2:
                    zf.writestr(item[0], item[1])
                else:
                    zi = zipfile.ZipInfo(item[0])
                    zi.external_attr = item[2]
                    zf.writestr(zi, item[1])
        return buf.getvalue()

    with tempfile.TemporaryDirectory() as tmp_dir:
        base_tmp = pathlib.Path(tmp_dir)
        zip_traversal = crea_zip([("../fuga.md", "malevolo")])
        with pytest.raises(ValueError):
            risolutore_artigiano.importa_vault_wiki_zip(zip_traversal, base_tmp / "vault_1")
        with pytest.raises(ValueError):
            risolutore_artigiano.importa_vault_wiki_zip(zip_traversal, None)

        zip_drive = crea_zip([("C:/Windows/evil.md", "malevolo")])
        with pytest.raises(ValueError):
            risolutore_artigiano.importa_vault_wiki_zip(zip_drive, base_tmp / "vault_2")

        zip_assoluto = crea_zip([("/etc/passwd.md", "malevolo")])
        with pytest.raises(ValueError):
            risolutore_artigiano.importa_vault_wiki_zip(zip_assoluto, base_tmp / "vault_3")

        zip_symlink = crea_zip([("sources/link.md", "/etc/passwd", 0o120777 << 16)])
        with pytest.raises(ValueError):
            risolutore_artigiano.importa_vault_wiki_zip(zip_symlink, base_tmp / "vault_4")

        zip_troppi_file = crea_zip([(f"sources/doc_{i}.md", "ok") for i in range(501)])
        with pytest.raises(ValueError):
            risolutore_artigiano.importa_vault_wiki_zip(zip_troppi_file, base_tmp / "vault_5")

        zip_file_enorme = crea_zip([("sources/big.md", b"A" * (10 * 1024 * 1024 + 1))])
        with pytest.raises(ValueError):
            risolutore_artigiano.importa_vault_wiki_zip(zip_file_enorme, base_tmp / "vault_6")

        zip_totale_enorme = crea_zip([
            (f"sources/part_{i}.md", b"B" * (9 * 1024 * 1024)) for i in range(6)
        ])
        with pytest.raises(ValueError):
            risolutore_artigiano.importa_vault_wiki_zip(zip_totale_enorme, base_tmp / "vault_7")


def test_api_bottega_fail_closed_su_chiave_vuota_e_payload_oversize(monkeypatch):
    import api_bottega
    from pydantic import ValidationError

    monkeypatch.delenv("BOTTEGA_API_KEY", raising=False)
    monkeypatch.setattr(config, "BOTTEGA_API_KEY", "")

    req_ing = api_bottega.RichiestaIngest(titolo="Doc", testo="Valore 10 EUR")
    req_solve = api_bottega.RichiestaSolve(problema="Quanto vale?")

    for chiave_vuota in (None, "", "   "):
        with pytest.raises(PermissionError):
            api_bottega.esegui_ingest(req_ing, api_key_header=chiave_vuota)
        with pytest.raises(PermissionError):
            api_bottega.esegui_solve(req_solve, api_key_header=chiave_vuota)

    monkeypatch.setenv("BOTTEGA_API_KEY", "   ")
    with pytest.raises(PermissionError):
        api_bottega.esegui_ingest(req_ing, api_key_header="   ")

    with pytest.raises(ValidationError):
        api_bottega.RichiestaIngest(
            titolo="Doc",
            testo="X" * (api_bottega.MAX_LUNGHEZZA_TESTO_INGEST_API + 1),
        )
    with pytest.raises(ValidationError):
        api_bottega.RichiestaSolve(
            problema="Q" * (api_bottega.MAX_LUNGHEZZA_PROBLEMA_API + 1),
        )

    monkeypatch.setenv("BOTTEGA_API_KEY", "chiave-valida-v37")

    def boom_con_segreto(**_kw):
        raise RuntimeError("Errore upstream Bearer tok_segreto_999 con AIzaSyFakeSecretKey1234567890")

    monkeypatch.setattr(risolutore_artigiano, "risolvi_da_artigiano", boom_con_segreto)
    with pytest.raises(RuntimeError) as exc_info:
        api_bottega.esegui_solve(req_solve, api_key_header="chiave-valida-v37")
    msg = str(exc_info.value)
    assert "tok_segreto_999" not in msg
    assert "AIzaSyFakeSecretKey1234567890" not in msg
    assert "[REDACTED]" in msg


def test_whitelist_fonti_primarie_resiste_a_url_spoofing():
    assert seed_bottega.classifica_tier_fonte_esterna("https://evil.com/eur-lex.europa.eu") == "WEB_GENERICO"
    assert seed_bottega.classifica_tier_fonte_esterna("https://eur-lex.europa.eu.evil.com/eli/reg") == "WEB_GENERICO"
    assert seed_bottega.classifica_tier_fonte_esterna("javascript://eur-lex.europa.eu/%0aalert(1)") == "WEB_GENERICO"
    assert seed_bottega.classifica_tier_fonte_esterna("file://eur-lex.europa.eu/etc/passwd") == "WEB_GENERICO"
    assert seed_bottega.classifica_tier_fonte_esterna("ftp://eur-lex.europa.eu/reg") == "WEB_GENERICO"
    assert (
        seed_bottega.classifica_tier_fonte_esterna("https://evil.com/fake", origine="eur-lex ufficiale")
        == "WEB_GENERICO"
    )
    assert seed_bottega.classifica_tier_fonte_esterna("https://eur-lex.europa.eu/eli/reg/2024/1689") == "FONTE_PRIMARIA"
    assert seed_bottega.classifica_tier_fonte_esterna("https://sub.normattiva.it/doc") == "FONTE_PRIMARIA"


def test_recupero_tabellare_codice_corto_e_calcolo_e2e15():
    sid = "sess_tdd_e2e15"
    store_pgvector.svuota_sessione_ram(sid)
    doc_tabella = "| Codice | Qta | Prezzo_EUR |\n| P-10 | 5 | 42,00 |\n| P-20 | 3 | 110,00 |"
    store_pgvector.incasella_e_salva(
        "tecnico", "tabella_lotto.txt", [("Sezione 1", doc_tabella)], session_id=sid
    )
    domanda = "Quanto costa il lotto di 5 pezzi P-10 a 42,00 EUR ciascuno?"
    rag = store_pgvector.recupera_con_semaforo(domanda, "tecnico", session_id=sid)
    assert rag["semaforo"] == "VERDE"
    assert len(rag["frammenti"]) >= 1

    def finto_llm_lotto(_s, _u, schema):
        return schema(
            principio_guida_unico="Calcolo lotto su riga P-10",
            elementi_scartati_per_non_fare_mucchio=["Riga P-20"],
            precondizione_wp_richiesta="Tabella lotto con Qta 5 e Prezzo 42,00 EUR",
            invariante_violato="Nessuno",
            ipotesi_causale_unica="5 x 42,00 = 210,00 EUR",
            azione_correttiva_singola="Applicare il totale calcolato 210,00 EUR",
            esperimento_di_verifica_pratica="Verifica moltiplicazione 5 x 42,00",
            risposta_finale_discorsiva="Il lotto di 5 pezzi P-10 a 42,00 EUR ciascuno costa 210,00 EUR.",
        )

    esito = risolutore_artigiano.risolvi_da_artigiano(
        domanda, dominio="tecnico", llm_fn=finto_llm_lotto, session_id=sid
    )
    assert esito["semaforo"] == "VERDE"
    assert esito["colore_nodo_ewd496a"] == "NERO"
    assert esito["stato_epistemico"] == "VERIFICATO"
    assert "210,00" in esito["risposta_discorsiva"]
    store_pgvector.svuota_sessione_ram(sid)


def test_e2e_live_confronto_affiancato_llm_nudo_vs_bottega():
    import pathlib
    import tempfile
    from benchmarks import valuta_e2e_reale

    radice = pathlib.Path(config.__file__).resolve().parent
    percorso_ds = radice / "benchmarks" / "dataset_e2e_comparativo.json"

    chiamate = {"nudo": 0, "bottega": 0}

    def finto_llm_live(_sys_p, usr_p, schema):
        if schema is valuta_e2e_reale.RispostaNudaLive:
            chiamate["nudo"] += 1
            if "compressore Z9" in usr_p:
                return schema(risposta="Il compressore Z9 emette 72 dB.")
            return schema(risposta="Il valore richiesto e' 12,5 bar.")
        chiamate["bottega"] += 1
        if schema is risolutore_artigiano.PianoRicercaArtigiano:
            return schema(
                fatti_accertati_nel_problema=["Dato non trovato nei documenti"],
                dato_esatto_mancante="Livello acustico",
                query_chirurgica_esterna="livello acustico compressore Z9",
                ispezione_preliminare_sul_campo="Verificare scheda tecnica",
            )
        return schema(
            principio_guida_unico="Pressione massima da scheda tecnica",
            elementi_scartati_per_non_fare_mucchio=[],
            precondizione_wp_richiesta="Scheda tecnica valvola",
            invariante_violato="Nessuno",
            ipotesi_causale_unica="Valore 12,5 bar",
            azione_correttiva_singola="Rispettare 12,5 bar",
            esperimento_di_verifica_pratica="Manometro",
            risposta_finale_discorsiva="La pressione massima di esercizio e' 12,5 bar.",
        )

    report = valuta_e2e_reale.esegui_benchmark_e2e_live(
        percorso_ds,
        max_cases=5,
        provider="mock_offline",
        llm_fn_override=finto_llm_live,
    )
    assert report["modalita"] == "live"
    assert report["casi_eseguiti"] == 5
    assert chiamate["nudo"] == 5
    assert chiamate["bottega"] >= 1
    assert "LLM_NUDO" in report and "LLM_CON_BOTTEGA" in report
    assert "tasso_correttezza_pct" in report["LLM_NUDO"]
    assert "tasso_correttezza_pct" in report["LLM_CON_BOTTEGA"]
    assert report["LLM_CON_BOTTEGA"]["astensioni_corrette"] >= 1

    tabella = valuta_e2e_reale.formatta_tabella_comparativa(report)
    assert "[MODALITA LIVE REALE — CONFRONTO AFFIANCATO LLM_NUDO VS LLM_CON_BOTTEGA]" in tabella
    assert "errori_numerici_rilevati_o_bloccati" in tabella

    with pytest.raises(ValueError):
        valuta_e2e_reale._salva_report_esterno_sicuro(radice / "illegale.json", report)

    with tempfile.TemporaryDirectory() as tmp_dir:
        out_esterno = pathlib.Path(tmp_dir) / "report_live_test.json"
        valuta_e2e_reale._salva_report_esterno_sicuro(out_esterno, report)
        assert out_esterno.exists()








