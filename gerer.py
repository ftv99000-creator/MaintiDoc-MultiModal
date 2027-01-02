"""Administration et démarrage de MaintiDoc.

  python gerer.py init                     crée .env (secrets), la base, les tables et l'accès restreint de l'agent
  python gerer.py utilisateur NOM ROLE     crée un compte ou change son mot de passe (technicien | responsable)
  python gerer.py desactiver NOM           désactive un compte
  python gerer.py liste                    affiche les comptes
  python gerer.py demarrer                 vérifie tout, puis lance le client web et le bot Telegram
"""
import getpass
import os
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".env"
ANCIEN_MDP = "maintidoc"  # mot de passe des versions précédentes, remplacé par init


def _docker() -> None:
    try:
        r = subprocess.run(["docker", "compose", "up", "-d", "--wait"], cwd=ROOT)
    except FileNotFoundError:
        sys.exit("Docker est introuvable. Installez ou démarrez Docker Desktop.")
    if r.returncode:
        sys.exit("La base n'a pas démarré. Vérifiez que Docker Desktop est lancé.")


def _connexion_possible(mdp: str) -> bool:
    import psycopg2
    import config as C
    try:
        psycopg2.connect(**{**C.PG, "password": mdp}, connect_timeout=5).close()
        return True
    except psycopg2.OperationalError:
        return False


def init() -> None:
    if ENV.exists():
        print(".env existe déjà : secrets conservés.")
    else:
        ENV.write_text(f"POSTGRES_PASSWORD={secrets.token_urlsafe(24)}\nAGENT_DB_PASSWORD={secrets.token_urlsafe(24)}\n"
                       "# Jeton donné par @BotFather (laisser vide pour désactiver le bot)\nTELEGRAM_BOT_TOKEN=\n", encoding="utf-8")
        print(".env créé.")
    import psycopg2
    from psycopg2 import sql
    import config as C
    _docker()
    nouveau = os.getenv("POSTGRES_PASSWORD")
    if not nouveau or not os.getenv("AGENT_DB_PASSWORD"):
        sys.exit("POSTGRES_PASSWORD et AGENT_DB_PASSWORD doivent être définis dans .env.")
    if not _connexion_possible(nouveau):
        if not _connexion_possible(ANCIEN_MDP):
            sys.exit("Connexion à la base impossible : le mot de passe de .env ne correspond pas à celui de la base.")
        c = psycopg2.connect(**{**C.PG, "password": ANCIEN_MDP})
        with c, c.cursor() as cur:
            cur.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(C.PG["user"]), sql.Literal(nouveau)))
        c.close()
        print("Mot de passe de la base remplacé (données conservées).")
    import auth
    import cmms_db
    auth.init_schema()
    cmms_db.creer_role_agent(os.environ["AGENT_DB_PASSWORD"])
    print("Base prête, accès restreint de l'agent créé.")


def utilisateur(nom: str, role: str) -> None:
    import auth
    auth.init_schema()
    mdp = getpass.getpass(f"Mot de passe de {nom} ({auth.MDP_MIN} caractères minimum, rien ne s'affiche) : ")
    if mdp != getpass.getpass("Confirmez : "):
        sys.exit("Les deux mots de passe sont différents.")
    try:
        auth.creer_utilisateur(nom, role, mdp)
    except ValueError as e:
        sys.exit(str(e))
    print(f"Compte enregistré : {nom} ({role}).")


def desactiver(nom: str) -> None:
    import auth
    print("Compte désactivé." if auth.desactiver(nom) else "Compte introuvable.")


def liste() -> None:
    import auth
    auth.init_schema()
    for u in auth.lister():
        print(f"{u['nom']:30} {u['role']:12} {'actif' if u['actif'] else 'désactivé':10} {'Telegram relié' if u['telegram'] else ''}")


def demarrer() -> None:
    if not ENV.exists():
        sys.exit("Première utilisation : lancez d'abord « python gerer.py init ».")
    _docker()
    import ollama
    import auth
    import config as C
    try:
        presents = {m.model.removesuffix(":latest") for m in ollama.list().models}
    except Exception:  # noqa: BLE001
        sys.exit("Ollama ne répond pas. Lancez l'application Ollama.")
    if C.LLM_MODEL.removesuffix(":latest") not in presents:
        sys.exit(f"Modèle absent : {C.LLM_MODEL} (voir « Étape 2 » du README).")
    if C.VLM_MODEL not in presents:
        print(f"Attention : {C.VLM_MODEL} absent, les photos ne seront pas analysées.")
    auth.init_schema()
    if not any(u["actif"] for u in auth.lister()):
        sys.exit("Aucun compte. Créez-en un : python gerer.py utilisateur VOTRE_NOM responsable")
    import uvicorn
    print(f"\nMaintiDoc : http://127.0.0.1:{C.WEB_PORT}  (Ctrl+C pour arrêter)\n")
    uvicorn.run("api:app", host="127.0.0.1", port=C.WEB_PORT, log_level="warning")


COMMANDES = {"init": (init, 0), "utilisateur": (utilisateur, 2), "desactiver": (desactiver, 1), "liste": (liste, 0),
             "demarrer": (demarrer, 0)}

if __name__ == "__main__":
    os.chdir(ROOT)
    nom, *args = sys.argv[1:] or [""]
    if nom not in COMMANDES or len(args) != COMMANDES[nom][1]:
        sys.exit(__doc__)
    COMMANDES[nom][0](*args)
