import sys

from guide_kit import *

p("Gérer les candidats depuis l'app", TITLE)
p("Étape 4 du projet : formulaires, mots de passe chiffrés, documents et modèles de lettre.<br/>Journal pédagogique : ce qui a été fait, comment, et pourquoi.", SUB)

box("Le pitch en 30 secondes", "J'ai rendu l'application autonome pour l'équipe : chaque membre crée et gère ses candidats depuis le navigateur, sans toucher aux fichiers du serveur. Les mots de passe des boîtes mail sont <b>chiffrés en base</b> avec une clé rangée hors du dossier de données, les documents téléversés sont <b>vérifiés et renommés</b> selon une convention stricte, et le modèle de lettre s'édite avec un <b>aperçu identique au caractère près</b> à ce que le bot envoie. J'ai validé ce dernier point en comparant l'aperçu aux 52 lettres réellement envoyées : ça m'a fait trouver et corriger un écart sur la date de début.")

h1("1. Le besoin")
bullets([
    "Avant : ajouter un candidat demandait de créer un fichier YAML, de copier des PDF avec le bon nom, d'écrire un modèle de lettre à la main et de mettre un mot de passe en clair dans un fichier .env sur le serveur. Seul moi pouvais le faire.",
    "Après : un membre de l'équipe fait tout depuis l'app, et ne voit que ses candidats.",
    "Contrainte : le bot tourne en production pendant ce temps. Rien ne doit casser ses envois.",
])

h1("2. Découper pour livrer sans risque")
table(header_row([
    ["Sous-étape", "Contenu", "Pourquoi à part"],
    ["4a", "Créer, modifier, activer/couper, supprimer un candidat", "La base de tout le reste"],
    ["4b", "Mot de passe de la boîte mail chiffré, test de connexion, adresse de transfert", "Touche aux secrets : à relire seul"],
    ["4c", "Documents : téléversement, ordre, remplacement, suppression", "Touche aux fichiers envoyés aux employeurs"],
    ["4d", "Modèle de lettre avec aperçu", "Touche au contenu des lettres"],
]), [2.4, 8.2, 5.8])
p("Chaque sous-étape a ses tests et son commit. En entretien : « je découpe pour que chaque morceau soit relisible, testable et réversible seul ».")

h1("3. Les choix, un par un")

step("3.1", "Garder les profils en YAML, mais écrire de façon atomique",
     "Modifier un profil depuis l'app sans jamais laisser le bot lire un fichier à moitié écrit.",
     """
handle, temporary = tempfile.mkstemp(dir=path.parent)   # même dossier, même disque
write(temporary, nouveau_contenu)
os.replace(temporary, path)                            # remplacement atomique
""",
     ["Le bot et l'app web sont deux processus qui lisent les mêmes fichiers. Si l'app écrit directement dans le fichier, le bot peut le lire au milieu de l'écriture.",
      "<b>os.replace</b> est atomique sur un même disque : un lecteur voit soit l'ancien fichier entier, soit le nouveau, jamais un mélange.",
      "Le formulaire ne modifie que ses champs. Le reste du profil (la partie cv, longue et structurée) est conservé tel quel : un test le vérifie.",
      "Pourquoi pas tout en base ? Les profils contiennent des structures riches (CV) déjà utilisées par la génération des PDF. Les garder en YAML évitait une migration risquée, sans rien perdre."],
     interview="« Deux processus partagent des fichiers : j'écris dans un fichier temporaire du même dossier puis je le renomme. Le renommage est atomique, donc aucun lecteur ne voit un fichier incomplet. »")

step("3.2", "Qui peut faire quoi",
     "Chacun gère ses candidats, l'admin voit tout, et rien ne se fait sans trace.",
     """
création   : tout membre actif   -> owner = created_by = lui
modifier   : can_access(user, candidat)   (vérifié côté serveur, à chaque requête)
supprimer  : admin seulement, en retapant l'identifiant du candidat
tout       : jeton CSRF + écriture dans le journal d'audit
""",
     ["Un membre qui demande le candidat d'un autre reçoit <b>404</b>, pas 403 : on ne révèle même pas que le candidat existe.",
      "La suppression efface le profil, les documents, les lettres, le mot de passe et l'historique (droit à l'effacement). Elle est irréversible, d'où la confirmation par saisie de l'identifiant.",
      "Le journal d'audit enregistre <b>les noms des champs modifiés</b>, pas leurs valeurs : on garde la trace sans recopier des données personnelles."])

step("3.3", "Refuser d'activer un candidat incomplet",
     "Empêcher qu'un candidat à moitié configuré déclenche des erreurs et des alertes à chaque passage.",
     """
prêt = adresse + fournisseur de la boîte mail
     + mot de passe d'application
     + au moins un document numéroté
     + un modèle de lettre
     + statut actif
""",
     "Un nouveau candidat démarre toujours avec les envois coupés. Le bouton « Turn on » est refusé tant qu'une case de la liste est rouge, et la page dit exactement ce qui manque. C'est le principe de « rendre impossibles les états invalides » plutôt que de les gérer après coup.")

step("3.4", "Chiffrer les mots de passe des boîtes mail",
     "Stocker le mot de passe d'application de chaque candidat sans qu'une copie de la base suffise à le lire.",
     """
from cryptography.fernet import Fernet
token = Fernet(cle).encrypt(mot_de_passe.encode())     # stocké en base
mot_de_passe = Fernet(cle).decrypt(token).decode()     # au moment d'envoyer

clé : /etc/ausbildung-bot/master.key   (root:ausbildung, droits 640)
données et sauvegardes : /srv/ausbildung-bot   -> ne contiennent que des tokens
""",
     ["<b>Fernet</b> = chiffrement authentifié (AES + HMAC) : un token modifié est détecté, pas déchiffré en n'importe quoi. C'est une recette éprouvée, je n'ai rien inventé en cryptographie.",
      "<b>La clé est ailleurs que les données</b> : les sauvegardes quotidiennes de la base ne contiennent aucun mot de passe lisible.",
      "<b>Champ en écriture seule</b> : l'app permet de remplacer le mot de passe, jamais de le relire. La page affiche seulement « défini le … par … ».",
      "<b>Pas de clé créée en silence</b> : si des mots de passe existent et que la clé manque, l'app s'arrête avec un message clair au lieu de générer une nouvelle clé qui rendrait tout illisible.",
      "Limite assumée : la clé et la base sont sur le même serveur. Ça protège contre une fuite de la base ou des sauvegardes, pas contre une prise de contrôle complète du serveur. Mais ce sont des mots de passe d'application, révocables en un clic sans toucher au compte."],
     interview="« J'ai chiffré les secrets avec Fernet, la clé hors du dossier de données pour que les sauvegardes ne contiennent que des tokens, et j'ai fait du champ un champ en écriture seule. Je connais la limite : ça ne protège pas d'une compromission totale du serveur, mais les secrets sont révocables. »")

step("3.5", "Tester la connexion, sans se faire bloquer",
     "Permettre de vérifier un mot de passe tout de suite, sans risquer un blocage du compte par Gmail ou Yahoo.",
     None,
     ["Le bouton fait une vraie connexion SMTP, sans rien envoyer.",
      "Il est limité à 5 essais par candidat toutes les 10 minutes : trop d'échecs de connexion peuvent faire bloquer le compte par le fournisseur.",
      "En cas d'échec, le journal garde le type d'erreur, jamais le mot de passe."])

step("3.6", "Téléverser des documents sans faire confiance au fichier",
     "Accepter les documents de l'équipe tout en respectant la convention que le bot utilise pour les joindre.",
     """
contenu = await upload.read(MAX + 1)          # jamais plus de 10 Mo en mémoire
contenu.startswith(b"%PDF-")                   # on vérifie le contenu, pas l'extension
nom    = f"{numéro:02d}{lettre}_{safe_name(type)}.pdf"   # le nom envoyé est ignoré
         01_Lebenslauf.pdf, 02a_Abiturzeugnis.pdf, 02b_Abiturzeugnis_Uebersetzung.pdf
renommage en deux temps : tous -> .renaming-N.pdf, puis -> noms finaux
""",
     ["<b>Le nom du fichier envoyé par le navigateur n'est jamais utilisé</b> : c'est la protection de base contre les noms piégés (../../etc/passwd) et les doublons.",
      "<b>Signature du contenu</b> (« magic bytes ») : un exécutable renommé en .pdf est refusé. Même chose pour la photo (JPEG ou PNG).",
      "<b>Renumérotation</b> : déplacer ou supprimer un document renumérote les autres. Le passage par des noms temporaires évite qu'un renommage écrase un fichier qui n'a pas encore bougé (01 -> 02 alors que 02 existe encore).",
      "<b>Consultation</b> : un document n'est servi que s'il figure dans la liste du candidat et si l'utilisateur y a accès. Tout autre nom donne 404, testé avec une tentative de traversée de dossier."],
     interview="« Pour les téléversements : taille bornée à la lecture, type vérifié sur le contenu, nom reconstruit côté serveur, et service des fichiers uniquement depuis une liste blanche. »")

step("3.7", "Un éditeur de modèle qui dit la vérité",
     "Permettre de modifier la lettre type sans risquer d'envoyer une lettre cassée.",
     """
1. analyse YAML + structure (subject, occupations, paragraphs) + motifs valides
2. aperçu sur une vraie annonce déjà téléchargée, avec les mêmes contrôles qu'avant l'envoi
3. enregistrement refusé si le modèle plante sur les dernières annonces
4. l'ancienne version est gardée en .bak
""",
     ["L'aperçu appelle <b>exactement la même fonction</b> que le bot (build_letter), puis les mêmes vérifications (objet, formule, nom complet, longueur, pas de placeholder).",
      "L'aperçu n'envoie rien et n'enregistre rien.",
      "La lettre affichée passe par l'échappement automatique de Jinja : un texte d'annonce contenant du HTML ne peut pas s'exécuter dans le navigateur (XSS)."])

h1("4. Comment j'ai vérifié")
bullets([
    "<b>206 tests automatiques</b>, dont 19 nouveaux : droits, CSRF, chiffrement, clé manquante, suppression complète, renumérotation des documents, fichiers piégés, éditeur de modèle.",
    "<b>Sur une copie des vraies données</b>, dans le navigateur : les pages des deux candidates, leurs 5 et 3 documents, l'aperçu de lettre.",
    "<b>Aperçu contre réalité</b> : j'ai régénéré, avec l'aperçu, toutes les lettres envoyées depuis le dernier changement de modèle et je les ai comparées au texte réellement envoyé. Premier résultat : 50 identiques sur 52. Les 2 écarts venaient de la date de début : le bot la prend dans l'historique (donnée la plus récente de l'annonce), l'aperçu la prenait dans un fichier qui pouvait être plus ancien. Après correction : <b>52 sur 52 identiques au caractère près</b>.",
])
box("Ce que ça m'a appris", "Un aperçu qui « ressemble » ne suffit pas : je l'ai confronté aux données réelles, et c'est cette comparaison qui a révélé que deux sources de vérité existaient pour la même information.", "#FFF7E6")

h1("5. Les pièges rencontrés")
table(header_row([
    ["Symptôme", "Cause", "Correction"],
    ["Le test d'import des mots de passe ne trouvait pas le .env", "def load_env(path=ENV_FILE) : en Python, la valeur par défaut est calculée une seule fois, au chargement du module. Changer ENV_FILE ensuite n'avait aucun effet", "path=None, puis path = path or ENV_FILE au moment de l'appel"],
    ["/candidates/new aurait affiché « candidat introuvable »", "La route /candidates/{id} attrape aussi « new » si elle est déclarée avant", "Les routes spécifiques sont enregistrées avant les routes génériques"],
    ["Aperçu différent de la lettre envoyée (2 cas)", "Deux sources pour la date de début", "L'aperçu lit la même source que le bot"],
]), [4.6, 6.4, 5.4])

h1("6. Mise en production")
bullets([
    "Le script de déploiement crée la clé maître une seule fois (/etc/ausbildung-bot/master.key), installe une commande <b>ausbildung-bot</b> qui lance le bot sous son compte avec la bonne configuration, et <b>refuse de déployer pendant un passage d'envoi</b>.",
    "Ensuite : import des mots de passe du .env dans la base chiffrée (ausbildung-bot import-mail-passwords), puis un petit script qui compare la version déchiffrée à celle du .env et n'affiche que « identical » ou « DIFFERENT », jamais les valeurs. Les deux étaient identiques et la base ne contenait que du texte chiffré.",
    "Seulement après : suppression des lignes MAIL_PASSWORD_ du .env, puis nouveau check-mail. Les deux boîtes fonctionnent avec la base chiffrée seule : <b>plus aucun mot de passe en clair sur le serveur</b>.",
    "Ordre volontaire : ajouter la nouvelle source, prouver qu'elle est équivalente, et seulement ensuite retirer l'ancienne. À aucun moment le bot n'a été sans mot de passe valide.",
])

h1("7. Questions d'entretien probables")
for question, answer in [
    ("Pourquoi chiffrer si le serveur est à toi ?", "Pour limiter les dégâts d'une fuite partielle : une sauvegarde copiée, une base exportée par erreur. Sans la clé, rangée ailleurs, les tokens sont inutilisables."),
    ("Comment évites-tu qu'un utilisateur voie les candidats des autres ?", "Une seule fonction de contrôle, appelée côté serveur à chaque requête qui touche un candidat, y compris pour télécharger un document. Les tests vérifient qu'un autre membre reçoit 404 sur chaque route."),
    ("Que se passe-t-il si quelqu'un envoie un fichier malveillant ?", "Taille bornée, contenu vérifié par sa signature, nom reconstruit côté serveur, et le fichier n'est servi qu'avec nosniff, depuis une liste blanche."),
    ("Pourquoi ne pas tout mettre en base de données ?", "Les profils et les PDF existaient déjà en fichiers, utilisés par le reste du bot. La base garde l'état qui change souvent et qui doit être partagé (statuts, comptes, secrets). Les fichiers gardent les documents. Écriture atomique pour la cohérence."),
    ("Comment sais-tu que l'aperçu est fiable ?", "Parce que je l'ai comparé aux lettres réellement envoyées : 52 sur 52 identiques après correction d'un écart que cette comparaison m'a fait découvrir."),
]:
    story.append(KeepTogether([Paragraph(f"<b>{question}</b>", BODY), Paragraph(answer, BODY), Spacer(1, 2)]))

build(sys.argv[1], "Gérer les candidats depuis l'app", "ausbildung-bot - Étape 4 : gestion des candidats")
