"""API et client web. Démarrage : python gerer.py demarrer  (http://127.0.0.1:8000)."""
import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

import auth
import cmms_db as db
import config as C
import service
from bot_telegram import Bot

COOKIE = "maintidoc_session"
ROOT = Path(__file__).resolve().parent
ENTETES = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
}


@asynccontextmanager
async def cycle(_app):
    auth.init_schema()
    service.demarrer()
    jeton = os.getenv("TELEGRAM_BOT_TOKEN")
    bot = Bot(jeton) if jeton else None
    if bot:
        bot.demarrer()
    print("Bot Telegram :", "démarré" if bot else "désactivé (TELEGRAM_BOT_TOKEN absent de .env)")
    yield
    if bot:
        bot.arreter()


app = FastAPI(title="MaintiDoc", docs_url=None, redoc_url=None, openapi_url=None, lifespan=cycle)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.middleware("http")
async def proteger(request: Request, suite):
    """Requêtes de modification : même site uniquement et taille bornée. En-têtes de sécurité partout."""
    refus = None
    if request.method not in ("GET", "HEAD"):
        origine = request.headers.get("origin")
        if request.headers.get("x-maintidoc") != "1" or (origine and urlsplit(origine).netloc != request.headers.get("host")):
            refus = JSONResponse({"detail": "Requête refusée."}, 403)
        taille = request.headers.get("content-length", "")
        if not refus and (not taille.isdigit() or int(taille) > service.PDF_MAX + 1024 * 1024):
            refus = JSONResponse({"detail": "Fichier trop lourd."}, 413)
    reponse = refus or await suite(request)
    for k, v in ENTETES.items():
        reponse.headers[k] = v
    if request.url.path.startswith("/api/"):
        reponse.headers["Cache-Control"] = "no-store"
    return reponse


@app.exception_handler(service.Refus)
async def refus_metier(_request, e):
    return JSONResponse({"detail": str(e)}, 400)


@app.exception_handler(auth.TropEssais)
async def trop_essais(_request, _e):
    return JSONResponse({"detail": "Trop d'essais. Réessayez dans 15 minutes."}, 429)


def connecte(request: Request) -> dict:
    u = auth.utilisateur_session(request.cookies.get(COOKIE))
    if not u:
        raise HTTPException(401, "Connectez-vous.")
    return u


def responsable(u: dict = Depends(connecte)) -> dict:
    if u["role"] != "responsable":
        raise HTTPException(403, "Action réservée à un responsable.")
    return u


# ---------------------------------------------------------------- session

class Connexion(BaseModel):
    nom: str = Field(max_length=60)
    mot_de_passe: str = Field(max_length=200)


@app.get("/api/sante")
def sante():
    return {"ok": True}


@app.post("/api/connexion")
def connexion(c: Connexion, request: Request, reponse: Response):
    u = auth.verifier(c.nom, c.mot_de_passe)
    if not u:
        raise HTTPException(401, "Nom ou mot de passe incorrect.")
    auth.fermer_session(request.cookies.get(COOKIE))
    reponse.set_cookie(COOKIE, auth.ouvrir_session(u["id"]), max_age=auth.DUREE_SESSION_H * 3600, httponly=True,
                       samesite="strict", secure=request.url.scheme == "https")
    return {"nom": u["nom"], "role": u["role"]}


@app.post("/api/deconnexion")
def deconnexion(request: Request, reponse: Response):
    auth.fermer_session(request.cookies.get(COOKIE))
    reponse.delete_cookie(COOKIE)
    return {"ok": True}


@app.get("/api/moi")
def moi(u: dict = Depends(connecte)):
    return {"nom": u["nom"], "role": u["role"], "telegram": u["telegram"], "bot": bool(os.getenv("TELEGRAM_BOT_TOKEN"))}


# ---------------------------------------------------------------- questions

@app.get("/api/messages")
def lire_messages(u: dict = Depends(connecte)):
    return {"messages": service.messages(u["id"], "web"), "en_cours": service.en_cours(u["id"])}


@app.post("/api/questions")
def poser(texte: str = Form(), photo: UploadFile | None = File(None), u: dict = Depends(connecte)):
    contenu = photo.file.read(service.PHOTO_MAX + 1) if photo else None
    return {"travail": service.poser_question(u, "web", texte, contenu)}


@app.get("/api/travaux/{cle}")
def travail(cle: str, u: dict = Depends(connecte)):
    t = service.etat(cle, u["id"])
    if not t:
        raise HTTPException(404, "Demande inconnue.")
    return t


@app.post("/api/conversation/nouvelle")
def nouvelle(u: dict = Depends(connecte)):
    service.nouvelle_conversation(u["id"], "web")
    return {"ok": True}


# ---------------------------------------------------------------- tickets (validation humaine)

class Decision(BaseModel):
    decision: str = Field(pattern="^(valide|rejete)$")
    titre: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=4000)
    priorite: str = Field(pattern=f"^({'|'.join(db.PRIORITES)})$")
    motif: str | None = Field(None, max_length=500)


@app.get("/api/tickets")
def tickets(u: dict = Depends(connecte)):
    decides = sorted(db.list_tickets("valide") + db.list_tickets("rejete"), key=lambda t: t["decide_le"], reverse=True)
    return {"brouillons": db.list_tickets("brouillon"), "decides": decides[:15]}


@app.post("/api/tickets/{ticket_id}/decision")
def decider(ticket_id: int, d: Decision, u: dict = Depends(responsable)):
    if d.decision == "valide":
        db.update_draft(ticket_id, d.titre.strip(), d.description.strip(), d.priorite, u["nom"])
    if not db.decide(ticket_id, d.decision, u["nom"], (d.motif or "").strip() or None):
        raise HTTPException(409, "Ce ticket n'est plus un brouillon.")
    return {"ok": True}


# ---------------------------------------------------------------- manuels et figures

@app.get("/api/documents")
def documents(u: dict = Depends(connecte)):
    return service.documents()


@app.post("/api/documents")
def ajouter_document(fichier: UploadFile, u: dict = Depends(responsable)):
    return {"travail": service.indexer(u, fichier.filename or "", fichier.file.read(service.PDF_MAX + 1))}


@app.get("/api/images/{nom}")
def image(nom: str, u: dict = Depends(connecte)):
    dossier = (ROOT / C.IMG_DIR).resolve()
    chemin = (dossier / nom).resolve()
    if chemin.parent != dossier or chemin.suffix.lower() != ".png" or not chemin.is_file():
        raise HTTPException(404, "Image introuvable.")
    return FileResponse(chemin, media_type="image/png")


# ---------------------------------------------------------------- Telegram

@app.post("/api/telegram/code")
def code_telegram(u: dict = Depends(connecte)):
    return {"code": auth.code_telegram(u["id"]), "minutes": auth.DUREE_CODE_MIN}


@app.post("/api/telegram/delier")
def delier(u: dict = Depends(connecte)):
    auth.delier_telegram(u["id"])
    return {"ok": True}


app.mount("/", StaticFiles(directory=ROOT / "web", html=True))
