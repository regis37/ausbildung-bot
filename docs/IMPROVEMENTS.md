# Improvements

Known points that work well enough for now, to handle later. Take one, fix it on its own branch or commit, then remove it here and add a line to [PROGRESS.md](PROGRESS.md).

| Noted | What happens | Where | Idea |
|---|---|---|---|
| 2026-12-28 | **Two applications to one employer from a shared mailbox.** An approved priority letter waits (daily limit). Meanwhile the bot applies to a job board ad of the same employer, at another address, for the same candidate. The priority letter still goes out at the next run. Only the applications of the *other* candidates of the mailbox stop it. | `send_priority_letters` in `worker/auto.py`, `pick_offers` in `services/offer_choice.py` | Hold the letter, or warn, when the candidate applied there after the approval; or let `pick_offers` skip the employers of the priority list, not only their addresses. |
| 2026-12-28 | **A mail that surely did not leave counts as "may have left".** When the connection breaks before the content is handed over (`MAIL FROM` or `RCPT TO`), the application stays "sending" until a person answers in the app. Before the content, a retry would be safe. | `_hand_over` in `integrations/mail.py` | Call `mail()`, `rcpt()` and `data()` one by one, and raise `DeliveryUnknown` only from `data()` on. |
