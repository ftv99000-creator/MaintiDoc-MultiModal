import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))   # secrets créés par « python gerer.py init », jamais versionnés

PG = dict(
    host=os.getenv("PGHOST", "127.0.0.1"),   # pas « localhost » : 2 s perdues par connexion à essayer IPv6 sous Windows
    port=int(os.getenv("PGPORT", 5432)),
    user=os.getenv("PGUSER", "maintidoc"),
    password=os.getenv("PGPASSWORD") or os.getenv("POSTGRES_PASSWORD", "maintidoc"),
    database=os.getenv("PGDATABASE", "maintidoc"),
)
EMBED_MODEL, EMBED_DIM = "BAAI/bge-m3", 1024          # texte (multilingue, open source)
CLIP_MODEL, CLIP_DIM = "clip-ViT-B-32", 512            # images
LLM_MODEL = os.getenv("LLM_MODEL", "maintidoc")        # génération + tool calling (fine-tuné, voir Modelfile)
VLM_MODEL = os.getenv("VLM_MODEL", "qwen2.5vl:3b")     # légendes d'images
IMG_DIR = "data/images"
# --- Étape 3 : MCP / GMAO simulée ---
CMMS_SERVER = "mcp_servers/cmms_server.py"   # serveur MCP stdio lancé par l'agent
# --- Étape 4 : client web, Telegram, sécurité ---
ROLE_AGENT = "maintidoc_agent"               # rôle PostgreSQL restreint du serveur MCP
WEB_PORT = int(os.getenv("WEB_PORT", 8000))


def env_mcp() -> dict[str, str]:
    """Environnement du serveur MCP : accès restreint à la base, sans les autres secrets."""
    env = {k: v for k, v in os.environ.items() if k not in ("TELEGRAM_BOT_TOKEN", "POSTGRES_PASSWORD")}
    if os.getenv("AGENT_DB_PASSWORD"):
        env.update(PGUSER=ROLE_AGENT, PGPASSWORD=os.environ["AGENT_DB_PASSWORD"])
    return env
