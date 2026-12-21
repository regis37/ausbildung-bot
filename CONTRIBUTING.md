# Contribuer à ausbildung-bot

Ce guide sert à installer le projet sur ton PC, à le faire tourner sans risque et à envoyer tes changements. Pour comprendre le code : [README.md](README.md) et [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Pour la chaîne GitHub Actions : [GITHUB-ACTIONS.md](GITHUB-ACTIONS.md).

## À savoir avant tout

- **Un push sur `main` part en production.** GitHub lance les tests puis, s'ils passent, déploie sur le serveur, qui envoie de vraies candidatures. Le travail pas fini va sur une branche : les tests y tournent aussi, sans déploiement.
- **Ne jamais envoyer de mail depuis ton PC.** Le serveur est le seul à envoyer. En local, utilise toujours `--dry-run` et ne mets jamais le mot de passe d'une vraie boîte mail dans ton `.env`.
- **Les données des candidats ne sont pas dans git** (`candidates/`, `documents/`, `letters/`, `data/` sont ignorés). En local, tu travailles avec les exemples. Les vraies données restent sur le serveur.

## Installer

Il faut **Python 3.10 ou plus récent** et **Git**. Le serveur tourne en Python 3.10.

Windows (PowerShell) :

```powershell
git clone https://github.com/regis37/ausbildung-bot.git
cd ausbildung-bot
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Linux ou macOS : même chose, avec `source .venv/bin/activate` à la place de la 4e ligne.

Vérifie que tout marche :

```powershell
python -m pytest -q
```

Tous les tests doivent passer (quelques-uns sont sautés, c'est normal).

## Lancer l'app web en local

```powershell
python -m ausbildung_bot migrate
python -m ausbildung_bot create-admin --email toi@example.org --name "Ton nom"
python -m ausbildung_bot web
```

Ouvre ensuite <http://127.0.0.1:8000> et connecte-toi avec le compte créé. La base locale (`data/bot.db`) est vide et ne concerne que ton PC.

Pour avoir un candidat de test, copie `candidates/example.yaml` vers `candidates/<id>.yaml` et `templates/example.yaml` vers `templates/<id>.yaml`, ou crée-le dans l'app. Pour voir les lettres que le bot écrirait, sans rien envoyer :

```powershell
python -m ausbildung_bot search --candidate <id>
python -m ausbildung_bot auto --dry-run --candidate <id>
```

Les lettres sont écrites dans `letters/<id>/`.

## Envoyer un changement

1. Crée une branche : `git switch -c ma-correction`.
2. Fais ton changement, petit et lisible, puis lance `python -m pytest -q`.
3. Ajoute **une ligne en français** en bas de [docs/PROGRESS.md](docs/PROGRESS.md) : la date et ce qui a changé, pour quelqu'un qui ne lit pas le code. Regis lit ces lignes pour savoir ce qui a changé.
4. Pousse la branche : `git push -u origin ma-correction`. Les tests tournent sur GitHub (onglet Actions).
5. Quand c'est prêt, merge dans `main` (par une PR, ou directement : `git switch main`, `git pull`, `git merge ma-correction`, `git push`). Le déploiement part tout seul. Regarde son résultat dans l'onglet Actions, workflow **Deploy**.

Si quelque chose casse après un déploiement : onglet Actions, **Deploy**, **Run workflow**, choisis `rollback`. Le serveur revient à la version d'avant. Ensuite, corrige et pousse de nouveau.

## Règles du projet

Elles sont toutes dans [CLAUDE.md](CLAUDE.md). Claude Code les lit tout seul. Les plus importantes :

- L'interface est en français. Chaque nouveau texte français a besoin de sa traduction EN et DE dans `ausbildung_bot/web/i18n_catalog.py`, sinon `tests/test_i18n.py` échoue.
- L'état passe toujours par `storage.current()`. Ne jamais lire ou écrire les fichiers d'état directement.
- Un changement des règles de réponse (`reply_kinds.py`) se teste d'abord à blanc sur les réponses stockées sur le serveur : demande à Regis.
- Ne jamais inventer de données personnelles (adresse, téléphone) dans un formulaire.

Les notes privées dont parle `CLAUDE.md` (accès au serveur, candidats, décisions passées) sont sur le PC de Regis, pas dans git. Si ton Claude en a besoin, demande à Regis.

## Avec Claude Code

Ton abonnement Claude Pro suffit. Avant de merger dans `main`, lance `/code-review` dans Claude Code pour faire relire ton changement. Dis-lui aussi que `main` déploie en production : `CLAUDE.md` le lui rappelle de toute façon.
