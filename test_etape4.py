"""Tests de l'étape 4 : comptes, droits, API, tickets, bot Telegram.

Usage : python test_etape4.py     (PostgreSQL démarré ; ni Ollama ni Telegram ne sont utilisés)
Tout se passe dans une base temporaire, supprimée à la fin : les vraies données ne sont pas touchées.
"""
import io
import json
import os
import secrets
import sys
import time

import psycopg2

import config as C

BASE = f"maintidoc_test_{secrets.token_hex(4)}"
ROLE = BASE + "_agent"


def admin(sql: str) -> None:
    c = psycopg2.connect(**ADMIN)
    c.autocommit = True
    c.cursor().execute(sql)
    c.close()


ADMIN = dict(C.PG)
admin(f"CREATE DATABASE {BASE}")
C.PG["database"] = os.environ["PGDATABASE"] = BASE
C.ROLE_AGENT = ROLE
os.environ["AGENT_DB_PASSWORD"] = secrets.token_urlsafe(16)
os.environ.pop("TELEGRAM_BOT_TOKEN", None)

echecs = 0


def ok(condition, texte: str) -> None:
    global echecs
    echecs += not condition
    print("OK" if condition else "KO", texte)


def refuse(sql: str) -> bool:
    c = psycopg2.connect(**{**C.PG, "user": ROLE, "password": os.environ["AGENT_DB_PASSWORD"]})
    try:
        with c, c.cursor() as cur:
            cur.execute(sql)
        return False
    except psycopg2.errors.InsufficientPrivilege:
        return True
    finally:
        c.close()


def main() -> None:
    import httpx
    from fastapi.testclient import TestClient
    from PIL import Image

    import agent as A
    import api
    import auth
    import cmms_db as db
    import seed_cmms
    import service
    import tools
    from bot_telegram import Bot

    auth.init_schema()
    seed_cmms.main()
    db.creer_role_agent(os.environ["AGENT_DB_PASSWORD"])

    print("\n--- accès de l'agent à la base")
    brouillon = "INSERT INTO tickets (equipement_id, titre, description, priorite, sources) VALUES ('POMPE-01','t','d','basse','[]') RETURNING id"
    ok(not refuse(brouillon) and not refuse("SELECT * FROM interventions"), "lit la GMAO et crée un brouillon")
    ok(refuse("UPDATE tickets SET statut = 'valide'"), "ne peut pas valider un ticket")
    ok(refuse("INSERT INTO tickets (equipement_id, titre, description, statut) VALUES ('POMPE-01','t','d','valide')"), "ne peut pas créer un ticket déjà validé")
    ok(refuse("SELECT * FROM utilisateurs") and refuse("SELECT * FROM sessions") and refuse("DELETE FROM audit_log"), "ne lit pas les comptes, n'efface pas le journal")

    mdp = secrets.token_urlsafe(12)
    auth.creer_utilisateur("chef", "responsable", mdp)
    auth.creer_utilisateur("tech", "technicien", mdp)
    auth.creer_utilisateur("autre", "technicien", mdp)
    try:
        auth.creer_utilisateur("x", "technicien", "court")
        ok(False, "mot de passe court refusé")
    except ValueError:
        ok(True, "mot de passe court refusé")

    recus = []
    A.build_agent = lambda: A.MCP_STATUS.update(ok=True) or "agent"

    def repondre(_agent, historique, question):
        recus.append((historique, question))
        tools.SOURCES.append({"source": "m.pdf", "page": 2, "type": "image", "image_path": "data/images/m_p2.png"})
        if "panne" in question:
            raise RuntimeError("détail interne")
        time.sleep(0.3)
        return "**Réponse** [m.pdf p.2]"
    A.ask = repondre
    service.describe_photo = lambda p: "voyant orange allumé"
    b = io.BytesIO()
    Image.new("RGB", (50, 50)).save(b, "PNG")
    image = b.getvalue()

    with TestClient(api.app, base_url="http://127.0.0.1") as serveur:
        def client(nom=None):
            c = TestClient(api.app, base_url="http://127.0.0.1", headers={"X-MaintiDoc": "1"})
            if nom:
                assert c.post("/api/connexion", json={"nom": nom, "mot_de_passe": mdp}).status_code == 200
            return c

        def attendre(c, cle):
            for _ in range(100):
                t = c.get(f"/api/travaux/{cle}").json()
                if t["etat"] in ("fini", "erreur"):
                    return t
                time.sleep(0.1)
            raise TimeoutError

        print("\n--- connexion")
        anonyme = client()
        ok(all(anonyme.get(f"/api/{r}").status_code == 401 for r in ("moi", "messages", "tickets", "documents", "travaux/x", "images/x.png")), "lecture refusée sans connexion")
        ok(anonyme.post("/api/questions", data={"texte": "x"}).status_code == 401, "question refusée sans connexion")
        ok(serveur.post("/api/connexion", json={"nom": "chef", "mot_de_passe": mdp}).status_code == 403, "requête d'un autre site refusée (en-tête absent)")
        ok(anonyme.post("/api/connexion", json={"nom": "chef", "mot_de_passe": mdp}, headers={"Origin": "http://pirate.test"}).status_code == 403, "origine étrangère refusée")
        ok(anonyme.get("/", headers={"Host": "pirate.test"}).status_code == 400, "nom d'hôte étranger refusé")
        r = client().post("/api/connexion", json={"nom": "tech", "mot_de_passe": mdp})
        ok(all(x in r.headers["set-cookie"].lower() for x in ("httponly", "samesite=strict")), "cookie protégé")
        codes = [anonyme.post("/api/connexion", json={"nom": "autre", "mot_de_passe": "faux"}).status_code for _ in range(6)]
        ok(codes == [401] * 5 + [429], "blocage après 5 mots de passe faux")
        ok(anonyme.post("/api/connexion", json={"nom": "' OR 1=1 --", "mot_de_passe": "x"}).status_code == 401, "injection SQL sans effet")
        page = anonyme.get("/")
        ok(page.status_code == 200 and "default-src 'self'" in page.headers["content-security-policy"], "page servie avec ses en-têtes de sécurité")

        chef, tech = client("chef"), client("tech")
        print("\n--- questions")
        cle = tech.post("/api/questions", data={"texte": "Ce voyant ?"}, files={"photo": ("../../x.png", image, "image/png")}).json()["travail"]
        ok(chef.get(f"/api/travaux/{cle}").status_code == 404, "réponse invisible pour un autre compte")
        t = attendre(tech, cle)
        ok(t["etat"] == "fini" and t["photo"] and t["sources"][0]["image"] == "m_p2.png", "réponse, photo et sources")
        attendre(tech, tech.post("/api/questions", data={"texte": "Et ensuite ?"}).json()["travail"])
        ok(len(recus[-1][0]) == 2 and "voyant orange" in recus[-1][0][0]["content"], "la photo reste dans la conversation")
        ok(len(tech.get("/api/messages").json()["messages"]) == 4 and not chef.get("/api/messages").json()["messages"], "conversations séparées")
        tech.post("/api/conversation/nouvelle")
        ok(not tech.get("/api/messages").json()["messages"], "nouvelle conversation")
        t = attendre(tech, tech.post("/api/questions", data={"texte": "panne"}).json()["travail"])
        ok(t["etat"] == "erreur" and "interne" not in t["erreur"], "erreur interne non divulguée")
        codes = [tech.post("/api/questions", data={"texte": f"q{i}"}).status_code for i in range(3)]
        ok(codes == [200, 200, 400], "deux demandes en attente au maximum")
        ok(chef.post("/api/questions", data={"texte": "x"}, files={"photo": ("a.png", b"<script>", "image/png")}).status_code == 400, "fausse image refusée")
        ok(chef.post("/api/questions", data={"texte": "x" * 2001}).status_code == 400, "question trop longue refusée")
        ok(all(chef.get(f"/api/images/{n}").status_code == 404 for n in ("..%2F..%2F.env", "%2E%2E%5C%2E%2E%5C.env", "absent.png")), "fichiers hors du dossier d'images inaccessibles")

        print("\n--- tickets et manuels")
        tid = chef.get("/api/tickets").json()["brouillons"][0]["id"]
        d = {"decision": "valide", "titre": "Titre revu", "description": "d", "priorite": "haute"}
        ok(tech.post(f"/api/tickets/{tid}/decision", json=d).status_code == 403, "un technicien ne valide pas")
        ok(chef.post(f"/api/tickets/{tid}/decision", json={**d, "priorite": "x"}).status_code == 422, "priorité invalide refusée")
        ok(chef.post(f"/api/tickets/{tid}/decision", json=d).status_code == 200 and chef.post(f"/api/tickets/{tid}/decision", json=d).status_code == 409, "validation par un responsable, une seule fois")
        v = chef.get("/api/tickets").json()["decides"][0]
        ok(v["decide_par"] == "chef" and v["titre"] == "Titre revu", "validation signée par le compte connecté")
        ok(tech.post("/api/documents", files={"fichier": ("a.pdf", b"%PDF-1.4", "application/pdf")}).status_code == 403, "un technicien n'ajoute pas de manuel")
        ok(chef.post("/api/documents", files={"fichier": ("a.pdf", b"MZ", "application/pdf")}).status_code == 400, "faux PDF refusé")
        recu = {}
        service.ingest_pdf = lambda p: recu.update(nom=os.path.basename(p)) or {"pages": 3, "tables": 2, "images": 1}
        with open("demo/manuel_fictif_POMPE-01.pdf", "rb") as f:
            t = attendre(chef, chef.post("/api/documents", files={"fichier": ("..\\..\\manuel <x>.pdf", f.read(), "application/pdf")}).json()["travail"])
        ok(t["etat"] == "fini" and recu["nom"] == "manuel _x_.pdf", "PDF accepté, nom de fichier nettoyé")

        print("\n--- bot Telegram")
        envois = []

        def telegram(requete: httpx.Request) -> httpx.Response:
            if "/file/" in requete.url.path:
                return httpx.Response(200, content=image)
            if requete.url.path.endswith("sendMessage"):
                envois.append(json.loads(requete.content)["text"])
            return httpx.Response(200, json={"ok": True, "result": {"file_path": "p.jpg", "file_size": 10}})
        bot = Bot("JETON", httpx.MockTransport(telegram))

        def ecrire(texte=None, qui=42, genre="private", **k):
            n = len(envois)
            bot.traiter({"chat": {"id": qui, "type": genre}, "from": {"id": qui}, **({"text": texte} if texte else {}), **k})
            return envois[n:]
        n = len(recus)
        ok("n'est pas relié" in ecrire("POMPE-01 vibre ?")[0] and len(recus) == n, "compte inconnu refusé")
        code = chef.post("/api/telegram/code").json()["code"]
        ok("relié : chef" in ecrire(f"/lier {code}")[0] and chef.get("/api/moi").json()["telegram"], "liaison par code")
        ok("incorrect" in ecrire(f"/lier {code}", qui=43)[0], "code à usage unique")
        essais = [ecrire("/lier FAUX", qui=44)[0] for _ in range(6)]
        ok("Trop d'essais" in essais[-1], "blocage après 5 codes faux")
        ok(ecrire("bonjour", genre="group") == [], "groupes ignorés")
        ok("légende" in ecrire(photo=[{"file_id": "a"}])[0], "photo sans question : explication")
        n = len(envois)
        ecrire(photo=[{"file_id": "a"}], caption="Ce voyant ?")
        for _ in range(100):
            if len(envois) >= n + 2:
                break
            time.sleep(0.1)
        ok("voyant orange" in " ".join(envois[n:]) and "**" not in envois[-1], "photo et question : réponse envoyée")
        ecrire("/delier")
        ok("n'est pas relié" in ecrire("encore")[0], "compte délié")

        print("\n--- fin de session")
        auth.desactiver("chef")
        ok(chef.get("/api/moi").status_code == 401, "compte désactivé : session fermée")
        tech.post("/api/deconnexion")
        ok(tech.get("/api/moi").status_code == 401, "déconnexion")


try:
    main()
finally:
    admin(f"DROP DATABASE IF EXISTS {BASE} WITH (FORCE)")
    admin(f"DROP ROLE IF EXISTS {ROLE}")
print(f"\n{'Tous les tests sont passés.' if not echecs else f'{echecs} test(s) en échec.'}")
sys.exit(bool(echecs))
