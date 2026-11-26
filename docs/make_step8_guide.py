import sys

from guide_kit import *

p("Une boîte mail pour plusieurs candidates", TITLE)
p("Étape 8 du projet : envoyer depuis une adresse commune sans mélanger les réponses ni se gêner chez les employeurs.<br/>Journal pédagogique : ce qui a été fait, comment, et pourquoi.", SUB)

box("Le pitch en 30 secondes", "Créer une boîte Gmail par candidate demande un numéro de téléphone à chaque fois, et Google bloque les créations à la chaîne. L'équipe a décidé d'utiliser <b>une adresse commune</b> pour les nouvelles candidates. Le bot savait déjà envoyer depuis n'importe quelle boîte ; le vrai problème était les <b>réponses</b>. Avant, une réponse était rattachée à une candidature d'après l'adresse de l'employeur ; dans une boîte commune, elle aurait été comptée chez toutes les candidates. J'ai rattaché chaque réponse au <b>mail exact</b> auquel elle répond, grâce à l'identifiant unique de chaque mail. J'ai aussi ajouté deux garde-fous : jamais deux candidates de la même boîte chez le même employeur, et au plus 30 envois par jour pour la boîte.")

h1("1. Le problème")
bullets([
    "Une seule boîte reçoit les réponses de plusieurs candidates. Il faut savoir à qui appartient chaque réponse, sans erreur.",
    "Un employeur qui reçoit deux candidatures depuis la même adresse, signées de deux noms différents, croit à une agence.",
    "Beaucoup de mails presque identiques depuis une même adresse peuvent faire classer la boîte comme spam.",
])

h1("2. Les choix, un par un")

step("2.1", "Rattacher une réponse au mail auquel elle répond",
     "Savoir à coup sûr quelle candidature a reçu une réponse.",
     """
à l'envoi :     Message-ID: <179527...@gmail.com>   (gardé dans sent.eml)
dans la réponse: In-Reply-To: <179527...@gmail.com>
                 References:  <...>
avis d'échec :   X-Original-Message-ID: <179527...@gmail.com>  (cité dans le texte)
ordre :  1. identifiant retrouvé  ->  la bonne candidature
         2. sinon adresse de l'employeur, puis son domaine (comme avant)
         3. boîte partagée : sinon, seulement si la réponse nomme la candidate
""",
     ["<b>Message-ID</b> : chaque mail reçoit un identifiant unique. Les logiciels de messagerie le recopient dans les en-têtes <b>In-Reply-To</b> et <b>References</b> de la réponse (norme RFC 5322). C'est exactement ce qu'il faut pour relier une réponse à son envoi.",
      "Le bot ne lit que les en-têtes de sent.eml, pas le PDF de plusieurs Mo : lire la première partie d'un fichier suffit.",
      "Un avis d'échec de livraison cite le mail d'origine : on y retrouve aussi l'identifiant. Les échecs sont donc maintenant reconnus et rattachés.",
      "Bénéfice aussi pour les boîtes individuelles : deux écoles de la Caritas avec le même domaine (@caritasmuenchen.org) étaient confondues ; elles ne le sont plus."],
     interview="« Pour rattacher les réponses, je m'appuie sur le Message-ID et les en-têtes In-Reply-To / References, plutôt que sur l'adresse de l'expéditeur. C'est ce que font les clients mail pour regrouper les conversations, et ça marche même quand plusieurs personnes partagent une boîte. »")

step("2.2", "Ne jamais envoyer deux candidates chez le même employeur",
     "Rester crédible auprès des employeurs, et couvrir plus d'endroits.",
     """
groupe = candidates dont l'adresse de boîte est la même (sans tenir compte des majuscules)
offres de la Jobbörse : déjà exclusives pour toutes les candidates (règle d'origine)
liste prioritaire     : avant l'envoi, si une autre candidate du groupe a postulé
                        à cette adresse ou chez cet employeur -> bloquée, avec une note
""",
     ["La règle existait déjà pour les offres de la Jobbörse, pour toutes les candidates : un employeur ne reçoit jamais deux dossiers de nous.",
      "Pour les listes prioritaires, faites à la main, le contrôle se fait au moment de l'envoi : c'est là que l'information est à jour."])

step("2.3", "Une limite par boîte",
     "Protéger la réputation de l'adresse commune.",
     """
par candidate :  10 par jour (inchangé), dont au plus 5 prioritaires
par boîte    :  30 par jour, toutes candidates confondues
""",
     ["Gmail accepte bien plus, mais une adresse neuve qui envoie beaucoup de mails semblables est surveillée. Mieux vaut monter doucement.",
      "La limite se règle dans automation.yaml (max_per_mailbox_per_day)."])

h1("3. Comment j'ai vérifié")
bullets([
    "<b>303 tests automatiques</b>, dont : lecture du Message-ID dans sent.eml, rattachement par In-Reply-To et par un avis d'échec, réponse d'une autre candidate ignorée, limite de la boîte, employeur déjà pris par le groupe.",
    "<b>Essai à blanc sur les vraies boîtes</b> de Tracy et d'Ela-Vanique, en lecture seule : toutes les réponses déjà connues retrouvent la même candidature ou une meilleure ; aucune régression.",
    "Après le déploiement : toutes les pages rendues sur les vraies données, dans les trois langues.",
])

h1("4. Ce que j'ai appris")
box("Utiliser ce que le protocole donne déjà", "Le problème semblait demander une règle compliquée (noms, objets, domaines). La solution propre existait dans la norme des e-mails depuis des décennies : chaque réponse dit à quel message elle répond. Avant d'inventer une heuristique, chercher ce que le standard fournit.", "#FFF7E6")
box("Un piège de mes outils", "Pendant l'écriture, l'outil qui modifiait les fichiers a transformé « \\b » (limite de mot dans une expression régulière) en un caractère de contrôle invisible. Les tests l'auraient peut-être laissé passer. Je cherche maintenant systématiquement les caractères de contrôle dans les fichiers modifiés.", "#FFF7E6")

h1("5. Questions d'entretien probables")
for question, answer in [
    ("Comment sais-tu à qui appartient une réponse dans une boîte partagée ?", "Par l'identifiant du message envoyé, que la réponse reprend dans In-Reply-To ou References. Si l'employeur répond sans ces en-têtes, je n'attribue la réponse que si elle nomme la candidate ; sinon je l'ignore plutôt que de me tromper."),
    ("Pourquoi ne pas créer une boîte par candidate ?", "C'est préférable pour la vie privée et la clarté, mais la création de comptes demande un numéro de téléphone à chaque fois. L'équipe a choisi une boîte commune pour la phase de candidature, et une adresse individuelle dès qu'une école répond positivement."),
    ("Quels risques avec une boîte commune ?", "La crédibilité (deux noms, une adresse) : réglée en ne mettant jamais deux candidates chez le même employeur. La réputation d'envoi : limitée à 30 mails par jour. La confidentialité : toute l'équipe voit les réponses de toutes les candidates de cette boîte."),
]:
    story.append(KeepTogether([Paragraph(f"<b>{question}</b>", BODY), Paragraph(answer, BODY), Spacer(1, 2)]))

build(sys.argv[1], "Une boîte mail pour plusieurs candidates", "ausbildung-bot - Étape 8 : boîte partagée")
