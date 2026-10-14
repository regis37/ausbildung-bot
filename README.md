# ausbildung-bot

Outil en ligne de commande qui **cherche, note et classe automatiquement des offres d'Ausbildung** en Allemagne pour plusieurs candidats, dans plusieurs domaines (soins, métal, …).

Il a été conçu pour accompagner des candidats qui se trouvent encore à l'étranger (Cameroun) : le score favorise les employeurs qui ont le plus de chances d'accepter une candidature internationale (logement, visa, candidats étrangers bienvenus, contact par mail, début de formation assez tardif pour le visa…).

> Statut : la **recherche + notation + rapport Excel** fonctionne. La génération des lettres et des brouillons de mails est prévue (voir [Feuille de route](#feuille-de-route)).

---

## Sommaire

1. [Fonctionnement en bref](#fonctionnement-en-bref)
2. [Installation](#installation)
3. [Utilisation](#utilisation)
4. [Structure du projet](#structure-du-projet)
5. [Configuration d'un candidat](#configuration-dun-candidat)
6. [Le système de score](#le-système-de-score)
7. [Le rapport Excel](#le-rapport-excel)
8. [L'API de la Bundesagentur für Arbeit](#lapi-de-la-bundesagentur-für-arbeit)
9. [Adapter le projet](#adapter-le-projet)
10. [Données personnelles](#données-personnelles)
11. [Dépannage](#dépannage)
12. [Conventions de code](#conventions-de-code)
13. [Feuille de route](#feuille-de-route)

---

## Fonctionnement en bref

```mermaid
flowchart LR
    A[candidates/*.yaml] --> B[Recherche API BA<br/>v6 /jobs]
    B --> C[Filtre titre +<br/>mots exclus]
    C --> D[Détails de l'offre<br/>v4 /jobdetails]
    D --> E[Score 0–100<br/>config/scoring.yaml]
    E --> F[Dédoublonnage +<br/>tri]
    F --> G[output/AAAA-MM-JJ_offers.xlsx]
    E --> H[data/history.json]
```

Pour chaque candidat actif :

1. **Recherche** : chaque métier listé dans sa fiche est cherché sur la Jobbörse de la Bundesagentur für Arbeit (offres d'Ausbildung uniquement, sans intérim ni agences privées).
2. **Filtre rapide** : les offres dont le titre ne correspond pas au métier visé, ou qui contiennent un mot exclu, sont écartées *avant* de télécharger leur description (gain de temps).
3. **Détails** : la description complète est récupérée (pour trouver l'adresse mail et les mots-clés).
4. **Score** : chaque offre reçoit un score de 0 à 100 selon les règles de `config/scoring.yaml`.
5. **Rapport** : les meilleures offres sont écrites dans un fichier Excel, un onglet par candidat.
6. **Historique** : chaque offre traitée est mémorisée dans `data/history.json` pour ne pas la proposer deux fois.

---

## Installation

Prérequis : **Python 3.10+** et **Git**.

```powershell
git clone https://github.com/regis37/ausbildung-bot.git
cd ausbildung-bot
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Sous Linux/macOS, remplacer `.venv\Scripts\activate` par `source .venv/bin/activate`.

> L'environnement virtuel (`.venv`) ne se crée **qu'une seule fois**. Les fois suivantes, il suffit de l'activer.

Ensuite, créer au moins une fiche candidat (voir [Configuration d'un candidat](#configuration-dun-candidat)).

---

## Utilisation

| Commande | Effet |
|---|---|
| `python -m ausbildung_bot search` | Cherche les **nouvelles** offres pour tous les candidats actifs et crée le rapport |
| `python -m ausbildung_bot search --candidate tsafack-tracy` | Un seul candidat (valeur = champ `id` de sa fiche) |
| `python -m ausbildung_bot search --days 60` | Offres publiées dans les 60 derniers jours (défaut : `published_within_days` dans `scoring.yaml`) |
| `python -m ausbildung_bot search --all` | Re-note **toutes** les offres, y compris celles déjà vues (utile après avoir modifié le barème) |
| `python -m ausbildung_bot search --no-details` | Sans télécharger les descriptions (rapide, mais score moins précis et pas d'adresses mail) |
| `python -m ausbildung_bot probe` | Diagnostic de l'API : teste les endpoints et enregistre des réponses brutes dans `output/` |
| `python -m pytest -q` | Lance les tests |

Routine conseillée : **une fois par semaine**, lancer `search`, ouvrir le rapport, marquer les offres retenues.

Le premier lancement peut prendre 10–15 minutes (des centaines de descriptions à télécharger). Les suivants ne traitent que les nouvelles offres.

---

## Structure du projet

```
ausbildung-bot/
├── ausbildung_bot/          Code source (package Python)
│   ├── __main__.py          Point d'entrée CLI : commandes search / probe, orchestration
│   ├── api.py               Client de l'API Jobbörse (recherche, détails, diagnostic)
│   ├── config.py            Chargement des fiches candidats et du barème, chemins du projet
│   ├── scoring.py           Calcul du score d'une offre + extraction des e-mails
│   ├── history.py           Mémoire des offres déjà vues (data/history.json)
│   └── report.py            Génération du fichier Excel
├── candidates/              Fiches candidats (YAML) — NON versionnées sauf example.yaml
│   └── example.yaml         Modèle à copier
├── config/
│   └── scoring.yaml         Barème : points, mots-clés, régions, seuils
├── tests/
│   └── test_scoring.py      Tests unitaires (score, parsing de l'API)
├── data/                    Généré — historique (non versionné)
├── output/                  Généré — rapports Excel, sorties de probe (non versionné)
├── documents/               Prévu — CV/diplômes par candidat (non versionné)
├── requirements.txt         Dépendances Python
└── .gitignore
```

### Rôle de chaque module

**`api.py`**
- `Job` : une offre normalisée (référence, titre, employeur, ville, région, dates, description).
- `JobSearchClient.search()` : recherche paginée (100 offres/page, 5 pages max par métier).
- `JobSearchClient.fetch_description()` : description complète d'une offre (+ diplôme exigé).
- `JobSearchClient.probe()` : diagnostic quand l'API change.
- `_job_from_search_item()` : convertit la réponse de l'API en `Job`. Gère l'ancien format (v4) et le nouveau (v6).
- Les endpoints sont essayés dans l'ordre de `SEARCH_PATHS` / `DETAIL_PATHS` ; le premier qui répond est retenu.

**`config.py`**
- `Candidate`, `SearchQuery` : structure d'une fiche candidat.
- `load_candidates()` : lit tous les `candidates/*.yaml` (sauf ceux commençant par `example`).
- `load_scoring()` : lit `config/scoring.yaml`.
- Constantes de chemins : `CANDIDATES_DIR`, `SCORING_FILE`, `DATA_DIR`, `OUTPUT_DIR`.

**`scoring.py`**
- `score_job(job, candidate, rules)` → `ScoredJob` (score, raisons, e-mails, exclu ou non).
- `extract_emails()` : trouve les adresses dans la description (ignore celles de l'Arbeitsagentur).
- `normalize_region()` : compare les régions quelle que soit l'écriture (`BADEN_WUERTTEMBERG` = `Baden-Württemberg`).

**`history.py`**
- Clé = `candidat:référence`. Statut par défaut `new`.
- `other_candidates_at_employer()` : signale si un autre candidat a déjà postulé chez le même employeur (statuts `selected` / `applied`).

**`report.py`**
- Un onglet par candidat, couleurs selon le score, lien cliquable vers l'offre, filtres automatiques.

**`__main__.py`**
- `run_search()` : enchaîne recherche → filtre → détails → score → dédoublonnage → rapport.
- `deduplicate()` : supprime les doublons (même employeur + même titre + même ville).

---

## Configuration d'un candidat

Copier `candidates/example.yaml` vers `candidates/<prenom-nom>.yaml` :

```yaml
id: tsafack-tracy
name: Tracy Tsafack
status: active
domain: nursing
german_level: B2
earliest_start: 2027-04-01
mailbox:
  provider: gmail
  address: prenom.nom@gmail.com
title_filter: "Pflege"
searches:
  - Pflegefachfrau
  - Pflegefachmann
  - query: Pflegefachassistent
    location: Bayern
    radius_km: 100
preferred_regions: [Bayern, Sachsen]
excluded_regions: []
excluded_keywords: [Nachtdienst]
```

| Champ | Obligatoire | Description |
|---|---|---|
| `id` | non (défaut : nom du fichier) | Identifiant court, utilisé dans `--candidate` et l'historique |
| `name` | oui | Nom affiché (nom de l'onglet Excel) |
| `status` | non (défaut `active`) | `active` = traité ; toute autre valeur (`paused`, `placed`) = ignoré |
| `domain` | oui | Clé d'un domaine dans `config/scoring.yaml` → `domains:` (`nursing`, `metal`, …) |
| `german_level` | non (défaut `B1`) | Niveau CECR. Une offre qui exige plus est pénalisée |
| `earliest_start` | non | Date de début la plus tôt possible. Une offre qui commence avant est pénalisée |
| `mailbox` | non | Boîte mail du candidat (utilisée plus tard pour les brouillons) |
| `title_filter` | non | Regex que le titre ou le métier de l'offre **doit** contenir. Sinon, l'offre est écartée |
| `searches` | oui | Liste de recherches. Texte simple ou objet `{query, location, radius_km}` |
| `preferred_regions` | non | Bonus si l'offre est dans une de ces régions |
| `excluded_regions` | non | Offres écartées dans ces régions |
| `excluded_keywords` | non | Regex : si trouvée dans le titre/la description, l'offre est écartée |

Les noms de régions s'écrivent librement (`Bayern`, `BAYERN`, `Baden-Württemberg`…), ils sont normalisés.

---

## Le système de score

Chaque offre part de `base_score` (40) puis gagne ou perd des points. Le score final est borné entre 0 et 100. Chaque ajustement est expliqué dans la colonne **Reasons** du rapport.

| Critère | Effet par défaut | Pourquoi |
|---|---|---|
| Début de formation ≥ 5 mois et ≥ `earliest_start` | +5 | Temps nécessaire pour le visa |
| Début trop proche | −30 | Visa impossible à temps |
| Offre publiée depuis ≥ 21 / 45 / 90 jours | +3 / +6 / +8 | Poste difficile à pourvoir → employeur plus ouvert |
| Adresse mail dans l'annonce | +15 | Candidature directe possible |
| Pas d'adresse mail | −10 | Candidature plus compliquée |
| Région à forte pénurie (Est, Bavière, BW) | +4 à +6 | Plus de places non pourvues |
| Région préférée du candidat | +10 | Choix personnel |
| Grande ville | −5 | Plus de concurrence |
| Niveau d'allemand exigé > niveau du candidat | −25 | Candidature vouée à l'échec |
| « internationale Bewerber », « aus dem Ausland »… | +20 | Signal le plus fort |
| Logement proposé | +12 | Facilite l'arrivée |
| Visa / Anerkennungsverfahren / Integrationskurs | +12 | Employeur habitué aux démarches |
| Cours de langue | +8 | |
| Petite entreprise / familiale | +4 | Décision plus rapide, plus flexible |
| Entretien vidéo mentionné | +5 | Compatible avec un candidat à l'étranger |
| Praktikum / Probearbeiten préalable | −10 | Impossible depuis l'étranger |
| Arbeitserlaubnis déjà exigée | −20 | Exclut de fait les candidats à l'étranger |
| Candidature uniquement via portail | −8 | Pas automatisable par mail |
| Duales Studium | −30 | Hors sujet |
| + règles propres au domaine (`domains:`) | variable | Ex. SHK/Rohrleitung +8 pour le métal |

Paramètres globaux dans `scoring.yaml` :

| Clé | Rôle |
|---|---|
| `min_score_to_list` | Score minimum pour apparaître dans le rapport (55) |
| `max_offers_per_candidate` | Nombre d'offres dans l'onglet principal (40) ; le reste va dans l'onglet « … - more » |
| `published_within_days` | Fenêtre de recherche par défaut (30 jours) |
| `fetch_descriptions` | `false` pour ne jamais télécharger les descriptions |

Les mots-clés sont des **expressions régulières** insensibles à la casse : `"Unterkunft|Wohnheim": 12` signifie « +12 si *Unterkunft* ou *Wohnheim* apparaît ».

> Après toute modification du barème, relancer avec `--all` pour re-noter les offres déjà vues.

---

## Le rapport Excel

Fichier : `output/AAAA-MM-JJ_offers.xlsx`

| Colonne | Contenu |
|---|---|
| Apply (x) | À remplir : mettre `x` pour les offres à retenir |
| Score | Vert ≥ 70, jaune ≥ 55 |
| Title / Employer / City / Region | Infos de l'offre |
| Start / Published | Date de début / date de première publication |
| Email | Adresse(s) trouvée(s) dans l'annonce |
| Link | Lien vers l'offre sur arbeitsagentur.de |
| Notes | Ex. « already used for: … » si un autre candidat a postulé chez cet employeur |
| Reasons | Détail du calcul du score |
| Refnr | Référence BA de l'offre |

---

## L'API de la Bundesagentur für Arbeit

Il n'existe pas d'API officielle documentée ; le projet utilise l'API publique de la Jobbörse, documentée par la communauté sur [bundesAPI/jobsuche-api](https://github.com/bundesAPI/jobsuche-api).

| Usage | Endpoint qui fonctionne (10/2026) |
|---|---|
| Recherche | `GET /pc/v6/jobs` |
| Détails | `GET /pc/v4/jobdetails/{base64(referenznummer)}` |

- Base : `https://rest.arbeitsagentur.de/jobboerse/jobsuche-service`
- En-tête : `X-API-Key: jobboerse-jobsuche`
- Paramètres utilisés : `was`, `wo`, `umkreis`, `angebotsart=4` (Ausbildung), `veroeffentlichtseit`, `zeitarbeit=false`, `pav=false`, `page`, `size`
- Limite : 5 pages × 100 offres par recherche (500 max). Pour aller au-delà, découper par région (`location`).

**Si l'API change** (erreurs 403/404) :
1. Lancer `python -m ausbildung_bot probe`.
2. Regarder `output/probe_search.json` et `output/probe_detail.json`.
3. Adapter `SEARCH_PATHS` / `DETAIL_PATHS` et `_job_from_search_item()` dans `api.py`.

---

## Adapter le projet

### Ajouter un candidat
Copier `candidates/example.yaml`, remplir, lancer `search --candidate <id>`.

### Ajouter un domaine (ex. cuisine)
Dans `config/scoring.yaml` :
```yaml
domains:
  gastronomy:
    positive:
      "Hotel|Restaurant|Kantine": 3
    negative:
      "Systemgastronomie": -5
```
Puis `domain: gastronomy` dans la fiche du candidat.

### Ajouter ou modifier un critère
- **Mot-clé** : ajouter une ligne sous `keywords.positive` / `keywords.negative` (tous domaines) ou sous `domains.<domaine>` (un seul domaine).
- **Nouveau type de critère** (ex. salaire minimum) : ajouter la logique dans `score_job()` (`scoring.py`), le paramètre dans `scoring.yaml`, et un test dans `tests/test_scoring.py`.

### Ajouter une colonne au rapport
Ajouter l'entrée dans `COLUMNS` et la valeur correspondante dans `values` (`report.py`).

### Ajouter une commande CLI
Ajouter un sous-parseur dans `main()` (`__main__.py`) et la fonction associée.

---

## Données personnelles

Ne sont **jamais** envoyés sur Git (voir `.gitignore`) :

- `candidates/*.yaml` (sauf `example.yaml`)
- `documents/` (CV, diplômes)
- `data/` (historique)
- `output/` (rapports)
- `.env` (mots de passe d'application des boîtes mail, prévu)

Ne jamais écrire de mot de passe dans le code ni dans un fichier versionné.

---

## Dépannage

| Problème | Solution |
|---|---|
| `403 … No match found for request` | L'endpoint a changé → voir [L'API](#lapi-de-la-bundesagentur-für-arbeit) et lancer `probe` |
| `Permission denied: .venv\Scripts\python.exe` | Le venv existe déjà et est actif : ne pas relancer `python -m venv .venv` |
| `No active candidate found` | Aucune fiche dans `candidates/`, ou `status` ≠ `active` |
| Une offre n'apparaît plus | Elle est dans `data/history.json` → relancer avec `--all` |
| Tout recommencer de zéro | Supprimer `data/history.json` |
| Warnings `LF will be replaced by CRLF` | Sans gravité (fins de ligne Windows) |

---

## Conventions de code

- Code, identifiants et chaînes de caractères **en anglais**.
- **Pas de commentaires** dans le code : les noms de fonctions et de variables doivent suffire ; la documentation est dans ce README.
- Toute nouvelle règle de score s'accompagne d'un test dans `tests/`.
- Les réglages modifiables vont dans `config/scoring.yaml`, pas dans le code.

---

## Feuille de route

- [x] Recherche multi-candidats / multi-domaines via l'API BA
- [x] Score configurable et rapport Excel
- [x] Historique et dédoublonnage
- [ ] Export des offres marquées `x` pour la rédaction des lettres
- [ ] Lettres de motivation adaptées par offre (rédigées avec Claude dans Cowork, stockées dans `letters/`)
- [ ] Création de brouillons dans la boîte du candidat (IMAP, mot de passe d'application dans `.env`) avec pièces jointes depuis `documents/<id>/`
- [ ] Suivi des statuts (`selected`, `applied`, `rejected`, `interview`) et relances automatiques
