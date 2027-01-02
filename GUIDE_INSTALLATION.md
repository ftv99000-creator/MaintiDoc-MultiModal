# Installer et lancer MaintiDoc

Guide pour un PC **Windows 10 ou 11**, avec le projet déjà cloné depuis GitHub. Les commandes sont à copier dans **PowerShell**, une par une. Pour macOS et Linux, voir la fin du guide.

## 1. Ce qu'il faut avant de commencer

**Matériel**
- 16 Go de RAM (avec 8 Go, le modèle principal ne tient pas)
- environ **25 Go libres** sur le disque
- pas besoin de carte graphique, mais sans elle une réponse prend 1 à 5 minutes

**Logiciels à installer**

| Logiciel | Lien | À savoir |
|---|---|---|
| Python 3.12 | https://www.python.org/downloads/ | Cocher **Add Python to PATH** pendant l'installation |
| Docker Desktop | https://www.docker.com/products/docker-desktop/ | Redémarrer le PC si l'installeur le demande |
| Ollama | https://ollama.com/download | |

**Un fichier à demander à l'auteur du projet : `maintidoc.gguf` (4,7 Go).** C'est le modèle fine-tuné. Il est trop gros pour GitHub, donc il n'est **pas** dans le dépôt cloné. Sans ce fichier, c'est possible aussi : voir l'option B de l'étape 4.

Avant de continuer, ouvrez **Docker Desktop** et **Ollama**, et laissez-les ouverts.

## 2. Ouvrir le dossier du projet

Ouvrez PowerShell dans le dossier où vous avez cloné le projet, puis :

```powershell
cd MaintiDoc-MultiModal
```

Toutes les commandes suivantes se lancent depuis ce dossier. Vérifiez que tout est prêt :

```powershell
python --version
```

```powershell
docker info --format "{{.ServerVersion}}"
```

```powershell
ollama --version
```

Chaque commande doit afficher un numéro de version. Si `docker` affiche une erreur, Docker Desktop n'est pas encore démarré.

## 3. Installer les bibliothèques Python

```powershell
python -m venv .venv
```

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 4. Installer les modèles d'IA

**Modèle de vision**, pour lire les photos (3,2 Go) :

```powershell
ollama pull qwen2.5vl:3b
```

**Modèle principal** : choisissez **une seule** des deux options.

### Option A (conseillée) : le modèle fine-tuné

1. Créez le dossier `models` :

```powershell
New-Item -ItemType Directory -Force models
```

2. Copiez-y le fichier `maintidoc.gguf`. Il doit garder exactement ce nom.

3. Vérifiez que le fichier est complet :

```powershell
(Get-FileHash models\maintidoc.gguf).Hash
```

Le résultat doit être `9F13DAAEF9A71F935E9BBD53BAC6F283C2672C83F3F1938B3EFFE2EAAAB28457`. Sinon, téléchargez-le de nouveau.

4. Ajoutez-le à Ollama :

```powershell
ollama create maintidoc -f Modelfile
```

Ollama en fait sa propre copie : après cette commande, vous pouvez supprimer `models\maintidoc.gguf` pour gagner 4,7 Go.

### Option B : sans le fichier `maintidoc.gguf`

Le modèle de base fonctionne aussi, avec des réponses un peu moins fiables (18 scénarios réussis sur 22, contre 21 pour le modèle fine-tuné) :

```powershell
ollama pull qwen2.5:7b
```

Il faudra ajouter une ligne dans `.env` : c'est indiqué à l'étape 5.

## 5. Préparer la base de données

```powershell
.\.venv\Scripts\python.exe gerer.py init
```

Cette commande crée le fichier `.env` avec des mots de passe aléatoires, puis démarre la base de données. Elle doit finir par « Base prête, accès restreint de l'agent créé. »

Ajoutez ensuite les données fictives (4 équipements et 10 interventions) :

```powershell
.\.venv\Scripts\python.exe seed_cmms.py
```

**Option B seulement** : ouvrez `.env` avec `notepad .env`, ajoutez cette ligne à la fin, puis enregistrez :

```text
LLM_MODEL=qwen2.5:7b
```

> Ne partagez jamais votre fichier `.env` : il contient vos mots de passe.

## 6. Créer votre compte

Remplacez `VOTRE_NOM`. Le mot de passe est demandé deux fois, et **rien ne s'affiche** pendant la saisie : c'est normal.

```powershell
.\.venv\Scripts\python.exe gerer.py utilisateur VOTRE_NOM responsable
```

Il existe deux rôles : `responsable` (valide les tickets et ajoute des manuels) et `technicien` (pose des questions et prépare des tickets).

## 7. Lancer l'application

```powershell
.\.venv\Scripts\python.exe gerer.py demarrer
```

Ouvrez ensuite **http://127.0.0.1:8000** et connectez-vous. Gardez le terminal ouvert : l'application s'arrête avec lui. Pour l'arrêter, faites **Ctrl+C**.

## 8. Premier essai

1. **Ajoutez le manuel** : à droite, sous **Manuels**, cliquez sur **Ajouter un PDF** et choisissez `demo\manuel_fictif_POMPE-01.pdf`. La première fois, l'application télécharge aussi environ 5 Go de modèles de recherche : cela peut être long selon votre connexion. Ne fermez rien.
2. **Posez une question simple** :

```text
POMPE-01 vibre, a-t-on déjà vu ça ?
```

La réponse doit citer l'intervention #1 du 12/03/2025.

3. **Essayez avec une photo** : cliquez sur **Joindre une photo**, choisissez `demo\photo_panneau_POMPE-01.png`, puis demandez :

```text
Que signifie ce voyant orange ? Consulte les dernières interventions et prépare un ticket si nécessaire.
```

4. **Préparez un ticket** :

```text
Prépare un ticket en priorité haute
```

5. Dans **Tickets à valider**, relisez et corrigez le ticket, puis cliquez sur **Valider**. Une validation est définitive.

Le manuel et les interventions sont **fictifs** : ne les utilisez pas sur une vraie installation. Le modèle peut se tromper, donc vérifiez toujours les sources citées.

## 9. Telegram (facultatif)

Il faut créer **votre propre bot** : deux PC ne peuvent pas utiliser le même jeton en même temps.

1. Dans Telegram, écrivez à **@BotFather**, envoyez `/newbot` et suivez ses questions. L'identifiant du bot doit finir par `bot`.
2. Ouvrez `.env` avec `notepad .env` et collez le jeton juste après `TELEGRAM_BOT_TOKEN=`, sans espace. Ne le montrez à personne.
3. Relancez l'application (étape 7).
4. Dans la page web, cliquez sur **Relier Telegram**, puis envoyez au bot le message affiché **en entier**, par exemple `/lier 1A2B3C4D`.

Pour une photo, écrivez la question **en légende**, dans le même message. Les messages passent par les serveurs de Telegram : n'envoyez pas de documents confidentiels.

## Les fois suivantes

Ouvrez Docker Desktop et Ollama, puis, dans le dossier du projet :

```powershell
.\.venv\Scripts\python.exe gerer.py demarrer
```

## En cas de problème

| Message ou symptôme | Solution |
|---|---|
| `python` n'est pas reconnu | Réinstallez Python en cochant **Add Python to PATH**, puis rouvrez PowerShell |
| « La base n'a pas démarré » | Ouvrez Docker Desktop, attendez qu'il soit prêt, puis relancez la commande |
| Le port 5432 est déjà utilisé | Ajoutez `PGPORT=5433` dans `.env`, puis relancez `gerer.py init` |
| Le port 8000 est déjà utilisé | Ajoutez `WEB_PORT=8001` dans `.env`, puis ouvrez http://127.0.0.1:8001 |
| « Ollama ne répond pas » | Ouvrez l'application Ollama |
| « Modèle absent : maintidoc » | Refaites l'étape 4, option A. Pour l'option B, vérifiez la ligne `LLM_MODEL` dans `.env` |
| « Aucun compte » | Refaites l'étape 6 |
| « le mot de passe de .env ne correspond pas » | Le fichier `.env` a été supprimé ou remplacé après l'installation. Remettez l'ancien, ou repartez de zéro (voir ci-dessous) |
| `memory allocation failed` ou « unable to allocate » | Mémoire insuffisante : fermez les autres applications |
| La réponse est très longue | Normal sans carte graphique. Posez une seule question à la fois |
| Mot de passe du compte oublié | Refaites l'étape 6 avec le même nom : le mot de passe est remplacé |

**Repartir de zéro.** Attention, cette commande **efface définitivement** la base : comptes, tickets, conversations et manuels indexés.

```powershell
docker compose down -v
```

Refaites ensuite les étapes 5, 6 et 8.

## macOS et Linux

Le projet n'a été testé que sous Windows. Les étapes sont les mêmes, avec ces différences :
- créez l'environnement avec `python3 -m venv .venv` ;
- remplacez `.\.venv\Scripts\python.exe` par `.venv/bin/python` ;
- créez le dossier avec `mkdir -p models`, et vérifiez le fichier avec `shasum -a 256 models/maintidoc.gguf` ;
- remplacez `notepad .env` par votre éditeur de texte.

Pour comprendre le fonctionnement du projet, voir [README.md](README.md).
