import sys

from guide_kit import *

p("Traiter les réponses des employeurs", TITLE)
p("Étape 5 du projet : classer, transférer une seule fois, suivre l'issue de chaque candidature.<br/>Journal pédagogique : ce qui a été fait, comment, et pourquoi.", SUB)

box("Le pitch en 30 secondes", "Le bot détectait déjà les réponses des employeurs, mais il comptait une réponse automatique « Automatische Antwort » comme une vraie réponse, et personne d'autre que moi n'était prévenu. J'ai ajouté une <b>classification par règles</b> (invitation, refus, accusé de réception, absence, autre), un <b>transfert de chaque réponse utile</b>, avec l'e-mail original en pièce jointe, vers l'adresse choisie pour le candidat, avec une garantie de <b>non-doublon même en cas de panne réseau</b>, et un <b>suivi de l'issue</b> de chaque candidature dans l'app. Sur les vraies données, Tracy est passée de « 11 réponses » à 6 vraies réponses.")

h1("1. Le problème")
bullets([
    "Les compteurs mentaient : un accusé de réception automatique comptait autant qu'une invitation à un entretien.",
    "Les réponses arrivaient dans la boîte du candidat, que l'équipe ne consulte pas. Seule une notification partait vers mon adresse.",
    "Rien ne permettait de suivre où en est chaque candidature : entretien, refus, offre.",
])

h1("2. Les choix, un par un")

step("2.1", "Classer par règles, pas par IA",
     "Reconnaître le type d'une réponse de façon fiable, gratuite et explicable.",
     """
classify(objet, texte, automatique) :
  absence     si automatique et "nicht im Büro", "Urlaub", "wieder erreichbar"...
  refus       si "Absage", "leider müssen", "nicht berücksichtigen", "bereits vergeben"...
  invitation  si "Einladung", "Vorstellungsgespräch", "Kennenlern", "Videogespräch"...
  accusé      si automatique ou "Eingangsbestätigung", "Bewerbung erhalten"...
  autre       sinon
automatique = en-têtes Auto-Submitted, X-Autoreply, Precedence: auto_reply
""",
     ["<b>Pourquoi pas d'IA</b> : on avait écarté les coûts d'un modèle. Surtout, les réponses des employeurs allemands suivent des formules très stables. Des règles lisibles se testent (10 cas réels en test automatique) et s'expliquent.",
      "<b>Ordre de priorité</b> : le refus passe avant l'invitation, car un refus peut contenir le mot « Einladung » (« wir können Ihnen leider keine Einladung… »).",
      "<b>Le piège de la citation</b> : une réponse contient souvent la lettre d'origine en dessous. Or la lettre finit par « Über eine Einladung … würde ich mich freuen ». Sans précaution, chaque réponse aurait été classée « invitation ». Le texte analysé est donc coupé au début de la citation (« Von: », « Am … schrieb », « Ursprüngliche Nachricht »), et cette phrase précise est ignorée.",
      "<b>Les en-têtes standard</b> (RFC 3834 : Auto-Submitted) signalent les réponses automatiques mieux que l'objet."],
     interview="« J'ai préféré des règles testées à un modèle : le domaine est étroit, les formules allemandes sont stables, et je peux expliquer chaque décision. J'ai eu un piège : le texte cité de notre propre lettre contenait le mot Einladung, alors je coupe la citation avant d'analyser. »")

step("2.2", "Transférer chaque réponse une seule fois",
     "Envoyer chaque réponse utile à l'adresse de transfert du candidat, sans jamais l'envoyer deux fois, même si une panne interrompt le passage.",
     """
table replies : (candidat, message_id) clé unique
                forwarded_at, notified_at   <- une colonne par livraison

pour chaque réponse :
    enregistrer (INSERT OR IGNORE)
    si pas absence :
        transfert    : si forwarded_at vide -> envoyer, puis noter forwarded_at
        notification : si notified_at vide  -> envoyer, puis noter notified_at
    marquer « vue » seulement si tout est livré
""",
     ["<b>Idempotence</b> : relancer le même traitement donne le même résultat, sans doublon. Si la notification échoue après un transfert réussi, le passage suivant retente seulement la notification. Un test simule exactement cette panne.",
      "<b>Message-ID</b> : chaque e-mail a un identifiant unique mondial. C'est la clé naturelle pour reconnaître un message déjà traité.",
      "<b>L'original en pièce jointe</b> (message/rfc822) : le destinataire reçoit l'e-mail complet, avec ses pièces jointes (convocation PDF, formulaire…). Rien n'est recopié ou perdu.",
      "<b>Envoyé depuis la boîte du candidat</b> : le transfert part du compte du candidat. C'est là que l'employeur attend la réponse, et aucune autre boîte n'a besoin d'être configurée.",
      "Les messages d'absence sont seulement enregistrés : ni transférés, ni notifiés."],
     interview="« Pour ne jamais transférer deux fois, je trace chaque livraison séparément, avec le Message-ID comme clé. Un échec partiel est retenté au passage suivant sans renvoyer ce qui est déjà parti. »")

step("2.3", "Suivre l'issue de chaque candidature",
     "Savoir en un coup d'œil où en est chaque candidature, et laisser l'humain corriger.",
     """
issues : -, interview, rejected, offer, accepted, withdrawn
invitation reçue -> issue proposée « interview » (outcome_by = reply)
refus reçu       -> issue proposée « rejected »
choix manuel     -> jamais écrasé par une réponse arrivée ensuite
""",
     ["La machine propose, l'humain dispose. Une issue choisie à la main n'est jamais remplacée automatiquement.",
      "Quand plusieurs réponses arrivent (accusé, puis invitation), c'est la plus significative qui compte, pas la première.",
      "Le tableau de bord ne compte plus les réponses automatiques, et affiche le nombre d'entretiens. Le fichier Excel gagne deux colonnes : type de réponse et issue."])

step("2.4", "Rattraper l'historique",
     "Classer les 15 réponses reçues avant cette étape.",
     """
ausbildung-bot classify-replies            # d'après l'objet seul
ausbildung-bot classify-replies --fetch    # relit les messages (lecture seule)
""",
     ["Premier passage, d'après l'objet seul : 5 accusés, 1 refus, 9 « autre ». Ces « AW: Bewerbung… » sont impossibles à classer sans leur texte, que l'ancien code ne gardait pas.",
      "Une invitation pouvait se cacher dans ces 9. D'où l'option --fetch, qui relit chaque message dans la boîte mail en lecture seule (BODY.PEEK : rien n'est marqué comme lu) et le reclasse d'après son texte.",
      "La commande peut être relancée sans risque : elle ne touche jamais une issue choisie à la main, et les anciennes réponses sont marquées comme reçues « avant le transfert », donc jamais transférées après coup."])

step("2.5", "Vérifier le classement sur les vraies réponses",
     "Ne pas déployer des règles qui « passent les tests » mais se trompent sur la réalité.",
     """
1er essai    : 1 « invitation » qui était un accusé de réception
               1 refus classé « autre »
correction 1 : mot d'invitation ignoré après « keine » / « nicht »
               nouvelle tournure de refus « nicht möglich, Ihre Bewerbung zu berücksichtigen »
2e essai     : régression -> une demande de pièces manquantes classée « refus »
               (« eine Online-Teilnahme ist leider nicht möglich » = une condition, pas un refus)
correction 2 : règle trop large retirée ; la classification par le texte remplace celle par l'objet
3e essai     : règles testées à blanc sur les 15 réponses du serveur, AVANT de déployer -> 15/15 justes
""",
     ["J'ai relu moi-même les extraits des 15 réponses et comparé avec le classement. Les tests automatiques passaient, mais ils ne contenaient que les cas auxquels j'avais pensé.",
      "Chaque erreur réelle est devenue un test (reformulé, sans données personnelles). Ces cas ne peuvent plus revenir sans être signalés.",
      "La régression m'a appris à <b>tester les nouvelles règles à blanc sur les vraies données avant de déployer</b> : j'ai copié le nouveau module dans /tmp sur le serveur et classé les 15 réponses sans rien modifier.",
      "Les issues proposées à tort pendant les essais ont été corrigées automatiquement, car elles venaient d'une réponse et non d'un humain."],
     interview="« Mes tests passaient, mais sur les vraies réponses j'avais deux erreurs, puis une régression en les corrigeant. J'ai transformé chaque cas réel en test et j'ai pris l'habitude de valider à blanc sur les données de production avant de déployer. »")

h1("3. Comment j'ai vérifié")
bullets([
    "<b>247 tests automatiques</b>, dont 41 nouveaux : 10 classements sur des formulations réelles, la coupure des citations, le transfert avec l'original attaché, la reprise après panne sans doublon, l'absence ni transférée ni notifiée, la priorité entre réponses, l'issue manuelle préservée, les droits et le CSRF sur le changement d'issue.",
    "<b>Sur une copie des vraies données</b> : rattrapage des 15 réponses existantes, puis affichage des pages des deux candidates.",
])

h1("4. Ce que j'ai appris")
box("Une donnée qu'on ne garde pas est perdue", "L'ancien code ne gardait que l'objet des réponses. Il a fallu relire les boîtes mail pour reclasser l'historique. Désormais, le texte utile (sans la citation) est gardé dans le journal des réponses.", "#FFF7E6")
box("Un incident sans gravité, mais instructif", "Pendant les tests, la copie de travail dans un dossier temporaire a été vidée en partie par le système, et un candidat semblait avoir disparu. Avant de chercher plus loin, j'ai vérifié que les vraies données (PC et serveur) étaient intactes, puis j'ai reconstruit la copie. Réflexe : ne jamais tester sur les vraies données, et ne jamais faire confiance à un dossier temporaire.", "#FFF7E6")

h1("5. Questions d'entretien probables")
for question, answer in [
    ("Comment garantis-tu qu'un e-mail n'est pas transféré deux fois ?", "Chaque réponse est enregistrée avec son Message-ID, et chaque livraison (transfert, notification) a sa propre date. On n'envoie que ce qui n'a pas de date, et on note la date juste après l'envoi réussi. Un test simule une panne entre les deux envois."),
    ("Pourquoi ne pas utiliser un modèle de langage pour classer ?", "Coût, latence et explicabilité. Le vocabulaire est étroit et stable, les règles sont testées sur de vrais cas, et l'humain peut corriger l'issue. Si les règles devenaient insuffisantes, on pourrait brancher un modèle derrière la même fonction classify()."),
    ("Que fais-tu des faux positifs ?", "La classification ne fait que proposer : l'issue se corrige d'un clic dans l'app, et une correction manuelle n'est jamais écrasée."),
    ("Lire la boîte mail d'un candidat, ce n'est pas intrusif ?", "Seuls les messages qui ressemblent à une réponse d'employeur sont lus (même adresse ou même domaine que la candidature, ou objet typique), en lecture seule, et seul un extrait utile est gardé."),
]:
    story.append(KeepTogether([Paragraph(f"<b>{question}</b>", BODY), Paragraph(answer, BODY), Spacer(1, 2)]))

build(sys.argv[1], "Traiter les réponses des employeurs", "ausbildung-bot - Étape 5 : réponses")
