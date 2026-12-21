# Avancement du projet

Architecture : [ARCHITECTURE.md](ARCHITECTURE.md). Chaque étape a sa branche `step-N-…`, fusionnée dans `main` quand les tests passent et que le bot tourne.

| # | Étape | Branche | État |
|---|---|---|---|
| 0 | Couche de stockage (aucun changement de comportement) | `step-0-storage` | ✅ fusionnée |
| 1 | SQLite et import des données existantes | `step-1-sqlite` | ✅ fusionnée |
| 2 | Comptes, validation par l'admin, droits, tableau de bord en lecture | `step-2-web-auth` | ✅ fusionnée |
| 3 | Serveur : HTTPS, le worker remplace le Task Scheduler | `step-3-deploy` | ✅ en production |
| 4 | Gestion des candidats : boîte mail chiffrée, upload des documents, adresse de transfert | `step-4-candidates` | ✅ en production |
| 5 | Transfert des réponses et suivi des statuts | `step-5-replies` | ✅ en production |
| 6 | Liste prioritaire relue avant l'envoi, lettres plus soignées | `step-6-priority` | ✅ en production |
| 7 | Nouveau design (maquettes Claude Design), app en français | `step-7-design` | ✅ en production |
| 8 | Boîte mail partagée entre plusieurs candidates | `step-8-shared-mailbox` | ✅ en production |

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

## Étape 2 : comptes et tableau de bord

But : chacun ouvre l'app dans son navigateur, voit ses candidats ; toi tu vois tout et tu valides les nouveaux comptes.

- [x] Comptes (`services/users.py`) : mots de passe hachés scrypt + sel, sessions côté serveur (révocables, expirent après 14 jours), inscription en attente jusqu'à validation
- [x] Droits (`services/access.py`) : admin voit tout ; membre voit ses candidats ; droit « tout voir » accordable ; `created_by` et propriétaire visibles ; vérification côté serveur à chaque requête
- [x] Journal des actions (`services/audit.py`) affiché sur la page Admin
- [x] App FastAPI + Jinja2 : connexion, inscription, page d'attente, tableau de bord, page candidat (envois, réponses, log), page Admin (comptes, propriétaires, journal)
- [x] Sécurité : CSRF sur chaque formulaire connecté, limite de tentatives sur connexion/inscription, cookie HttpOnly/SameSite, l'admin ne peut pas se désactiver lui-même, un candidat non autorisé renvoie 404
- [x] Commandes `create-admin` et `web` ; variable `AUSBILDUNG_BOT_ROOT` pour séparer code et données (Docker)
- [x] 183 tests ; essai dans le navigateur sur une copie des vraies données
- [x] Fusion dans `main`
- [ ] **À faire par Régis** : `python -m ausbildung_bot create-admin --email … --name …`, puis `python -m ausbildung_bot web` et ouvrir <http://127.0.0.1:8000>

Reporté : mail à l'admin quand quelqu'un s'inscrit (il faut une boîte mail « application », étape 3) ; le badge sur le menu Admin le remplace pour l'instant.

## Étape 3 : serveur

Serveur Oracle Cloud gratuit (Ubuntu 22.04, 1 Go de RAM) qui héberge déjà le portfolio SSH (port 22). Choix : pas de Docker (trop gourmand pour 1 Go), venv Python + services systemd durcis + Caddy. Explications détaillées pour apprendre et pour les entretiens : `docs/etape-3-deploiement.pdf`.

- [x] Inspection en lecture seule (portfolio sur 22, SSH sur 2222, pas de swap, fwupd 165 Mo)
- [x] Code prêt pour Linux : `config/` reste avec le code, données dans `AUSBILDUNG_BOT_ROOT`, heure de Berlin, commande `backup`, IP réelle derrière le proxy
- [x] Serveur préparé : 31 mises à jour + nouveau noyau, swap 2 Go, fwupd coupé, Python venv, Caddy, iptables 80/443 (redémarrage OK, portfolio revenu)
- [x] App installée : compte `ausbildung`, `/opt` (code) + `/srv` (données privées), service web, sauvegarde quotidienne testée, déploiement en une commande (`scripts/deploy.ps1`) rejoué 3 fois
- [x] Timer d'envoi installé mais **désactivé** (pas de double envoi)
- [x] Ports 80/443 ouverts dans la Security List Oracle (par Régis)
- [x] HTTPS en ligne : https://candidatures.regisafack.duckdns.org (Let's Encrypt, valide jusqu'au 15.02.2027, renouvellement automatique), en-têtes de sécurité, port 8000 fermé depuis Internet
- [x] Bascule le 17.11 à 13:10 : PC en pause, copie cohérente de la base + profils, modèles, documents, lettres (664 Mo) + `.env` (600), empreinte serveur identique au PC, SMTP et IMAP OK pour les deux boîtes, `resume` sur le serveur, timer activé (premier passage serveur à 15:30)
- [x] Compte admin déjà présent (copié avec la base)
- [x] Passage de 15:30 vérifié (voir étape 4)
- [x] Tâche Windows « ausbildung-bot auto » supprimée le 17.11 (le PC reste en pause en plus, par sécurité)

## Étape 4 : gestion des candidats

Explications pour apprendre et pour les entretiens : `docs/etape-4-candidats.pdf`.

- [x] 4a : créer (le créateur devient responsable), modifier (écriture atomique, partie `cv` conservée), activer seulement si tout est prêt, supprimer (admin, en retapant l'identifiant, efface tout)
- [x] 4b : mot de passe d'application chiffré (Fernet, clé dans `/etc/ausbildung-bot`, hors des sauvegardes), jamais réaffiché, bouton de test limité, adresse de transfert enregistrée (utilisée à l'étape 5)
- [x] 4c : documents téléversés vérifiés (PDF, 10 Mo), renommés selon la convention (`01_…`, `02a_…`/`02b_…`), ordre, remplacement, suppression, photo du CV
- [x] 4d : modèle de lettre éditable avec aperçu ; l'aperçu reproduit au caractère près les 52 lettres envoyées avec le modèle actuel
- [x] 206 tests ; essai dans le navigateur sur une copie des vraies données
- [x] Déployé le 17.11 à 14:03 avec ton accord : clé maître créée, mots de passe importés et chiffrés (déchiffrement identique au `.env` vérifié sans les afficher), **lignes `MAIL_PASSWORD_` retirées du `.env` du serveur**, `check-mail` OK pour les deux boîtes depuis la base chiffrée seule
- [x] Passage de 15:30 vérifié (premier sur le serveur, premier avec les mots de passe chiffrés) : 4 envois, 0 erreur ; quota de 10 par candidate atteint pour la journée

## Étape 5 : réponses des employeurs

Explications pour apprendre et pour les entretiens : `docs/etape-5-reponses.pdf`.

- [x] 5a : classification par règles (invitation, refus, accusé de réception, absence, autre) d'après l'objet, le texte sans la citation de notre lettre, et les en-têtes de réponse automatique ; journal de toutes les réponses
- [x] 5b : chaque réponse utile est transférée une seule fois (original en pièce jointe) vers l'adresse de transfert du candidat et notifiée à `ALERT_TO`, même après une panne ; les absences sont seulement enregistrées
- [x] 5c : issue de chaque candidature (entretien, refus, offre, acceptée, retirée) proposée d'après les réponses, modifiable à la main ; les réponses automatiques ne comptent plus ; colonnes type et issue dans l'Excel
- [x] `classify-replies` (et `--fetch`, lecture seule des boîtes) pour classer les 15 réponses reçues avant ; essai sur une copie des vraies données : Anna passe de 11 « réponses » à 6 vraies réponses
- [x] 237 tests
- [x] Déployé le 17.11 (ton accord) ; `classify-replies --fetch` sur les 15 réponses réelles. La vérification à la main a révélé 2 erreurs puis 1 régression, corrigées et testées avant le dernier déploiement : **7 refus, 6 accusés de réception, 2 à traiter à la main** (Würzburg : postuler via le portail en ligne ; Krefeld : pièces manquantes), aucune invitation pour l'instant
- [x] Adresse de transfert renseignée pour les deux candidates (adresse Yahoo de Régis), le 17.11
- [x] Passage de 20:00 vérifié le 17.11 (premier avec le transfert actif) : quota atteint pour les deux, donc aucun envoi ; relève des réponses sans erreur, aucune nouvelle réponse ; service terminé avec succès ; site, Caddy et portfolio actifs
- [x] Journée du 18.11 vérifiée : 20 envois (10 par candidate), 0 erreur ; premier transfert réel (accusé de réception Meiser pour Max) transféré et notifié une seule fois ; sauvegarde de 03:15 faite

## Étape 6 : liste prioritaire

But : des employeurs choisis à la main (où d'autres Camerounais ont été pris) passent avant les offres de la Jobbörse, avec des lettres relues par un humain avant l'envoi.

- [x] Bloc « Priority list » sur la page du candidat : ajout, ordre (↑ ↓), état de chaque employeur
- [x] Chaque lettre est un brouillon : page de relecture (lettre + texte du mail modifiables, PDF complet à ouvrir), bouton « Save and approve » ; toute modification remet en brouillon
- [x] Le bot envoie d'abord les brouillons approuvés, dans l'ordre, puis complète avec les offres normales, dans la limite de 10 par jour ; sans approuvé, rien ne change
- [x] Employeurs sans adresse mail (portail en ligne) : « apply on their website », PDF prêt à téléverser, bouton « applied by hand »
- [x] Pas de doublon : avertissement si quelqu'un a déjà postulé à cette adresse ou chez cet employeur ; les adresses de la liste sont réservées (le bot ne les prend pas via une annonce)
- [x] Lettres plus soignées pour tous : lettre de candidature spontanée (sans « Referenznummer »), phrase propre à chaque employeur, mail court avec la lettre en PDF (au lieu de la lettre entière dans le mail), heures de passage décalées au hasard jusqu'à 20 minutes
- [x] Essai sur une copie des données : 11 employeurs importés pour Anna, 11 lettres valides, essai à blanc : 2 prioritaires d'abord puis 2 offres normales, aucun envoi
- [x] 262 tests
- [x] Déployé le 18.11 au soir (ton accord) ; nouveaux modèles de Anna et Max installés après un essai sur leurs 12 dernières offres réelles (ancienne version gardée en `.yaml.bak`) ; liste importée : 10 brouillons + Koblenz (portail) ; prochain passage décalé au hasard (08:42 le 19.11)
- [x] Les commandes lancées à la main sur le serveur créent maintenant des fichiers privés, comme les services (umask 027)
- [ ] Toi : relire et approuver les 10 brouillons dans l'app ; postuler à la main sur le portail de Koblenz avec le PDF
- [x] PDF d'explication : `docs/etape-6-priorite.pdf`
- [x] 18.11 : création de Mia dans l'app (vrai test). Lenteur de 15 s puis « unreachable » : Caddy proposait HTTP/3 (UDP 443) que les pare-feux bloquent ; HTTP/3 désactivé (`Alt-Svc: clear`). Formulaire envoyé deux fois : ouvre le profil existant. Date de début obligatoirement future. Déployé (ton accord)
- [x] Modèle de lettre de Mia installé (tiré de son CV, testé sur 12 vraies offres)
- [x] Mia : date (2027-08-01), ville et documents (CV, Abitur + 3 attestations de stage traduites, B2) ; modèle de lettre complété avec les faits de ses attestations ; lettre et PDF (8 pages) vérifiés
- [ ] Mia : vérifier le numéro de téléphone du profil ; boîte mail à créer (mot de passe d'application), puis test et « Turn on »
- [x] Mia : liste prioritaire importée (10 brouillons, mêmes maisons que Anna sans Koblenz)
- [x] 20.11 : le tableau de bord semblait figé au 18.11 : c'était un onglet restauré depuis le cache du navigateur. Les pages ne sont plus jamais mises en cache, et le tableau de bord affiche l'heure de chargement. Déployé
- [x] 20.11 : chaque réponse arrivait deux fois (transfert + notification vers la même adresse Yahoo) : un seul mail quand les deux adresses sont identiques. Les accusés de réception automatiques ne sont plus transférés (visibles dans l'app). Déployé, `main` poussé sur GitHub

## Étape 7 : nouveau design

Maquettes : canevas Claude Design « ausbildung-bot – maquettes » (tableau de bord, page candidate, relecture, téléphone), validées le 20.11.

- [x] Style commun : couleurs, boutons, étiquettes d'état (avec un mot, pas seulement une couleur), cartes ; pas de police externe (aucune donnée de visiteur envoyée à Google)
- [x] Tableau de bord : bloc « À faire » (brouillons, portails, réponses à traiter, candidates bloquées), cartes avec chiffres et barre du jour, activité lisible (seulement les candidates visibles par le membre)
- [x] Page candidate : en-tête, 4 chiffres, onglets (Prioritaires, Candidatures, Réponses, Documents), panneau « Prête à postuler », boîte mail, lettre-type
- [x] Relecture : la lettre affichée comme une page, envoi et bouton d'approbation à droite
- [x] Toute l'app en français, messages d'erreur compris ; sur téléphone, les tableaux deviennent des cartes
- [x] 271 tests ; vérifié dans le navigateur sur la copie des données (ordinateur et téléphone)
- [x] 3 langues : français, anglais, allemand. Bouton FR · EN · DE en haut à droite (choix gardé dans un cookie), sinon la langue du navigateur. Un test vérifie que chaque texte a sa traduction ; 279 tests
- [x] Déployé le 20.11 (ton accord) ; pages rendues sur les vraies données dans les 3 langues avant de valider
- [x] PDF d'explication : `docs/etape-7-design.pdf`

## Maintenance

- [x] 23.11 : l'app passe à **https://candidatures.registsafack.duckdns.org** (nom DuckDNS sans faute de frappe, nouveau certificat Let's Encrypt) ; l'ancienne adresse regisafack redirige vers la nouvelle en gardant la page. Le nom regisafack reste réservé dans DuckDNS. SSH : `ssh -p 2222 -i …\oracle.key ubuntu@registsafack.duckdns.org`
- [x] 23.11 : Caritas en Bavière pour Anna (idée d'un collaborateur). La plupart des Caritas bavaroises ne prennent les candidatures que par portail ou téléphone : 7 contacts par mail vérifiés (Augsburg, Donaustauf, 2 écoles de Caritas München, Dachau, 2 maisons à Würzburg), approuvés sans relecture à ta demande ; 5 portails à faire à la main (München, Regensburg, Eichstätt, Bamberg, Passau). Au plus 5 prioritaires par jour, le reste pour les offres normales. À refaire pour Mia quand sa boîte mail existera
- [x] 26.11 : tri des réponses corrigé (invitation ou refus sous condition = « à lire », « anderweitig » seulement dans « anderweitig vergeben/besetzt », échecs de livraison = « à lire »), testé sur les 43 réponses stockées puis déployé ; 4 réponses reclassées (école Caritas München, Krefeld, Cellitinnen, échec Christophorus)

## Étape 8 : boîte mail partagée

Explications : `docs/etape-8-boite-partagee.pdf`.

- [x] Réponses rattachées au mail exact (Message-ID repris dans In-Reply-To / References, ou cité dans un avis d'échec) ; dans une boîte partagée, une réponse non rattachée n'est gardée que si elle nomme la candidate
- [x] Jamais deux candidates d'une même boîte chez le même employeur (prioritaires bloquées avec une note) ; au plus 30 envois par jour pour la boîte
- [x] L'app indique « Boîte partagée avec … »
- [x] 303 tests ; essai à blanc sur les vraies boîtes de Anna et Max (aucune régression, 2 rattachements corrigés, 4 anciens avis d'échec reconnus) ; déployé le 26.11 (ton accord)
- [ ] Pour chaque nouvelle candidate : mettre l'adresse commune et le même mot de passe d'application dans sa fiche

## Journal

- **2026-11-16** : architecture validée (équipe + validation des comptes par l'admin, VPS, modèles YAML, pas d'IA pour l'instant). Début de l'étape 0.
- **2026-11-16** : étape 0 fusionnée dans `main`. Le passage de demain 08:30 sera le premier avec le nouveau code : vérifier `data/auto.log`.
- **2026-11-16** : étape 1 fusionnée dans `main`. Migration des vraies données faite le soir même : le bot tourne sur `data/bot.db`.
- **2026-11-16** : étape 2 fusionnée dans `main`. L'app tourne en local ; pas encore de compte créé sur la vraie base.
- **2026-11-17** : premier vrai passage sur SQLite à 08:30 (8 envois, 0 erreur). Compte admin créé. Serveur préparé et app installée. Bascule à 13:10 : **le serveur envoie, le PC est en pause pour de bon.**
- **2026-11-17** : étape 4 en production à 14:03. Plus aucun mot de passe en clair sur le serveur.
- **2026-11-17** : étape 5 en production. Les 15 réponses existantes sont classées ; 2 demandent une action (Würzburg, Krefeld).
- **2026-12-01** : lettres-types de Anna et Max corrigées (fausses mentions « logement » et « entreprise familiale » déclenchées par « Wohnraumlüftung », « Fachhandwerksbetrieb », « Wohnheim für Menschen mit Behinderung » ; « beglaubigte Übersetzung » retiré ; entretien « am einfachsten online » au lieu de « nur online »), essai à blanc sur 375 offres. Limite portée à 20 envois par jour et par candidat (6 par passage) ; passage à 40 si aucune boîte n'est bloquée d'ici le 08.12.
- **2026-12-01** : réponses transférées lisibles dans Yahoo : le texte de l'employeur est décodé dans le corps du mail, ses fichiers sont joints comme fichiers et l'original complet en `original-message.eml` (Yahoo affichait le mail joint en quoted-printable brut, avec des `=C3=BC` et des lignes coupées).
- **2026-12-02** : le tableau de bord affiche la vraie limite du jour (lue dans `config/automation.yaml`, elle était écrite en dur à 10). Ménage des « à faire » de Anna : 3 prioritaires Caritas retirées (München, Eichstätt, Passau), 9 réponses réglées (avis d'échec, Helios et BayWa refaites sur portail, München → retirées ; FIMAG → refusée). Restent 2 vraies actions : Rems-Murr-Kliniken et CAB Caritas Augsburg demandent une candidature sur leur portail.
- **2026-12-03** : boîte de Clara : le mot de passe enregistré (23 lettres) n'est pas un mot de passe d'application Gmail (16 lettres) ; 199 connexions refusées depuis le 28.11, envoi auto coupé le 02.12. Le bot arrête maintenant le passage d'une candidate au premier refus de sa boîte ; l'app refuse un mot de passe Gmail/Yahoo qui n'a pas 16 lettres et n'active l'envoi auto qu'après un test de connexion réussi. Reste à faire par son référent : créer le mot de passe d'application de Clara.
- **2026-12-08** : boîte commune `ausbildungsbewerbung.de@gmail.com` en service pour les nouveaux candidats. Lea Sophie Becker et Jonas Peter Schmidt créés (documents, CV générés, lettres-types adaptées, mail = lettre complète). La boîte commune démarre à 10 envois par jour au total (`max_per_mailbox_per_day`), à augmenter vers 30 si Gmail ne bloque rien.
- **2026-12-08** : TRP Bau (Max) demande de venir en Allemagne avec un visa de recherche d'Ausbildung pour un entretien et une semaine d'essai : ce n'est pas une invitation. Une réponse qui demande un visa ou un déplacement préalable est maintenant classée « à lire » (essai à blanc sur 122 réponses : 2 changements, tous deux justes). Réponse envoyée à TRP Bau dans le fil pour demander d'abord un entretien vidéo.
- **2026-12-08** : l'app a son icône dans l'onglet du navigateur (carré bleu-vert « ab », comme le logo) : `/favicon.svg`, `/favicon.ico` et `/apple-touch-icon.png`, publics et mis en cache 7 jours.
- **2026-12-08** : page **Réglages** (admins) : envois par jour et par candidat, total d'une boîte commune, lettres prioritaires par jour, score minimum, âge maximum des offres, alerte après X jours sans envoi, et pause / reprise de l'envoi. Les valeurs changées dans l'app sont en base (`run_state`, clé `setting:…`), passent avant `config/automation.yaml`, comptent dès le passage suivant et sont notées dans le journal. Les envois par passage montent tout seuls avec la limite du jour. Les cartes des boîtes communes affichent le total de la boîte.
- **2026-12-09** : boîte commune partagée équitablement : chaque candidate a au plus sa part du total du jour (10 pour 3 → 4 chacune), sinon Jonas et Lea prenaient tout et Mia n'envoyait rien. Les mails HTML (« f&uuml;r », « &nbsp; ») sont décodés avant le classement, et « bitten Sie um Geduld » / « sobald wir Neuigkeiten » comptent comme accusés de réception (essai à blanc sur 131 réponses : 4 changements, tous justes).
- **2026-12-10** : `CLAUDE.md` ajouté (index technique versionné). Les notes privées (serveur, candidats, portails, décisions) sont dans le dossier mémoire de Claude pour ce projet, hors git. Une discussion par sujet pour économiser les tokens.
- **2026-12-10** : `CLAUDE.md` demande maintenant de noter chaque décision dans les notes mémoire, et de corriger l'ancienne quand une nouvelle la remplace (pas de lignes contradictoires). Les récaps des anciennes sessions sont fusionnés dans ces notes, plus une note « pièges ».
- **2026-12-10** : « la Stelle mit einer anderen Person / einem anderen Bewerber zu besetzen » (FIMAG) compte maintenant comme un refus (essai à blanc sur 136 réponses : 1 changement, juste).
- **2026-12-10** : « Zu unserem Bedauern » et « keine Einsatzmöglichkeit » (Uniklinik Heidelberg) comptent maintenant comme un refus (essai à blanc sur 136 réponses : 1 changement, juste).
- **2026-12-10** : un profil peut avoir `extra_occupations` (liste de {search, match}) : des métiers en plus de ceux du domaine, pour ce candidat seulement. Anna y a Pflegefachassistenz, Pflegeassistenz, Altenpflegehilfe et Gesundheits- und Krankenpflegehilfe (son modèle de lettre est adapté). Réglages : âge max d'une offre 180 j (au lieu de 90) et score minimum 40 (au lieu de 50), pour tous les candidats. Chercher l'e-mail sur le site de l'employeur a été testé et écarté (40 employeurs : aucune adresse de candidature, surtout des info@ ou celles de sites d'annonces).
- **2026-12-11** : candidatures sur les portails des employeurs (offres sans e-mail), faites avec Claude dans le navigateur. `portal-queue` liste les offres (une par employeur, les meilleures d'abord, avec un avertissement quand un employeur au nom proche a déjà été contacté). `portal-prepare` écrit la lettre et le dossier à envoyer (PDF complet, lettre seule, chaque document seul). `portal-done` enregistre la candidature : état « portal », à part de « sent » pour ne pas manger la limite d'e-mails par jour. L'employeur compte comme contacté, et ses réponses sont rattachées par l'adresse de contact ou le domaine du portail.
- **2026-12-11** : les phrases facultatives des lettres (logement, candidatures de l'étranger, Praxisanleitung…) ne sont écrites que si l'annonce l'affirme vraiment : pas niée (« leider keine Wohnmöglichkeit »), pas un titre de liste de papiers à fournir (« Bewerber aus dem Ausland: – Aufenthaltstitel »), pas une exigence de titre de séjour. Essai à blanc sur ~800 lettres envoyées : 6 phrases fausses repérées, dont « KEINE Anfragen aus dem AUSLAND! ». « Azubiwohnbereich » (une unité de soins) ne compte plus comme logement (score et 5 modèles sur le serveur). Le titre de séjour exigé comme pièce à fournir (« – Aufenthaltstitel für Deutschland », « Arbeits- und Aufenthaltserlaubnis ») coûte 60 points. `portal-queue` relit les meilleures offres et les rescore avec les règles du jour avant de les montrer (une offre retirée passe « unavailable », une qui montre maintenant un e-mail est laissée au bot).
- **2026-12-11** : préparation de la prochaine séance portail. `portal-queue` écarte toute offre qui a une pénalité de -45 ou pire (titre de séjour exigé, pas d'aide au visa), même si des bonus la remontent. La phrase « candidatures de l'étranger » n'est plus écrite quand l'annonce parle des étrangers dans une condition (« Nachweis eines gleichwertigen Schulabschlusses … (für ausländische Bewerber) ») : essai à blanc sur 780 lettres, seule celle de Nordhausen change. Nouvelle commande `portal-email` : quand le CAPTCHA de la Jobbörse montre l'e-mail de l'employeur, elle met l'adresse et la formule d'appel (« Sehr geehrter Herr Köhn, ») dans la candidature, montre la lettre, et l'envoie avec `--send` par le chemin habituel du bot. `deploy.ps1` déploie main tel qu'il est sur GitHub, sans `git pull` avant, refuse s'il reste des commits non poussés, et met ensuite le dossier local à jour.
- **2026-12-14** : tri des réponses. Un mail dont l'encodage n'est déclaré que dans le HTML (« <meta charset=utf-8> », cas de la Lebenshilfe Bad Dürkheim) est lu en UTF-8 : avant, les « ü » devenaient illisibles et « Leider müssen » n'était plus reconnu comme refus. « Anderweitige Anhänge können nicht berücksichtigt werden » (une phrase sur les pièces jointes) ne compte plus comme refus (Aatalklinik). Essai à blanc sur les 173 réponses du serveur : seule l'Aatalklinik change.
- **2026-12-15** : tri des offres. « Bitte keine Bewerbungen aus dem Ausland », « fester Wohnsitz in Deutschland » et « Nicht-EU-Staaten: Aufenthaltserlaubnis mit Arbeitserlaubnis » coûtent 60 points (l'offre sort de `portal-queue` et passe sous le score minimum). « Vorpraktikum » et « gültiger Führerschein » coûtent 10 points. La phrase « candidatures de l'étranger » n'est plus écrite quand l'annonce dit « bei/für Bewerber(n) aus dem Ausland: … » (une liste de conditions). Essai à blanc sur les 1 029 annonces des lettres du serveur : 4 offres exclues (DRK Limbach, 2 Aragon, un « KEINE Anfragen aus dem AUSLAND »), 7 phrases « étranger » fausses en moins, 14 Vorpraktikum. Premier lot portail du 15.12 : les 5 meilleures offres de Anna avaient toutes un défaut.
- **2026-12-15** : modèles de lettre sur le serveur (Anna, Mia, Jonas, Lea ; copies `.bak-20261215`) : la règle « Psychiatr|Psychosomat » ne regarde plus que le titre et l'employeur (`scope: title`). Toute formation généraliste a un passage obligatoire en psychiatrie, donc presque chaque annonce citait le mot (Mobile Hilfe Kuchen : 120 h). Essai à blanc sur les 29 lettres qui avaient ce paragraphe : il reste pour la Psychiatrische Klinik et Rodewisch ; les autres prennent le paragraphe « personnes âgées » ou « clinique ».
- **2026-12-15** : tri des offres, suite. Coûtent aussi 60 points : « aktueller Aufenthaltstitel », « Aufenthalts- und Arbeitserlaubnis », « Aufenthaltsgenehmigung beizulegen » et « die Bewerbung erst einzureichen, wenn » (Anerkennung exigée avant de postuler). Trouvé en relisant les 6 offres suivantes de Anna : seule la Klinik Eichstätt (Altmühltal) était propre. Essai à blanc sur les 1 029 annonces des lettres : 1 changement, juste (« gültige Aufenthalts- und Arbeitserlaubnis »).
- **2026-12-15** : la phrase « candidatures de l'étranger » n'est pas écrite non plus pour « Wenn Du aus dem Ausland kommst, benötigen wir zusätzlich: » ou « Bei Auszubildenden aus dem Ausland sind B1-Kenntnisse erwünscht » (une condition, pas un accueil). Essai à blanc sur les 1 033 annonces des lettres : 3 changements, tous justes (Uniklinikum Dresden, Caritas Kinzigtal, une 3e « Wenn Du Dich aus dem Ausland bewerben möchtest, benötigst Du… »).
- **2026-12-15** : une adresse e-mail collée au mot suivant dans une annonce (« info@pflegedienst-hassel.deExterner », Pflegedienst Hassel) n'emporte plus ce mot : l'extension s'arrête avant la majuscule. La candidature de Anna du 08.12 était partie vers « …deexterner » (domaine introuvable).
- **2026-12-15** : avant chaque envoi (offres et lettres prioritaires), le bot vérifie que le domaine de l'adresse reçoit du courrier (enregistrement MX, sinon A/AAAA). S'il n'en reçoit clairement pas, la candidature est sautée (prioritaire : en erreur « le domaine de l'adresse ne reçoit pas de courrier ») ; si le DNS ne répond pas, l'envoi part quand même. Nouvelle dépendance `dnspython`. Vérifié : pflegedienst-hassel.de oui, …deexterner non. On déploie désormais une fois par tâche terminée, pas après chaque commit.
- **2026-12-15** : boîte commune : une réponse n'est plus rattachée au mauvais candidat quand deux candidats ont écrit au même employeur (Asklepios, 14.12 : la réponse de Lübben à Lea était aussi enregistrée chez Jonas, qui avait écrit à Stadtroda). Une réponse dont les en-têtes désignent le mail d'un autre candidat de la même boîte est ignorée ; le rattachement par simple domaine ne vaut que si la réponse nomme le candidat. Essai à blanc sur les 178 réponses du serveur : aucune réponse de la boîte commune n'était rattachée par le domaine seul (le cas Asklepios avait été corrigé à la main), donc aucun changement.
- **2026-12-16** : « nous ne pouvons pas vous proposer de place correspondante » (« keinen entsprechenden Platz anbieten », Caritas St. Anna Haus pour Lea) est classé comme refus. Essai à blanc sur les 198 réponses du serveur : seule celle-ci change (autre → refus).
- **2026-12-16** : l'heure de réception d'une réponse est convertie en heure locale (Berlin), comme l'heure d'envoi. Avant, on gardait l'heure du fuseau de l'expéditeur : les mails non distribués de Google (-0800) semblaient arriver 9 h avant l'envoi, les réponses Outlook (+0000) une heure trop tôt. Les réponses déjà enregistrées ne sont pas corrigées.
- **2026-12-16** : deux nouvelles rubriques (domaines) : « Froid et climatisation » (`cooling` : Mechatroniker/in – Kältetechnik, Anlagenmechaniker/in SHK) et « Cuisine » (`cooking` : Koch/Köchin, Fachkraft – Küche), avec leurs mots-clés de score. Le formulaire candidat affiche les rubriques en français. Boîte commune : la part de chaque candidat se calcule entre ceux qui envoient vraiment (envoi automatique actif) ; Clara (envoi automatique coupé) ne prend plus de part.
- **2026-12-18** : sur téléphone, l'onglet Réponses d'un candidat n'est plus écrasé dans une colonne étroite à gauche : le tableau empilé gardait ses largeurs de colonnes fixes (120 px). Les tableaux empilés ignorent maintenant ces largeurs et prennent toute la largeur de l'écran.
- **2026-12-18** : le bot lit aussi le dossier spam (« [Gmail]/Spam », « Bulk » chez Yahoo) en plus de la boîte de réception ; dans le spam, il ne garde que les mails rattachés à une candidature (le 17.12, un rebond pour Jonas n'était que dans le spam).
- **2026-12-21** : dans un mail en HTML, le bloc `<style>` (et `<head>`, `<script>`, les commentaires) est retiré avant de lire le texte. Les mails rexx (Alexianer, Bethesda, MUL Cottbus) commençaient par du CSS qui remplissait l'extrait de 700 caractères : le « Leider… » n'était pas lu et le refus était classé « autre ». Essai à blanc sur les 246 réponses du serveur : 4 changent, toutes autre → refus. Les réponses déjà enregistrées ne sont pas corrigées.
- **2026-12-21** : préparation du déploiement par GitHub Actions (étape 3 sur 7). Nouveau compte serveur `deploy`, installé une fois à la main par `deploy/setup-deploy-user.sh` : il ne peut lancer qu'un script root figé sur le serveur, `/usr/local/sbin/ausbildung-deploy` (`deploy`, `rollback`, `status`). Ce script reçoit l'archive, refuse les liens et les chemins hors du dossier, installe les paquets en wheels seulement et jamais en root, remplace le code, et revient tout seul à l'ancienne version si l'app ne répond pas. Il ne touche ni Caddy ni systemd. `install.sh` installe aussi les paquets en tant que `deploy` une fois ce compte créé. Rien n'est encore installé sur le serveur.
- **2026-12-21** : intégration continue (étape 5 sur 7) : GitHub Actions lance les tests (Python 3.10, comme le serveur) à chaque push et à chaque PR (`.github/workflows/ci.yml`). Le résultat s'affiche en vert ou en rouge sur chaque commit.
- **2026-12-21** : déploiement automatique (étape 6 sur 7). Un push ou un merge sur `main` lance les tests puis, s'ils passent, déploie sur le serveur par le compte `deploy` (`.github/workflows/deploy.yml`). Un push sur une autre branche lance seulement les tests. Si un envoi automatique est en cours, le déploiement attend qu'il finisse (jusqu'à une heure). Le résumé du run liste les commits déployés et les nouvelles lignes de ce fichier. Bouton « Run workflow » dans l'onglet Actions : redéployer, revenir en arrière (`rollback`) ou voir l'état (`status`).
- **2026-12-21** : deux guides à la racine du dépôt. `CONTRIBUTING.md` explique comment installer le projet, le lancer en local sans rien envoyer et envoyer un changement (une branche, une ligne dans ce fichier, un merge sur `main` qui déploie). `GITHUB-ACTIONS.md` explique les tests et le déploiement automatiques, et comment les changer : couper le déploiement, ajouter une approbation, changer la clé, revenir en arrière.
- **2026-12-21** : le projet est sous licence AGPL-3.0 (fichier `LICENSE`, texte officiel, mention dans le README) : chacun peut réutiliser et modifier le code, mais une version modifiée proposée comme service en ligne doit publier son code. Dans `.env.example`, les noms de deux candidates sont remplacés par des noms d'exemple (`MUSTERMANN_MAX`, `MUSTER_ANNA`).
- **2026-12-21** : le dépôt est public, donc plus aucun vrai nom de candidat dedans : README, tests, guides, commentaires et ce fichier utilisent des noms d'exemple (Anna Muster, Max Mustermann, Lea Becker, Jonas Schmidt, Mia, Clara). Les guides `CONTRIBUTING.md` et `GITHUB-ACTIONS.md` sont passés en anglais. `CLAUDE.md` ajoute deux règles : pas de données personnelles dans le dépôt, et tous les fichiers en anglais (sauf l'interface et ce fichier).
