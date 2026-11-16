# Avancement du projet

Architecture : [ARCHITECTURE.md](ARCHITECTURE.md). Chaque étape a sa branche `step-N-…`, fusionnée dans `main` quand les tests passent et que le bot tourne.

| # | Étape | Branche | État |
|---|---|---|---|
| 0 | Couche de stockage (aucun changement de comportement) | `step-0-storage` | ✅ fusionnée |
| 1 | SQLite et import des données existantes | `step-1-sqlite` | ✅ fusionnée |
| 2 | Comptes, validation par l'admin, droits, tableau de bord en lecture | `step-2-web-auth` | ⏭️ prochaine |
| 3 | VPS : Docker, HTTPS, le worker remplace le Task Scheduler | `step-3-deploy` | ⏳ à faire |
| 4 | Gestion des candidats : boîte mail chiffrée, upload des documents, adresse de transfert | `step-4-candidates` | ⏳ à faire |
| 5 | Transfert des réponses et suivi des statuts | `step-5-replies` | ⏳ à faire |

Reporté : IA pour les lettres, React, Postgres, paiement.

## Étape 0 : couche de stockage

But : le code métier ne lit plus et n'écrit plus directement les fichiers d'état. Il passe par `storage.current()`. L'étape 1 pourra brancher SQLite sans toucher au reste.

- [x] Plan et documents d'architecture
- [x] `ausbildung_bot/storage/` : interface + `FileStorage` (mêmes fichiers qu'aujourd'hui)
- [x] `auto`, `applications`, `replies`, `sent`, `letters`, CLI passent par le stockage
- [x] Tests (un stockage temporaire par test) : 84 tests OK
- [x] Vérification : ancien et nouveau code en dry-run sur deux copies des vraies données → mêmes 8 candidatures, lettres, statuts et historique identiques
- [x] Fusion dans `main` (aucun envoi en cours ; le bot lit les vraies données via le stockage)

Ce qui reste en fichiers : documents, lettres, PDF, e-mails (`letters/`, `documents/`), logs, rapports Excel. Les mots de passe restent dans `.env` jusqu'à l'étape 4.

## Étape 1 : SQLite

But : le même comportement, mais l'état (historique, statut des candidatures, pause, alertes, réponses vues) vit dans une base `data/bot.db` qu'une app web et un worker pourront lire en même temps.

- [x] `SqliteStorage`, même interface que `FileStorage`, choisie automatiquement dès que `data/bot.db` existe
- [x] Tous les tests tournent sur les deux backends (171 tests)
- [x] Commande `migrate` (une fois, refuse de tourner pendant un envoi) et `set-status` (remplace l'édition à la main de `status.json`)
- [x] Vérification sur une copie des vraies données : état identique après migration, même choix d'offres dans le même ordre, même liste `sent`
- [x] Fusion dans `main`
- [x] `migrate` lancé sur les vraies données le 16.11 à 21:28 (sauvegarde dans `data-backup-2026-11-16-before-migrate/`, base identique aux fichiers)
- [ ] Vérifier le passage de 08:30 le 17.11 dans `data/auto.log` (premier passage sur SQLite)

Reste en fichiers : les profils `candidates/*.yaml` et les modèles de lettres (déplacés à l'étape 4, avec la gestion des candidats dans l'app), les documents, lettres, PDF et e-mails.

## Journal

- **2026-11-16** : architecture validée (équipe + validation des comptes par l'admin, VPS, modèles YAML, pas d'IA pour l'instant). Début de l'étape 0.
- **2026-11-16** : étape 0 fusionnée dans `main`. Le passage de demain 08:30 sera le premier avec le nouveau code : vérifier `data/auto.log`.
- **2026-11-16** : étape 1 fusionnée dans `main`. Migration des vraies données faite le soir même : le bot tourne sur `data/bot.db`.
