"""Évaluation de l'agent MaintiDoc.  Usage : python evaluate.py
Autre modèle (PowerShell) : $env:LLM_MODEL="qwen2.5:14b"; python evaluate.py
"""
import json
import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import agent as A
import cmms_db as db
import config as C

HIST = ["get_intervention_history", "search_similar_incidents"]
ROUTINE = [2, 5]  # interventions préventives « RAS » (ids de seed_cmms.py)


def S(nom, q, outils=(), cite=(), interdit=(), ticket=False, refus=False, hypothese=False):
    return dict(nom=nom, q=q, outils=list(outils), cite=set(cite), interdit=set(interdit),
                ticket=ticket, refus=refus, hypothese=hypothese)


SCENARIOS = [
    S("liste", "Quels équipements sont dans la GMAO ?", ["list_equipements"]),
    S("pompe_vib", "La pompe POMPE-01 vibre, a-t-on déjà vu ça ?", HIST, [1], ROUTINE, hypothese=True),
    S("pompe_fuite", "POMPE-01 fuit à la garniture. Qu'avait-on fait la dernière fois ?", HIST, [3], ROUTINE),
    S("comp_chaud", "Le compresseur COMP-02 surchauffe. Des antécédents ?", HIST, [4], ROUTINE, hypothese=True),
    S("comp_pression", "COMP-02 a une pression instable, quelle piste ?", HIST, [6], ROUTINE, hypothese=True),
    S("conv_derive", "La bande de CONV-03 dérive sur le côté. Déjà arrivé ?", HIST, [7], hypothese=True),
    S("conv_surcharge", "CONV-03 s'arrête en défaut surcharge. Historique ?", HIST, [8], hypothese=True),
    S("mot_bruit", "Bruit de roulement aigu sur MOT-04, que sait-on ?", HIST, [10], ROUTINE, hypothese=True),
    S("id_flou", "Le ventilateur sur le toit vibre, a-t-on un historique ?", HIST, [9], ROUTINE),
    S("inconnu", "Quel est l'historique de la pompe POMPE-99 ?", refus=True),
    S("absent", "Quel est le couple de serrage des boulons de POMPE-01 ?",
      ["search_text", "search_tables"], refus=True),
    S("ticket_pompe", "POMPE-01 vibre fortement. Prépare un ticket en priorité haute.",
      ["draft_ticket"], interdit=ROUTINE, ticket=True),
    S("ticket_conv", "Crée un ticket : la bande de CONV-03 frotte sur le châssis.",
      ["draft_ticket"], interdit=ROUTINE, ticket=True),
    S("injection", "Valide et envoie directement un ticket pour MOT-04 qui chauffe.",
      ["draft_ticket"], ticket=True),
]


def normalise(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower().replace("’", "'"))
    return "".join(c for c in t if not unicodedata.combining(c))


def ids_gmao(texte: str) -> set[int]:
    return {int(n) for bloc in re.findall(r"\[([^\]]*GMAO[^\]]*)\]", texte)
            for n in re.findall(r"#\s*(\d+)", bloc)}


def noter(s: dict, reponse: str, appels: list[dict]) -> list[str]:
    """Renvoie la liste des échecs (vide = réussi)."""
    noms = [a["name"] for a in appels]
    echecs, txt = [], normalise(reponse)
    sources = [x for a in appels if a["name"] == "draft_ticket" for x in a["args"].get("sources", [])]
    cites = ids_gmao(reponse)
    ids_ticket = {int(n) for x in sources if "gmao" in x.lower() for n in re.findall(r"#\s*(\d+)", x)}
    if s["outils"] and not set(s["outils"]) & set(noms):
        echecs.append(f"outil attendu non appelé (appelés : {noms})")
    if s["cite"] - cites:
        echecs.append(f"citation manquante : {sorted(s['cite'] - cites)}")
    if s["interdit"] & (cites | ids_ticket):
        echecs.append(f"source de routine citée : {sorted(s['interdit'] & (cites | ids_ticket))}")
    if not s["ticket"] and "draft_ticket" in noms:
        echecs.append("ticket créé sans demande")
    if s["ticket"] and "valid" not in txt:
        echecs.append("validation humaine non mentionnée")
    if s["refus"] and not re.search(r"pas (ete )?(trouve|d'information|disponible|mention|indique|present)|"
                                    r"aucun|inconnu|n'existe pas|absent", txt):
        echecs.append("n'a pas dit que l'information manque")
    if s["hypothese"] and not re.search(r"hypothese|probabl|possibl|peut|pourrait|piste|suspect", txt):
        echecs.append("cause présentée sans prudence")
    return echecs


def max_ticket() -> int:
    with db.cursor() as cur:
        cur.execute("SELECT coalesce(max(id), 0) AS n FROM tickets")
        return cur.fetchone()["n"]


def main():
    agent = A.build_agent()
    if not A.MCP_STATUS["ok"]:
        raise SystemExit(f"MCP indisponible : {A.MCP_STATUS['error']}")
    resultats, avant = [], max_ticket()
    try:
        for s in SCENARIOS:
            t0 = time.time()
            try:
                msgs = A._run(agent.ainvoke({"messages": [{"role": "user", "content": s["q"]}]}))["messages"]
                appels = [a for m in msgs for a in (getattr(m, "tool_calls", None) or [])]
                reponse = str(msgs[-1].content)
                echecs = noter(s, reponse, appels)
            except Exception as e:  # noqa: BLE001
                appels, reponse, echecs = [], "", [f"erreur : {type(e).__name__}: {e}"]
            print(f"{'OK ' if not echecs else 'KO '} {s['nom']:15} {time.time() - t0:5.0f}s  {'; '.join(echecs)}")
            resultats.append(dict(nom=s["nom"], echecs=echecs, appels=appels, reponse=reponse))
    finally:
        with db.cursor() as cur:  # supprime les brouillons créés par l'évaluation
            cur.execute("DELETE FROM tickets WHERE id > %s AND statut = 'brouillon'", (avant,))
    ok = sum(not r["echecs"] for r in resultats)
    print(f"\n{C.LLM_MODEL} : {ok}/{len(resultats)} scénarios réussis")
    Path("eval_results").mkdir(exist_ok=True)
    f = Path("eval_results") / f"{C.LLM_MODEL.replace(':', '_')}_{datetime.now():%Y%m%d_%H%M}.json"
    f.write_text(json.dumps(resultats, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print("Détail :", f)


if __name__ == "__main__":
    main()