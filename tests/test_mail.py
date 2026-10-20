from email.message import EmailMessage

from ausbildung_bot import mail


class FakeImap:
    def __init__(self, drafts):
        self.drafts = drafts
        self.deleted = []
        self.expunged = False

    def select(self, folder):
        return "OK", [b"1"]

    def search(self, charset, *criteria):
        return "OK", [b" ".join(str(i).encode() for i in self.drafts)]

    def fetch(self, number, query):
        subject = self.drafts[int(number)]
        header = EmailMessage()
        header["Subject"] = subject
        return "OK", [(b"1", bytes(header))]

    def store(self, number, op, flags):
        self.deleted.append(int(number))

    def expunge(self):
        self.expunged = True


def test_only_drafts_with_same_subject_are_removed():
    imap = FakeImap({1: "Bewerbung als Anlagenmechaniker – Größe", 2: "Andere Bewerbung"})
    removed = mail._remove_matching_drafts(imap, '"Drafts"', "info@firma.de", "Bewerbung als Anlagenmechaniker – Größe")
    assert removed == 1
    assert imap.deleted == [1]
    assert imap.expunged


def test_password_key():
    assert mail.password_key("zebaze-ela-vanique") == "MAIL_PASSWORD_ZEBAZE_ELA_VANIQUE"
