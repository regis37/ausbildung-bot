# Tests et déploiement avec GitHub Actions

Ce fichier explique comment le code part de GitHub vers le serveur, ce qui a été mis en place le 21.12.2026, et comment le changer plus tard. Il ne contient aucun secret.

## En une image

```
push sur une branche  ──►  CI : tests  ──►  croix verte ou rouge, rien d'autre

push ou merge sur main ──► Deploy : tests ──► verts ? ──► SSH vers le serveur (compte deploy)
                                                           └─► ausbildung-deploy deploy
                                                                ├─ vérifie l'archive
                                                                ├─ installe les paquets
                                                                ├─ remplace le code, redémarre l'app
                                                                └─ l'app ne répond pas ? retour à l'ancienne version
```

## Les morceaux, et où ils se trouvent

| Morceau | Où | Rôle |
|---|---|---|
| `ci.yml` | `.github/workflows/` | Lance les tests sur une machine de GitHub (Ubuntu 22.04, Python 3.10, comme le serveur) |
| `deploy.yml` | `.github/workflows/` | Sur `main` : relance les tests puis déploie. Bouton « Run workflow » : `deploy`, `rollback`, `status` |
| Environnement `Production` | GitHub : Settings > Environments | Garde le secret `DEPLOY_SSH_KEY`. Seule la branche `main` peut s'en servir |
| Ruleset « main: no force-push, no deletion » | GitHub : Settings > Rules > Rulesets | Interdit de réécrire l'historique de `main` ou de la supprimer |
| Compte `deploy` | serveur, `/var/lib/ausbildung-deploy` | Le compte avec lequel GitHub se connecte. Pas de mot de passe, pas de shell |
| `authorized_keys` du compte `deploy` | serveur, `/var/lib/ausbildung-deploy/.ssh/` (appartient à root) | La clé publique de GitHub, avec une commande forcée : elle ne peut lancer que le script ci-dessous |
| `ausbildung-deploy` | serveur, `/usr/local/sbin/` (copie de `deploy/ausbildung-deploy`) | Le seul script que `deploy` peut lancer en root, par une règle sudo (`/etc/sudoers.d/ausbildung-deploy`) |
| `setup-deploy-user.sh` | `deploy/` | Installe ou réinstalle tout ce qui précède sur le serveur. Peut être relancé sans risque |

Ta clé personnelle (`oracle.key`, compte `ubuntu`) n'est utilisée nulle part par GitHub. Elle sert seulement aux opérations faites à la main.

## Comment un fichier de workflow se lit

GitHub exécute chaque fichier `.yml` du dossier `.github/workflows/`. Il n'y a rien à activer : il suffit de pousser le fichier.

- `on:` dit **quand** le workflow se lance : `push`, `pull_request`, `workflow_dispatch` (le bouton), `workflow_call` (appelé par un autre workflow).
- `jobs:` contient les **tâches**. Chacune tourne sur une machine neuve (`runs-on`). `needs:` fait attendre une tâche après une autre.
- `steps:` contient les **étapes** d'une tâche, dans l'ordre. `uses:` reprend une action toute faite (par exemple `actions/checkout` pour récupérer le code), `run:` lance des commandes shell.
- `${{ secrets.X }}` lit un secret, `${{ inputs.X }}` lit un choix du bouton.

`deploy.yml` réutilise `ci.yml` (`uses: ./.github/workflows/ci.yml`). Les tests sont donc écrits à un seul endroit.

## Voir ce qui se passe

- Onglet **Actions** du dépôt : un run par push ou par clic. Clique sur un run, puis sur un job, pour voir le log de chaque étape.
- Le **résumé** d'un run Deploy affiche ce que le serveur a répondu, les commits déployés depuis la dernière fois, avec leur auteur, et les nouvelles lignes de `docs/PROGRESS.md`.
- Dans un terminal :

```powershell
gh run list --repo regis37/ausbildung-bot --limit 5
gh run view --repo regis37/ausbildung-bot --log-failed
```

- Sur le serveur, chaque déploiement est noté dans le journal : `sudo journalctl -t ausbildung-deploy -n 20`.

GitHub t'envoie un mail quand un run que tu as déclenché échoue (réglable dans les notifications de ton compte GitHub).

## Ce que fait le serveur à chaque déploiement

Ces étapes sont dans `deploy/ausbildung-deploy`.

1. Il refuse s'il y a un envoi automatique en cours. Le workflow réessaie alors toutes les 2 minutes, pendant une heure au maximum.
2. Il refuse l'archive si elle dépasse 50 Mo, si elle contient des liens ou des chemins qui sortent du dossier, ou si `requirements.txt` contient des URL ou des options.
3. Il installe les paquets Python en paquets déjà compilés (« wheels ») seulement, avec le compte `deploy`, jamais en root.
4. Il remplace `/opt/ausbildung-bot` et garde la version d'avant dans `/opt/ausbildung-bot.old`.
5. Il redémarre l'app et vérifie qu'elle répond. Si elle ne répond pas, il revient tout seul à la version d'avant et le run devient rouge.
6. Il écrit le numéro du commit dans `/opt/ausbildung-bot/.release`.
7. Il ne touche **jamais** à Caddy, aux fichiers systemd, au script `ausbildung-bot` ni à lui-même. Si une de ces copies a changé dans le dépôt, le run affiche `NOTE: ... install it by hand`.

Un `rollback` échange la version en ligne et celle d'avant. Deux `rollback` de suite remettent donc la version du départ. Les paquets Python, eux, ne reviennent pas en arrière.

## Changer des choses plus tard

| Je veux… | Faire |
|---|---|
| Arrêter un moment les déploiements automatiques | Actions > Deploy > bouton « … » > **Disable workflow** (puis Enable pour reprendre). Les tests continuent |
| Demander mon accord avant chaque déploiement | Settings > Environments > Production > coche **Required reviewers** et mets ton compte. GitHub t'enverra une demande à chaque déploiement |
| Redéployer, revenir en arrière, voir l'état | Actions > Deploy > **Run workflow**, choisis `deploy`, `rollback` ou `status` (branche `main`) |
| Ajouter une étape aux tests (un linter par exemple) | Ajoute une étape `- name: … / run: …` dans `ci.yml`. Pousse d'abord sur une branche pour l'essayer |
| Changer la version de Python | `python-version` dans `ci.yml`. Le serveur doit avoir la même : sinon, les tests passent sur GitHub mais pas forcément sur le serveur |
| Modifier `deploy/ausbildung-deploy` | Pousse le changement (le déploiement l'apporte dans `/opt/ausbildung-bot`, et le run affiche une `NOTE`), puis installe-le : `ssh … ubuntu@152.70.21.255 "sudo bash /opt/ausbildung-bot/deploy/setup-deploy-user.sh"` |
| Changer un fichier systemd ou le Caddyfile | Pousse, puis à la main avec `ubuntu` : `sudo install -m 644 /opt/ausbildung-bot/deploy/systemd/<fichier> /etc/systemd/system/ && sudo systemctl daemon-reload`, ou pour Caddy `sudo install -m 644 /opt/ausbildung-bot/deploy/Caddyfile /etc/caddy/Caddyfile && sudo systemctl reload caddy`. Ou lance `scripts\deploy.ps1`, qui installe tout |
| Changer la clé de déploiement (perdue ou volée) | 1. `ssh-keygen -t ed25519 -N '""' -C github-actions-deploy -f C:\Users\regis\.ssh\ausbildung-deploy` · 2. sur le serveur, remplace la ligne de `/var/lib/ausbildung-deploy/.ssh/authorized_keys` par `command="sudo -n /usr/local/sbin/ausbildung-deploy ${SSH_ORIGINAL_COMMAND:-deploy}",restrict ` suivi de la nouvelle clé publique · 3. `Get-Content -Raw C:\Users\regis\.ssh\ausbildung-deploy \| gh secret set DEPLOY_SSH_KEY --env Production --repo regis37/ausbildung-bot` · 4. supprime le fichier de la clé privée |
| Couper tout de suite l'accès de GitHub au serveur | Sur le serveur : vide `/var/lib/ausbildung-deploy/.ssh/authorized_keys` (`sudo truncate -s 0 …`) |
| Changer de serveur (IP, port) | `SERVER`, `PORT` et `HOST_KEY` en haut de `deploy.yml`. `HOST_KEY` se lit sur le serveur : `cut -d" " -f1,2 /etc/ssh/ssh_host_ed25519_key.pub`, précédé de `[IP]:port` |
| Protéger `main` davantage (PR obligatoire, tests verts avant de merger) | Settings > Rules > Rulesets > la règle de `main` : coche « Require a pull request » ou « Require status checks » (check `tests`). Mets-toi dans « Bypass list » pour continuer à pousser directement |
| Déployer sans GitHub (urgence) | `powershell -ExecutionPolicy Bypass -File "D:\Github\ausbildung-bot\scripts\deploy.ps1" -Server "ubuntu@152.70.21.255"`, avec ta clé personnelle |

## Ce que ça protège, et ce que ça ne protège pas

- **Protégé** : un test cassé ne part pas en production. Une version qui ne démarre pas est retirée toute seule. La clé de GitHub ne peut rien faire d'autre que déployer, revenir en arrière ou afficher l'état. Une PR venant d'un fork du dépôt public n'a pas accès au secret.
- **Pas protégé** : une personne qui a le droit d'écrire dans le dépôt peut changer le code ou les workflows, et ce code tourne sur le serveur avec l'accès aux boîtes mail. Le système protège contre les erreurs, pas contre un collaborateur malveillant. Donne le droit d'écriture seulement à des gens de confiance (Settings > Collaborators).
- **Pas couvert par les tests** : un bug que les tests ne voient pas. C'est pour ça que `rollback` existe.

## Coût

GitHub Actions est gratuit pour un dépôt public. Un déploiement prend environ 1 à 2 minutes.
