"use strict";
// Les textes (réponses, GMAO, tickets) sont toujours insérés avec textContent, jamais comme du HTML.

const $ = (s) => document.querySelector(s);
let moi = null, photo = null;

function el(nom, props = {}, ...enfants) {
  const e = Object.assign(document.createElement(nom), props);
  e.append(...enfants.filter((x) => x != null));
  return e;
}

async function api(chemin, options = {}) {
  const o = { ...options, headers: { "X-MaintiDoc": "1" } };
  if (o.json) { o.body = JSON.stringify(o.json); o.headers["Content-Type"] = "application/json"; delete o.json; }
  let r;
  try { r = await fetch("/api/" + chemin, o); }
  catch { throw new Error("Le serveur ne répond pas. Vérifiez que MaintiDoc est démarré."); }
  const corps = await r.json().catch(() => ({}));
  if (r.ok) return corps;
  if (r.status === 401 && moi) { moi = null; afficherConnexion(); }
  throw Object.assign(new Error(typeof corps.detail === "string" ? corps.detail : "Demande refusée : vérifiez les champs."), { statut: r.status });
}
const poster = (chemin, json = {}) => api(chemin, { method: "POST", json });

function erreur(formulaire, message) {
  const p = formulaire.querySelector(".erreur");
  p.textContent = message || "";
  p.hidden = !message;
}

// ---------------------------------------------------------------- session

function afficherConnexion() {
  $("#application").hidden = true;
  $("#connexion").hidden = false;
  $("#fil").replaceChildren();
  $("#form-connexion [name=nom]").focus();
}

async function ouvrir() {
  moi = await api("moi");
  $("#connexion").hidden = true;
  $("#application").hidden = false;
  const chef = moi.role === "responsable";
  $("#qui").textContent = `${moi.nom} · ${moi.role}`;
  $("#info-role").textContent = chef ? "" : "Seul un responsable peut valider ou rejeter un ticket.";
  $("#ajout-document").hidden = !chef;
  afficherTelegram();
  await Promise.all([chargerMessages(), chargerTickets(), chargerDocuments()]);
}

$("#form-connexion").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target, bouton = f.querySelector("button");
  bouton.disabled = true;
  try {
    await poster("connexion", { nom: f.nom.value, mot_de_passe: f.mdp.value });
    f.reset(); erreur(f);
    await ouvrir();
  } catch (e) { erreur(f, e.message); }
  bouton.disabled = false;
});

$("#deconnexion").addEventListener("click", async () => {
  await poster("deconnexion").catch(() => {});
  moi = null;
  afficherConnexion();
});

// ---------------------------------------------------------------- conversation

function texteRiche(texte) {  // seule mise en forme gérée : **gras**
  const d = el("div", { className: "texte" });
  texte.split(/\*\*(.+?)\*\*/gs).forEach((t, i) => d.append(i % 2 ? el("strong", { textContent: t }) : t));
  return d;
}

function bulle(m) {
  const d = el("article", { className: "message " + m.role }, texteRiche(m.contenu));
  if (m.photo) d.append(el("details", { open: true }, el("summary", { textContent: "Vu sur la photo (à vérifier)" }), texteRiche(m.photo)));
  if (m.sources?.length) {
    const ul = el("ul");
    for (const s of m.sources) {
      const li = el("li", { textContent: `${s.source}, p.${s.page} (${s.type})` });
      if (s.image) li.append(el("img", { src: "/api/images/" + encodeURIComponent(s.image), alt: `Figure de la page ${s.page}`, loading: "lazy" }));
      ul.append(li);
    }
    d.append(el("details", {}, el("summary", { textContent: `Sources consultées (${m.sources.length})` }), ul));
  }
  return d;
}

const defiler = () => { const f = $("#fil"); f.scrollTop = f.scrollHeight; };

async function chargerMessages() {
  const { messages, en_cours } = await api("messages");
  const vide = el("p", { className: "vide", textContent: "Décrivez le problème ou posez une question, par exemple : « POMPE-01 vibre, a-t-on déjà vu ça ? ». Vous pouvez joindre une photo du panneau de commande." });
  $("#fil").replaceChildren(...(messages.length ? messages.map(bulle) : [vide]));
  defiler();
  if (en_cours.length) suivre(en_cours.at(-1)).catch(() => {});
}

async function attendre(cle, progres) {
  const debut = Date.now();
  for (;;) {
    const t = await api("travaux/" + encodeURIComponent(cle));
    if (t.etat === "fini") return t;
    if (t.etat === "erreur") throw new Error(t.erreur);
    progres(t, Math.round((Date.now() - debut) / 1000));
    await new Promise((r) => setTimeout(r, 2000));
  }
}

async function suivre(cle) {
  const attente = el("p", { className: "message attente", textContent: "Recherche en cours…" });
  $("#fil").append(attente); defiler();
  try {
    await attendre(cle, (t, s) => {
      attente.textContent = t.devant ? `En attente : ${t.devant} demande(s) avant la vôtre.` : `Recherche en cours… ${s} s (souvent 1 à 5 minutes)`;
    });
    await Promise.all([chargerMessages(), chargerTickets()]);
  } catch (e) {
    attente.className = "message erreur";
    attente.textContent = e.message;
  }
}

$("#form-question").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target, texte = f.texte.value.trim(), bouton = f.querySelector(".principal");
  if (!texte || bouton.disabled) return;
  const donnees = new FormData();
  donnees.append("texte", texte);
  if (photo) donnees.append("photo", photo);
  bouton.disabled = true; erreur(f);
  try {
    const { travail } = await api("questions", { method: "POST", body: donnees });
    f.reset(); choisirPhoto(null);
    $("#fil .vide")?.remove();
    $("#fil").append(bulle({ role: "user", contenu: texte }));
    await suivre(travail);
  } catch (e) { erreur(f, e.message); }
  bouton.disabled = false;
});

$("#form-question textarea").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); $("#form-question").requestSubmit(); }
});

function choisirPhoto(fichier) {
  photo = fichier;
  const img = $("#apercu img");
  if (img.src) URL.revokeObjectURL(img.src);
  if (fichier) img.src = URL.createObjectURL(fichier); else img.removeAttribute("src");
  $("#apercu").hidden = !fichier;
  $("#photo").value = "";
}
$("#photo").addEventListener("change", (ev) => { if (ev.target.files[0]) choisirPhoto(ev.target.files[0]); });
$("#retirer-photo").addEventListener("click", () => choisirPhoto(null));
$("#nouvelle").addEventListener("click", async () => {
  try { await poster("conversation/nouvelle"); await chargerMessages(); } catch (e) { erreur($("#form-question"), e.message); }
});

// ---------------------------------------------------------------- tickets

function carteTicket(t) {
  const chef = moi.role === "responsable";
  const titre = el("input", { value: t.titre, maxLength: 120, disabled: !chef });
  const desc = el("textarea", { value: t.description, rows: 5, maxLength: 4000, disabled: !chef });
  const prio = el("select", { disabled: !chef }, ...["basse", "normale", "haute", "critique"].map((p) => el("option", { value: p, textContent: p, selected: p === t.priorite })));
  const carte = el("form", { className: "ticket" },
    el("p", {}, el("strong", { textContent: `#${t.id} · ${t.equipement_id}` })),
    el("p", { className: "discret", textContent: `${t.equipement}, créé le ${new Date(t.cree_le).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" })}` }),
    el("label", {}, "Titre", titre), el("label", {}, "Description", desc), el("label", {}, "Priorité", prio),
    el("p", { className: "discret", textContent: "Sources : " + t.sources.join(" ; ") }));
  if (!chef) return carte;
  const motif = el("input", { maxLength: 500 });
  const decider = async (decision) => {
    erreur(carte);
    try {
      await poster(`tickets/${t.id}/decision`, { decision, titre: titre.value, description: desc.value, priorite: prio.value, motif: motif.value });
      await chargerTickets();
    } catch (e) { if (e.statut === 409) await chargerTickets(); else erreur(carte, e.message); }
  };
  const rejeter = el("button", { type: "button", textContent: "Rejeter" });
  rejeter.addEventListener("click", () => decider("rejete"));
  carte.addEventListener("submit", (ev) => { ev.preventDefault(); decider("valide"); });
  carte.append(el("label", {}, "Motif (en cas de rejet)", motif), el("p", { className: "erreur", hidden: true }),
    el("div", { className: "actions" }, rejeter, el("button", { className: "principal", textContent: "Valider" })));
  return carte;
}

async function chargerTickets() {
  const { brouillons, decides } = await api("tickets");
  $("#brouillons").replaceChildren(...(brouillons.length ? brouillons.map(carteTicket) : [el("p", { className: "discret", textContent: "Aucun brouillon en attente." })]));
  $("#decides").replaceChildren(...decides.map((t) => el("li", { textContent: `#${t.id} ${t.statut === "valide" ? "validé" : "rejeté"} par ${t.decide_par} : ${t.titre}` })));
  $("#nb-tickets").textContent = brouillons.length;
  $("#nb-tickets").hidden = !brouillons.length;
}

// ---------------------------------------------------------------- manuels

async function chargerDocuments() {
  const docs = await api("documents");
  $("#documents").replaceChildren(...(docs.length ? docs.map((d) => el("li", { textContent: `${d.nom} (${d.pages} p.)` })) : [el("li", { textContent: "Aucun manuel indexé." })]));
}

$("#pdf").addEventListener("change", async (ev) => {
  const fichier = ev.target.files[0], etat = $("#etat-document");
  if (!fichier) return;
  const donnees = new FormData();
  donnees.append("fichier", fichier);
  ev.target.value = "";
  try {
    etat.textContent = "Envoi…";
    const { travail } = await api("documents", { method: "POST", body: donnees });
    const t = await attendre(travail, (x, s) => { etat.textContent = x.devant ? "En attente…" : `Indexation de ${fichier.name}… ${s} s`; });
    etat.textContent = `${t.nom} indexé : ${t.stats.pages} pages, ${t.stats.tables} tableaux, ${t.stats.images} images.`;
    await chargerDocuments();
  } catch (e) { etat.textContent = e.message; }
});

// ---------------------------------------------------------------- Telegram

function afficherTelegram() {
  const b = $("#telegram");
  b.hidden = !moi.bot;
  b.textContent = moi.telegram ? "Délier Telegram" : "Relier Telegram";
  $("#etat-telegram").textContent = !moi.bot ? "Le bot n'est pas activé sur ce serveur."
    : moi.telegram ? "Votre compte Telegram est relié."
    : "Posez vos questions depuis Telegram. Vos messages et photos passent alors par les serveurs de Telegram.";
}

$("#telegram").addEventListener("click", async () => {
  try {
    if (moi.telegram) { await poster("telegram/delier"); moi = await api("moi"); return afficherTelegram(); }
    const { code, minutes } = await poster("telegram/code");
    $("#etat-telegram").textContent = `Envoyez ce message au bot dans les ${minutes} minutes : /lier ${code}`;
  } catch (e) { $("#etat-telegram").textContent = e.message; }
});

// ---------------------------------------------------------------- démarrage

for (const [id, panneau] of [["#onglet-chat", false], ["#onglet-panneau", true]]) {
  $(id).addEventListener("click", () => {
    $("#application").classList.toggle("vue-panneau", panneau);
    $("#onglet-chat").setAttribute("aria-pressed", String(!panneau));
    $("#onglet-panneau").setAttribute("aria-pressed", String(panneau));
  });
}
ouvrir().catch(afficherConnexion);
