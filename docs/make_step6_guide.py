import sys

from guide_kit import *

p("Une liste prioritaire relue par un humain", TITLE)
p("Étape 6 du projet : des employeurs choisis à la main passent en premier, avec des lettres plus soignées.<br/>Journal pédagogique : ce qui a été fait, comment, et pourquoi.", SUB)

box("Le pitch en 30 secondes", "Un ami nous a donné une liste d'établissements où des candidats de notre profil ont déjà été pris. Ces adresses valent plus que des annonces prises au hasard. J'ai ajouté une <b>liste prioritaire</b> par candidat : chaque employeur reçoit une <b>lettre de candidature spontanée</b> générée à partir du modèle, avec une phrase écrite pour lui. La lettre reste un <b>brouillon</b> jusqu'à ce qu'un humain la relise et l'approuve. Le bot envoie d'abord les lettres approuvées, puis complète avec les offres normales, sans dépasser 10 envois par jour. J'en ai profité pour rendre tous les envois plus naturels : un mail court avec la lettre en PDF, et des heures d'envoi qui varient.")

h1("1. Le problème")
bullets([
    "Le bot ne savait postuler qu'à des annonces de la Jobbörse. Or ces établissements n'ont pas toujours d'annonce publiée.",
    "Pour des cibles aussi précieuses, une lettre ratée serait du gâchis. Il fallait qu'un humain puisse relire avant l'envoi.",
    "Les mails envoyés contenaient la lettre entière collée dans le corps. C'est un signe d'envoi automatique. Une personne écrit un mail court et joint son dossier.",
])

h1("2. Les choix, un par un")

step("2.1", "Brouillon, puis approbation, puis envoi",
     "Ne rien envoyer à une cible prioritaire sans qu'un humain ait lu la lettre.",
     """
draft     --(relue, « Save and approve »)--> approved
approved  --(passage du bot)-------------> sending --> sent
approved  --(lettre modifiée)------------> draft      # il faut ré-approuver
sending   --(panne pendant l'envoi)------> reste sending : jamais renvoyé automatiquement
pas d'adresse mail -------------------> manual (portail en ligne, PDF à téléverser)
""",
     ["<b>Une machine à états</b> : chaque employeur a un état précis, et seules certaines transitions sont permises. La route web refuse par exemple de passer un brouillon directement à « envoyé ».",
      "<b>Toute modification annule l'approbation</b> : on approuve un texte précis, pas un employeur. Si le texte change, l'accord ne vaut plus.",
      "<b>L'état « sending »</b> : il est noté juste avant l'envoi. Si le serveur tombe au mauvais moment, on ne sait pas si le mail est parti. Plutôt que de risquer un doublon, le bot ne renvoie pas : l'app demande à l'humain de vérifier le dossier « Envoyés »."],
     interview="« Pour les candidatures importantes, j'ai mis un humain dans la boucle : la machine prépare, l'humain approuve un texte précis, et toute modification annule l'approbation. En cas de panne pendant l'envoi, je préfère bloquer et demander une vérification plutôt que risquer d'envoyer deux fois. »")

step("2.2", "La priorité dans le quota du jour",
     "Envoyer les prioritaires en premier, sans casser la limite de 10 par jour ni le reste du bot.",
     """
à chaque passage, pour chaque candidat :
    reste = min(10 - envoyés aujourd'hui, 4 par passage)
    envoyer les approuvés, dans l'ordre de la liste, jusqu'à « reste »
    compléter avec les offres normales (comme avant)
    les adresses de la liste sont « réservées » : le bot ne les prend pas via une annonce
""",
     ["Si rien n'est approuvé, le code passe directement aux offres normales : <b>le comportement d'avant est inchangé</b>. C'est important pour déployer sans risque.",
      "Un envoi prioritaire est enregistré dans le même historique que les autres. Le compteur du jour, la détection des réponses et le transfert vers l'adresse de suivi fonctionnent donc sans code en plus.",
      "Les doublons sont signalés à l'ajout : même adresse mail, même employeur, ou déjà dans la liste d'un autre candidat."])

step("2.3", "Une lettre spontanée à partir du même modèle",
     "Écrire une vraie candidature spontanée sans dupliquer tout le système de lettres.",
     """
modèle YAML du candidat
  subject, paragraphs        <- lettres pour une annonce (inchangé)
  email                      <- texte court du mail (nouveau, optionnel)
  spontaneous:               <- variante sans annonce (nouveau, optionnel)
    subject, email, paragraphs   avec {employer} et {personal}
""",
     ["La variante « spontaneous » remplace seulement les clés qu'elle redéfinit (fusion de dictionnaires). Le reste du modèle est réutilisé.",
      "<b>{personal}</b> est une phrase écrite pour cet employeur, à partir de ce qu'on sait de lui (groupes de vie pour personnes atteintes de démence, maison de retraite et hôpital chez le même employeur…). Un paragraphe vide disparaît, donc la phrase est facultative.",
      "Les sections nouvelles sont <b>optionnelles</b> : un modèle ancien continue de marcher, et un modèle sans « spontaneous » donne un message clair au lieu d'une lettre bancale.",
      "Avant d'installer les nouveaux modèles en production, je les ai testés sur les 12 dernières offres réelles de chaque candidate : aucune erreur, sinon l'installation était refusée."])

step("2.4", "Des envois qui ressemblent à une personne",
     "Réduire les signes d'un envoi automatique.",
     """
avant : mail = lettre entière + signature, PDF en pièce jointe, toujours à 08:30:12
après : mail = 3 phrases + signature, la lettre est la 1re page du PDF
        passages décalés au hasard de 0 à 20 minutes (systemd RandomizedDelaySec)
""",
     ["C'est la pratique recommandée en Allemagne : un court message d'accompagnement, et tout le dossier dans un seul PDF.",
      "Les pauses aléatoires entre deux envois existaient déjà. Il restait l'heure de départ, identique à la seconde près chaque jour."])

step("2.5", "L'app : un bloc et une page de relecture",
     "Rendre la relecture rapide pour quelqu'un qui n'est pas développeur.",
     """
page du candidat : « Priority list »  -> ordre (↑ ↓), état, lien « review »
page de relecture : lettre + texte du mail modifiables, PDF complet à ouvrir,
                    « Save the draft », « Save and approve », « Remove »
""",
     ["Mêmes protections que le reste de l'app : un membre ne voit que ses candidats (404 sinon), chaque formulaire porte un jeton CSRF, chaque action est notée dans le journal d'audit.",
      "Le PDF est généré à la demande, exactement comme il sera envoyé. On relit donc le vrai document, pas une approximation."])

h1("3. Comment j'ai vérifié")
bullets([
    "<b>262 tests automatiques</b>, dont 15 nouveaux : lettre spontanée et mail court, brouillon et approbation, ré-approbation après modification, ordre d'envoi (prioritaires puis offres normales), limite du jour, adresse refusée, panne réseau, mode à blanc, doublons, droits et CSRF dans l'app.",
    "<b>Sur une copie des vraies données</b> : import des 11 employeurs, contrôle des 11 lettres, lecture du PDF, essai à blanc du bot (2 prioritaires d'abord, puis 2 offres normales, aucun envoi), parcours dans le navigateur.",
    "<b>Sur le serveur</b> : modèles testés sur les vraies offres avant installation, liste importée en brouillons, aucun envoi tant que rien n'est approuvé.",
])

h1("4. Ce que j'ai appris")
box("Vérifier une source avant de s'en servir", "Pour écrire une phrase propre à chaque employeur, j'ai cherché des informations sur chacun. Les annuaires en ligne se contredisaient parfois. Je n'ai gardé que des faits confirmés par plusieurs sources ou par l'employeur lui-même. Et c'est pour ça que l'humain relit : une phrase fausse dans une lettre coûte plus cher qu'une phrase générale.", "#FFF7E6")
box("Un détail de déploiement", "Les fichiers créés par une commande lancée à la main sur le serveur étaient lisibles par le groupe, alors que ceux créés par les services sont privés (umask 027). Le dossier parent restait fermé, donc rien n'était exposé, mais j'ai aligné la commande sur les services. Leçon : vérifier les droits des fichiers créés par chaque chemin d'exécution, pas seulement par le chemin principal.", "#FFF7E6")

h1("5. Questions d'entretien probables")
for question, answer in [
    ("Pourquoi ne pas envoyer automatiquement comme pour les annonces ?", "Le coût d'une erreur n'est pas le même. Une annonce parmi des milliers peut être ratée ; une cible recommandée, non. L'automatisation prépare 95 % du travail, l'humain valide le reste en une minute par lettre."),
    ("Comment évites-tu d'envoyer deux fois la même candidature ?", "Avec un état « sending » noté avant l'envoi, une réservation des adresses de la liste pour que le bot ne les reprenne pas via une annonce, et une vérification des doublons à l'ajout."),
    ("Comment as-tu ajouté la fonctionnalité sans risque pour la production ?", "Tout est optionnel : sans lettre approuvée, le chemin d'exécution est exactement celui d'avant. Les nouveaux modèles ont été testés sur les vraies offres avant d'être installés, avec une copie de l'ancienne version."),
]:
    story.append(KeepTogether([Paragraph(f"<b>{question}</b>", BODY), Paragraph(answer, BODY), Spacer(1, 2)]))

build(sys.argv[1], "Une liste prioritaire relue par un humain", "ausbildung-bot - Étape 6 : liste prioritaire")
