import sys

from guide_kit import *

p("Handling the employers' replies", TITLE)
p("Step 5 of the project: classify, forward only once, follow the outcome of each application.<br/>Learning log: what was done, how, and why.", SUB)

box("The 30-second pitch", "The bot already detected the employers' replies, but it counted an automatic reply “Automatische Antwort” as a real one, and nobody but me was told. I added a <b>rule-based classification</b> (invitation, rejection, acknowledgement, absence, other), a <b>forward of each useful reply</b>, with the original e-mail attached, to the address chosen for the candidate, with a guarantee of <b>no duplicate even after a network failure</b>, and a <b>follow-up of the outcome</b> of each application in the app. On the real data, Anna went from “11 replies” to 6 real replies.")

h1("1. The problem")
bullets([
    "The counters lied: an automatic acknowledgement counted as much as an invitation to an interview.",
    "The replies arrived in the candidate's mailbox, which the team does not read. Only a notification went to my address.",
    "Nothing showed where each application stood: interview, rejection, offer.",
])

h1("2. The choices, one by one")

step("2.1", "Classifying with rules, not with AI",
     "Recognise the type of a reply in a reliable, free and explainable way.",
     """
classify(subject, text, automatic):
  absence          if automatic and "nicht im Büro", "Urlaub", "wieder erreichbar"...
  rejection        if "Absage", "leider müssen", "nicht berücksichtigen", "bereits vergeben"...
  invitation       if "Einladung", "Vorstellungsgespräch", "Kennenlern", "Videogespräch"...
  acknowledgement  if automatic or "Eingangsbestätigung", "Bewerbung erhalten"...
  other            otherwise
automatic = headers Auto-Submitted, X-Autoreply, Precedence: auto_reply
""",
     ["<b>Why no AI</b>: we had ruled out the cost of a model. Above all, the replies of German employers follow very stable wordings. Readable rules can be tested (10 real cases as automatic tests) and explained.",
      "<b>Order of priority</b>: a rejection comes before an invitation, because a rejection can contain the word “Einladung” (“wir können Ihnen leider keine Einladung…”).",
      "<b>The trap of the quote</b>: a reply often contains the original letter below it. And the letter ends with “Über eine Einladung … würde ich mich freuen”. Without care, every reply would have been classified as an “invitation”. So the text analysed is cut at the start of the quote (“Von:”, “Am … schrieb”, “Ursprüngliche Nachricht”), and this exact sentence is ignored.",
      "<b>The standard headers</b> (RFC 3834: Auto-Submitted) signal automatic replies better than the subject."],
     interview="“I preferred tested rules to a model: the field is narrow, the German wordings are stable, and I can explain each decision. I met one trap: the quoted text of our own letter contained the word Einladung, so I cut the quote before analysing.”")

step("2.2", "Forwarding each reply only once",
     "Send each useful reply to the candidate's forward address, without ever sending it twice, even if a failure interrupts the run.",
     """
table replies: (candidate, message_id) unique key
               forwarded_at, notified_at   <- one column per delivery

for each reply:
    record it (INSERT OR IGNORE)
    if not an absence:
        forward      : if forwarded_at is empty -> send, then write forwarded_at
        notification : if notified_at is empty  -> send, then write notified_at
    mark as "seen" only if everything is delivered
""",
     ["<b>Idempotence</b>: running the same treatment again gives the same result, without a duplicate. If the notification fails after a successful forward, the next run only tries the notification again. A test simulates exactly this failure.",
      "<b>Message-ID</b>: each e-mail has an identifier that is unique worldwide. It is the natural key to recognise a message already handled.",
      "<b>The original as an attachment</b> (message/rfc822): the recipient gets the complete e-mail, with its attachments (PDF invitation, form…). Nothing is retyped or lost.",
      "<b>Sent from the candidate's mailbox</b>: the forward leaves from the candidate's account. That is where the employer expects the answer, and no other mailbox needs to be configured.",
      "Absence messages are only recorded: neither forwarded nor notified."],
     interview="“To never forward twice, I track each delivery separately, with the Message-ID as the key. A partial failure is retried at the next run without sending again what already left.”")

step("2.3", "Following the outcome of each application",
     "See at a glance where each application stands, and let a human correct it.",
     """
outcomes: -, interview, rejected, offer, accepted, withdrawn
invitation received -> suggested outcome "interview" (outcome_by = reply)
rejection received  -> suggested outcome "rejected"
choice by hand      -> never overwritten by a reply that arrives later
""",
     ["The machine suggests, the human decides. An outcome chosen by hand is never replaced automatically.",
      "When several replies arrive (acknowledgement, then invitation), the most meaningful one counts, not the first.",
      "The dashboard no longer counts automatic replies, and shows the number of interviews. The Excel file gains two columns: reply type and outcome."])

step("2.4", "Catching up on the history",
     "Classify the 15 replies received before this step.",
     """
ausbildung-bot classify-replies            # from the subject alone
ausbildung-bot classify-replies --fetch    # reads the messages again (read-only)
""",
     ["First pass, from the subject alone: 5 acknowledgements, 1 rejection, 9 “other”. These “AW: Bewerbung…” cannot be classified without their text, which the old code did not keep.",
      "An invitation could be hiding in these 9. Hence the --fetch option, which reads each message again in the mailbox, read-only (BODY.PEEK: nothing is marked as read), and classifies it again from its text.",
      "The command can be run again without risk: it never touches an outcome chosen by hand, and the old replies are marked as received “before the forward existed”, so they are never forwarded afterwards."])

step("2.5", "Checking the classification on the real replies",
     "Not deploy rules that “pass the tests” but get reality wrong.",
     """
1st attempt  : 1 "invitation" that was an acknowledgement
               1 rejection classified as "other"
fix 1        : invitation word ignored after "keine" / "nicht"
               new rejection wording "nicht möglich, Ihre Bewerbung zu berücksichtigen"
2nd attempt  : regression -> a request for missing papers classified as "rejection"
               ("eine Online-Teilnahme ist leider nicht möglich" = a condition, not a rejection)
fix 2        : rule that was too wide removed; classifying by the text replaces classifying by the subject
3rd attempt  : rules dry-run on the 15 replies of the server BEFORE deploying -> 15/15 right
""",
     ["I read the excerpts of the 15 replies myself and compared them with the classification. The automatic tests passed, but they held only the cases I had thought of.",
      "Each real mistake became a test (reworded, without personal data). These cases can no longer come back unnoticed.",
      "The regression taught me to <b>dry-run new rules on the real data before deploying</b>: I copied the new module into /tmp on the server and classified the 15 replies without changing anything.",
      "The outcomes wrongly suggested during the attempts were corrected automatically, because they came from a reply and not from a human."],
     interview="“My tests passed, but on the real replies I had two mistakes, then a regression while fixing them. I turned each real case into a test and got into the habit of a dry run on production data before deploying.”")

h1("3. How I checked")
bullets([
    "<b>247 automatic tests</b>, 41 of them new: 10 classifications on real wordings, cutting the quotes, the forward with the original attached, recovery after a failure without a duplicate, absences neither forwarded nor notified, priority between replies, the outcome chosen by hand preserved, rights and CSRF on changing an outcome.",
    "<b>On a copy of the real data</b>: catching up on the 15 existing replies, then showing the pages of the two candidates.",
])

h1("4. What I learned")
box("Data you do not keep is lost", "The old code kept only the subject of the replies. The mailboxes had to be read again to classify the history. From now on, the useful text (without the quote) is kept in the reply log.", "#FFF7E6")
box("A harmless but instructive incident", "During the tests, the system partly emptied the working copy in a temporary folder, and a candidate seemed to have disappeared. Before looking further, I checked that the real data (PC and server) was intact, then rebuilt the copy. The reflex: never test on the real data, and never trust a temporary folder.", "#FFF7E6")

h1("5. Likely interview questions")
for question, answer in [
    ("How do you guarantee that an e-mail is not forwarded twice?", "Each reply is recorded with its Message-ID, and each delivery (forward, notification) has its own date. Only what has no date is sent, and the date is written right after the successful send. A test simulates a failure between the two sends."),
    ("Why not use a language model to classify?", "Cost, latency and explainability. The vocabulary is narrow and stable, the rules are tested on real cases, and a human can correct the outcome. If the rules were no longer enough, a model could be plugged in behind the same classify() function."),
    ("What do you do about false positives?", "The classification only suggests: the outcome is corrected in one click in the app, and a correction by hand is never overwritten."),
    ("Isn't reading a candidate's mailbox intrusive?", "Only messages that look like an employer's reply are read (same address or same domain as the application, or a typical subject), read-only, and only a useful excerpt is kept."),
]:
    story.append(KeepTogether([Paragraph(f"<b>{question}</b>", BODY), Paragraph(answer, BODY), Spacer(1, 2)]))

build(sys.argv[1], "Handling the employers' replies", "ausbildung-bot - Step 5: replies")
