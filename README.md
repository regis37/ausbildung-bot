# ausbildung-bot

Recherche et notation automatiques d'offres d'Ausbildung (Bundesagentur für Arbeit) pour plusieurs candidats et plusieurs domaines.

## Installation (Windows)

```powershell
cd ausbildung-bot
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Utilisation

```powershell
python -m ausbildung_bot search
python -m ausbildung_bot search --candidate tsafack-tracy
python -m ausbildung_bot search --days 60 --all
```

Le rapport est créé dans `output/AAAA-MM-JJ_offers.xlsx` : un onglet par candidat, offres triées par score. Mettre un `x` dans la colonne « Apply » pour les offres à retenir.

Les offres déjà vues sont mémorisées dans `data/history.json` et ne réapparaissent pas (sauf avec `--all`).

## Ajouter un candidat

Copier `candidates/example.yaml` vers `candidates/<prenom-nom>.yaml` et remplir :

- `domain` : clé de domaine dans `config/scoring.yaml` (`nursing`, `metal`, …)
- `searches` : métiers recherchés (texte libre BA, optionnellement `location` + `radius_km`)
- `title_filter` : regex que le titre de l'offre doit contenir
- `earliest_start`, `german_level`, `preferred_regions`, `excluded_regions`, `excluded_keywords`

## Ajouter un domaine

Ajouter une entrée sous `domains:` dans `config/scoring.yaml` avec ses mots-clés `positive` / `negative` (regex → points).

## Données personnelles

`candidates/*.yaml` (sauf l'exemple), `data/`, `output/`, `documents/` et `.env` sont exclus de Git.

## Tests

```powershell
python -m pytest -q
```
