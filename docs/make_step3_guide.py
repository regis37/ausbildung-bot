import sys
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table, TableStyle

OUT = sys.argv[1]
ACCENT = colors.HexColor("#1F4E78")
base = getSampleStyleSheet()["Normal"]
BODY = ParagraphStyle("b", parent=base, fontName="Helvetica", fontSize=10, leading=14, spaceAfter=6, alignment=TA_LEFT)
SMALL = ParagraphStyle("s", parent=BODY, fontSize=8.5, leading=11, textColor=colors.HexColor("#555555"))
TITLE = ParagraphStyle("t", parent=BODY, fontName="Helvetica-Bold", fontSize=22, leading=27, textColor=ACCENT, spaceAfter=4)
SUB = ParagraphStyle("st", parent=BODY, fontSize=12, leading=16, textColor=colors.HexColor("#444444"), spaceAfter=14)
H1 = ParagraphStyle("h1", parent=BODY, fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=ACCENT, spaceBefore=14, spaceAfter=8)
H2 = ParagraphStyle("h2", parent=BODY, fontName="Helvetica-Bold", fontSize=11.5, leading=15, textColor=colors.HexColor("#222222"), spaceBefore=10, spaceAfter=4)
LABEL = ParagraphStyle("l", parent=BODY, fontName="Helvetica-Bold", fontSize=9.5, textColor=ACCENT, spaceAfter=1, spaceBefore=3)
CODE = ParagraphStyle("c", parent=base, fontName="Courier", fontSize=8.2, leading=10.4, textColor=colors.HexColor("#E2E8F0"))
BOX = ParagraphStyle("x", parent=BODY, fontSize=9.5, leading=13, spaceAfter=0)
CELL = ParagraphStyle("cell", parent=BODY, fontSize=9, leading=12, spaceAfter=0)

story = []


def p(text, style=BODY):
    story.append(Paragraph(text, style))


def h1(text):
    story.append(Paragraph(text, H1))


def h2(text):
    story.append(Paragraph(text, H2))


def bullets(items):
    for item in items:
        story.append(Paragraph(item, BODY, bulletText="-"))


def code(text):
    block = Preformatted(text.strip("\n"), CODE)
    table = Table([[block]], colWidths=[16.4 * cm])
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#0F172A")), ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    story.append(table)
    story.append(Spacer(1, 6))


def box(title, text, color="#EAF2FB"):
    content = [Paragraph(f"<b>{title}</b>", BOX), Paragraph(text, BOX)]
    table = Table([[content]], colWidths=[16.4 * cm])
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(color)), ("LINEBEFORE", (0, 0), (0, -1), 3, ACCENT), ("LEFTPADDING", (0, 0), (-1, -1), 9), ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
    story.append(KeepTogether([table, Spacer(1, 8)]))


def step(number, title, goal, commands, why, interview=None, learned=None):
    h2(f"{number}. {title}")
    story.append(Paragraph("But", LABEL))
    p(goal)
    if commands:
        story.append(Paragraph("Comment", LABEL))
        code(commands)
    story.append(Paragraph("Pourquoi comme ça", LABEL))
    if isinstance(why, list):
        bullets(why)
    else:
        p(why)
    if learned:
        box("Ce que ça m'a appris", learned, "#FFF7E6")
    if interview:
        box("En entretien, je dis", interview)


def table(rows, widths):
    data = [[Paragraph(cell, CELL) for cell in row] for row in rows]
    t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), ACCENT), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D0D7E2")), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    for i in range(1, len(rows)):
        if i % 2 == 0:
            t.setStyle(TableStyle([("BACKGROUND", (0, i), (-1, i), colors.HexColor("#F5F8FC"))]))
    story.append(t)
    story.append(Spacer(1, 8))


def header_row(rows):
    rows[0] = [f"<font color='white'><b>{c}</b></font>" for c in rows[0]]
    return rows


p("Déployer ausbildung-bot sur un serveur", TITLE)
p("Étape 3 du projet : de mon PC Windows à un serveur Linux en ligne 24 h/24.<br/>Journal pédagogique : ce qui a été fait, comment, et pourquoi.", SUB)

box("Le pitch en 30 secondes", "J'ai déployé une application Python (FastAPI + SQLite) qui envoie des candidatures automatiquement, sur un petit serveur Oracle Cloud gratuit de 1 Go de RAM, à côté d'un service déjà en production que je ne devais pas casser. J'ai choisi une installation légère sans Docker : un environnement virtuel Python, des services <b>systemd</b> durcis, des <b>timers</b> systemd à la place de la tâche planifiée Windows, et <b>Caddy</b> comme reverse proxy avec HTTPS automatique. Les données sont séparées du code, la base est sauvegardée tous les jours, et une mise à jour se fait en une commande depuis mon PC, avec retour arrière possible.")

h1("1. Point de départ et contraintes")
bullets([
    "<b>Avant</b> : le bot tournait sur mon PC Windows, lancé 4 fois par jour par le Planificateur de tâches, avec réveil de la veille. Si le PC était éteint, rien ne partait. L'app web n'était joignable que depuis ce PC.",
    "<b>Le serveur</b> : une VM Oracle Cloud « Always Free », Ubuntu 22.04, 2 vCPU, <b>956 Mo de RAM, pas de swap</b>, 45 Go de disque.",
    "<b>Déjà en production dessus</b> : mon portfolio accessible en SSH sur le port 22 (une app Go). Mon propre accès d'administration est sur le port 2222. Les deux devaient rester intacts.",
    "<b>Domaine</b> : regisafack.duckdns.org (DuckDNS, gratuit). J'utilise le sous-domaine candidatures.regisafack.duckdns.org, que DuckDNS fait pointer automatiquement vers la même IP.",
    "<b>Règle d'or</b> : le bot envoie de vrais e-mails. Il ne doit jamais tourner à deux endroits en même temps, sinon les employeurs reçoivent la candidature en double.",
])

h1("2. L'architecture finale")
code("""
Internet
   |
   v
[Oracle Cloud : Security List du réseau]      pare-feu n°1 (console Oracle)
   |  ports 22, 2222, 80, 443
   v
[Ubuntu : iptables]                            pare-feu n°2 (dans la VM)
   |
   +--> :22    portfolio (déjà là, inchangé)
   +--> :2222  sshd (mon administration)
   +--> :80    Caddy -> redirige vers HTTPS (+ challenge Let's Encrypt)
   +--> :443   Caddy (certificat HTTPS automatique)
                 |
                 v  reverse proxy
           127.0.0.1:8000  uvicorn + FastAPI  (service ausbildung-web)
                 |
                 v
           /srv/ausbildung-bot/data/bot.db  (SQLite, mode WAL)
                 ^
                 |  4 fois par jour, heure de Berlin
           ausbildung-auto.timer -> ausbildung-auto.service (envois)
           ausbildung-backup.timer -> ausbildung-backup.service (03:15)
""")
table(header_row([
    ["Emplacement", "Contenu", "Appartient à"],
    ["/opt/ausbildung-bot", "Le code (remplacé à chaque déploiement)", "root, lecture seule pour le service"],
    ["/opt/ausbildung-venv", "L'environnement Python et ses paquets", "root"],
    ["/srv/ausbildung-bot", "Les données : base, profils, documents, lettres, .env, sauvegardes", "ausbildung, invisible pour les autres comptes"],
    ["/etc/systemd/system/ausbildung-*", "Services et timers", "root"],
    ["/etc/caddy/Caddyfile", "Configuration du reverse proxy", "root"],
]), [4.6, 7.0, 4.8])

h1("3. Les étapes, une par une")

step("3.1", "Observer avant de toucher",
     "Connaître l'état réel du serveur avant toute modification : mémoire, ports ouverts, services, pare-feu, mises à jour en attente.",
     """
free -h                          # mémoire et swap
sudo ss -tlnp                    # quels programmes écoutent sur quels ports
systemctl list-units --type=service --state=running
sudo iptables -S INPUT           # règles du pare-feu
systemctl cat portfolio.service  # comment tourne le service existant
""",
     ["Je n'ai rien installé ni modifié pendant cette phase : uniquement des commandes de lecture.",
      "C'est là que j'ai découvert que <b>le port 22 n'était pas SSH</b> mais mon portfolio, et que SSH était sur 2222. Sans cette inspection, j'aurais pu casser l'un ou l'autre en touchant au pare-feu.",
      "J'ai aussi vu que <b>fwupd</b> (mise à jour de firmware, inutile sur une VM) occupait à lui seul 165 Mo des 956 Mo."],
     interview="« Sur un serveur qui héberge déjà quelque chose, je commence toujours par un état des lieux en lecture seule : ports, services, pare-feu, mémoire. Ça m'a évité de casser un service existant qui écoutait sur le port 22. »")

step("3.2", "Se connecter en SSH de façon sûre",
     "Piloter le serveur depuis mon PC, avec une clé (pas de mot de passe), en vérifiant qu'on parle bien au bon serveur.",
     """
ssh -p 2222 -i ~/.ssh/oracle.key ubuntu@regisafack.duckdns.org
# l'empreinte du serveur est vérifiée contre ~/.ssh/known_hosts
# (StrictHostKeyChecking=yes : si elle change, la connexion est refusée)
""",
     ["<b>Clé SSH</b> : la clé privée reste sur mon PC, seule la clé publique est sur le serveur. Rien ne transite qui permettrait de se faire passer pour moi.",
      "<b>Empreinte du serveur</b> : à la première connexion, SSH enregistre l'empreinte du serveur. Ensuite, si elle change, c'est peut-être une attaque de l'homme du milieu : la connexion est refusée.",
      "Incident rencontré : le DNS de ma box n'arrivait plus à résoudre le nom DuckDNS. J'ai vérifié avec un DNS public (nslookup ... 1.1.1.1), puis je me suis connecté par l'IP en gardant la vérification d'empreinte (option HostKeyAlias)."],
     learned="Un problème de « nom introuvable » ne veut pas dire que le serveur est en panne : il faut séparer la résolution DNS (nom -> IP) de la connexion elle-même.")

step("3.3", "Rendre le code prêt pour Linux",
     "Que le même code tourne sur Windows et sur Linux, avec le code et les données dans des dossiers séparés.",
     """
# config.py
CODE_DIR   = dossier du code            -> config/*.yaml (règles, métiers)
ROOT       = $AUSBILDUNG_BOT_ROOT ou CODE_DIR -> candidats, base, lettres
# service systemd
Environment=AUSBILDUNG_BOT_ROOT=/srv/ausbildung-bot
Environment=TZ=Europe/Berlin
""",
     ["<b>Séparer code et données</b> : je peux remplacer tout le code à chaque mise à jour sans jamais risquer d'écraser une donnée. Le code peut même être en lecture seule pour le programme.",
      "<b>Fuseau horaire</b> : le serveur est en UTC, mais les quotas (10 envois par jour) et les dates d'envoi déjà en base sont en heure de Berlin. La variable TZ garde le même comportement qu'avant.",
      "J'ai vérifié qu'aucune dépendance Windows ne restait : les PDF utilisent des polices intégrées à reportlab, et les fonctions Windows (réveil, maintien éveillé) ne s'activent que sur Windows.",
      "Ajout d'une commande <b>backup</b> et de tests (187 tests passent)."])

step("3.4", "Mettre le système à jour",
     "Appliquer les 31 mises à jour de sécurité en attente, dont un nouveau noyau, puis redémarrer.",
     """
sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get -y \\
     -o Dpkg::Options::=--force-confold upgrade
sudo apt-get -y autoremove
sudo systemctl reboot
""",
     ["<b>DEBIAN_FRONTEND=noninteractive</b> : aucune question ne bloque le script.",
      "<b>--force-confold</b> : si un paquet propose un nouveau fichier de configuration, on garde le mien (par exemple sshd sur le port 2222). Sinon, une mise à jour pourrait remettre SSH sur 22 et me couper l'accès.",
      "Le redémarrage était nécessaire pour charger le nouveau noyau. J'ai prévenu que le portfolio serait coupé environ une minute. Il est revenu tout seul grâce à son service systemd (enabled). Le serveur était de retour en 50 secondes."],
     interview="« Avant un reboot sur une machine distante, je vérifie que SSH et les services critiques sont activés au démarrage et que les configs ne seront pas écrasées par les mises à jour. »")

step("3.5", "Faire tenir l'app dans 1 Go de RAM",
     "Éviter que le système tue un programme par manque de mémoire, par exemple pendant la fusion des PDF.",
     """
sudo systemctl mask fwupd                 # -165 Mo
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/90-swappiness.conf
""",
     ["<b>Swap</b> : de l'espace disque utilisé comme mémoire de secours. C'est lent, mais ça évite que le noyau tue un processus (« OOM killer ») lors d'un pic.",
      "<b>swappiness=10</b> : le système n'utilise le swap qu'en dernier recours, donc l'app reste rapide en temps normal.",
      "<b>chmod 600</b> : le swap peut contenir des morceaux de mémoire (donc potentiellement des secrets), il ne doit être lisible que par root.",
      "Résultat : 600 Mo disponibles au lieu de 415, plus 2 Go de marge."])

step("3.6", "Pourquoi pas Docker ?",
     "Choisir la méthode d'installation adaptée à la machine.",
     None,
     ["Docker est très bien pour livrer la même image partout. Mais sur 1 Go de RAM, son démon consomme environ 100 à 150 Mo en permanence, pour un seul programme Python.",
      "systemd fait déjà ce dont j'ai besoin : démarrer au boot, redémarrer en cas de crash, limiter la mémoire, isoler le programme, centraliser les journaux.",
      "Le code reste prêt pour Docker (la variable AUSBILDUNG_BOT_ROOT sépare les données de l'image) si je change de serveur un jour."],
     interview="« J'ai écarté Docker par sobriété, pas par principe : sur 1 Go de RAM, systemd m'apportait l'isolation, le redémarrage automatique et les journaux sans le coût du démon. »")

step("3.7", "Deux pare-feux à ouvrir pour le web",
     "Rendre les ports 80 et 443 joignables depuis Internet, sans rien ouvrir d'autre.",
     """
# pare-feu n°2, dans la VM : insérer AVANT la règle finale REJECT
line=$(sudo iptables -L INPUT --line-numbers -n | awk '$2=="REJECT"{print $1; exit}')
sudo iptables -I INPUT $line -p tcp -m state --state NEW --dport 80  -j ACCEPT
sudo iptables -I INPUT $line -p tcp -m state --state NEW --dport 443 -j ACCEPT
sudo netfilter-persistent save        # survit au redémarrage

# pare-feu n°1, console Oracle : Networking > VCN > Security Lists
#   Ingress : source 0.0.0.0/0, TCP, ports 80 et 443
""",
     ["Sur Oracle Cloud, il y a <b>deux pare-feux en série</b>. Celui de la VM (iptables) et celui du réseau virtuel (Security List). Il faut ouvrir les deux.",
      "Les règles iptables sont lues dans l'ordre : une règle ajoutée <i>après</i> le REJECT final ne servirait à rien. D'où l'insertion à la bonne position.",
      "Le diagnostic : depuis Internet, les ports 80 et 443 donnaient un <b>timeout</b>. Un REJECT d'iptables aurait répondu immédiatement « refusé ». Un timeout signifie que les paquets sont jetés plus tôt, donc par la Security List Oracle.",
      "Je n'ouvre que 80 et 443. L'app elle-même écoute sur 127.0.0.1:8000, donc elle est injoignable directement depuis Internet."],
     learned="Lire la différence entre « connexion refusée » et « timeout » permet de savoir quel pare-feu bloque.")

step("3.8", "Caddy : reverse proxy et HTTPS automatique",
     "Servir l'app en HTTPS avec un vrai certificat, renouvelé tout seul, et ajouter des en-têtes de sécurité.",
     """
candidatures.regisafack.duckdns.org {
    encode zstd gzip
    reverse_proxy 127.0.0.1:8000
    header {
        Strict-Transport-Security "max-age=31536000"
        X-Content-Type-Options "nosniff"
        X-Frame-Options "DENY"
        Referrer-Policy "same-origin"
        -Server
    }
}
""",
     ["<b>Reverse proxy</b> : Caddy reçoit les connexions publiques et les transmet à l'app locale. L'app n'a pas à gérer le TLS.",
      "<b>HTTPS automatique</b> : Caddy obtient un certificat Let's Encrypt (protocole ACME) et le renouvelle avant expiration. Le port 80 doit être ouvert pour le challenge HTTP-01, puis il redirige vers HTTPS (j'ai vérifié : réponse 308 vers https://).",
      "<b>En-têtes</b> : HSTS force le HTTPS dans le navigateur, nosniff et DENY bloquent des attaques classiques (type MIME, clickjacking), et on masque le nom du serveur.",
      "Caddy plutôt que Nginx + Certbot : un seul programme, une configuration de 10 lignes, des certificats gérés sans cron."])

step("3.9", "Un compte dédié et le moindre privilège",
     "Si l'app est compromise, l'attaquant ne doit avoir accès qu'à ses propres données.",
     """
sudo useradd --system --home-dir /srv/ausbildung-bot \\
             --shell /usr/sbin/nologin ausbildung
sudo chown -R ausbildung:ausbildung /srv/ausbildung-bot
sudo chmod -R o-rwx /srv/ausbildung-bot
# dans chaque service :  UMask=0027
""",
     ["<b>Compte système sans shell</b> : personne ne peut s'y connecter.",
      "<b>Code détenu par root</b> : le service peut lire le code mais pas le modifier.",
      "<b>o-rwx et UMask=0027</b> : les fichiers créés par le bot (base, lettres, .env) ne sont lisibles par aucun autre compte du serveur, pas même ubuntu sans sudo."])

step("3.10", "systemd : services durcis",
     "Faire tourner l'app web en permanence, la relancer si elle plante, et limiter ce qu'elle peut faire.",
     """
[Service]
User=ausbildung
ExecStart=/opt/ausbildung-venv/bin/python -m ausbildung_bot web --host 127.0.0.1
Restart=on-failure          # relance en cas de crash
MemoryMax=300M              # elle ne peut pas affamer le portfolio
NoNewPrivileges=yes         # impossible de gagner des droits (sudo, setuid)
ProtectSystem=strict        # tout le système en lecture seule...
ReadWritePaths=/srv/ausbildung-bot   # ...sauf ses données
ProtectHome=yes  PrivateTmp=yes
""",
     ["Ces options transforment un simple « lancer un programme » en un bac à sable : même avec une faille dans l'app, elle ne peut ni écrire dans le système, ni lire /home, ni dépasser sa mémoire.",
      "Les journaux vont dans journald : <b>journalctl -u ausbildung-web</b>."],
     interview="« J'ai durci les services avec les options de sandboxing de systemd : système en lecture seule sauf le dossier de données, pas d'escalade de privilèges, limite mémoire. Ça coûte quelques lignes et ça limite fortement l'impact d'une faille. »")

step("3.11", "Des timers à la place de la tâche planifiée Windows",
     "Lancer les envois à 08:30, 11:30, 15:30 et 20:00, heure de Berlin, même après une coupure.",
     """
[Timer]
OnCalendar=*-*-* 08:30:00 Europe/Berlin
OnCalendar=*-*-* 11:30:00 Europe/Berlin
OnCalendar=*-*-* 15:30:00 Europe/Berlin
OnCalendar=*-*-* 20:00:00 Europe/Berlin
Persistent=true     # un passage manqué (serveur éteint) est rattrapé au démarrage
""",
     ["Le service lancé est de type <b>oneshot</b> : il fait un passage puis s'arrête, avec une durée maximale (TimeoutStartSec=2h).",
      "Avantages par rapport à cron : fuseau horaire par ligne (le changement d'heure été/hiver est géré), rattrapage des passages manqués, journaux et statut avec systemctl, même sandbox que le service web.",
      "<b>Le timer d'envoi est installé mais pas activé</b> : il ne le sera qu'au moment de la bascule, en même temps que je désactive la tâche Windows.",
      "Un deuxième timer lance la <b>sauvegarde</b> tous les jours à 03:15."],
     interview="« J'ai remplacé la tâche planifiée Windows par des timers systemd, avec le fuseau horaire explicite et Persistent=true pour rattraper un passage manqué. Et j'ai séparé l'installation de l'activation, pour éviter que deux machines envoient en même temps. »")

step("3.12", "La vraie IP des visiteurs derrière le proxy",
     "Garder une limite de tentatives de connexion efficace.",
     """
uvicorn.run(app, host="127.0.0.1", port=8000,
            proxy_headers=True, forwarded_allow_ips="127.0.0.1")
""",
     ["Derrière Caddy, toutes les requêtes semblent venir de 127.0.0.1. La limite « 10 tentatives par adresse » deviendrait une limite globale : un attaquant pourrait bloquer la connexion de tout le monde.",
      "Caddy transmet l'IP réelle dans l'en-tête X-Forwarded-For. L'app ne fait confiance à cet en-tête <b>que s'il vient de 127.0.0.1</b>, c'est-à-dire de Caddy. Sinon, n'importe qui pourrait inventer une fausse IP."],
     learned="Un en-tête envoyé par le client n'est jamais fiable par défaut. On ne lui fait confiance que s'il vient d'un proxy connu.")

step("3.13", "Sauvegarder la base SQLite",
     "Pouvoir revenir en arrière en cas de fausse manipulation ou de corruption.",
     """
source = sqlite3.connect("bot.db")
copy   = sqlite3.connect("bot-2026-11-17.db.partial")
source.backup(copy)                 # API de sauvegarde en ligne de SQLite
os.replace(".partial", ".db")       # la copie n'apparaît qu'une fois complète
# on garde les 14 dernières
""",
     ["Copier le fichier bot.db pendant que le bot écrit peut donner une copie incohérente (mode WAL : une partie des données est encore dans bot.db-wal). L'API backup de SQLite produit une copie cohérente, même pendant un envoi.",
      "Le fichier .partial renommé à la fin garantit qu'une sauvegarde visible est toujours complète.",
      "Testé sur le serveur : backups/bot-2026-11-17.db créé, droits rw-r----- (privé)."])

step("3.14", "Déployer en une commande, avec retour arrière",
     "Mettre à jour le serveur depuis mon PC de façon fiable et répétable.",
     """
# sur le PC (PowerShell)
powershell -ExecutionPolicy Bypass -File scripts\\deploy.ps1
#   1. refuse si des changements ne sont pas commités
#   2. git archive HEAD  -> archive du code commité uniquement
#   3. scp de l'archive, puis exécution de deploy/install.sh sur le serveur
# sur le serveur, install.sh :
#   décompresse dans /opt/ausbildung-bot.new, installe les paquets,
#   puis bascule : actuel -> .old, .new -> actuel ; redémarre le web ; vérifie
""",
     ["<b>Seul le code commité part</b> : ce qui tourne en production correspond toujours à un commit précis.",
      "<b>Bascule rapide</b> : la nouvelle version est préparée à côté, puis on échange deux dossiers. En cas de problème, l'ancienne version est dans /opt/ausbildung-bot.old.",
      "<b>Idempotent</b> : on peut relancer le script autant de fois qu'on veut, il donne le même résultat. Je l'ai relancé trois fois pendant l'installation.",
      "Le script se termine par un contrôle de santé : l'app doit répondre HTTP 200 en local."])

h1("4. Les problèmes rencontrés (et comment je les ai résolus)")
p("Ce sont souvent les meilleures histoires à raconter en entretien : un problème concret, un diagnostic, une correction durable.")
table(header_row([
    ["Symptôme", "Cause", "Correction"],
    ["« Could not resolve hostname » depuis mon PC", "Le DNS de la box ne résolvait plus le domaine DuckDNS", "Vérification avec un DNS public, connexion par IP en gardant la vérification de l'empreinte"],
    ["Caddy refuse de recharger sa configuration", "La commande de validation, lancée en root, avait créé le fichier de log au nom de root. Caddy (compte caddy) ne pouvait plus l'ouvrir", "Fichier rendu à caddy ; la validation tourne désormais sous le compte caddy"],
    ["« empty database created » affiché alors que la base existait", "Après le durcissement des droits, le compte ubuntu ne voyait plus le fichier. Sans danger : la création ne touche jamais une base existante", "Test de présence fait avec sudo"],
    ["Contrôle final « HTTP 000 »", "Le contrôle interrogeait l'app avant la fin de son démarrage", "Boucle d'attente de 10 secondes maximum"],
    ["Ports 80/443 en timeout depuis Internet", "Security List Oracle fermée (pas iptables : un REJECT aurait répondu tout de suite)", "Règles d'entrée à ajouter dans la console Oracle"],
]), [4.6, 6.0, 5.8])

h1("5. Les commandes du quotidien")
code("""
systemctl status ausbildung-web            # l'app web tourne-t-elle ?
journalctl -u ausbildung-web -n 50         # ses derniers messages
systemctl list-timers 'ausbildung-*'       # prochains passages et sauvegarde
journalctl -u ausbildung-auto --since today
sudo tail -f /srv/ausbildung-bot/data/auto.log    # le journal du bot
sudo systemctl start ausbildung-auto       # lancer un passage à la main
sudo -u ausbildung env AUSBILDUNG_BOT_ROOT=/srv/ausbildung-bot \\
     bash -c 'cd /opt/ausbildung-bot && /opt/ausbildung-venv/bin/python -m ausbildung_bot pause'
free -h ; df -h /                          # mémoire, disque

# retour à la version précédente
sudo mv /opt/ausbildung-bot /opt/ausbildung-bot.bad
sudo mv /opt/ausbildung-bot.old /opt/ausbildung-bot
sudo systemctl restart ausbildung-web
""")

h1("6. La bascule : passer du PC au serveur sans doublon")
p("Le risque principal de toute la migration : que le PC et le serveur envoient en même temps, et qu'un employeur reçoive deux fois la même candidature. La bascule a été faite le 17 novembre à 13:10, entre le passage de 11:30 et celui de 15:30.")
step("6.1", "Geler la source",
     "Arrêter les envois sur le PC avant de copier quoi que ce soit.",
     """
python -m ausbildung_bot pause        # sur le PC : effet immédiat, sans droits admin
""",
     ["On fige d'abord l'ancien système : plus rien ne change dans sa base pendant la copie.",
      "J'ai utilisé la commande pause de l'application plutôt que de désactiver la tâche Windows : elle ne demande pas de droits administrateur et agit tout de suite. La tâche Windows peut être supprimée plus tard, à tête reposée."])
step("6.2", "Copier les données de façon cohérente",
     "Transférer la base, les fichiers et les secrets, sans corruption et sans exposer le mot de passe des boîtes mail.",
     """
python -m ausbildung_bot backup --dir <dossier>      # copie cohérente de bot.db
tar -cf - candidates templates documents letters | ssh serveur 'sudo tar -xf - -C /srv/ausbildung-bot'
ssh serveur 'sudo install -o ausbildung -m 600 /dev/stdin /srv/ausbildung-bot/.env' < .env
""",
     ["La base est copiée avec l'API de sauvegarde SQLite, pas en copiant le fichier : la copie est cohérente.",
      "Les dossiers passent dans un flux tar à travers SSH : un seul transfert chiffré, sans fichier intermédiaire (664 Mo en 2 minutes).",
      "Le .env arrive directement avec les bons droits (600, propriétaire ausbildung), grâce à install. Il n'est jamais affiché ni écrit ailleurs."])
step("6.3", "Prouver que la copie est identique",
     "Ne pas se contenter de « la copie s'est bien passée » : comparer.",
     """
# même script lancé sur le PC et sur le serveur
empreinte = sha256(historique), sha256(statuts par candidat), nombre d'envois,
            documents joints, modèle de lettre présent, réponses déjà vues
diff empreinte-pc.json empreinte-serveur.json   -> identiques
""",
     ["Une empreinte (hash) résume des milliers de lignes en quelques caractères : si un seul statut diffère, le hash change.",
      "Résultat : 52 et 51 candidatures envoyées, mêmes documents, même historique (16 968 offres) des deux côtés."],
     interview="« Pour la migration, j'ai comparé une empreinte des données calculée des deux côtés avec le même script, plutôt que de faire confiance au transfert. »")
step("6.4", "Tester avant d'activer, puis activer",
     "Vérifier que le serveur peut se connecter aux boîtes mail, puis lui confier les envois.",
     """
python -m ausbildung_bot check-mail          # SMTP : Gmail OK, Yahoo OK
(test IMAP en lecture seule)                  # lecture des réponses OK
python -m ausbildung_bot resume              # la base copiée était en pause
sudo systemctl enable --now ausbildung-auto.timer   # prochain passage 15:30
""",
     ["Les connexions SMTP (envoi) et IMAP (lecture des réponses) ont été testées depuis l'IP du serveur, sans rien envoyer ni marquer comme lu.",
      "Détail piège : la base copiée contenait l'état « en pause » du PC. Il fallait donc reprendre les envois sur le serveur, et seulement là.",
      "Ordre volontaire : pause à la source, copie, vérification, test, puis activation. À aucun moment les deux machines n'ont été actives ensemble.",
      "Le compte administrateur de l'app web était dans la base : il a suivi tout seul."])
box("Retour arrière possible", "Si le serveur posait problème : désactiver le timer (systemctl disable --now ausbildung-auto.timer), recopier la base du serveur vers le PC, puis python -m ausbildung_bot resume sur le PC. Les données du PC n'ont pas été supprimées.", "#FFF7E6")

h1("7. Questions d'entretien probables")
qa = [
    ("Pourquoi un reverse proxy devant l'app ?", "Pour séparer les responsabilités : Caddy gère le TLS, les certificats, la compression et les en-têtes de sécurité ; l'app n'écoute qu'en local et ne s'occupe que du métier. On peut aussi héberger plusieurs apps sur le même serveur, une par sous-domaine."),
    ("Comment ton app redémarre-t-elle après un crash ou un reboot ?", "C'est un service systemd « enabled » avec Restart=on-failure. Les envois sont des timers avec Persistent=true, qui rattrapent un passage manqué."),
    ("Comment protèges-tu les secrets ?", "Le fichier .env est dans le dossier de données, détenu par un compte dédié et illisible pour les autres comptes (o-rwx, UMask 0027). Il n'est jamais dans Git, et le code déployé vient de git archive, donc il ne contient aucun fichier ignoré."),
    ("Comment sais-tu que la sauvegarde est bonne ?", "J'utilise l'API backup de SQLite (copie cohérente même pendant les écritures), je n'expose la copie qu'une fois complète, et un test automatique vérifie qu'on relit bien les données dans la copie."),
    ("Que se passe-t-il si un déploiement casse tout ?", "L'ancienne version reste dans /opt/ausbildung-bot.old : deux mv et un restart. Et le script vérifie la santé de l'app à la fin, donc je le vois tout de suite."),
    ("Qu'est-ce que tu ferais avec plus de moyens ?", "Une surveillance externe (alerte si le site ne répond plus), des sauvegardes copiées hors du serveur, un pipeline CI qui lance les tests et déploie à chaque merge, et une image Docker si l'app doit tourner sur plusieurs machines."),
]
for question, answer in qa:
    story.append(KeepTogether([Paragraph(f"<b>{question}</b>", BODY), Paragraph(answer, BODY), Spacer(1, 2)]))


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#888888"))
    canvas.drawString(2 * cm, 1.2 * cm, "ausbildung-bot - Étape 3 : déploiement")
    canvas.drawRightString(19 * cm, 1.2 * cm, f"page {doc.page}")
    canvas.restoreState()


SimpleDocTemplate(OUT, pagesize=A4, leftMargin=2.3 * cm, rightMargin=2.3 * cm, topMargin=2 * cm, bottomMargin=2 * cm, title="Déployer ausbildung-bot sur un serveur", author="Regis Tsafack").build(story, onFirstPage=footer, onLaterPages=footer)
print(OUT)
