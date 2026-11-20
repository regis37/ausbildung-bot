import sys

from guide_kit import *

p("Un nouveau design, en trois langues", TITLE)
p("Étape 7 du projet : maquettes avec Claude Design, puis une interface claire, en français, anglais et allemand.<br/>Journal pédagogique : ce qui a été fait, comment, et pourquoi.", SUB)

box("Le pitch en 30 secondes", "L'app marchait, mais elle ressemblait à un outil technique : une longue page par candidate, des chiffres bruts, le journal du bot affiché tel quel, tout en anglais. J'ai d'abord dessiné quatre écrans dans <b>Claude Design</b> (tableau de bord, page candidate, relecture d'un brouillon, version téléphone), avec les vraies données, et je les ai fait valider. Ensuite je les ai codés <b>sans changer de technologie</b> : les mêmes pages générées par le serveur, un seul fichier de style partagé. L'app est passée au <b>français</b>, puis à <b>trois langues</b> avec un bouton FR · EN · DE.")

h1("1. Le problème")
bullets([
    "On ne voyait pas d'un coup d'œil ce qu'il fallait faire : relire des brouillons, postuler sur un portail, répondre à un employeur.",
    "La page d'une candidate mélangeait tout sur une seule longue page : documents, réponses, candidatures, journal.",
    "L'équipe est francophone, et de futurs membres pourraient être germanophones : une interface en anglais n'allait à personne.",
])

h1("2. Les choix, un par un")

step("2.1", "Dessiner avant de coder",
     "Se mettre d'accord sur l'interface avant d'écrire une ligne de code.",
     """
canevas Claude Design : 4 écrans côte à côte
  tableau de bord · page candidate · relecture · téléphone
avec les vrais chiffres du serveur (84 envoyées, 6 réponses, 4 refus…)
validé -> codé
""",
     ["Changer une maquette prend une minute ; changer du code testé prend une heure. On valide donc l'apparence d'abord.",
      "<b>De vraies données, pas de faux texte</b> : avec les vrais chiffres, on voit tout de suite si une carte est trop chargée ou si un libellé est trop long.",
      "La version téléphone était dans les maquettes dès le départ, parce que l'app est surtout consultée sur mobile."],
     interview="« Je fais valider des maquettes avec de vraies données avant de coder. C'est moins cher de corriger un dessin que du code, et les vraies données révèlent les problèmes de place tout de suite. »")

step("2.2", "Un petit design system dans une seule feuille de style",
     "Que toutes les pages se ressemblent, sans répéter les couleurs et les tailles partout.",
     """
:root {
  --primary: #155E75;  --ground: #F4F6F8;  --ink: #142030; ...
}
.btn / .btn-primary / .pill-review / .pill-bad / .card / .tabs / .stats ...
""",
     ["Les couleurs sont des <b>variables CSS</b> : les changer à un endroit les change partout.",
      "Chaque étiquette d'état porte <b>un mot</b> (« à relire », « refus ») et pas seulement une couleur : les daltoniens et les lecteurs d'écran comprennent aussi.",
      "Contrastes vérifiés (au moins 4,5:1), boutons d'au moins 44 px de haut pour le doigt, champs reliés à leur étiquette.",
      "<b>Pas de police chargée chez Google</b> : cela enverrait l'adresse IP de chaque visiteur à Google, un problème connu avec le RGPD en Allemagne. Les polices du système suffisent."])

step("2.3", "Le tableau de bord répond à « qu'est-ce que je dois faire ? »",
     "Transformer des données brutes en actions.",
     """
À faire = calculé à chaque affichage :
  brouillons prioritaires à relire
  candidatures à faire sur un portail
  réponses « à lire » sans issue choisie
  candidates bloquées (boîte mail, mot de passe, documents manquants)
Activité = le journal du bot, relu par des expressions régulières
           et filtré sur les candidates que le membre a le droit de voir
""",
     ["Le journal brut reste disponible pour l'admin, replié.",
      "<b>Attention aux droits</b> : l'activité est filtrée par candidate. Un membre ne voit pas les envois des candidates des autres, même dans le résumé."])

step("2.4", "Des onglets plutôt qu'une longue page",
     "Retrouver vite une information sur une candidate.",
     """
/candidates/tsafack-tracy?tab=priority | applications | replies | documents
chaque formulaire revient sur son onglet après l'envoi
sur téléphone : chaque ligne de tableau devient une carte
""",
     ["L'onglet est dans l'adresse : on peut garder un lien direct vers « Documents » de Nelie.",
      "Sur un petit écran, les tableaux défilaient sur le côté et cachaient le bouton d'action. Une règle CSS les transforme en cartes empilées."])

step("2.5", "Trois langues sans bibliothèque",
     "Afficher l'app en français, anglais ou allemand, au choix.",
     """
dans les pages :  {{ _("Envoi automatique actif") }}
catalogue :       "Envoi automatique actif": ("Automatic sending on", "Automatischer Versand aktiv")
langue :          cookie « lang » (bouton FR · EN · DE)  sinon  langue du navigateur  sinon  français
""",
     ["Le texte français sert de clé : s'il manque une traduction, l'app affiche le français au lieu d'une erreur.",
      "Les phrases avec des nombres gardent des emplacements : « {n} à relire » devient « {n} to review ». Un test vérifie que chaque traduction garde les mêmes emplacements.",
      "Un test lit toutes les pages et échoue si un texte n'a pas sa version anglaise et allemande : on ne peut plus oublier une traduction.",
      "<b>Sécurité</b> : le bouton de langue renvoie vers la page d'origine, mais seulement vers une page du site. Sinon, quelqu'un pourrait fabriquer un lien qui passe par notre site pour envoyer vers un site piégé (redirection ouverte).",
      "Les lettres restent en allemand quelle que soit la langue de l'interface : elles partent vers des employeurs allemands."],
     interview="« J'ai fait l'internationalisation avec un catalogue simple et une fonction de traduction, sans dépendance. Le texte source sert de repli, un test garantit que rien ne manque, et la redirection du sélecteur est limitée au site pour éviter une redirection ouverte. »")

h1("3. Comment j'ai vérifié")
bullets([
    "<b>279 tests automatiques</b>, dont les nouveaux : bloc « À faire », activité filtrée par droits, traductions complètes, emplacements conservés, choix de la langue, redirection limitée au site.",
    "<b>Dans le navigateur, sur la copie des données</b> : tableau de bord, page candidate, relecture, en largeur ordinateur et téléphone, puis en allemand. Deux défauts trouvés et corrigés : un tableau trop large à côté du panneau, et des étiquettes d'état trop longues.",
    "<b>Sur le serveur, avant de valider</b> : toutes les pages rendues sur les vraies données, dans les trois langues, sans rien modifier.",
])

h1("4. Ce que j'ai appris")
box("Une maquette n'est pas une spécification", "Le passage au code a demandé des choix que la maquette ne montrait pas : que faire quand le nom est très long, quand une candidate n'a encore rien envoyé, quand l'écran fait 375 pixels. Tester avec les vraies données et en taille téléphone les a fait apparaître.", "#FFF7E6")
box("Traduire, c'est aussi des pluriels", "« 1 brouillon », « 3 brouillons » : chaque langue a ses règles. J'ai gardé des formes simples (« Entwürfe : 3 ») plutôt qu'un système de pluriels complet. C'est une limite connue, à revoir si l'app grandit.", "#FFF7E6")

h1("5. Questions d'entretien probables")
for question, answer in [
    ("Pourquoi ne pas être passé à React ?", "Le besoin était visuel, pas technique. Des pages générées par le serveur avec une bonne feuille de style suffisent, chargent vite, ne demandent pas de compilation et gardent les protections déjà en place (CSRF, droits). Changer de technologie aurait ajouté du risque sans bénéfice pour l'utilisateur."),
    ("Comment gérez-vous les traductions manquantes ?", "Le français sert de repli, donc rien ne casse. Et un test automatique échoue dès qu'un texte n'a pas ses traductions."),
    ("Qu'avez-vous fait pour l'accessibilité ?", "Contrastes vérifiés, état écrit en toutes lettres et pas seulement en couleur, vrais boutons et vrais liens, étiquettes reliées aux champs, zones de clic de 44 px, langue de la page déclarée pour les lecteurs d'écran."),
]:
    story.append(KeepTogether([Paragraph(f"<b>{question}</b>", BODY), Paragraph(answer, BODY), Spacer(1, 2)]))

build(sys.argv[1], "Un nouveau design, en trois langues", "ausbildung-bot - Étape 7 : design et langues")
