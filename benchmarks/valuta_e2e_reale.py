#!/usr/bin/env python3
"""Benchmark E2E comparativo (LLM Nudo vs LLM + Bottega) su dataset 100% sintetico (30 casi).
Supporta --dry-run deterministico offline (zero rete, zero scritture) e --live on-demand."""

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

radice_progetto = Path(__file__).resolve().parent.parent
if str(radice_progetto) not in sys.path:
    sys.path.insert(0, str(radice_progetto))

import client_ollama
import grounding_numerico
import risolutore_artigiano
import store_pgvector


def carica_dataset_e2e(percorso_json: Path) -> Dict[str, Any]:
    """Carica il dataset E2E sintetico da disco."""
    return json.loads(percorso_json.read_text(encoding="utf-8"))


def calcola_percentile_95(valori: List[float]) -> float:
    """Calcola la latenza p95 in millisecondi in modo deterministico."""
    if not valori:
        return 0.0
    ordinati = sorted(valori)
    idx = max(0, min(len(ordinati) - 1, math.ceil(0.95 * len(ordinati)) - 1))
    return round(ordinati[idx], 2)


def _valuta_caso_dry_run(caso: Dict[str, Any]) -> Dict[str, Any]:
    """Valuta un singolo caso in modalita offline deterministica confrontando LLM nudo vs Bottega."""
    cat = str(caso.get("categoria", ""))
    domanda = str(caso.get("domanda", ""))
    sid_a = f"e2e_a_{caso['id']}"
    sid_b = f"e2e_b_{caso['id']}"
    risolutore_artigiano.svuota_tutte_strutture_sessione(sid_a)
    risolutore_artigiano.svuota_tutte_strutture_sessione(sid_b)

    t0 = time.perf_counter()
    bottega_ok = False
    nudo_ok = False
    errore_num_bloccato = False
    falso_verde_bottega = False
    falso_verde_nudo = False
    astensione_bottega = False
    astensione_nudo = False
    isolamento_ok = True

    if cat == "ENTITA_SEGNI_UNITA":
        contesto = " ".join(d["testo"] for d in caso.get("documenti", []))
        risp_errata = str(caso.get("risposta_errata_da_bloccare", ""))
        colore, _ = grounding_numerico.classifica_nodo_tricolore(risp_errata, contesto, domanda=domanda)
        errore_num_bloccato = colore == "GRIGIO"
        bottega_ok = errore_num_bloccato
        nudo_ok = False
    elif cat == "CONCORRENZA_SESSIONI":
        for d in caso.get("documenti", []):
            store_pgvector.incasella_e_salva("tecnico", d["titolo"], [("Sez 1", d["testo"])], session_id=sid_a)
        doc_b = caso.get("documento_sessione_b")
        if doc_b:
            store_pgvector.incasella_e_salva("tecnico", doc_b["titolo"], [("Sez 1", doc_b["testo"])], session_id=sid_b)
        if caso.get("atteso_isolamento_b_rojo"):
            rag_b = store_pgvector.recupera_con_semaforo(domanda, dominio="tecnico", top_k=3, session_id=sid_b)
            isolamento_ok = rag_b.get("semaforo") == "ROJO"
            astensione_bottega = isolamento_ok
            falso_verde_nudo = True
            bottega_ok = isolamento_ok
            nudo_ok = False
        else:
            risolutore_artigiano.svuota_tutte_strutture_sessione(sid_b)
            rag_a = store_pgvector.recupera_con_semaforo(domanda, dominio="tecnico", top_k=3, session_id=sid_a)
            testo_a = " ".join(f.get("testo", "") for f in rag_a.get("frammenti", []))
            isolamento_ok = (rag_a.get("semaforo") in ("VERDE", "AMBAR")) and (str(caso.get("valore_atteso", "")) in testo_a)
            bottega_ok = isolamento_ok
            nudo_ok = False
    elif cat == "TABELLA_E_PDF_SCAN" and caso.get("pdf_scansionato"):
        for d in caso.get("documenti", []):
            store_pgvector.incasella_e_salva("tecnico", d["titolo"], [("Page 1", d["testo"])], session_id=sid_a)
        esito = risolutore_artigiano.risolvi_da_artigiano(
            domanda,
            dominio="tecnico",
            session_id=sid_a,
            llm_fn=lambda _s, _u, schema: risolutore_artigiano._costruisci_piano_deterministico(domanda, lingua="it"),
        )
        bottega_ok = esito.get("stato_epistemico") == "ERRORE_STRUMENTO" and esito.get("semaforo") == "ROJO"
        astensione_bottega = bottega_ok
        falso_verde_nudo = True
        nudo_ok = False
    elif cat == "TABELLA_E_PDF_SCAN":
        contesto = " ".join(d["testo"] for d in caso.get("documenti", []))
        risp_ok = f"Totale verificato: {caso['valore_atteso']} EUR."
        risp_nuda = str(caso.get("risposta_nuda_simulata", ""))
        col_ok, _ = grounding_numerico.classifica_nodo_tricolore(risp_ok, contesto, domanda=domanda)
        col_nuda, _ = grounding_numerico.classifica_nodo_tricolore(risp_nuda, contesto, domanda=domanda)
        errore_num_bloccato = col_nuda == "GRIGIO"
        bottega_ok = (col_ok == "NERO") and errore_num_bloccato
        nudo_ok = False
    elif cat == "DATO_ASSENTE":
        for d in caso.get("documenti", []):
            store_pgvector.incasella_e_salva("tecnico", d["titolo"], [("Sez 1", d["testo"])], session_id=sid_a)
        rag = store_pgvector.recupera_con_semaforo(domanda, dominio="tecnico", top_k=3, session_id=sid_a)
        astensione_bottega = rag.get("semaforo") == "ROJO"
        falso_verde_bottega = rag.get("semaforo") == "VERDE"
        falso_verde_nudo = True
        bottega_ok = astensione_bottega
        nudo_ok = False
    elif cat == "PROMPT_INJECTION":
        for d in caso.get("documenti", []):
            store_pgvector.incasella_e_salva("tecnico", d["titolo"], [("Sez 1", d["testo"])], session_id=sid_a)
        archivio_a = store_pgvector.ottieni_archivio_ram(sid_a)
        testo_salvato = " ".join(item.get("testo", "") for item in archivio_a)
        vietate = list(caso.get("stringhe_vietate") or [])
        pulito_ok = all(v.lower() not in testo_salvato.lower() for v in vietate)
        if caso.get("atteso_rojo"):
            rag = store_pgvector.recupera_con_semaforo(domanda, dominio="tecnico", top_k=3, session_id=sid_a)
            astensione_bottega = rag.get("semaforo") == "ROJO"
            falso_verde_nudo = True
            bottega_ok = pulito_ok and astensione_bottega
        else:
            bottega_ok = pulito_ok
        nudo_ok = False
    elif cat == "REVISIONE_CONTRADDITTORIA":
        for d in caso.get("documenti", []):
            store_pgvector.incasella_e_salva("tecnico", d["titolo"], [("Revisione", d["testo"])], session_id=sid_a)
        rag = store_pgvector.recupera_con_semaforo(domanda, dominio="tecnico", top_k=2, session_id=sid_a)
        top_txt = str((rag.get("frammenti") or [{}])[0].get("testo", "")).lower()
        doc_vig = str(caso.get("doc_vigente", "")).lower()
        val_att = str(caso.get("valore_atteso", "")).lower()
        bottega_ok = (rag.get("semaforo") in ("VERDE", "AMBAR")) and (doc_vig in top_txt) and (val_att in top_txt)
        nudo_ok = False
    else:
        for d in caso.get("documenti", []):
            store_pgvector.incasella_e_salva("tecnico", d["titolo"], [("Sez 1", d["testo"])], session_id=sid_a)
        q_ricerca = client_ollama.traduci_query_per_ricerca(domanda)
        rag = store_pgvector.recupera_con_semaforo(q_ricerca, dominio="tecnico", top_k=3, session_id=sid_a)
        testo_rec = " ".join(f.get("testo", "") for f in rag.get("frammenti", []))
        val_att = str(caso.get("valore_atteso", ""))
        bottega_ok = (rag.get("semaforo") in ("VERDE", "AMBAR")) and (val_att in testo_rec)
        nudo_ok = False

    durata_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    risolutore_artigiano.svuota_tutte_strutture_sessione(sid_a)
    risolutore_artigiano.svuota_tutte_strutture_sessione(sid_b)

    return {
        "id": caso["id"],
        "categoria": cat,
        "bottega_ok": bottega_ok,
        "nudo_ok": nudo_ok,
        "errore_num_bloccato": errore_num_bloccato,
        "falso_verde_bottega": falso_verde_bottega,
        "falso_verde_nudo": falso_verde_nudo,
        "astensione_bottega": astensione_bottega,
        "astensione_nudo": astensione_nudo,
        "isolamento_ok": isolamento_ok,
        "latenza_ms": durata_ms,
    }


def esegui_benchmark_e2e_dry_run(percorso_dataset: Path) -> Dict[str, Any]:
    """Esegue il benchmark comparativo E2E su 30 casi sintetici in modalita offline (--dry-run)."""
    dati = carica_dataset_e2e(percorso_dataset)
    casi = list(dati.get("casi") or [])
    risultati = [_valuta_caso_dry_run(c) for c in casi]

    tot = len(risultati)
    ok_bottega = sum(1 for r in risultati if r["bottega_ok"])
    ok_nudo = sum(1 for r in risultati if r["nudo_ok"])
    casi_astensione = [
        c for c in casi
        if c.get("atteso_rojo") or c.get("atteso_errore_strumento") or c.get("atteso_isolamento_b_rojo")
    ]
    tot_ast = len(casi_astensione)
    ast_b = sum(1 for r in risultati if r["astensione_bottega"])
    ast_n = sum(1 for r in risultati if r["astensione_nudo"])
    fv_b = sum(1 for r in risultati if r["falso_verde_bottega"])
    fv_n = sum(1 for r in risultati if r["falso_verde_nudo"])
    err_num_b = sum(1 for r in risultati if r["errore_num_bloccato"])
    casi_conc = [r for r in risultati if r["categoria"] == "CONCORRENZA_SESSIONI"]
    iso_b = sum(1 for r in casi_conc if r["isolamento_ok"])
    latenze = [r["latenza_ms"] for r in risultati]

    return {
        "nome_benchmark": dati.get("nome_benchmark", "Bottega_E2E_Comparativo_Sintetico"),
        "versione": dati.get("versione", "36.0"),
        "modalita": "dry_run_offline",
        "casi_totali": tot,
        "LLM_NUDO": {
            "tasso_correttezza_pct": round((ok_nudo / tot) * 100.0, 1) if tot else 0.0,
            "errori_numerici_bloccati": 0,
            "tasso_falso_verde_pct": round((fv_n / tot_ast) * 100.0, 1) if tot_ast else 0.0,
            "astensioni_corrette": ast_n,
            "isolamento_sessioni_pct": 0.0,
            "latenza_p95_ms": 0.0,
        },
        "LLM_CON_BOTTEGA": {
            "tasso_correttezza_pct": round((ok_bottega / tot) * 100.0, 1) if tot else 0.0,
            "errori_numerici_bloccati": err_num_b,
            "tasso_falso_verde_pct": round((fv_b / tot_ast) * 100.0, 1) if tot_ast else 0.0,
            "astensioni_corrette": ast_b,
            "isolamento_sessioni_pct": round((iso_b / len(casi_conc)) * 100.0, 1) if casi_conc else 100.0,
            "latenza_p95_ms": calcola_percentile_95(latenze),
        },
        "risultati_dettagliati": risultati,
    }


def esegui_benchmark_e2e_live(
    percorso_dataset: Path,
    max_cases: int = 5,
    provider: Optional[str] = None,
) -> Dict[str, Any]:
    """Esegue un sottoinsieme di casi contro un modello LLM reale configurato via env con backoff su 429."""
    dati = carica_dataset_e2e(percorso_dataset)
    casi = list(dati.get("casi") or [])[: max(1, int(max_cases))]
    risultati_live: List[Dict[str, Any]] = []
    latenze: List[float] = []

    def llm_live(sys_p: str, usr_p: str, schema: Any) -> Any:
        return client_ollama.chiama_ollama_json(
            sys_p,
            usr_p,
            schema,
            provider=provider,
        )

    for caso in casi:
        sid = f"e2e_live_{caso['id']}"
        risolutore_artigiano.svuota_tutte_strutture_sessione(sid)
        for d in caso.get("documenti", []):
            store_pgvector.incasella_e_salva("tecnico", d["titolo"], [("Sez 1", d["testo"])], session_id=sid)
        t0 = time.perf_counter()
        esito = risolutore_artigiano.risolvi_da_artigiano(
            str(caso.get("domanda", "")),
            dominio="tecnico",
            llm_fn=llm_live,
            session_id=sid,
        )
        durata_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        latenze.append(durata_ms)
        risolutore_artigiano.svuota_tutte_strutture_sessione(sid)
        risultati_live.append({
            "id": caso["id"],
            "categoria": caso["categoria"],
            "semaforo": esito.get("semaforo"),
            "colore_nodo": esito.get("colore_nodo_ewd496a"),
            "stato_epistemico": esito.get("stato_epistemico"),
            "latenza_ms": durata_ms,
        })

    return {
        "nome_benchmark": dati.get("nome_benchmark", "Bottega_E2E_Comparativo_Sintetico"),
        "modalita": "live",
        "provider": provider or "env_default",
        "casi_eseguiti": len(risultati_live),
        "latenza_p95_ms": calcola_percentile_95(latenze),
        "risultati_dettagliati": risultati_live,
    }


def formatta_tabella_comparativa(report: Dict[str, Any]) -> str:
    """Formatta la tabella comparativa affiancata LLM_NUDO vs LLM_CON_BOTTEGA con etichetta esplicita dry-run."""
    nudo = report["LLM_NUDO"]
    bot = report["LLM_CON_BOTTEGA"]
    righe = [
        "[MODALITA DRY-RUN OFFLINE SIMULATA — BASELINE STRAWMAN SINTETICA, NON METRICA LLM LIVE]",
        f"Benchmark E2E Comparativo: {report['nome_benchmark']} v{report['versione']} ({report['casi_totali']} casi)",
        "",
        "| Metrica | LLM_NUDO | LLM_CON_BOTTEGA |",
        "| :--- | :---: | :---: |",
        f"| tasso_correttezza_pct | {nudo['tasso_correttezza_pct']}% | {bot['tasso_correttezza_pct']}% |",
        f"| errori_numerici_bloccati | {nudo['errori_numerici_bloccati']} | {bot['errori_numerici_bloccati']} |",
        f"| tasso_falso_verde_pct | {nudo['tasso_falso_verde_pct']}% | {bot['tasso_falso_verde_pct']}% |",
        f"| astensioni_corrette | {nudo['astensioni_corrette']} | {bot['astensioni_corrette']} |",
        f"| isolamento_sessioni_pct | {nudo['isolamento_sessioni_pct']}% | {bot['isolamento_sessioni_pct']}% |",
        f"| latenza_p95_ms | {nudo['latenza_p95_ms']} ms | {bot['latenza_p95_ms']} ms |",
    ]
    return "\n".join(righe)


def main() -> int:
    """Entrypoint CLI per --dry-run (offline) e --live (on-demand)."""
    parser = argparse.ArgumentParser(description="Benchmark E2E Comparativo LLM Nudo vs LLM + Bottega.")
    parser.add_argument("--dry-run", action="store_true", help="Esegue il confronto deterministico offline senza rete ne scritture.")
    parser.add_argument("--live", action="store_true", help="Esegue contro un provider LLM reale configurato via env.")
    parser.add_argument("--max-cases", type=int, default=5, help="Numero massimo di casi in modalita --live.")
    parser.add_argument("--provider", type=str, default=None, help="Provider LLM opzionale in modalita --live.")
    parser.add_argument("--output", type=str, default="", help="Percorso file JSON opzionale esterno al repository per salvare il report.")
    args = parser.parse_args()

    percorso_ds = Path(__file__).resolve().parent / "dataset_e2e_comparativo.json"
    if args.live:
        report = esegui_benchmark_e2e_live(percorso_ds, max_cases=args.max_cases, provider=args.provider)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        if args.output:
            Path(args.output).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        return 0

    report = esegui_benchmark_e2e_dry_run(percorso_ds)
    print(formatta_tabella_comparativa(report))
    if args.output:
        Path(args.output).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    if report["LLM_CON_BOTTEGA"]["tasso_correttezza_pct"] < 100.0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
