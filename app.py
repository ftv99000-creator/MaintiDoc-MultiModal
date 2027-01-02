import pathlib, tempfile
import streamlit as st
import tools
import agent as agent_mod
import auth
import cmms_db
import config as C
from agent import build_agent, ask
from ingest import ingest_pdf, describe_photo

st.set_page_config(page_title="MaintiDoc", page_icon="🔧")
st.title("🔧 MaintiDoc — RAG multimodal")

@st.cache_resource
def get_agent():
    return build_agent()


@st.cache_resource
def init_cmms():
    try:
        auth.init_schema()
        return None
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {e}"


def avec_photo(m: dict) -> str:
    """Texte transmis à l'agent : le message, plus la description de la photo jointe s'il y en a une."""
    if "photo" not in m:
        return m["content"]
    return f"{m['content']}\n\n[Description automatique de la photo jointe : {m['photo']}]"


db_error = init_cmms()
if db_error:
    st.error(f"Base de données indisponible : {db_error}. Lancez « python gerer.py init ».")
    st.stop()
if "utilisateur" not in st.session_state:
    with st.form("connexion"):
        nom = st.text_input("Nom")
        mdp = st.text_input("Mot de passe", type="password")
        if st.form_submit_button("Se connecter"):
            try:
                u = auth.verifier(nom, mdp)
            except auth.TropEssais:
                st.error("Trop d'essais. Réessayez dans 15 minutes.")
            else:
                if u:
                    st.session_state.utilisateur = u
                    st.rerun()
                st.error("Nom ou mot de passe incorrect.")
    st.caption("Créer un compte : python gerer.py utilisateur NOM responsable")
    st.stop()
utilisateur = st.session_state.utilisateur
responsable = utilisateur["role"] == "responsable"
get_agent()  # construit l'agent dès le démarrage : l'état de la connexion MCP est ainsi connu pour la barre latérale

with st.sidebar:
    st.caption(f"{utilisateur['nom']} ({utilisateur['role']})")
    pdf = st.file_uploader("Document PDF", type="pdf") if responsable else None
    if pdf and st.button("Indexer le document"):
        p = pathlib.Path(tempfile.gettempdir()) / pdf.name
        p.write_bytes(pdf.getvalue())
        with st.status("Indexation…") as s:
            stats = ingest_pdf(str(p), progress=lambda m: s.update(label=m))
        st.success(f"{stats['pages']} pages, {stats['tables']} tableaux, {stats['images']} images")
    photo = st.file_uploader("Photo (optionnel)", type=["png", "jpg", "jpeg"])

if "chat" not in st.session_state:
    st.session_state.chat = []

for m in st.session_state.chat:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])

if q := st.chat_input("Votre question technique…"):
    st.session_state.chat.append({"role": "user", "content": q})
    with st.chat_message("user"):
        st.markdown(q)
    if photo:
        st.sidebar.image(photo)
    if photo and photo.file_id != st.session_state.get("photo_decrite"):  # décrite une seule fois
        p = pathlib.Path(tempfile.gettempdir()) / photo.name
        p.write_bytes(photo.getvalue())
        try:
            with st.spinner("Analyse de la photo…"):
                description = describe_photo(str(p))
            # conservée avec le message : les questions suivantes peuvent s'y référer
            st.session_state.chat[-1]["photo"] = description
            st.session_state.photo_decrite = photo.file_id
        except Exception as e:  # noqa: BLE001 — la question reste traitée sans la photo
            st.warning(f"Photo non analysée, réponse sans en tenir compte. Vérifiez que le modèle de vision est installé "
                       f"(`ollama pull {C.VLM_MODEL}`). Détail : {type(e).__name__}: {e}")
    if "photo" in st.session_state.chat[-1]:
        with st.expander("Description automatique de la photo (à vérifier)", expanded=True):
            st.markdown(st.session_state.chat[-1]["photo"])
    messages = [{"role": m["role"], "content": avec_photo(m)} for m in st.session_state.chat]
    tools.SOURCES.clear()
    with st.chat_message("assistant"):
        with st.spinner("Recherche…"):
            ans = ask(get_agent(), messages[:-1], messages[-1]["content"])
        st.markdown(ans)
        with st.expander("Sources consultées"):
            seen = set()
            for s in tools.SOURCES:
                key = (s.get("source"), s.get("page"), s.get("type"), s.get("image_path"))
                if key in seen: continue
                seen.add(key)
                st.caption(f"{s.get('source')} — p.{s.get('page')} ({s.get('type')})")
                if s.get("image_path"):
                    st.image(s["image_path"])
    st.session_state.chat.append({"role": "assistant", "content": ans})

# ---------------------------------------------------------------- Étape 3 : validation humaine des tickets
# (placé en fin de script pour qu'un brouillon créé pendant la réponse apparaisse immédiatement)
with st.sidebar:
    st.divider()
    st.subheader("🎫 Tickets à valider")
    if agent_mod.MCP_STATUS["ok"] and not db_error:
        st.caption("GMAO connectée via MCP : " + ", ".join(agent_mod.MCP_STATUS["tools"]))
    else:
        st.warning("GMAO indisponible (mode documentation seule). "
                   + (db_error or agent_mod.MCP_STATUS["error"] or "Raison inconnue."))
    user = utilisateur["nom"]
    if not responsable:
        st.caption("Seul un responsable peut valider ou rejeter un ticket.")
    if not db_error:
        drafts = cmms_db.list_tickets("brouillon")
        if not drafts:
            st.caption("Aucun brouillon en attente.")
        for t in drafts:
            with st.expander(f"#{t['id']} — {t['titre']}", expanded=True):
                st.caption(f"{t['equipement_id']} · {t['equipement']} · créé le {t['cree_le']:%d/%m/%Y %H:%M}")
                titre = st.text_input("Titre", t["titre"], key=f"ti{t['id']}")
                desc = st.text_area("Description", t["description"], key=f"de{t['id']}", height=140)
                prio = st.selectbox("Priorité", cmms_db.PRIORITES,
                                    index=cmms_db.PRIORITES.index(t["priorite"]), key=f"pr{t['id']}")
                st.markdown("**Sources citées**")
                for src in t["sources"]:
                    st.caption(f"• {src}")
                motif = st.text_input("Motif (si rejet)", key=f"mo{t['id']}")
                c1, c2 = st.columns(2)
                if c1.button("✅ Valider", key=f"ok{t['id']}", disabled=not responsable) and responsable:
                    cmms_db.update_draft(t["id"], titre, desc, prio, user)
                    cmms_db.decide(t["id"], "valide", user)
                    st.rerun()
                if c2.button("❌ Rejeter", key=f"ko{t['id']}", disabled=not responsable) and responsable:
                    cmms_db.decide(t["id"], "rejete", user, motif or None)
                    st.rerun()
        with st.expander("Historique des décisions"):
            done = cmms_db.list_tickets("valide") + cmms_db.list_tickets("rejete")
            for t in sorted(done, key=lambda x: x["decide_le"], reverse=True)[:15]:
                st.caption(f"#{t['id']} {t['statut']} — {t['titre']} ({t['decide_par']})")