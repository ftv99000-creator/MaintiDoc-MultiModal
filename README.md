# 🔧 MaintiDoc

Assistant documentaire destiné aux techniciens de maintenance. Il exploite des manuels techniques (texte, tableaux, schémas, photos) pour répondre à des questions avec des **références vérifiables** (fichier + page).

> **État du projet : Étape 4 sur 4** — RAG agentique multimodal, historique des interventions, tickets avec validation humaine, client web et bot Telegram, sur un seul PC.
> MaintiDoc ne pilote aucun équipement et ne remplace pas un technicien habilité.

## Fonctionnalités

- **Extraction multimodale** d'un PDF : texte, tableaux, images et figures vectorielles (PyMuPDF)
- **Indexation vectorielle** avec LlamaIndex, embeddings open source (`BAAI/bge-m3`) et stockage dans **PostgreSQL + pgvector**
- **Recherche d'images** avec **CLIP** et par **légendes textuelles** générées par un modèle de vision
- **Pipeline RAG** avec un LLM open source (Qwen via **Ollama**), réponses fondées sur le contexte retrouvé et citées `[fichier p.N]`
- **Agent LangChain** qui choisit ses outils de recherche (texte, tableaux, figures, recherche visuelle)
- **Client web** avec comptes et rôles : questions, photo, sources, validation des tickets, ajout de manuels
- **Bot Telegram** : questions et photos depuis un téléphone
- **Interface Streamlit** : version de démonstration des étapes 1 à 3, avec les mêmes comptes

## Architecture

```mermaid
flowchart LR
    PDF[PDF] --> P[Extraction PyMuPDF]
    P --> T[Texte + tableaux]
    P --> I[Images / figures]
    I --> V[Modèle de vision<br/>légendes]
    I --> C[CLIP]
    T --> E[Embeddings bge-m3]
    V --> E
    E --> PG[(PostgreSQL<br/>pgvector)]
    C --> PG
    Q[Question] --> A[Agent LangChain<br/>Qwen / Ollama]
    A -->|outils| PG
    PG --> A
    A --> R[Réponse + sources]
```

## Prérequis

- Python 3.10+ (testé avec 3.12)
- [Docker](https://www.docker.com/) (pour PostgreSQL + pgvector)
- [Ollama](https://ollama.com/)
- RAM conseillée : 16 Go pour les modèles 7B ; 8 Go suffisent avec les modèles 3B

## Installation

```bash
git clone https://github.com/<votre-compte>/maintidoc.git
cd maintidoc

# 1. Modèles Ollama
# LLM par défaut : maintidoc, à créer depuis le GGUF (voir « Étape 2 »)
ollama pull qwen2.5:7b        # alternative sans le GGUF (ou qwen2.5:3b) : définir LLM_MODEL
ollama pull qwen2.5vl:3b      # légendes d'images et description de photos

# 2. Dépendances Python
python -m venv .venv
.venv\Scripts\activate        # Linux/macOS : source .venv/bin/activate
pip install -r requirements.txt

# 3. Secrets, base de données et données fictives
python gerer.py init          # crée .env, démarre PostgreSQL, crée les tables et l'accès restreint de l'agent
python seed_cmms.py

# 4. Premier compte (le mot de passe est demandé sans s'afficher)
python gerer.py utilisateur VOTRE_NOM responsable
```

## Utilisation

```bash
python gerer.py demarrer      # http://127.0.0.1:8000
```

1. Connectez-vous, puis ajoutez un manuel avec **Ajouter un PDF** (rôle responsable).
2. Posez vos questions. Une réponse prend généralement 1 à 5 minutes sans carte graphique ; les demandes sont traitées une par une.
3. (Optionnel) Joignez une photo d'équipement : elle est décrite automatiquement et la description, affichée et à vérifier, est ajoutée à la question.
4. Ouvrez **Sources consultées** pour vérifier les passages et figures utilisés.

**Démonstration** : indexez `demo/manuel_fictif_POMPE-01.pdf` (document **fictif**, à ne pas utiliser sur une installation réelle), joignez `demo/photo_panneau_POMPE-01.png`, puis demandez : « Que signifie ce voyant orange ? Consulte les dernières interventions et prépare un ticket si nécessaire. »

**Contrôles sur les réponses** (`agent.py`) : un ticket ou une intervention GMAO que les outils n'ont pas fournis est refusé, et la documentation est consultée d'office quand la question porte dessus et que le modèle l'a oubliée. Une génération qui tourne en boucle est coupée, puis relancée une fois ; en cas de nouvel échec, les interventions trouvées dans la GMAO sont affichées telles quelles.

Exemples de questions :
- « Quelles sont les valeurs de la table de comparaison des modèles ? »
- « Montre le schéma de l'architecture. »
- « Explique le mécanisme décrit à la section 3. »

## Structure du projet

| Fichier | Rôle |
|---|---|
| `gerer.py` | Installation, comptes et démarrage |
| `api.py`, `web/` | API et client web |
| `bot_telegram.py` | Bot Telegram |
| `service.py` | File de questions et conversations, communes au web et à Telegram |
| `auth.py` | Comptes, rôles, sessions, liaison Telegram |
| `test_etape4.py` | Tests de l'étape 4, sur une base temporaire |
| `app.py` | Interface Streamlit (démonstration) |
| `agent.py` | Agent LangChain et prompt système |
| `tools.py` | Outils de recherche (texte, tableaux, figures, CLIP) |
| `ingest.py` | Extraction du PDF, légendes, indexation |
| `stores.py` | Connexions pgvector, modèles d'embeddings et CLIP |
| `config.py` | Paramètres (modèles, base de données) |
| `docker-compose.yml` | PostgreSQL + pgvector |
| `make_dataset.py`, `dataset/` | Jeu d'entraînement du fine-tuning |
| `Modelfile` | Import du modèle fine-tuné dans Ollama |
| `evaluate.py` | Évaluation de l'agent (comparaison de modèles) |

## Configuration

Les modèles se règlent dans `config.py` ou par variables d'environnement :

| Variable | Défaut | Description |
|---|---|---|
| `LLM_MODEL` | `maintidoc` | LLM de génération (doit gérer les appels d'outils) |
| `VLM_MODEL` | `qwen2.5vl:3b` | Modèle de vision |
| `PGHOST`, `PGPORT` | `127.0.0.1`, `5432` | Connexion PostgreSQL |
| `WEB_PORT` | `8000` | Port du client web |
| `POSTGRES_PASSWORD`, `AGENT_DB_PASSWORD` | dans `.env` | Créés par `python gerer.py init` |
| `TELEGRAM_BOT_TOKEN` | vide | Jeton du bot, dans `.env` uniquement |

Pour changer le modèle d'embeddings, modifiez aussi `EMBED_DIM` (1024 pour `bge-m3`) et recréez les tables.

## Étape 2 — Modèle fine-tuné

`Qwen2.5-7B-Instruct` a été affiné (LoRA, Unsloth, Google Colab) sur `dataset/`, puis fusionné et exporté en GGUF `Q4_K_M` (4,7 Go). Les poids ne sont pas versionnés.

1. Copier `maintidoc.gguf` dans `models/`. Ollama en fait sa propre copie : prévoir environ 10 Go libres pendant l'import.
2. Créer le modèle : `ollama create maintidoc -f Modelfile`. Une fois le modèle créé, le fichier de `models/` peut être supprimé.
3. Lancer l'application : `maintidoc` est le modèle par défaut. Pour revenir au modèle de base (PowerShell) :

```powershell
$env:LLM_MODEL = "qwen2.5:7b"
streamlit run app.py
```

Résultats à contexte égal (8192 tokens) : 21/22 scénarios GMAO réussis, contre 18/22 pour `qwen2.5:7b`. Sur 5 questions documentaires, 3 réponses justes pour chacun, mais `maintidoc` cite moins souvent la page (3/5 contre 5/5). Cette comparaison est antérieure aux contrôles sur les réponses ; avec eux, `maintidoc` réussit 22/22 scénarios GMAO (le modèle de base n'a pas été remesuré).

Ollama (testé en 0.40) n'accepte plus les adaptateurs LoRA (`ADAPTER`) : il faut le GGUF fusionné, pas `adapter_model.safetensors`.

**Comparer au modèle de base** : lancer les deux séries avec `LLM_MODEL` à `qwen2.5:7b`, puis à `maintidoc`. Les résultats vont dans `eval_results/`.

```powershell
python evaluate.py
python evaluate.py nouveaux
```

## Étape 3 — MCP : historique GMAO et tickets

L'agent dispose, en plus des outils de recherche documentaire, d'un **serveur MCP** (`mcp_servers/cmms_server.py`, transport stdio, lancé automatiquement par `agent.py`) connecté à une GMAO simulée dans le même PostgreSQL.

| Outil MCP | Type | Rôle |
| --- | --- | --- |
| `list_equipements` | lecture | équipements connus |
| `get_intervention_history` | lecture | historique d'un équipement |
| `search_similar_incidents` | lecture | pannes passées similaires (tous équipements) |
| `draft_ticket` | écriture limitée | crée un **brouillon** (sources citées obligatoires) |

**Garde-fous**
- Aucun outil de soumission/validation n'est exposé à l'agent : seul un **responsable connecté** peut passer un brouillon à `valide` ou `rejete`. La décision est signée par son compte.
- Un ticket sans source citée est refusé par le serveur.
- Chaque appel d'outil et chaque décision humaine sont consignés dans la table `audit_log`.
- Les textes de la GMAO sont traités comme des données (consigne de prompt contre l'injection d'instructions).
- Si le serveur MCP ou la base est indisponible, l'agent continue en mode documentation seule.

**Mise en route**
```
python gerer.py init
python seed_cmms.py          # schéma + données fictives (idempotent)
python mcp_smoke_test.py     # vérifie le serveur MCP (optionnel ; laisse un brouillon de test)
python gerer.py demarrer
```

Exemples : « Cette pompe vibre, a-t-on déjà vu ça sur POMPE-01 ? » puis « Prépare un ticket ».

Le statut `valide` est l'état final dans cette version : il n'y a pas encore d'envoi vers une vraie GMAO. Pour en brancher une, remplacer les fonctions de `cmms_db.py` (ou appeler son API depuis `decide`).

## Étape 4 — Client web, Telegram, sécurité et déploiement

```mermaid
flowchart LR
    N[Navigateur] -->|127.0.0.1| W[API FastAPI]
    T[Téléphone] --> S[Serveurs Telegram] <-->|interrogation sortante| W
    W --> F[File : une demande à la fois] --> G[Agent]
    G --> O[Ollama]
    G -->|MCP, accès restreint| D[(PostgreSQL)]
    W -->|validation par un responsable| D
```

**Rôles**

| Action | Technicien | Responsable |
|---|---|---|
| Questions, photos, brouillons de ticket | oui | oui |
| Valider ou rejeter un ticket | non | oui |
| Ajouter un manuel | non | oui |

**Comptes** : `python gerer.py utilisateur NOM ROLE` (crée ou change le mot de passe), `liste`, `desactiver NOM`.

**Bot Telegram**
1. Dans Telegram, écrire à `@BotFather`, envoyer `/newbot` et suivre ses questions.
2. Coller le jeton dans `.env`, après `TELEGRAM_BOT_TOKEN=`, puis relancer `python gerer.py demarrer`. Ne jamais le publier.
3. Dans le client web, cliquer sur **Relier Telegram** et envoyer au bot le message affiché (`/lier CODE`).

Les messages et photos envoyés au bot passent par les serveurs de Telegram : ne pas l'utiliser avec des documents confidentiels sans autorisation. Un ticket ne peut pas être validé depuis Telegram.

**Sécurité**
- Mots de passe hachés (scrypt, sel unique), blocage de 15 minutes après 5 échecs, sessions de 12 h dans un cookie inaccessible aux scripts.
- L'agent utilise un rôle PostgreSQL distinct (`maintidoc_agent`) : il lit la GMAO et crée des brouillons, mais la base lui refuse de valider un ticket ou de lire les comptes.
- Client web et base accessibles depuis ce PC uniquement. Requêtes venant d'un autre site refusées, politique de contenu stricte.
- Photos et PDF contrôlés (type réel, taille, nombre de pages, nom de fichier).
- Connexions, questions, appels d'outils et décisions consignés dans `audit_log`.

**Limites** : pas de HTTPS, inutile tant que l'accès reste local, mais indispensable avant toute ouverture au réseau. Ollama et l'application tournent directement sur Windows ; seule la base est dans Docker. Une question envoyée avant un arrêt du serveur est perdue.

**Tests** : `python test_etape4.py` (ni Ollama ni Telegram nécessaires, base temporaire).

## Réinitialiser l'index

```bash
docker compose exec db psql -U maintidoc -d maintidoc -c "DROP TABLE IF EXISTS data_text_chunks, data_clip_images;"
```

## Dépannage

| Erreur | Cause et solution |
|---|---|
| `model '...' not found (404)` | Modèle non téléchargé : `ollama pull <modèle>` |
| `unable to allocate ... buffer (500)` | RAM insuffisante : utiliser un modèle plus petit (3B), fermer d'autres applications |
| `memory allocation of ... bytes failed` au chargement des modèles | Mémoire saturée : n'ouvrir qu'une interface à la fois (client web **ou** Streamlit), chacune charge ses propres modèles de recherche |
| Résultats en double | Réindexer le PDF sous le même nom de fichier : l'ancienne version est remplacée |
| Schéma introuvable | Les figures vectorielles sont détectées par heuristique ; vérifier le dossier `data/images` |

## Limites connues

- L'extraction de tableaux fonctionne mieux sur les tableaux à bordures.
- CLIP comprend surtout l'anglais pour les requêtes textuelles.
- La qualité des légendes dépend du modèle de vision choisi.
- Les réponses doivent toujours être vérifiées dans les sources citées.

## Feuille de route

- [x] **Étape 1** — RAG agentique multimodal
- [x] **Étape 2** — Fine-tuning (Qwen2.5-7B, LoRA)
- [x] **Étape 3** — Orchestration agentique et MCP (historique des interventions, préparation de tickets avec validation humaine)
- [x] **Étape 4** — Client web, Telegram, sécurité et déploiement sur un PC

## Licence

À définir (par exemple MIT).
