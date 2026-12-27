import sys

from guide_kit import *

p("A priority list reviewed by a human", TITLE)
p("Step 6 of the project: employers chosen by hand go first, with more careful letters.<br/>Learning log: what was done, how, and why.", SUB)

box("The 30-second pitch", "A friend gave us a list of places where candidates with our profile were already accepted. These addresses are worth more than ads picked at random. I added a <b>priority list</b> per candidate: each employer gets a <b>spontaneous application letter</b> generated from the template, with a sentence written for them. The letter stays a <b>draft</b> until a human has read and approved it. The bot sends the approved letters first, then fills up with the normal offers, without exceeding 10 sends a day. I took the opportunity to make all the sending more natural: a short e-mail with the letter as a PDF, and sending times that vary.")

h1("1. The problem")
bullets([
    "The bot could only apply to ads of the Jobbörse. But these places do not always have a published ad.",
    "For targets this valuable, a poor letter would be a waste. A human had to be able to review before sending.",
    "The e-mails sent held the whole letter pasted into the body. That is a sign of automatic sending. A person writes a short e-mail and attaches their file.",
])

h1("2. The choices, one by one")

step("2.1", "Draft, then approval, then sending",
     "Send nothing to a priority target before a human has read the letter.",
     """
draft     --(reviewed, "Save and approve")-> approved
approved  --(run of the bot)-------------> sending --> sent
approved  --(letter changed)-------------> draft      # has to be approved again
sending   --(failure while sending)------> stays sending: never sent again automatically
no e-mail address ---------------------> manual (online portal, PDF to upload)
""",
     ["<b>A state machine</b>: each employer has a precise state, and only some transitions are allowed. For example, the web route refuses to move a draft straight to “sent”.",
      "<b>Any change cancels the approval</b>: you approve a precise text, not an employer. If the text changes, the agreement no longer holds.",
      "<b>The “sending” state</b>: it is written just before the send. If the server goes down at the wrong moment, nobody knows whether the e-mail left. Rather than risk a duplicate, the bot does not send again: the app asks a human to check the “Sent” folder."],
     interview="“For the important applications, I put a human in the loop: the machine prepares, the human approves a precise text, and any change cancels the approval. If a failure happens while sending, I would rather block and ask for a check than risk sending twice.”")

step("2.2", "Priority within the daily quota",
     "Send the priority ones first, without breaking the limit of 10 a day or the rest of the bot.",
     """
at each run, for each candidate:
    left = min(10 - sent today, 4 per run)
    send the approved ones, in the order of the list, up to "left"
    fill up with the normal offers (as before)
    the addresses of the list are "reserved": the bot does not take them through an ad
""",
     ["If nothing is approved, the code goes straight to the normal offers: <b>the previous behaviour is unchanged</b>. That matters for deploying without risk.",
      "A priority send is recorded in the same history as the others. So the daily counter, the detection of replies and the forward to the follow-up address work without extra code.",
      "Duplicates are reported when adding: same e-mail address, same employer, or already on another candidate's list."])

step("2.3", "A spontaneous letter from the same template",
     "Write a real spontaneous application without duplicating the whole letter system.",
     """
the candidate's YAML template
  subject, paragraphs        <- letters for an ad (unchanged)
  email                      <- short text of the e-mail (new, optional)
  spontaneous:               <- variant without an ad (new, optional)
    subject, email, paragraphs   with {employer} and {personal}
""",
     ["The “spontaneous” variant replaces only the keys it redefines (merging dictionaries). The rest of the template is reused.",
      "<b>{personal}</b> is a sentence written for this employer, from what is known about them (living groups for people with dementia, a nursing home and a hospital with the same employer…). An empty paragraph disappears, so the sentence is optional.",
      "The new sections are <b>optional</b>: an old template keeps working, and a template without “spontaneous” gives a clear message instead of a lame letter.",
      "Before installing the new templates in production, I tested them on the last 12 real offers of each candidate: no error, otherwise the installation was refused."])

step("2.4", "Sending that looks like a person",
     "Reduce the signs of automatic sending.",
     """
before: e-mail = whole letter + signature, PDF attached, always at 08:30:12
after : e-mail = 3 sentences + signature, the letter is page 1 of the PDF
        runs shifted at random by 0 to 20 minutes (systemd RandomizedDelaySec)
""",
     ["This is the recommended practice in Germany: a short accompanying message, and the whole file in a single PDF.",
      "The random pauses between two sends already existed. What was left was the start time, identical to the second every day."])

step("2.5", "The app: a block and a review page",
     "Make the review quick for someone who is not a developer.",
     """
candidate page: "Priority list"  -> order (up/down), state, "review" link
review page   : letter + e-mail text editable, complete PDF to open,
                "Save the draft", "Save and approve", "Remove"
""",
     ["The same protections as the rest of the app: a member only sees their own candidates (404 otherwise), each form carries a CSRF token, each action is written to the audit log.",
      "The PDF is generated on request, exactly as it will be sent. So you review the real document, not an approximation."])

h1("3. How I checked")
bullets([
    "<b>262 automatic tests</b>, 15 of them new: spontaneous letter and short e-mail, draft and approval, new approval after a change, sending order (priority ones, then normal offers), daily limit, refused address, network failure, dry run, duplicates, rights and CSRF in the app.",
    "<b>On a copy of the real data</b>: import of the 11 employers, check of the 11 letters, reading the PDF, dry run of the bot (2 priority ones first, then 2 normal offers, nothing sent), a walk through in the browser.",
    "<b>On the server</b>: templates tested on the real offers before the installation, list imported as drafts, nothing sent as long as nothing is approved.",
])

h1("4. What I learned")
box("Check a source before using it", "To write a sentence specific to each employer, I looked for information about each one. The online directories sometimes contradicted each other. I kept only facts confirmed by several sources or by the employer itself. And that is why a human reviews: a false sentence in a letter costs more than a general one.", "#FFF7E6")
box("A deployment detail", "The files created by a command run by hand on the server could be read by the group, while those created by the services are private (umask 027). The parent folder stayed closed, so nothing was exposed, but I aligned the command with the services. The lesson: check the permissions of the files created by every execution path, not only by the main one.", "#FFF7E6")

h1("5. Likely interview questions")
for question, answer in [
    ("Why not send automatically as for the ads?", "The cost of a mistake is not the same. One ad among thousands can be missed; a recommended target cannot. Automation prepares 95% of the work, a human validates the rest in a minute per letter."),
    ("How do you avoid sending the same application twice?", "With a “sending” state written before the send, a reservation of the list's addresses so the bot does not pick them up through an ad, and a check for duplicates when adding."),
    ("How did you add the feature without risk for production?", "Everything is optional: without an approved letter, the execution path is exactly the previous one. The new templates were tested on the real offers before being installed, with a copy of the old version."),
]:
    story.append(KeepTogether([Paragraph(f"<b>{question}</b>", BODY), Paragraph(answer, BODY), Spacer(1, 2)]))

build(sys.argv[1], "A priority list reviewed by a human", "ausbildung-bot - Step 6: priority list")
