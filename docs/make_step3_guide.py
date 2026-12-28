import sys

from guide_kit import *

p("Deploying ausbildung-bot to a server", TITLE)
p("Step 3 of the project: from my Windows PC to a Linux server online 24 hours a day.<br/>Learning log: what was done, how, and why.", SUB)

box("The 30-second pitch", "I deployed a Python application (FastAPI + SQLite) that sends applications automatically, on a small free Oracle Cloud server with 1 GB of RAM, next to a service already in production that I must not break. I chose a light installation without Docker: a Python virtual environment, hardened <b>systemd</b> services, systemd <b>timers</b> instead of the Windows scheduled task, and <b>Caddy</b> as a reverse proxy with automatic HTTPS. The data is separate from the code, the database is backed up every day, and an update takes one command from my PC, with a way back.")

h1("1. Starting point and constraints")
bullets([
    "<b>Before</b>: the bot ran on my Windows PC, started 4 times a day by the Task Scheduler, waking it from sleep. If the PC was off, nothing was sent. The web app could only be reached from that PC.",
    "<b>The server</b>: an Oracle Cloud “Always Free” VM, Ubuntu 22.04, 2 vCPU, <b>956 MB of RAM, no swap</b>, 45 GB of disk.",
    "<b>Already in production on it</b>: my portfolio, reachable over SSH on port 22 (a Go app). My own admin access is on port 2222. Both had to stay intact.",
    "<b>Domain</b>: registsafack.duckdns.org (DuckDNS, free). I use the subdomain candidatures.registsafack.duckdns.org, which DuckDNS points to the same IP automatically.",
    "<b>Golden rule</b>: the bot sends real e-mails. It must never run in two places at the same time, otherwise employers receive the application twice.",
])

h1("2. The final architecture")
code("""
Internet
   |
   v
[Oracle Cloud: Security List of the network]   firewall no. 1 (Oracle console)
   |  ports 22, 2222, 80, 443
   v
[Ubuntu: iptables]                             firewall no. 2 (inside the VM)
   |
   +--> :22    portfolio (already there, unchanged)
   +--> :2222  sshd (my administration)
   +--> :80    Caddy -> redirects to HTTPS (+ Let's Encrypt challenge)
   +--> :443   Caddy (automatic HTTPS certificate)
                 |
                 v  reverse proxy
           127.0.0.1:8000  uvicorn + FastAPI  (service ausbildung-web)
                 |
                 v
           /srv/ausbildung-bot/data/bot.db  (SQLite, WAL mode)
                 ^
                 |  4 times a day, Berlin time
           ausbildung-auto.timer -> ausbildung-auto.service (sending)
           ausbildung-backup.timer -> ausbildung-backup.service (03:15)
""")
table(header_row([
    ["Location", "Content", "Belongs to"],
    ["/opt/ausbildung-bot", "The code (replaced at each deploy)", "root, read-only for the service"],
    ["/opt/ausbildung-venv", "The Python environment and its packages", "root"],
    ["/srv/ausbildung-bot", "The data: database, profiles, documents, letters, .env, backups", "ausbildung, invisible to the other accounts"],
    ["/etc/systemd/system/ausbildung-*", "Services and timers", "root"],
    ["/etc/caddy/Caddyfile", "Reverse proxy configuration", "root"],
]), [4.6, 7.0, 4.8])

h1("3. The steps, one by one")

step("3.1", "Look before touching",
     "Know the real state of the server before any change: memory, open ports, services, firewall, pending updates.",
     """
free -h                          # memory and swap
sudo ss -tlnp                    # which programs listen on which ports
systemctl list-units --type=service --state=running
sudo iptables -S INPUT           # firewall rules
systemctl cat portfolio.service  # how the existing service runs
""",
     ["I installed and changed nothing during this phase: read commands only.",
      "That is where I found out that <b>port 22 was not SSH</b> but my portfolio, and that SSH was on 2222. Without this look, I could have broken either one while touching the firewall.",
      "I also saw that <b>fwupd</b> (firmware updates, useless on a VM) alone took 165 MB of the 956 MB."],
     interview="“On a server that already hosts something, I always start with a read-only survey: ports, services, firewall, memory. It kept me from breaking an existing service that was listening on port 22.”")

step("3.2", "Connecting over SSH safely",
     "Control the server from my PC, with a key (no password), checking that I am talking to the right server.",
     """
ssh -p 2222 -i ~/.ssh/oracle.key ubuntu@registsafack.duckdns.org
# the server's fingerprint is checked against ~/.ssh/known_hosts
# (StrictHostKeyChecking=yes: if it changes, the connection is refused)
""",
     ["<b>SSH key</b>: the private key stays on my PC, only the public key is on the server. Nothing travels that would let someone pass for me.",
      "<b>Server fingerprint</b>: at the first connection, SSH stores the server's fingerprint. If it changes later, it may be a man-in-the-middle attack: the connection is refused.",
      "Incident met: my router's DNS could no longer resolve the DuckDNS name. I checked with a public DNS (nslookup ... 1.1.1.1), then connected by IP while keeping the fingerprint check (HostKeyAlias option)."],
     learned="A “name not found” problem does not mean the server is down: DNS resolution (name -> IP) and the connection itself have to be looked at separately.")

step("3.3", "Making the code ready for Linux",
     "The same code runs on Windows and on Linux, with the code and the data in separate folders.",
     """
# config.py
CODE_DIR   = folder of the code         -> config/*.yaml (rules, occupations)
ROOT       = $AUSBILDUNG_BOT_ROOT or CODE_DIR -> candidates, database, letters
# systemd service
Environment=AUSBILDUNG_BOT_ROOT=/srv/ausbildung-bot
Environment=TZ=Europe/Berlin
""",
     ["<b>Separating code and data</b>: I can replace all the code at each update without ever risking overwriting data. The code can even be read-only for the program.",
      "<b>Time zone</b>: the server is in UTC, but the quotas (10 sends a day) and the send dates already in the database are in Berlin time. The TZ variable keeps the same behaviour as before.",
      "I checked that no Windows dependency was left: the PDFs use fonts built into reportlab, and the Windows functions (wake-up, staying awake) only run on Windows.",
      "Added a <b>backup</b> command and tests (187 tests pass)."])

step("3.4", "Updating the system",
     "Apply the 31 pending security updates, including a new kernel, then restart.",
     """
sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get -y \\
     -o Dpkg::Options::=--force-confold upgrade
sudo apt-get -y autoremove
sudo systemctl reboot
""",
     ["<b>DEBIAN_FRONTEND=noninteractive</b>: no question blocks the script.",
      "<b>--force-confold</b>: if a package offers a new configuration file, mine is kept (for example sshd on port 2222). Otherwise an update could put SSH back on 22 and lock me out.",
      "The restart was needed to load the new kernel. I gave notice that the portfolio would be down for about a minute. It came back by itself thanks to its systemd service (enabled). The server was back in 50 seconds."],
     interview="“Before rebooting a remote machine, I check that SSH and the critical services are enabled at boot and that the updates will not overwrite the configs.”")

step("3.5", "Fitting the app into 1 GB of RAM",
     "Keep the system from killing a program for lack of memory, for example while PDFs are merged.",
     """
sudo systemctl mask fwupd                 # -165 MB
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/90-swappiness.conf
""",
     ["<b>Swap</b>: disk space used as emergency memory. It is slow, but it keeps the kernel from killing a process (“OOM killer”) during a peak.",
      "<b>swappiness=10</b>: the system uses swap only as a last resort, so the app stays fast in normal use.",
      "<b>chmod 600</b>: swap can hold pieces of memory (so possibly secrets), only root may read it.",
      "Result: 600 MB available instead of 415, plus 2 GB of margin."])

step("3.6", "Why not Docker?",
     "Choose the installation method that fits the machine.",
     None,
     ["Docker is great for shipping the same image everywhere. But on 1 GB of RAM, its daemon permanently uses about 100 to 150 MB, for a single Python program.",
      "systemd already does what I need: start at boot, restart after a crash, limit memory, isolate the program, centralise the logs.",
      "The code stays ready for Docker (the AUSBILDUNG_BOT_ROOT variable separates the data from the image) if I change servers one day."],
     interview="“I left Docker out for economy, not on principle: on 1 GB of RAM, systemd gave me isolation, automatic restart and logs without the cost of the daemon.”")

step("3.7", "Two firewalls to open for the web",
     "Make ports 80 and 443 reachable from the Internet, without opening anything else.",
     """
# firewall no. 2, inside the VM: insert BEFORE the final REJECT rule
line=$(sudo iptables -L INPUT --line-numbers -n | awk '$2=="REJECT"{print $1; exit}')
sudo iptables -I INPUT $line -p tcp -m state --state NEW --dport 80  -j ACCEPT
sudo iptables -I INPUT $line -p tcp -m state --state NEW --dport 443 -j ACCEPT
sudo netfilter-persistent save        # survives a reboot

# firewall no. 1, Oracle console: Networking > VCN > Security Lists
#   Ingress: source 0.0.0.0/0, TCP, ports 80 and 443
""",
     ["On Oracle Cloud there are <b>two firewalls in a row</b>: the VM's (iptables) and the virtual network's (Security List). Both have to be opened.",
      "iptables rules are read in order: a rule added <i>after</i> the final REJECT would do nothing. Hence the insertion at the right position.",
      "The diagnosis: from the Internet, ports 80 and 443 gave a <b>timeout</b>. An iptables REJECT would have answered “refused” at once. A timeout means the packets are dropped earlier, so by Oracle's Security List.",
      "I open only 80 and 443. The app itself listens on 127.0.0.1:8000, so it cannot be reached directly from the Internet."],
     learned="Telling “connection refused” from “timeout” shows which firewall is blocking.")

step("3.8", "Caddy: reverse proxy and automatic HTTPS",
     "Serve the app over HTTPS with a real certificate, renewed by itself, and add security headers.",
     """
candidatures.registsafack.duckdns.org {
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
     ["<b>Reverse proxy</b>: Caddy receives the public connections and passes them to the local app. The app does not have to handle TLS.",
      "<b>Automatic HTTPS</b>: Caddy gets a Let's Encrypt certificate (ACME protocol) and renews it before it expires. Port 80 must be open for the HTTP-01 challenge, then it redirects to HTTPS (I checked: a 308 answer to https://).",
      "<b>Headers</b>: HSTS forces HTTPS in the browser, nosniff and DENY block classic attacks (MIME type, clickjacking), and the server name is hidden.",
      "Caddy rather than Nginx + Certbot: a single program, a 10-line configuration, certificates managed without cron."])

step("3.9", "A dedicated account and least privilege",
     "If the app is compromised, the attacker must only reach its own data.",
     """
sudo useradd --system --home-dir /srv/ausbildung-bot \\
             --shell /usr/sbin/nologin ausbildung
sudo chown -R ausbildung:ausbildung /srv/ausbildung-bot
sudo chmod -R o-rwx /srv/ausbildung-bot
# in each service:  UMask=0027
""",
     ["<b>System account without a shell</b>: nobody can log in with it.",
      "<b>Code owned by root</b>: the service can read the code but not change it.",
      "<b>o-rwx and UMask=0027</b>: the files the bot creates (database, letters, .env) cannot be read by any other account of the server, not even ubuntu without sudo."])

step("3.10", "systemd: hardened services",
     "Keep the web app running, restart it if it crashes, and limit what it can do.",
     """
[Service]
User=ausbildung
ExecStart=/opt/ausbildung-venv/bin/python -m ausbildung_bot web --host 127.0.0.1
Restart=on-failure          # restarts after a crash
MemoryMax=300M              # it cannot starve the portfolio
NoNewPrivileges=yes         # no way to gain rights (sudo, setuid)
ProtectSystem=strict        # the whole system read-only...
ReadWritePaths=/srv/ausbildung-bot   # ...except its data
ProtectHome=yes  PrivateTmp=yes
""",
     ["These options turn a simple “start a program” into a sandbox: even with a flaw in the app, it can neither write to the system, nor read /home, nor exceed its memory.",
      "The logs go to journald: <b>journalctl -u ausbildung-web</b>."],
     interview="“I hardened the services with systemd's sandboxing options: system read-only except the data folder, no privilege escalation, a memory limit. It costs a few lines and strongly limits the impact of a flaw.”")

step("3.11", "Timers instead of the Windows scheduled task",
     "Start the sending runs at 08:30, 11:30, 15:30 and 20:00, Berlin time, even after an outage.",
     """
[Timer]
OnCalendar=*-*-* 08:30:00 Europe/Berlin
OnCalendar=*-*-* 11:30:00 Europe/Berlin
OnCalendar=*-*-* 15:30:00 Europe/Berlin
OnCalendar=*-*-* 20:00:00 Europe/Berlin
Persistent=true     # a missed run (server off) is caught up at boot
""",
     ["The service started is of type <b>oneshot</b>: it does one run then stops, with a maximum duration (TimeoutStartSec=2h).",
      "Advantages over cron: a time zone per line (daylight saving time is handled), missed runs caught up, logs and status with systemctl, the same sandbox as the web service.",
      "<b>The sending timer is installed but not enabled</b>: it will be only at the moment of the switch, when I disable the Windows task.",
      "A second timer runs the <b>backup</b> every day at 03:15."],
     interview="“I replaced the Windows scheduled task with systemd timers, with an explicit time zone and Persistent=true to catch up a missed run. And I separated installing from enabling, so two machines never send at the same time.”")

step("3.12", "The visitors' real IP behind the proxy",
     "Keep the limit on login attempts effective.",
     """
uvicorn.run(app, host="127.0.0.1", port=8000,
            proxy_headers=True, forwarded_allow_ips="127.0.0.1")
""",
     ["Behind Caddy, every request seems to come from 127.0.0.1. The limit “10 attempts per address” would become a global limit: an attacker could block everybody's login.",
      "Caddy passes the real IP in the X-Forwarded-For header. The app trusts this header <b>only if it comes from 127.0.0.1</b>, that is from Caddy. Otherwise anybody could make up a false IP."],
     learned="A header sent by the client is never trustworthy by default. It is trusted only if it comes from a known proxy.")

step("3.13", "Backing up the SQLite database",
     "Be able to go back after a wrong move or a corruption.",
     """
source = sqlite3.connect("bot.db")
copy   = sqlite3.connect("bot-2026-11-17.db.partial")
source.backup(copy)                 # SQLite's online backup API
os.replace(".partial", ".db")       # the copy appears only once complete
# the last 14 are kept
""",
     ["Copying the bot.db file while the bot writes can give an inconsistent copy (WAL mode: part of the data is still in bot.db-wal). SQLite's backup API produces a consistent copy, even during a sending run.",
      "The .partial file renamed at the end guarantees that a visible backup is always complete.",
      "Tested on the server: backups/bot-2026-11-17.db created, permissions rw-r----- (private)."])

step("3.14", "Deploying in one command, with a way back",
     "Update the server from my PC in a reliable and repeatable way.",
     """
# on the PC (PowerShell)
powershell -ExecutionPolicy Bypass -File scripts\\deploy.ps1
#   1. refuses if some changes are not committed
#   2. git archive HEAD  -> archive of the committed code only
#   3. scp of the archive, then deploy/install.sh runs on the server
# on the server, install.sh:
#   unpacks into /opt/ausbildung-bot.new, installs the packages,
#   then swaps: current -> .old, .new -> current; restarts the web app; checks
""",
     ["<b>Only committed code leaves</b>: what runs in production always matches a precise commit.",
      "<b>Quick swap</b>: the new version is prepared on the side, then two folders are exchanged. If there is a problem, the old version is in /opt/ausbildung-bot.old.",
      "<b>Idempotent</b>: the script can be run as often as you like, it gives the same result. I ran it three times during the installation.",
      "The script ends with a health check: the app must answer HTTP 200 locally."])

h1("4. The problems met (and how I solved them)")
p("These are often the best stories to tell in an interview: a concrete problem, a diagnosis, a lasting fix.")
table(header_row([
    ["Symptom", "Cause", "Fix"],
    ["“Could not resolve hostname” from my PC", "The router's DNS no longer resolved the DuckDNS domain", "Check with a public DNS, connect by IP while keeping the fingerprint check"],
    ["Caddy refuses to reload its configuration", "The validation command, run as root, had created the log file in root's name. Caddy (caddy account) could no longer open it", "File given back to caddy; the validation now runs under the caddy account"],
    ["“empty database created” shown although the database existed", "After the permissions were hardened, the ubuntu account no longer saw the file. Harmless: the creation never touches an existing database", "Presence test done with sudo"],
    ["Final check “HTTP 000”", "The check asked the app before it had finished starting", "Waiting loop of at most 10 seconds"],
    ["Ports 80/443 time out from the Internet", "Oracle Security List closed (not iptables: a REJECT would have answered at once)", "Ingress rules to add in the Oracle console"],
]), [4.6, 6.0, 5.8])

h1("5. Everyday commands")
code("""
systemctl status ausbildung-web            # is the web app running?
journalctl -u ausbildung-web -n 50         # its last messages
systemctl list-timers 'ausbildung-*'       # next runs and backup
journalctl -u ausbildung-auto --since today
sudo tail -f /srv/ausbildung-bot/data/auto.log    # the bot's log
sudo systemctl start ausbildung-auto       # start a run by hand
sudo -u ausbildung env AUSBILDUNG_BOT_ROOT=/srv/ausbildung-bot \\
     bash -c 'cd /opt/ausbildung-bot && /opt/ausbildung-venv/bin/python -m ausbildung_bot pause'
free -h ; df -h /                          # memory, disk

# back to the previous version
sudo mv /opt/ausbildung-bot /opt/ausbildung-bot.bad
sudo mv /opt/ausbildung-bot.old /opt/ausbildung-bot
sudo systemctl restart ausbildung-web
""")

h1("6. The switch: from the PC to the server without duplicates")
p("The main risk of the whole migration: the PC and the server sending at the same time, and an employer receiving the same application twice. The switch was made on 17 November at 13:10, between the 11:30 run and the 15:30 one.")
step("6.1", "Freezing the source",
     "Stop the sending on the PC before copying anything.",
     """
python -m ausbildung_bot pause        # on the PC: immediate effect, no admin rights
""",
     ["The old system is frozen first: nothing changes in its database during the copy.",
      "I used the application's pause command rather than disabling the Windows task: it needs no administrator rights and acts at once. The Windows task can be removed later, without hurry."])
step("6.2", "Copying the data consistently",
     "Transfer the database, the files and the secrets, without corruption and without exposing the mailbox passwords.",
     """
python -m ausbildung_bot backup --dir <folder>       # consistent copy of bot.db
tar -cf - candidates templates documents letters | ssh server 'sudo tar -xf - -C /srv/ausbildung-bot'
ssh server 'sudo install -o ausbildung -m 600 /dev/stdin /srv/ausbildung-bot/.env' < .env
""",
     ["The database is copied with SQLite's backup API, not by copying the file: the copy is consistent.",
      "The folders go through a tar stream over SSH: a single encrypted transfer, no file in between (664 MB in 2 minutes).",
      "The .env arrives directly with the right permissions (600, owner ausbildung), thanks to install. It is never shown nor written elsewhere."])
step("6.3", "Proving that the copy is identical",
     "Not settle for “the copy went well”: compare.",
     """
# same script run on the PC and on the server
fingerprint = sha256(history), sha256(statuses per candidate), number of sends,
              attached documents, letter template present, replies already seen
diff fingerprint-pc.json fingerprint-server.json   -> identical
""",
     ["A fingerprint (hash) sums up thousands of lines in a few characters: if a single status differs, the hash changes.",
      "Result: 52 and 51 applications sent, same documents, same history (16,968 offers) on both sides."],
     interview="“For the migration, I compared a fingerprint of the data computed on both sides with the same script, rather than trusting the transfer.”")
step("6.4", "Testing before enabling, then enabling",
     "Check that the server can log in to the mailboxes, then hand it the sending.",
     """
python -m ausbildung_bot check-mail          # SMTP: Gmail OK, Yahoo OK
(read-only IMAP test)                         # reading replies OK
python -m ausbildung_bot resume              # the copied database was paused
sudo systemctl enable --now ausbildung-auto.timer   # next run 15:30
""",
     ["The SMTP (sending) and IMAP (reading replies) connections were tested from the server's IP, without sending anything or marking anything as read.",
      "A trap: the copied database held the PC's “paused” state. So the sending had to be resumed on the server, and only there.",
      "A deliberate order: pause at the source, copy, check, test, then enable. At no moment were both machines active together.",
      "The web app's administrator account was in the database: it came along by itself."])
box("A way back", "If the server caused problems: disable the timer (systemctl disable --now ausbildung-auto.timer), copy the database from the server back to the PC, then python -m ausbildung_bot resume on the PC. The data on the PC was not deleted.", "#FFF7E6")

h1("7. Likely interview questions")
qa = [
    ("Why a reverse proxy in front of the app?", "To separate responsibilities: Caddy handles TLS, certificates, compression and security headers; the app only listens locally and only does its own job. Several apps can also share the server, one per subdomain."),
    ("How does your app restart after a crash or a reboot?", "It is an “enabled” systemd service with Restart=on-failure. The sending runs are timers with Persistent=true, which catch up a missed run."),
    ("How do you protect the secrets?", "The .env file is in the data folder, owned by a dedicated account and unreadable for the other accounts (o-rwx, UMask 0027). It is never in Git, and the deployed code comes from git archive, so it holds no ignored file."),
    ("How do you know the backup is good?", "I use SQLite's backup API (a consistent copy even during writes), I expose the copy only once it is complete, and an automatic test checks that the data can be read back from the copy."),
    ("What happens if a deploy breaks everything?", "The old version stays in /opt/ausbildung-bot.old: two mv and a restart. And the script checks the app's health at the end, so I see it at once."),
    ("What would you do with more means?", "External monitoring (an alert if the site stops answering), backups copied off the server, a CI pipeline that runs the tests and deploys at each merge, and a Docker image if the app has to run on several machines."),
]
for question, answer in qa:
    story.append(KeepTogether([Paragraph(f"<b>{question}</b>", BODY), Paragraph(answer, BODY), Spacer(1, 2)]))

build(sys.argv[1], "Deploying ausbildung-bot to a server", "ausbildung-bot - Step 3: deployment")
