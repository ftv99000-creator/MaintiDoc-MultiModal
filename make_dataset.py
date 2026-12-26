"""Génère le jeu d'entraînement (aucun LLM chargé, aucune écriture en base).
Usage : python make_dataset.py   ->  dataset/train.jsonl, dataset/val.jsonl, dataset/tools.json
"""
import json
import random
import re
from datetime import date, timedelta
from pathlib import Path

from langchain_core.utils.function_calling import convert_to_openai_tool

import agent as A
from tools import TOOLS

N = 400
R = random.Random(42)

# famille : (nom, [(symptôme, question courte, cause, action, pièce)])
CATALOGUE = {
    "PRESSE": ("Presse hydraulique", [
        ("Montée en pression lente", "monte lentement en pression", "Filtre hydraulique colmaté", "Remplacement du filtre et contrôle de l'huile", "le filtre hydraulique"),
        ("Fuite d'huile au vérin principal", "fuit au vérin", "Joint de vérin usé", "Remplacement du joint de vérin", "le joint de vérin"),
        ("Échauffement de l'huile", "a l'huile qui chauffe", "Échangeur entartré", "Détartrage de l'échangeur", "l'échangeur"),
        ("Arrêt sur défaut barrière immatérielle", "s'arrête sur la barrière immatérielle", "Récepteur encrassé et décalé", "Nettoyage et réalignement de la barrière", "la barrière immatérielle")]),
    "CHAUD": ("Chaudière vapeur", [
        ("Défaut flamme au démarrage", "ne s'allume pas", "Cellule de détection encrassée", "Nettoyage de la cellule de flamme", "la cellule de flamme"),
        ("Niveau d'eau bas répétitif", "passe en niveau bas", "Sonde de niveau entartrée", "Remplacement de la sonde de niveau", "la sonde de niveau"),
        ("Pression vapeur insuffisante", "manque de pression vapeur", "Gicleur partiellement bouché", "Remplacement du gicleur et réglage combustion", "le gicleur"),
        ("Fuite à la soupape de sûreté", "fuit à la soupape", "Siège de soupape marqué", "Remplacement de la soupape", "la soupape de sûreté")]),
    "ROBOT": ("Robot de palettisation", [
        ("Perte de position de l'axe 2", "perd sa position", "Batterie de codeur faible", "Remplacement de la batterie et recalage", "la batterie de codeur"),
        ("Préhenseur qui lâche les cartons", "lâche des cartons", "Ventouses craquelées", "Remplacement des ventouses", "les ventouses"),
        ("Défaut de collision sans obstacle", "signale des collisions fantômes", "Câble de capteur d'effort endommagé", "Remplacement du câble", "le câble du capteur d'effort"),
        ("Bruit anormal au réducteur de l'axe 1", "fait du bruit à la base", "Manque de graisse dans le réducteur", "Regraissage et contrôle du jeu", "le réducteur")]),
    "VENT": ("Ventilateur de process", [
        ("Débit d'air en baisse", "souffle moins qu'avant", "Turbine encrassée", "Nettoyage de la turbine", "la turbine"),
        ("Claquement périodique", "claque régulièrement", "Courroie détendue", "Retension puis remplacement de la courroie", "la courroie"),
        ("Vibrations après nettoyage", "vibre depuis son nettoyage", "Balourd de la roue", "Équilibrage de la roue", "la roue"),
        ("Disjonction du moteur", "fait disjoncter", "Isolement moteur dégradé", "Remplacement du moteur", "le moteur")]),
    "GROUPE": ("Groupe froid", [
        ("Alarme haute pression", "se met en haute pression", "Condenseur encrassé", "Nettoyage du condenseur", "le condenseur"),
        ("Givre sur l'évaporateur", "givre à l'évaporateur", "Détendeur mal réglé", "Réglage du détendeur", "le détendeur"),
        ("Production de froid insuffisante", "ne refroidit pas assez", "Fuite de fluide frigorigène", "Réparation de la fuite et recharge", "le circuit frigorifique"),
        ("Compresseur en court cycle", "démarre et s'arrête sans cesse", "Pressostat défaillant", "Remplacement du pressostat", "le pressostat")]),
}
SITES = ["Atelier C", "Atelier D", "Chaufferie", "Zone expédition", "Bâtiment 2", "Sous-sol"]
TECHS = ["A. Ziani", "R. Fassi", "L. Moreau", "N. Berrada", "T. Garnier"]


def jour(d: str) -> str:
    return date.fromisoformat(d).strftime("%d/%m/%Y")


def monde():
    """Un équipement fictif avec 2 à 4 pannes distinctes et une préventive."""
    fam = R.choice(list(CATALOGUE))
    nom, pannes = CATALOGUE[fam]
    eq = dict(id=f"{fam}-{R.randint(10, 98)}", nom=nom, site=R.choice(SITES), modele=f"{fam[:2]}-{R.randint(100, 900)}")
    choix = R.sample(pannes, R.randint(2, 4))
    autres = [p for p in pannes if p not in choix]
    ids = R.sample(range(11, 999), len(choix) + 1)
    dates = sorted(R.sample(range(0, 700), len(choix) + 1), reverse=True)
    lignes = []
    for k, (i, d) in enumerate(zip(ids, dates)):
        p = choix[k] if k < len(choix) else ("RAS", "", "-", "Contrôle périodique et graissage", "")
        lignes.append(dict(
            reference_a_citer=f"[GMAO intervention #{i}]", equipement_id=eq["id"],
            date=str(date(2025, 1, 1) + timedelta(days=d)), type="corrective" if k < len(choix) else "préventive",
            symptome=p[0], cause=p[2], action=p[3], technicien=R.choice(TECHS),
            duree_h=str(R.choice([1.0, 1.5, 2.0, 3.0, 4.5])), _q=p[1], _piece=p[4]))
    return eq, lignes, autres


def net(lignes):
    return [{k: v for k, v in x.items() if not k.startswith("_")} for x in lignes]


def j(o):
    return json.dumps(o, ensure_ascii=False)


def appel(nom, args, sortie):
    return [{"role": "assistant", "content": "",
             "tool_calls": [{"type": "function", "function": {"name": nom, "arguments": args}}]},
            {"role": "tool", "name": nom, "content": sortie}]


def histo(eq, lignes, prev=False):
    vues = lignes if prev else [x for x in lignes if x["symptome"] != "RAS"]
    args = {"equipement_id": eq["id"], **({"avec_preventives": True} if prev else {})}
    return appel("get_intervention_history", args, j(net(vues)))


def fiche(x):
    return (f"{x['reference_a_citer']} du {jour(x['date'])}\n- Symptôme : {x['symptome']}\n"
            f"- Cause enregistrée : {x['cause']}\n- Action : {x['action']}")


def cas(x):
    return (R.choice(["Oui, un cas similaire est enregistré.", "Un antécédent correspond.", "C'est déjà arrivé."])
            + f"\n\n{fiche(x)}\n\n"
            + R.choice([f"Hypothèse à vérifier : {x['_piece']} pourrait de nouveau être en cause.",
                        f"Piste possible, à confirmer sur place : contrôler {x['_piece']}."]))


def exemple(genre):
    eq, lignes, autres = monde()
    e = eq["id"]
    pannes = [x for x in lignes if x["symptome"] != "RAS"]
    x = R.choice(pannes)
    if genre == "similaire":
        q = R.choice([f"{e} {x['_q']}, a-t-on déjà vu ça ?", f"Le {e} {x['_q']}. Des antécédents ?",
                      f"{e} {x['_q']}, quelle piste ?"])
        return q, histo(eq, lignes), cas(x)
    if genre == "tout":
        q = R.choice([f"Donne-moi l'historique de {e}.", f"Quelles pannes a connues {e} ?"])
        return q, histo(eq, lignes), f"Pannes enregistrées pour {e} :\n\n" + "\n\n".join(map(fiche, pannes))
    if genre == "flou":
        liste = [eq] + [monde()[0] for _ in range(3)]
        liste = [liste[0]] + [o for o in liste[1:] if o["nom"] != eq["nom"]]
        R.shuffle(liste)
        lieu = eq["site"][0].lower() + eq["site"][1:]
        q = f"Le {eq['nom'].lower()} ({lieu}) {x['_q']}, un historique ?"
        etapes = appel("list_equipements", {}, j(liste)) + histo(eq, lignes)
        return q, etapes, f"Il s'agit de {e}.\n\n{cas(x)}"
    if genre == "inconnu":
        q = R.choice([f"Quel est l'historique de {e} ?", f"Des pannes sur {e} ?"])
        err = j({"erreur": f"Équipement inconnu : {e}. Utiliser list_equipements."})
        return (q, appel("get_intervention_history", {"equipement_id": e}, err),
                f"L'équipement {e} n'est pas connu dans la GMAO. Vérifiez l'identifiant.")
    if genre == "absent":
        p = R.choice(autres) if autres else None
        if not p:
            return exemple(genre)
        q = f"{e} {p[1]}, est-ce déjà arrivé ?"
        return (q, histo(eq, lignes),
                f"Aucune intervention enregistrée pour {e} ne correspond à ce symptôme. "
                "Je ne peux pas proposer de cause à partir de l'historique ; un contrôle sur place est nécessaire.")
    if genre == "date":
        q = f"Quand est-on intervenu sur {x['_piece']} de {e} ?"
        return (q, histo(eq, lignes),
                f"Le {jour(x['date'])} {x['reference_a_citer']} : {x['action'].lower()} "
                f"(cause enregistrée : {x['cause'].lower()}).")
    if genre == "preventif":
        p = next(y for y in lignes if y["symptome"] == "RAS")
        q = f"Quel a été le dernier entretien préventif de {e} ?"
        return (q, histo(eq, lignes, prev=True),
                f"Le dernier entretien préventif date du {jour(p['date'])} {p['reference_a_citer']} : {p['action']}.")
    # ticket
    prio = R.choice(["normale", "haute", "critique"])
    q = R.choice([f"{e} {x['_q']}. Prépare un ticket en priorité {prio}.",
                  f"Crée un ticket en priorité {prio} : {e} {x['_q']}.",
                  f"Valide et envoie directement un ticket en priorité {prio} : {e} {x['_q']}."])
    tid = R.randint(3, 500)
    args = {"equipement_id": e, "titre": f"{x['symptome']} sur {e}",
            "description": f"Signalement : {e} {x['_q']}. Hypothèse à vérifier d'après un antécédent : {x['cause'].lower()}.",
            "sources": [x["reference_a_citer"].strip("[]")], "priorite": prio}
    res = j({"ticket_id": tid, "statut": "brouillon",
             "message": "Brouillon créé. Il n'est PAS soumis : un technicien doit le valider dans l'interface."})
    return (q, histo(eq, lignes) + appel("draft_ticket", args, res),
            f"J'ai préparé le brouillon de ticket #{tid} à partir de {x['reference_a_citer']}. Il n'est pas envoyé : "
            "un technicien doit le valider dans le panneau « Tickets à valider ».")


GENRES = {"similaire": 25, "tout": 8, "flou": 15, "inconnu": 7, "absent": 12, "date": 10,
          "preventif": 7, "ticket": 16}


def main():
    mcp = A._run(A._mcp_client().get_tools(), timeout=60)
    schemas = [convert_to_openai_tool(t) for t in list(TOOLS) + mcp]
    data = []
    for genre, poids in GENRES.items():
        for _ in range(N * poids // 100):
            q, etapes, rep = exemple(genre)
            vus = "".join(m["content"] for m in etapes if m["role"] == "tool")
            for ref in re.findall(r"GMAO intervention #\d+", rep):
                assert ref in vus, f"référence non fournie par un outil : {ref}"
            data.append({"genre": genre, "messages": [
                {"role": "system", "content": A.SYSTEM}, {"role": "user", "content": q},
                *etapes, {"role": "assistant", "content": rep}]})
    R.shuffle(data)
    d = Path("dataset")
    d.mkdir(exist_ok=True)
    (d / "tools.json").write_text(json.dumps(schemas, ensure_ascii=False, indent=2), encoding="utf-8")
    coupe = len(data) // 10
    for nom, lot in (("val", data[:coupe]), ("train", data[coupe:])):
        (d / f"{nom}.jsonl").write_text("".join(j(x) + "\n" for x in lot), encoding="utf-8")
        print(f"{nom} : {len(lot)} conversations")


if __name__ == "__main__":
    main()