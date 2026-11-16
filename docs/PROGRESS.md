# Avancement du projet

Architecture : [ARCHITECTURE.md](ARCHITECTURE.md). Chaque étape a sa branche `step-N-…`, fusionnée dans `main` quand les tests passent et que le bot tourne.

| # | Étape | Branche | État |
|---|---|---|---|
| 0 | Couche de stockage (aucun changement de comportement) | `step-0-storage` | ✅ fusionnée |
| 1 | SQLite et import des données existantes | `step-1-sqlite` | ⏭️ prochaine |
| 2 | Comptes, validation par l'admin, droits, tableau de bord en lecture | `step-2-web-auth` | ⏳ à faire |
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

## Journal

- **2026-11-16** : architecture validée (équipe + validation des comptes par l'admin, VPS, modèles YAML, pas d'IA pour l'instant). Début de l'étape 0.
- **2026-11-16** : étape 0 fusionnée dans `main`. Le passage de demain 08:30 sera le premier avec le nouveau code : vérifier `data/auto.log`.
