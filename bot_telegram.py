"""Bot Telegram de MaintiDoc, lancé par api.py si TELEGRAM_BOT_TOKEN est défini.

Il interroge Telegram (long polling) : aucune adresse publique n'est nécessaire.
Seuls les comptes reliés par un code créé dans le client web sont servis, en conversation privée.
La validation des tickets reste réservée au client web.
"""
import logging
import threading

import httpx

import auth
import service

logging.getLogger("httpx").setLevel(logging.WARNING)  # ses journaux contiennent l'URL, donc le jeton

AIDE = ("Posez une question, ou envoyez une photo avec votre question en légende.\n\n"
        "/nouveau : commencer une nouvelle conversation\n/delier : déconnecter ce compte Telegram\n\n"
        "Les tickets restent des brouillons : un responsable les valide dans le client web.")
INCONNU = ("Ce compte Telegram n'est pas relié à MaintiDoc. Dans le client web, cliquez sur « Relier Telegram », "
           "puis envoyez ici : /lier suivi du code affiché.")


class Bot:
    def __init__(self, jeton: str, transport: httpx.BaseTransport | None = None):
        self._jeton = jeton
        self._http = httpx.Client(base_url="https://api.telegram.org", timeout=40, transport=transport)
        self._stop = threading.Event()

    def demarrer(self) -> None:
        threading.Thread(target=self._boucle, name="maintidoc-telegram", daemon=True).start()

    def arreter(self) -> None:
        self._stop.set()

    def _appeler(self, methode: str, **params):
        r = self._http.post(f"/bot{self._jeton}/{methode}", json=params)
        if r.status_code != 200:  # pas de raise_for_status : son message contient le jeton
            raise RuntimeError(f"Telegram {methode} : HTTP {r.status_code}")
        return r.json()["result"]

    def envoyer(self, chat: int, texte: str) -> None:
        texte = texte.replace("**", "")
        try:
            for i in range(0, len(texte), 4000):
                self._appeler("sendMessage", chat_id=chat, text=texte[i:i + 4000])
        except Exception as e:  # noqa: BLE001
            print(f"[telegram] envoi impossible ({type(e).__name__})")

    def _boucle(self) -> None:
        suivant, attente = 0, 5
        while not self._stop.is_set():
            try:
                for u in self._appeler("getUpdates", offset=suivant, timeout=25, allowed_updates=["message"]):
                    suivant = u["update_id"] + 1
                    self.traiter(u.get("message") or {})
                attente = 5
            except Exception as e:  # noqa: BLE001 — coupure réseau ou jeton refusé : on réessaie, de moins en moins souvent
                print(f"[telegram] {e if isinstance(e, RuntimeError) else type(e).__name__}, nouvel essai dans {attente} s")
                self._stop.wait(attente)
                attente = min(attente * 2, 300)

    def traiter(self, m: dict) -> None:
        if m.get("chat", {}).get("type") != "private" or "from" not in m:
            return
        chat = m["chat"]["id"]
        try:
            self._repondre(chat, m["from"]["id"], m)
        except service.Refus as e:
            self.envoyer(chat, str(e))
        except auth.TropEssais:
            self.envoyer(chat, "Trop d'essais. Réessayez dans 15 minutes.")
        except Exception as e:  # noqa: BLE001
            print(f"[telegram] message non traité ({type(e).__name__})")
            self.envoyer(chat, "Une erreur est survenue. Réessayez dans un instant.")

    def _repondre(self, chat: int, telegram_id: int, m: dict) -> None:
        texte = (m.get("text") or m.get("caption") or "").strip()
        commande, _, reste = texte.partition(" ")
        if commande == "/lier":
            u = auth.lier_telegram(reste, telegram_id)
            return self.envoyer(chat, f"Compte relié : {u['nom']}.\n\n{AIDE}" if u else "Code incorrect ou expiré.")
        u = auth.utilisateur_telegram(telegram_id)
        if not u:
            return self.envoyer(chat, INCONNU)
        if commande in ("/start", "/aide", "/help"):
            return self.envoyer(chat, AIDE)
        if commande == "/nouveau":
            service.nouvelle_conversation(u["id"], "telegram")
            return self.envoyer(chat, "Nouvelle conversation.")
        if commande == "/delier":
            auth.delier_telegram(u["id"])
            return self.envoyer(chat, "Ce compte Telegram n'est plus relié.")
        photo = None
        if m.get("photo"):
            if not texte:
                return self.envoyer(chat, "Renvoyez la photo avec votre question en légende.")
            photo = self._telecharger(m["photo"][-1]["file_id"])  # la dernière est la plus grande
        elif not texte:
            return self.envoyer(chat, "Je ne traite que le texte et les photos.")
        service.poser_question(u, "telegram", texte, photo, quand_fini=lambda t: self._rendre(chat, telegram_id, u, t))
        self.envoyer(chat, "Question reçue. La réponse prend généralement 1 à 5 minutes.")

    def _telecharger(self, file_id: str) -> bytes:
        infos = self._appeler("getFile", file_id=file_id)
        if infos.get("file_size", 0) > service.PHOTO_MAX:
            raise service.Refus("Photo trop lourde (10 Mo maximum).")
        r = self._http.get(f"/file/bot{self._jeton}/{infos['file_path']}")
        if r.status_code != 200:
            raise RuntimeError("téléchargement de la photo")
        return r.content

    def _rendre(self, chat: int, telegram_id: int, u: dict, t: dict) -> None:
        actuel = auth.utilisateur_telegram(telegram_id)
        if not actuel or actuel["id"] != u["id"]:  # compte délié ou désactivé pendant le traitement
            return
        if t["etat"] == "erreur":
            return self.envoyer(chat, t["erreur"])
        parties = [t["reponse"]]
        if t.get("photo"):
            parties.insert(0, f"Ce que j'ai vu sur la photo (à vérifier) :\n{t['photo']}")
        self.envoyer(chat, "\n\n".join(parties))
