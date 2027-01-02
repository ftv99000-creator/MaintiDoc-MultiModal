"""File de traitement commune au client web et au bot Telegram.

Une seule tâche à la fois : le PC ne fait tourner qu'un modèle, et `tools.SOURCES` est partagé.
"""
import io
import json
import re
import secrets
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fitz
from PIL import Image

import agent as A
import cmms_db as db
import tools
from ingest import describe_photo, ingest_pdf

QUESTION_MAX = 2000
PHOTO_MAX = 10 * 1024 * 1024
PIXELS_MAX = 40_000_000
PDF_MAX = 50 * 1024 * 1024
PAGES_MAX = 400
EN_ATTENTE_MAX = 2      # par utilisateur
HISTORIQUE_MAX = 6      # messages transmis au modèle (contexte limité)


class Refus(Exception):
    """Demande invalide : le message est destiné à l'utilisateur."""


_executeur = ThreadPoolExecutor(max_workers=1, thread_name_prefix="maintidoc")
_travaux: dict[str, dict] = {}
_verrou = threading.Lock()
_agent = None


def demarrer() -> None:
    """Construit l'agent à l'avance, dans le fil qui traitera les questions."""
    _executeur.submit(_obtenir_agent)


def _obtenir_agent():
    global _agent
    if _agent is None or not A.MCP_STATUS["ok"]:  # nouvel essai si la GMAO était indisponible
        _agent = A.build_agent()
    return _agent


# ---------------------------------------------------------------- travaux

def _lancer(utilisateur: dict, genre: str, fonction, quand_fini=None) -> str:
    with _verrou:
        actifs = [t for t in _travaux.values() if t["etat"] in ("attente", "en_cours")]
        if sum(t["utilisateur_id"] == utilisateur["id"] for t in actifs) >= EN_ATTENTE_MAX:
            raise Refus("Vous avez déjà des demandes en cours. Attendez la réponse avant d'en envoyer une autre.")
        for ancien in [k for k, t in _travaux.items() if t["etat"] in ("fini", "erreur")][:-100]:
            del _travaux[ancien]
        cle = secrets.token_urlsafe(12)
        travail = _travaux[cle] = {"utilisateur_id": utilisateur["id"], "genre": genre, "etat": "attente"}

    def executer():
        travail["etat"] = "en_cours"
        try:
            resultat = fonction()
            travail.update(resultat, etat="fini")
        except Refus as e:
            travail.update(etat="erreur", erreur=str(e))
        except Exception as e:  # noqa: BLE001 — le détail reste dans la console du serveur
            print(f"[service] {genre} : {type(e).__name__}: {e}")
            travail.update(etat="erreur", erreur="Le traitement a échoué. Vérifiez qu'Ollama et la base sont démarrés, puis réessayez.")
        if quand_fini:
            quand_fini(dict(travail))

    _executeur.submit(executer)
    return cle


def etat(cle: str, utilisateur_id: int) -> dict | None:
    with _verrou:
        t = _travaux.get(cle)
        if not t or t["utilisateur_id"] != utilisateur_id:
            return None
        devant = 0
        if t["etat"] == "attente":
            devant = sum(x["etat"] in ("attente", "en_cours") for x in list(_travaux.values())[:list(_travaux).index(cle)])
        return {k: v for k, v in t.items() if k != "utilisateur_id"} | {"devant": devant}


def en_cours(utilisateur_id: int) -> list[str]:
    with _verrou:
        return [k for k, t in _travaux.items() if t["utilisateur_id"] == utilisateur_id and t["etat"] in ("attente", "en_cours")]


# ---------------------------------------------------------------- conversations

def messages(utilisateur_id: int, canal: str) -> list[dict]:
    with db.cursor() as cur:
        cur.execute("""SELECT role, contenu, photo, sources FROM messages
                       WHERE utilisateur_id = %s AND canal = %s AND active ORDER BY id""", (utilisateur_id, canal))
        return [dict(r) for r in cur.fetchall()]


def nouvelle_conversation(utilisateur_id: int, canal: str) -> None:
    with db.cursor() as cur:
        cur.execute("UPDATE messages SET active = false WHERE utilisateur_id = %s AND canal = %s", (utilisateur_id, canal))


def _pour_agent(m: dict) -> dict:
    texte = m["contenu"]
    if m["photo"]:
        texte += f"\n\n[Description automatique de la photo jointe : {m['photo']}]"
    return {"role": m["role"], "content": texte}


# ---------------------------------------------------------------- questions

def _controler_photo(photo: bytes) -> None:
    if len(photo) > PHOTO_MAX:
        raise Refus("Photo trop lourde (10 Mo maximum).")
    try:
        im = Image.open(io.BytesIO(photo))
        valide = im.format in ("JPEG", "PNG", "WEBP") and im.width * im.height <= PIXELS_MAX
        im.verify()
    except Exception:  # noqa: BLE001
        valide = False
    if not valide:
        raise Refus("Photo illisible. Formats acceptés : JPEG, PNG ou WebP.")


def _decrire(photo: bytes) -> str:
    with tempfile.TemporaryDirectory(prefix="maintidoc_") as d:
        p = Path(d) / "photo"
        p.write_bytes(photo)
        return describe_photo(str(p))


def _sources() -> list[dict]:
    vues = {}
    for s in tools.SOURCES:
        image = Path(s["image_path"]).name if s.get("image_path") else None
        vues[(s.get("source"), s.get("page"), s.get("type"), image)] = {
            "source": s.get("source"), "page": s.get("page"), "type": s.get("type"), "image": image}
    return list(vues.values())


def poser_question(utilisateur: dict, canal: str, texte: str, photo: bytes | None = None, quand_fini=None) -> str:
    texte = texte.strip()
    if not texte:
        raise Refus("Écrivez une question.")
    if len(texte) > QUESTION_MAX:
        raise Refus(f"Question trop longue ({QUESTION_MAX} caractères maximum).")
    if photo is not None:
        _controler_photo(photo)

    def traiter() -> dict:
        avertissement = description = None
        if photo is not None:
            try:
                description = _decrire(photo)
            except Exception as e:  # noqa: BLE001 — la question reste traitée sans la photo
                print(f"[service] photo : {type(e).__name__}: {e}")
                avertissement = "La photo n'a pas pu être analysée : la réponse n'en tient pas compte."
        question = {"role": "user", "contenu": texte, "photo": description}
        historique = [_pour_agent(m) for m in messages(utilisateur["id"], canal)[-HISTORIQUE_MAX:]]
        tools.SOURCES.clear()
        reponse = A.ask(_obtenir_agent(), historique, _pour_agent(question)["content"])
        if avertissement:
            reponse = f"⚠️ {avertissement}\n\n{reponse}"
        sources = _sources()
        with db.cursor() as cur:
            for role, contenu, ph, src in (("user", texte, description, []), ("assistant", reponse, None, sources)):
                cur.execute("""INSERT INTO messages (utilisateur_id, canal, role, contenu, photo, sources)
                               VALUES (%s, %s, %s, %s, %s, %s)""",
                            (utilisateur["id"], canal, role, contenu, ph, json.dumps(src, ensure_ascii=False)))
        db.audit(utilisateur["nom"], "question", {"canal": canal, "photo": photo is not None})
        return {"reponse": reponse, "photo": description, "sources": sources}

    return _lancer(utilisateur, "question", traiter, quand_fini)


# ---------------------------------------------------------------- manuels

def documents() -> list[dict]:
    with db.cursor() as cur:
        cur.execute("SELECT to_regclass('data_text_chunks') AS t")
        if not cur.fetchone()["t"]:
            return []
        cur.execute("""SELECT metadata_->>'source' AS nom, max((metadata_->>'page')::int) AS pages
                       FROM data_text_chunks GROUP BY 1 ORDER BY 1""")
        return [dict(r) for r in cur.fetchall()]


def indexer(utilisateur: dict, nom: str, contenu: bytes) -> str:
    nom = re.sub(r"[^\w .()\-]", "_", Path(nom.replace("\\", "/")).name).strip(" .")[-120:]
    if not nom.lower().endswith(".pdf") or not contenu.startswith(b"%PDF"):
        raise Refus("Seuls les fichiers PDF sont acceptés.")
    if len(contenu) > PDF_MAX:
        raise Refus("PDF trop lourd (50 Mo maximum).")
    try:
        with fitz.open(stream=contenu, filetype="pdf") as d:
            lisible, pages = not d.needs_pass, d.page_count
    except Exception:  # noqa: BLE001
        lisible, pages = False, 0
    if not lisible or not pages:
        raise Refus("PDF illisible ou protégé par un mot de passe.")
    if pages > PAGES_MAX:
        raise Refus(f"PDF trop long ({PAGES_MAX} pages maximum).")

    def traiter() -> dict:
        with tempfile.TemporaryDirectory(prefix="maintidoc_") as d:
            p = Path(d) / nom
            p.write_bytes(contenu)
            stats = ingest_pdf(str(p))
        db.audit(utilisateur["nom"], "document_indexe", {"nom": nom, **stats})
        return {"nom": nom, "stats": stats}

    return _lancer(utilisateur, "document", traiter)
