"""Comptes, rôles, sessions et liaison Telegram.

Rôles : « technicien » (questions, brouillons) ; « responsable » (en plus : valider les tickets, indexer des manuels).
Mots de passe hachés avec scrypt ; seuls les condensats des jetons de session et des codes sont enregistrés.
"""
import hashlib
import hmac
import secrets
import threading
import time

import cmms_db as db

ROLES = ("technicien", "responsable")
MDP_MIN = 10
DUREE_SESSION_H = 12
DUREE_CODE_MIN = 10
ESSAIS_MAX, FENETRE_S = 5, 15 * 60

SCHEMA = """
CREATE TABLE IF NOT EXISTS utilisateurs (
    id          SERIAL PRIMARY KEY,
    nom         TEXT NOT NULL UNIQUE,
    role        TEXT NOT NULL CHECK (role IN ('technicien', 'responsable')),
    mdp         TEXT NOT NULL,
    actif       BOOLEAN NOT NULL DEFAULT true,
    telegram_id BIGINT UNIQUE
);
CREATE TABLE IF NOT EXISTS sessions (
    jeton          TEXT PRIMARY KEY,
    utilisateur_id INTEGER NOT NULL REFERENCES utilisateurs(id) ON DELETE CASCADE,
    expire         TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS codes_telegram (
    code           TEXT PRIMARY KEY,
    utilisateur_id INTEGER NOT NULL UNIQUE REFERENCES utilisateurs(id) ON DELETE CASCADE,
    expire         TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id             SERIAL PRIMARY KEY,
    utilisateur_id INTEGER NOT NULL REFERENCES utilisateurs(id) ON DELETE CASCADE,
    canal          TEXT NOT NULL,
    role           TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    contenu        TEXT NOT NULL,
    photo          TEXT,
    sources        JSONB NOT NULL DEFAULT '[]',
    active         BOOLEAN NOT NULL DEFAULT true,
    cree_le        TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


class TropEssais(Exception):
    """Trop d'échecs récents : réessayer plus tard."""


def init_schema() -> None:
    db.init_schema()
    with db.cursor() as cur:
        cur.execute(SCHEMA)


# ---------------------------------------------------------------- mots de passe

def _hacher(mdp: str, sel: bytes) -> str:
    return hashlib.scrypt(mdp.encode(), salt=sel, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024).hex()


def hacher(mdp: str) -> str:
    sel = secrets.token_bytes(16)
    return f"{sel.hex()}${_hacher(mdp, sel)}"


_LEURRE = hacher(secrets.token_hex(8))  # même durée de calcul quand le compte n'existe pas


def _correspond(mdp: str, enregistre: str) -> bool:
    sel, condensat = enregistre.split("$")
    return hmac.compare_digest(_hacher(mdp, bytes.fromhex(sel)), condensat)


def _condensat(jeton: str) -> str:
    return hashlib.sha256(jeton.encode()).hexdigest()


# ---------------------------------------------------------------- limitation des essais

_echecs: dict[str, list[float]] = {}
_verrou = threading.Lock()


def _controler(cle: str) -> None:
    with _verrou:
        recents = [t for t in _echecs.get(cle, []) if time.monotonic() - t < FENETRE_S]
        _echecs[cle] = recents
        if len(recents) >= ESSAIS_MAX:
            raise TropEssais


def _echec(cle: str) -> None:
    with _verrou:
        _echecs.setdefault(cle, []).append(time.monotonic())


# ---------------------------------------------------------------- comptes

def creer_utilisateur(nom: str, role: str, mdp: str) -> None:
    """Crée le compte, ou change le rôle et le mot de passe s'il existe (et ferme ses sessions)."""
    nom = nom.strip()
    if not nom or len(nom) > 60:
        raise ValueError("Le nom doit faire entre 1 et 60 caractères.")
    if role not in ROLES:
        raise ValueError(f"Rôle inconnu. Valeurs possibles : {', '.join(ROLES)}.")
    if len(mdp) < MDP_MIN:
        raise ValueError(f"Le mot de passe doit faire au moins {MDP_MIN} caractères.")
    with db.cursor() as cur:
        cur.execute(
            """INSERT INTO utilisateurs (nom, role, mdp) VALUES (%s, %s, %s)
               ON CONFLICT (nom) DO UPDATE SET role = EXCLUDED.role, mdp = EXCLUDED.mdp, actif = true RETURNING id""",
            (nom, role, hacher(mdp)))
        cur.execute("DELETE FROM sessions WHERE utilisateur_id = %s", (cur.fetchone()["id"],))
    db.audit("administration", "compte_enregistre", {"nom": nom, "role": role})


def desactiver(nom: str) -> bool:
    with db.cursor() as cur:
        cur.execute("UPDATE utilisateurs SET actif = false, telegram_id = NULL WHERE nom = %s RETURNING id", (nom,))
        ligne = cur.fetchone()
        if ligne:
            cur.execute("DELETE FROM sessions WHERE utilisateur_id = %s", (ligne["id"],))
            cur.execute("DELETE FROM codes_telegram WHERE utilisateur_id = %s", (ligne["id"],))
    if ligne:
        db.audit("administration", "compte_desactive", {"nom": nom})
    return ligne is not None


def lister() -> list[dict]:
    with db.cursor() as cur:
        cur.execute("SELECT nom, role, actif, telegram_id IS NOT NULL AS telegram FROM utilisateurs ORDER BY nom")
        return [dict(r) for r in cur.fetchall()]


def verifier(nom: str, mdp: str) -> dict | None:
    """Renvoie {id, nom, role} si le mot de passe est bon. Lève TropEssais après plusieurs échecs."""
    nom = nom.strip()
    cle = f"compte:{nom.lower()}"
    _controler(cle)
    with db.cursor() as cur:
        cur.execute("SELECT id, nom, role, mdp FROM utilisateurs WHERE nom = %s AND actif", (nom,))
        u = cur.fetchone()
    if not _correspond(mdp, u["mdp"] if u else _LEURRE) or not u:
        _echec(cle)
        db.audit("connexion", "echec", {"nom": nom[:60]})
        return None
    with _verrou:
        _echecs.pop(cle, None)
    db.audit(u["nom"], "connexion")
    return {k: u[k] for k in ("id", "nom", "role")}


# ---------------------------------------------------------------- sessions web

def ouvrir_session(utilisateur_id: int) -> str:
    jeton = secrets.token_urlsafe(32)
    with db.cursor() as cur:
        cur.execute("DELETE FROM sessions WHERE expire < now()")
        cur.execute("INSERT INTO sessions (jeton, utilisateur_id, expire) VALUES (%s, %s, now() + %s * interval '1 hour')",
                    (_condensat(jeton), utilisateur_id, DUREE_SESSION_H))
    return jeton


def utilisateur_session(jeton: str | None) -> dict | None:
    if not jeton:
        return None
    with db.cursor() as cur:
        cur.execute(
            """SELECT u.id, u.nom, u.role, u.telegram_id IS NOT NULL AS telegram
               FROM sessions s JOIN utilisateurs u ON u.id = s.utilisateur_id
               WHERE s.jeton = %s AND s.expire > now() AND u.actif""", (_condensat(jeton),))
        u = cur.fetchone()
    return dict(u) if u else None


def fermer_session(jeton: str | None) -> None:
    if jeton:
        with db.cursor() as cur:
            cur.execute("DELETE FROM sessions WHERE jeton = %s", (_condensat(jeton),))


# ---------------------------------------------------------------- liaison Telegram

def code_telegram(utilisateur_id: int) -> str:
    """Code à usage unique, à envoyer au bot pour relier son compte Telegram."""
    code = secrets.token_hex(4).upper()
    with db.cursor() as cur:
        cur.execute(
            """INSERT INTO codes_telegram (code, utilisateur_id, expire) VALUES (%s, %s, now() + %s * interval '1 minute')
               ON CONFLICT (utilisateur_id) DO UPDATE SET code = EXCLUDED.code, expire = EXCLUDED.expire""",
            (_condensat(code), utilisateur_id, DUREE_CODE_MIN))
    return code


def lier_telegram(code: str, telegram_id: int) -> dict | None:
    cle = f"telegram:{telegram_id}"
    _controler(cle)
    with db.cursor() as cur:
        cur.execute("DELETE FROM codes_telegram WHERE code = %s AND expire > now() RETURNING utilisateur_id",
                    (_condensat(code.strip().upper()),))
        ligne = cur.fetchone()
        if ligne:
            cur.execute("UPDATE utilisateurs SET telegram_id = NULL WHERE telegram_id = %s", (telegram_id,))
            cur.execute("UPDATE utilisateurs SET telegram_id = %s WHERE id = %s AND actif RETURNING id, nom, role",
                        (telegram_id, ligne["utilisateur_id"]))
            ligne = cur.fetchone()
    if not ligne:
        _echec(cle)
        return None
    db.audit(ligne["nom"], "telegram_lie")
    return dict(ligne)


def delier_telegram(utilisateur_id: int) -> None:
    with db.cursor() as cur:
        cur.execute("UPDATE utilisateurs SET telegram_id = NULL WHERE id = %s", (utilisateur_id,))


def utilisateur_telegram(telegram_id: int) -> dict | None:
    with db.cursor() as cur:
        cur.execute("SELECT id, nom, role FROM utilisateurs WHERE telegram_id = %s AND actif", (telegram_id,))
        u = cur.fetchone()
    return dict(u) if u else None
