import sys

from guide_kit import *

p("One mailbox for several candidates", TITLE)
p("Step 8 of the project: sending from a common address without mixing the replies or getting in each other's way with employers.<br/>Learning log: what was done, how, and why.", SUB)

box("The 30-second pitch", "Creating a Gmail account per candidate asks for a phone number each time, and Google blocks accounts created one after the other. The team decided to use <b>one common address</b> for the new candidates. The bot could already send from any mailbox; the real problem was the <b>replies</b>. Before, a reply was tied to an application by the employer's address; in a common mailbox, it would have counted for all the candidates. I tied each reply to the <b>exact e-mail</b> it answers, thanks to each e-mail's unique identifier. I also added two safeguards: never two candidates of the same mailbox at the same employer, and at most 30 sends a day for the mailbox.")

h1("1. The problem")
bullets([
    "A single mailbox receives the replies for several candidates. We need to know whom each reply belongs to, without a mistake.",
    "An employer who gets two applications from the same address, signed with two different names, thinks of an agency.",
    "Many nearly identical e-mails from one address can get the mailbox classified as spam.",
])

h1("2. The choices, one by one")

step("2.1", "Tying a reply to the e-mail it answers",
     "Know for sure which application received a reply.",
     """
when sending  : Message-ID: <179527...@gmail.com>   (kept in sent.eml)
in the reply  : In-Reply-To: <179527...@gmail.com>
                References:  <...>
failure notice: X-Original-Message-ID: <179527...@gmail.com>  (quoted in the text)
order: 1. identifier found  ->  the right application
       2. otherwise the employer's address, then its domain (as before)
       3. shared mailbox: otherwise, only if the reply names the candidate
""",
     ["<b>Message-ID</b>: each e-mail gets a unique identifier. Mail programs copy it into the <b>In-Reply-To</b> and <b>References</b> headers of the reply (RFC 5322). It is exactly what is needed to link a reply to its send.",
      "The bot reads only the headers of sent.eml, not the PDF of several MB: reading the first part of a file is enough.",
      "A delivery failure notice quotes the original e-mail: the identifier is there too. So failures are now recognised and tied to their application.",
      "A gain for individual mailboxes too: two Caritas schools with the same domain (@caritasmuenchen.org) used to be confused; they no longer are."],
     interview="“To tie the replies, I rely on the Message-ID and the In-Reply-To / References headers, rather than on the sender's address. It is what mail clients do to group conversations, and it works even when several people share a mailbox.”")

step("2.2", "Never sending two candidates to the same employer",
     "Stay credible with employers, and cover more places.",
     """
group = candidates whose mailbox address is the same (ignoring upper and lower case)
Jobbörse offers : already exclusive across all candidates (original rule)
priority list   : before sending, if another candidate of the group applied
                  to this address or this employer -> blocked, with a note
""",
     ["The rule already existed for the Jobbörse offers, for all candidates: an employer never gets two files from us.",
      "For the priority lists, made by hand, the check happens at the moment of sending: that is when the information is up to date."])

step("2.3", "A limit per mailbox",
     "Protect the reputation of the common address.",
     """
per candidate:  10 a day (unchanged), at most 5 of them priority ones
per mailbox  :  30 a day, all candidates together
""",
     ["Gmail accepts far more, but a new address that sends many similar e-mails is watched. Better to go up slowly.",
      "The limit is set in automation.yaml (max_per_mailbox_per_day)."])

h1("3. How I checked")
bullets([
    "<b>303 automatic tests</b>, including: reading the Message-ID in sent.eml, tying by In-Reply-To and by a failure notice, another candidate's reply ignored, mailbox limit, employer already taken by the group.",
    "<b>Dry run on the real mailboxes</b> of Anna and Max, read-only: all the replies already known find the same application or a better one; no regression.",
    "After the deploy: all pages rendered on the real data, in the three languages.",
])

h1("4. What I learned")
box("Use what the protocol already gives", "The problem seemed to need a complicated rule (names, subjects, domains). The clean solution had existed in the e-mail standard for decades: each reply says which message it answers. Before inventing a heuristic, look for what the standard provides.", "#FFF7E6")
box("A trap of my tools", "While writing, the tool that edited the files turned “\\b” (word boundary in a regular expression) into an invisible control character. The tests might have let it through. I now always look for control characters in the changed files.", "#FFF7E6")

h1("5. Likely interview questions")
for question, answer in [
    ("How do you know whom a reply belongs to in a shared mailbox?", "By the identifier of the message sent, which the reply repeats in In-Reply-To or References. If the employer answers without these headers, I assign the reply only if it names the candidate; otherwise I ignore it rather than get it wrong."),
    ("Why not create one mailbox per candidate?", "It is better for privacy and clarity, but creating accounts asks for a phone number each time. The team chose a common mailbox for the application phase, and an individual address as soon as a school answers positively."),
    ("What are the risks of a common mailbox?", "Credibility (two names, one address): solved by never sending two candidates to the same employer. Sending reputation: limited to 30 e-mails a day. Confidentiality: the whole team sees the replies for all the candidates of this mailbox."),
]:
    story.append(KeepTogether([Paragraph(f"<b>{question}</b>", BODY), Paragraph(answer, BODY), Spacer(1, 2)]))

build(sys.argv[1], "One mailbox for several candidates", "ausbildung-bot - Step 8: shared mailbox")
