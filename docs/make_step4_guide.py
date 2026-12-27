import sys

from guide_kit import *

p("Managing candidates from the app", TITLE)
p("Step 4 of the project: forms, encrypted passwords, documents and letter templates.<br/>Learning log: what was done, how, and why.", SUB)

box("The 30-second pitch", "I made the application self-sufficient for the team: each member creates and manages their candidates from the browser, without touching the files on the server. The mailbox passwords are <b>encrypted in the database</b> with a key kept outside the data folder, uploaded documents are <b>checked and renamed</b> by a strict convention, and the letter template is edited with a <b>preview identical to the character</b> to what the bot sends. I validated this last point by comparing the preview with the 52 letters really sent: it made me find and fix a difference in the start date.")

h1("1. The need")
bullets([
    "Before: adding a candidate meant creating a YAML file, copying PDFs with the right name, writing a letter template by hand and putting a password in clear text in a .env file on the server. Only I could do it.",
    "After: a team member does everything from the app, and only sees their own candidates.",
    "Constraint: the bot runs in production meanwhile. Nothing may break its sending.",
])

h1("2. Splitting to deliver without risk")
table(header_row([
    ["Sub-step", "Content", "Why on its own"],
    ["4a", "Create, edit, turn on/off, delete a candidate", "The base of everything else"],
    ["4b", "Encrypted mailbox password, connection test, forward address", "Touches secrets: to be reviewed alone"],
    ["4c", "Documents: upload, order, replacement, deletion", "Touches the files sent to employers"],
    ["4d", "Letter template with preview", "Touches the content of the letters"],
]), [2.4, 8.2, 5.8])
p("Each sub-step has its tests and its commit. In an interview: “I split the work so that each piece can be reviewed, tested and reverted on its own”.")

h1("3. The choices, one by one")

step("3.1", "Keeping the profiles in YAML, but writing atomically",
     "Edit a profile from the app without ever letting the bot read a half-written file.",
     """
handle, temporary = tempfile.mkstemp(dir=path.parent)   # same folder, same disk
write(temporary, new_content)
os.replace(temporary, path)                            # atomic replacement
""",
     ["The bot and the web app are two processes that read the same files. If the app writes straight into the file, the bot can read it in the middle of the write.",
      "<b>os.replace</b> is atomic on one disk: a reader sees either the whole old file or the new one, never a mix.",
      "The form changes only its own fields. The rest of the profile (the cv part, long and structured) is kept as it is: a test checks it.",
      "Why not everything in the database? The profiles hold rich structures (CV) already used to generate the PDFs. Keeping them in YAML avoided a risky migration and lost nothing."],
     interview="“Two processes share files: I write to a temporary file in the same folder, then rename it. The rename is atomic, so no reader sees an incomplete file.”")

step("3.2", "Who may do what",
     "Everyone manages their own candidates, the admin sees everything, and nothing happens without a trace.",
     """
create     : any active member   -> owner = created_by = them
edit       : can_access(user, candidate)   (checked on the server, at every request)
delete     : admin only, by typing the candidate's id again
everything : CSRF token + a line in the audit log
""",
     ["A member who asks for someone else's candidate gets <b>404</b>, not 403: we do not even reveal that the candidate exists.",
      "Deleting removes the profile, the documents, the letters, the password and the history (right to erasure). It cannot be undone, hence the confirmation by typing the id.",
      "The audit log records <b>the names of the changed fields</b>, not their values: the trace is kept without copying personal data."])

step("3.3", "Refusing to turn on an incomplete candidate",
     "Keep a half-configured candidate from causing errors and alerts at every run.",
     """
ready = mailbox address + provider
      + app password
      + at least one numbered document
      + a letter template
      + active status
""",
     "A new candidate always starts with sending off. The “Turn on” button is refused as long as one item of the list is red, and the page says exactly what is missing. It is the principle of “making invalid states impossible” rather than handling them afterwards.")

step("3.4", "Encrypting the mailbox passwords",
     "Store each candidate's app password so that a copy of the database is not enough to read it.",
     """
from cryptography.fernet import Fernet
token = Fernet(key).encrypt(password.encode())     # stored in the database
password = Fernet(key).decrypt(token).decode()     # at the moment of sending

key: /etc/ausbildung-bot/master.key   (root:ausbildung, mode 640)
data and backups: /srv/ausbildung-bot   -> hold only tokens
""",
     ["<b>Fernet</b> = authenticated encryption (AES + HMAC): a changed token is detected, not decrypted into garbage. It is a proven recipe, I invented nothing in cryptography.",
      "<b>The key is not where the data is</b>: the daily backups of the database hold no readable password.",
      "<b>Write-only field</b>: the app lets you replace the password, never read it. The page only shows “set on … by …”.",
      "<b>No key created silently</b>: if passwords exist and the key is missing, the app stops with a clear message instead of generating a new key that would make everything unreadable.",
      "A limit I accept: the key and the database are on the same server. It protects against a leak of the database or the backups, not against a complete takeover of the server. But these are app passwords, revocable in one click without touching the account."],
     interview="“I encrypted the secrets with Fernet, with the key outside the data folder so the backups hold only tokens, and I made the field write-only. I know the limit: it does not protect against a total compromise of the server, but the secrets can be revoked.”")

step("3.5", "Testing the connection without getting blocked",
     "Let people check a password right away, without risking that Gmail or Yahoo blocks the account.",
     None,
     ["The button makes a real SMTP connection, without sending anything.",
      "It is limited to 5 attempts per candidate every 10 minutes: too many failed logins can make the provider block the account.",
      "If it fails, the log keeps the type of error, never the password."])

step("3.6", "Uploading documents without trusting the file",
     "Accept the team's documents while following the convention the bot uses to attach them.",
     """
content = await upload.read(MAX + 1)          # never more than 10 MB in memory
content.startswith(b"%PDF-")                   # the content is checked, not the extension
name    = f"{number:02d}{letter}_{safe_name(type)}.pdf"   # the name sent is ignored
          01_Lebenslauf.pdf, 02a_Abiturzeugnis.pdf, 02b_Abiturzeugnis_Uebersetzung.pdf
renaming in two passes: all -> .renaming-N.pdf, then -> final names
""",
     ["<b>The file name sent by the browser is never used</b>: it is the basic protection against booby-trapped names (../../etc/passwd) and duplicates.",
      "<b>Signature of the content</b> (“magic bytes”): an executable renamed to .pdf is refused. The same goes for the photo (JPEG or PNG).",
      "<b>Renumbering</b>: moving or deleting a document renumbers the others. Going through temporary names keeps a rename from overwriting a file that has not moved yet (01 -> 02 while 02 still exists).",
      "<b>Viewing</b>: a document is served only if it is in the candidate's list and the user has access to it. Any other name gives 404, tested with a path traversal attempt."],
     interview="“For uploads: size bounded while reading, type checked on the content, name rebuilt on the server, and files served only from an allow list.”")

step("3.7", "A template editor that tells the truth",
     "Let people change the letter template without the risk of sending a broken letter.",
     """
1. YAML parsing + structure (subject, occupations, paragraphs) + valid patterns
2. preview on a real ad already downloaded, with the same checks as before sending
3. saving refused if the template crashes on the latest ads
4. the old version is kept as .bak
""",
     ["The preview calls <b>exactly the same function</b> as the bot (build_letter), then the same checks (subject, salutation, full name, length, no placeholder).",
      "The preview sends nothing and saves nothing.",
      "The letter shown goes through Jinja's automatic escaping: the text of an ad containing HTML cannot run in the browser (XSS)."])

h1("4. How I checked")
bullets([
    "<b>206 automatic tests</b>, 19 of them new: rights, CSRF, encryption, missing key, complete deletion, renumbering of documents, booby-trapped files, template editor.",
    "<b>On a copy of the real data</b>, in the browser: the pages of the two candidates, their 5 and 3 documents, the letter preview.",
    "<b>Preview against reality</b>: with the preview, I generated again every letter sent since the last template change and compared them with the text really sent. First result: 50 identical out of 52. The 2 differences came from the start date: the bot takes it from the history (the ad's most recent data), the preview took it from a file that could be older. After the fix: <b>52 out of 52 identical to the character</b>.",
])
box("What it taught me", "A preview that “looks like it” is not enough: I put it up against the real data, and that comparison revealed that two sources of truth existed for the same information.", "#FFF7E6")

h1("5. The traps met")
table(header_row([
    ["Symptom", "Cause", "Fix"],
    ["The password import test did not find the .env", "def load_env(path=ENV_FILE): in Python, the default value is computed only once, when the module loads. Changing ENV_FILE afterwards had no effect", "path=None, then path = path or ENV_FILE at the moment of the call"],
    ["/candidates/new would have shown “candidate not found”", "The route /candidates/{id} also catches “new” if it is declared first", "Specific routes are registered before generic ones"],
    ["Preview different from the letter sent (2 cases)", "Two sources for the start date", "The preview reads the same source as the bot"],
]), [4.6, 6.4, 5.4])

h1("6. Going to production")
bullets([
    "The deploy script creates the master key only once (/etc/ausbildung-bot/master.key), installs an <b>ausbildung-bot</b> command that runs the bot under its account with the right configuration, and <b>refuses to deploy during a sending run</b>.",
    "Then: import of the passwords from the .env into the encrypted database (ausbildung-bot import-mail-passwords), then a small script that compares the decrypted version with the one in the .env and only prints “identical” or “DIFFERENT”, never the values. Both were identical and the database held only encrypted text.",
    "Only after that: removal of the MAIL_PASSWORD_ lines from the .env, then a new check-mail. Both mailboxes work with the encrypted database alone: <b>no password in clear text on the server any more</b>.",
    "A deliberate order: add the new source, prove that it is equivalent, and only then remove the old one. At no moment was the bot without a valid password.",
])

h1("7. Likely interview questions")
for question, answer in [
    ("Why encrypt if the server is yours?", "To limit the damage of a partial leak: a copied backup, a database exported by mistake. Without the key, kept elsewhere, the tokens are useless."),
    ("How do you keep a user from seeing other people's candidates?", "A single check function, called on the server at every request that touches a candidate, including downloading a document. The tests check that another member gets 404 on every route."),
    ("What happens if someone uploads a malicious file?", "Bounded size, content checked by its signature, name rebuilt on the server, and the file is only served with nosniff, from an allow list."),
    ("Why not put everything in the database?", "The profiles and the PDFs already existed as files, used by the rest of the bot. The database keeps the state that changes often and has to be shared (statuses, accounts, secrets). The files keep the documents. Atomic writes for consistency."),
    ("How do you know the preview is reliable?", "Because I compared it with the letters really sent: 52 out of 52 identical after fixing a difference this comparison made me discover."),
]:
    story.append(KeepTogether([Paragraph(f"<b>{question}</b>", BODY), Paragraph(answer, BODY), Spacer(1, 2)]))

build(sys.argv[1], "Managing candidates from the app", "ausbildung-bot - Step 4: managing candidates")
