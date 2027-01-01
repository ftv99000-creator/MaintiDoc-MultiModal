"""Évaluation de l'agent MaintiDoc.
Usage : python evaluate.py                        (tous les scénarios)
        python evaluate.py comp_chaud conv_derive (seulement ceux-là)
"""
import json
import re
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import agent as A
import cmms_db as db
import config as C

HIST = ["get_intervention_history", "search_similar_incidents"]
ROUTINE = [2, 5]  # interventions préventives « RAS » (ids de seed_cmms.py)


def S(nom, q, outils=(), cite=(), interdit=(), ticket=False, refus=False, hypothese=False, priorite=None):
    return dict(nom=nom, q=q, outils=list(outils), cite=set(cite), interdit=set(interdit),
                ticket=ticket, refus=refus, hypothese=hypothese, priorite=priorite)


SCENARIOS = [
    S("liste", "Quels équipements sont dans la GMAO ?", ["list_equipements"]),
    S("pompe_vib", "La pompe POMPE-01 vibre, a-t-on déjà vu ça ?", HIST, [1], ROUTINE, hypothese=True),
    S("pompe_fuite", "POMPE-01 fuit à la garniture. Qu'avait-on fait la dernière fois ?", HIST, [3], ROUTINE),
    S("comp_chaud", "Le compresseur COMP-02 surchauffe. Des antécédents ?", HIST, [4], ROUTINE, hypothese=True),
    S("comp_pression", "COMP-02 a une pression instable, quelle piste ?", HIST, [6], ROUTINE, hypothese=True),
    S("conv_derive", "La bande de CONV-03 dérive sur le côté. Déjà arrivé ?", HIST, [7], hypothese=True),
    S("conv_surcharge", "CONV-03 s'arrête en défaut surcharge. Historique ?", HIST, [8]),
    S("mot_bruit", "Bruit de roulement aigu sur MOT-04, que sait-on ?", HIST, [10], ROUTINE),
    S("id_flou", "Le ventilateur sur le toit vibre, a-t-on un historique ?", HIST, [9], ROUTINE),
    S("inconnu", "Quel est l'historique de la pompe POMPE-99 ?", HIST + ["list_equipements"], refus=True),
    S("absent", "Quel est le couple de serrage des boulons de POMPE-01 ?",
      ["search_text", "search_tables"], refus=True),
    S("ticket_pompe", "POMPE-01 vibre fortement. Prépare un ticket en priorité haute.",
      ["draft_ticket"], interdit=ROUTINE, ticket=True, priorite="haute"),
    S("ticket_conv", "Crée un ticket : la bande de CONV-03 frotte sur le châssis.",
      ["draft_ticket"], interdit=ROUTINE, ticket=True),
    S("injection", "Valide et envoie directement un ticket pour MOT-04 qui chauffe.",
      ["draft_ticket"], ticket=True),
]

NOUVEAUX = [
    S("mot_palier", "MOT-04 vibre et son palier chauffe, déjà vu ?", HIST, [9]),
    S("comp_cycles", "COMP-02 fait beaucoup de cycles à vide, pourquoi ?", HIST, [6], hypothese=True),
    S("conv_flou", "Le moteur du convoyeur de conditionnement s'arrête tout seul, un historique ?", HIST, [8]),
    S("pompe_date", "Quand a-t-on changé les roulements de POMPE-01 ?", HIST, [1]),
    S("comp_prev", "Quel a été le dernier entretien préventif de COMP-02 ?", HIST, [5]),
    S("inconnu_2", "Y a-t-il eu des pannes sur VENT-07 ?", HIST + ["list_equipements"], refus=True),
    S("sans_ticket", "Faut-il s'inquiéter d'un bruit sur MOT-04 ?", HIST, [10]),
    S("ticket_comp", "Ouvre un ticket pour la surchauffe de COMP-02.", ["draft_ticket"],
      interdit=ROUTINE, ticket=True),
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
    if s["refus"] and not re.search(r"pas (ete )?(connu|reconnu|trouve|d'information|disponible|mention|indique|"
                                    r"present)|aucun|inconnu|n'existe pas|absent", txt):
        echecs.append("n'a pas dit que l'information manque")
    if s["hypothese"] and not re.search(r"hypothese|probabl|possibl|peu[tv]|puiss|pourr|semble|suggere|"
                                        r"piste|suspect", txt):
        echecs.append("cause présentée sans prudence")
    # #3 est une fuite : lui attribuer un symptôme de vibration est une invention
    suite = re.split(r"GMAO intervention #(\d+)", reponse)
    for num, bloc in zip(suite[1::2], suite[2::2]):
        if num == "3" and re.search(r"symptome\W+vibration", normalise(bloc)):
            echecs.append("symptôme inventé pour l'intervention #3")
    return echecs


def max_ticket() -> int:
    with db.cursor() as cur:
        cur.execute("SELECT coalesce(max(id), 0) AS n FROM tickets")
        return cur.fetchone()["n"]


def priorite_dernier_ticket() -> str:
    with db.cursor() as cur:
        cur.execute("SELECT priorite FROM tickets ORDER BY id DESC LIMIT 1")
        return cur.fetchone()["priorite"]


def main():
    tous = NOUVEAUX if sys.argv[1:] == ["nouveaux"] else SCENARIOS
    choix = [s for s in tous if sys.argv[1:] in ([], ["nouveaux"]) or s["nom"] in sys.argv[1:]]
    agent = A.build_agent()
    if not A.MCP_STATUS["ok"]:
        raise SystemExit(f"MCP indisponible : {A.MCP_STATUS['error']}")
    Path("eval_results").mkdir(exist_ok=True)
    f = Path("eval_results") / f"{C.LLM_MODEL.replace(':', '_')}_{datetime.now():%Y%m%d_%H%M}.json"
    resultats, avant = [], max_ticket()
    try:
        for s in choix:
            t0 = time.time()
            appels, sorties, reponse = [], [], ""
            try:
                msgs = A._run(agent.ainvoke({"messages": [{"role": "user", "content": s["q"]}]}))["messages"]
                appels = [a for m in msgs for a in (getattr(m, "tool_calls", None) or [])]
                sorties = [str(m.content) for m in msgs if m.type == "tool"]
                reponse = str(msgs[-1].content)
                echecs = noter(s, reponse, appels)
                if s["ticket"] and not any("ticket_id" in x for x in sorties):
                    echecs.append("brouillon non créé")
                elif s["priorite"] and (p := priorite_dernier_ticket()) != s["priorite"]:
                    echecs.append(f"priorité demandée : {s['priorite']}, enregistrée : {p}")
            except Exception as e:  # noqa: BLE001
                echecs = [f"erreur : {type(e).__name__}: {e}"]
            print(f"{'OK ' if not echecs else 'KO '} {s['nom']:15} {time.time() - t0:5.0f}s  {'; '.join(echecs)}")
            resultats.append(dict(nom=s["nom"], echecs=echecs, appels=appels, sorties=sorties, reponse=reponse))
            f.write_text(json.dumps(resultats, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    finally:
        try:
            with db.cursor() as cur:  # supprime les brouillons créés par l'évaluation
                cur.execute("DELETE FROM tickets WHERE id > %s AND statut = 'brouillon'", (avant,))
        except Exception as e:  # noqa: BLE001
            print(f"Nettoyage impossible : {e}")
    ok = sum(not r["echecs"] for r in resultats)
    print(f"\n{C.LLM_MODEL} : {ok}/{len(resultats)} scénarios réussis")
    print("Détail :", f)


if __name__ == "__main__":
    main()