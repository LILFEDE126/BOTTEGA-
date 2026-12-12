#!/usr/bin/env python3
"""Ring 0 (THE Foundations) English QA suite: config, logging_bottega, anatomia_ast."""

from datetime import datetime, timezone
from decimal import Decimal
import io
import json
import logging
import logging.handlers
import sys
from types import MappingProxyType, SimpleNamespace

import pytest

import anatomia_ast
import config
import logging_bottega


def test_config_threshold_invariants_and_immutability():
    assert 0.0 <= config.TAU_DOMINIO <= config.TAU_BASSO <= config.TAU_ALTO <= 1.0
    assert config.RRF_K >= 1
    assert isinstance(config.GERARCHIA_LIVELLI_THE, MappingProxyType)
    assert len(config.GERARCHIA_LIVELLI_THE) == 14
    with pytest.raises(TypeError):
        config.GERARCHIA_LIVELLI_THE["new_module"] = 99


def test_config_db_dev_vs_prod_and_empty_env_defaults(monkeypatch):
    monkeypatch.setattr(config, "BOTTEGA_ENV", "dev")
    monkeypatch.setenv("DB_HOST", "")
    monkeypatch.setenv("DB_PORT", "")
    monkeypatch.setenv("DB_NAME", "")
    monkeypatch.setenv("DB_USER", "")
    monkeypatch.setenv("DB_PASSWORD", "")
    cfg_dev = config.get_db_config()
    assert cfg_dev["host"] == "127.0.0.1"
    assert cfg_dev["port"] == 5432
    assert cfg_dev["dbname"] == "bottega"
    assert cfg_dev["user"] == "postgres"

    monkeypatch.setattr(config, "BOTTEGA_ENV", "prod")
    monkeypatch.delenv("DB_PASSWORD", raising=False)
    with pytest.raises(RuntimeError):
        config.get_db_config()

    monkeypatch.setenv("DB_PASSWORD", "Strong_Prod_Pass_2026!")
    cfg_prod = config.get_db_config()
    assert cfg_prod["password"] == "Strong_Prod_Pass_2026!"


def test_config_endpoint_resolution_for_all_providers(monkeypatch):
    for var in ("LLM_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "LLM_BASE_URL"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(config, "LLM_API_KEY", "")
    monkeypatch.setattr(config, "LLM_BASE_URL", "")

    ep_ollama = config.get_llm_endpoint_config(provider="ollama")
    assert ep_ollama["provider"] == "ollama"
    assert ep_ollama["api_key"] == ""
    assert ep_ollama["chat_url"].endswith("/api/chat")
    assert config.ha_chiave_dedicata_provider("ollama", api_key="anything") is False

    with pytest.raises(RuntimeError):
        config.get_llm_endpoint_config(provider="openai_compat")

    ep_compat = config.get_llm_endpoint_config(
        provider="openai_compat",
        base_url="http://127.0.0.1:8000/v1/",
        model="custom-local-7b",
        api_key="local-key",
    )
    assert ep_compat["provider"] == "openai_compat"
    assert ep_compat["chat_url"] == "http://127.0.0.1:8000/v1/chat/completions"
    assert ep_compat["model"] == "custom-local-7b"
    assert ep_compat["api_key"] == "local-key"

    ep_compat_full = config.get_llm_endpoint_config(
        provider="custom",
        base_url="http://127.0.0.1:8000/v1/chat/completions",
    )
    assert ep_compat_full["chat_url"] == "http://127.0.0.1:8000/v1/chat/completions"

    for cloud_prov in ("gemini", "groq", "openrouter", "deepseek", "openai"):
        with pytest.raises(RuntimeError):
            config.get_llm_endpoint_config(provider=cloud_prov)
        ep = config.get_llm_endpoint_config(provider=cloud_prov, api_key="test-key-offline")
        assert ep["provider"] == cloud_prov
        assert ep["api_key"] == "test-key-offline"

    ep_gem_non_gem_model = config.get_llm_endpoint_config(
        provider="gemini", api_key="test-key", model="llama-3"
    )
    assert ep_gem_non_gem_model["model"].startswith("gemini-")

    with pytest.raises(ValueError):
        config.get_llm_endpoint_config(provider="nonexistent_provider_xyz")


def test_config_streamlit_secrets_fallback_and_primary_domains(monkeypatch):
    fake_st = SimpleNamespace(secrets={"GROQ_API_KEY": "  secret_from_st  "})
    monkeypatch.setitem(sys.modules, "streamlit", fake_st)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert config.risolvi_chiave_api(provider="groq") == "secret_from_st"
    assert config.ha_chiave_dedicata_provider("groq") is True

    class BrokenSecrets:
        def __contains__(self, _k):
            raise RuntimeError("secrets unavailable")

    monkeypatch.setitem(sys.modules, "streamlit", SimpleNamespace(secrets=BrokenSecrets()))
    assert config._leggi_secret_streamlit("ANY_KEY") == ""

    assert "eur-lex.europa.eu" in config.FONTI_PRIMARIE_DOMINI
    assert "normattiva.it" in config.FONTI_PRIMARIE_DOMINI
    opts = config.opzioni_ollama_deterministiche(512)
    assert opts == {"temperature": 0.0, "seed": 42, "num_predict": 512}


def test_logging_queue_handler_utc_formats_and_secret_redaction(monkeypatch):
    assert logging_bottega.redigi_segreti_testo("") == ""
    raw = (
        "URL https://api.example.com?key=TOPSECRET123 "
        "Header Bearer tok_abc_999 "
        "AQ.Ab8RN6FakeToken "
        "AIzaSyFakeGoogleKey999 "
        "gsk_FakeGroqKey123 "
        "sk-FakeOpenAIKey456"
    )
    redacted = logging_bottega.redigi_segreti_testo(raw)
    for leaked in ("TOPSECRET123", "tok_abc_999", "AQ.Ab8RN6FakeToken", "AIzaSyFakeGoogleKey999", "gsk_FakeGroqKey123", "sk-FakeOpenAIKey456"):
        assert leaked not in redacted
    assert redacted.count("[REDACTED]") == 6

    assert logging_bottega.resolver_log_format("JSON") == "json"
    assert logging_bottega.resolver_log_format("text") == "text"
    assert logging_bottega.resolver_log_format("invalid_format") == "text"

    class BadStr:
        def __str__(self):
            raise ValueError("cannot stringify")

    assert logging_bottega.resolver_log_format(BadStr()) == "text"

    fmt_json = logging_bottega.FormatterJSON()
    try:
        raise RuntimeError("Boom with Bearer secret_in_trace and AIzaSyTraceSecret123")
    except RuntimeError:
        exc_info = sys.exc_info()
    rec = logging.LogRecord(
        name="bottega.test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=10,
        msg="Failed with gsk_MsgSecret99",
        args=(),
        exc_info=exc_info,
    )
    rec.code = "TEST_001"
    rec.amount = Decimal("12.34")
    rec.ts_extra = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rec.extra_secret = "sk-ExtraSecret88"
    rendered_json = json.loads(fmt_json.format(rec))
    for key in ("ts", "level", "code", "logger", "process", "thread", "msg", "exc"):
        assert key in rendered_json
    assert rendered_json["ts"].endswith("Z")
    assert rendered_json["amount"] == "12.34"
    assert "gsk_MsgSecret99" not in rendered_json["msg"]
    assert "secret_in_trace" not in rendered_json["exc"]
    assert "AIzaSyTraceSecret123" not in rendered_json["exc"]
    assert "sk-ExtraSecret88" not in rendered_json["extra_secret"]

    fmt_text = logging_bottega.FormatterText("%(message)s")
    rec_txt = logging.LogRecord("bottega.test", logging.INFO, __file__, 1, "Bearer tok_txt_1", (), None)
    assert "tok_txt_1" not in fmt_text.format(rec_txt)

    monkeypatch.setenv("BOTTEGA_LOG_FORMAT", "json")
    test_logger = logging_bottega.configura_logger("bottega.ring0.unit.json")
    assert len(test_logger.handlers) == 1
    assert isinstance(test_logger.handlers[0], logging.handlers.QueueHandler)
    assert test_logger.propagate is False
    logging_bottega._ferma_listener_sicuro(getattr(test_logger, "_queue_listener", None))
    test_logger.handlers.clear()


def test_anatomia_ast_full_edge_cases():
    empty_res = anatomia_ast.analizza_codice_ast("")
    assert empty_res["numero_funzioni"] == 0
    assert empty_res["totale_except_nudi"] == 0
    assert empty_res["cicli_senza_variante"] == 0
    assert empty_res["usi_global_mutabili"] == 0

    with pytest.raises(SyntaxError):
        anatomia_ast.analizza_codice_ast("def broken(:\n    pass")

    sample = (
        "import os\n"
        "from math import sqrt\n"
        "CACHE = []\n"
        "MAP: dict = {}\n"
        "def risky():\n"
        "    global CACHE\n"
        "    try:\n"
        "        while True:\n"
        "            for i in range(2):\n"
        "                break\n"
        "    except:\n"
        "        pass\n"
        "class Worker:\n"
        "    def run(self):\n"
        "        try:\n"
        "            return sqrt(4)\n"
        "        except Exception:\n"
        "            return 0\n"
    )
    res = anatomia_ast.analizza_codice_ast(sample)
    assert res["numero_funzioni"] == 2
    assert res["totale_except_nudi"] == 1
    assert res["totale_except_generici"] == 1
    assert res["cicli_senza_variante"] == 1
    assert res["usi_global_mutabili"] >= 3
    assert "os" in res["import_rilevati"] and "math" in res["import_rilevati"]
    names = {f["nome"] for f in res["funzioni"]}
    assert "risky" in names and "Worker.run" in names
    assert "digraph CallGraph" in res["dot_graph"]
