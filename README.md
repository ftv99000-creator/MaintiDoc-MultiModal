# 🔧 MaintiDoc

Assistant documentaire destiné aux techniciens de maintenance. Il exploite des manuels techniques (texte, tableaux, schémas, photos) pour répondre à des questions avec des **références vérifiables** (fichier + page).

> **État du projet : Étape 3 sur 4 (MCP / GMAO simulée)** — RAG agentique multimodal + historique des interventions + tickets avec validation humaine.
> MaintiDoc ne pilote aucun équipement et ne remplace pas un technicien habilité.

## Fonctionnalités

- **Extraction multimodale** d'un PDF : texte, tableaux, images et figures vectorielles (PyMuPDF)
- **Indexation vectorielle** avec LlamaIndex, embeddings open source (`BAAI/bge-m3`) et stockage dans **PostgreSQL + pgvector**
- **Recherche d'images** avec **CLIP** et par **légendes textuelles** générées par un modèle de vision
- **Pipeline RAG** avec un LLM open source (Qwen via **Ollama**), réponses fondées sur le contexte retrouvé et citées `[fichier p.N]`
- **Agent LangChain** qui choisit ses outils de recherche (texte, tableaux, figures, recherche visuelle)
- **Interface Streamlit** : chargement du PDF, chat, photo optionnelle, affichage des sources consultées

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

# 1. Base de données
docker compose up -d

# 2. Modèles Ollama
# LLM par défaut : maintidoc, à créer depuis le GGUF (voir « Étape 2 »)
ollama pull qwen2.5:7b        # alternative sans le GGUF (ou qwen2.5:3b) : définir LLM_MODEL
ollama pull qwen2.5vl:3b      # légendes d'images et description de photos

# 3. Dépendances Python
python -m venv .venv
.venv\Scripts\activate        # Linux/macOS : source .venv/bin/activate
pip install -r requirements.txt
```

## Utilisation

```bash
streamlit run app.py
```

1. Chargez un PDF dans la barre latérale, puis cliquez sur **Indexer le document**.
2. Posez vos questions dans le chat.
3. (Optionnel) Joignez une photo d'équipement : elle est décrite automatiquement et la description, affichée et à vérifier, est ajoutée à la question.
4. Ouvrez **Sources consultées** pour vérifier les passages et figures utilisés.

**Démonstration** : indexez `demo/manuel_fictif_POMPE-01.pdf` (document **fictif**, à ne pas utiliser sur une installation réelle), joignez `demo/photo_panneau_POMPE-01.png`, puis demandez : « Que signifie ce voyant orange ? Consulte les dernières interventions et prépare un ticket si nécessaire. »

**Contrôles sur les réponses** (`agent.py`) : un ticket ou une intervention GMAO que les outils n'ont pas fournis est refusé, et la documentation est consultée d'office quand la question porte dessus et que le modèle l'a oubliée.

Exemples de questions :
- « Quelles sont les valeurs de la table de comparaison des modèles ? »
- « Montre le schéma de l'architecture. »
- « Explique le mécanisme décrit à la section 3. »

## Structure du projet

| Fichier | Rôle |
|---|---|
| `app.py` | Interface Streamlit |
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
| `PGHOST`, `PGPORT` | `localhost`, `5432` | Connexion PostgreSQL |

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
- Aucun outil de soumission/validation n'est exposé à l'agent : seul le panneau **« Tickets à valider »** de l'interface (nom du validateur obligatoire) peut passer un brouillon à `valide` ou `rejete`.
- Un ticket sans source citée est refusé par le serveur.
- Chaque appel d'outil et chaque décision humaine sont consignés dans la table `audit_log`.
- Les textes de la GMAO sont traités comme des données (consigne de prompt contre l'injection d'instructions).
- Si le serveur MCP ou la base est indisponible, l'agent continue en mode documentation seule.

**Mise en route**
```
docker compose up -d
pip install -r requirements.txt
python seed_cmms.py          # schéma + données fictives (idempotent)
python mcp_smoke_test.py     # vérifie le serveur MCP (optionnel)
streamlit run app.py
```

Exemples : « Cette pompe vibre, a-t-on déjà vu ça sur POMPE-01 ? » puis « Prépare un ticket ».

Le statut `valide` est l'état final dans cette version : il n'y a pas encore d'envoi vers une vraie GMAO. Pour en brancher une, remplacer les fonctions de `cmms_db.py` (ou appeler son API depuis `decide`).

## Réinitialiser l'index

```bash
docker compose exec db psql -U maintidoc -d maintidoc -c "DROP TABLE IF EXISTS data_text_chunks, data_clip_images;"
```

## Dépannage

| Erreur | Cause et solution |
|---|---|
| `model '...' not found (404)` | Modèle non téléchargé : `ollama pull <modèle>` |
| `unable to allocate ... buffer (500)` | RAM insuffisante : utiliser un modèle plus petit (3B), fermer d'autres applications |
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
- [ ] **Étape 4** — Client web, Telegram/Discord, sécurité et déploiement

## Licence

À définir (par exemple MIT).
