import dns.exception
import dns.resolver
import pytest

from ausbildung_bot.integrations.mail import domain_receives_mail


class Record:
    def __init__(self, exchange):
        self.exchange = exchange


def fake_dns(monkeypatch, answers):
    """answers: record type -> list of records, or an exception class to raise."""
    def resolve(self, domain, record_type):
        answer = answers.get(record_type, dns.resolver.NoAnswer)
        if isinstance(answer, type) and issubclass(answer, Exception):
            raise answer()
        return answer
    monkeypatch.setattr(dns.resolver.Resolver, "resolve", resolve)


@pytest.mark.parametrize("answers, expected", [
    ({"MX": [Record("mx.pflegedienst-hassel.de.")]}, True),
    ({"MX": dns.resolver.NXDOMAIN}, False),  # « …deexterner »: the domain does not exist
    ({"MX": [Record(".")]}, False),  # null MX: the domain says it takes no mail
    ({"A": [object()]}, True),  # no MX but an address: mail goes there
    ({}, False),
    ({"MX": dns.exception.Timeout}, None),  # DNS down: unknown, not a reason to skip
])
def test_domain_receives_mail(monkeypatch, answers, expected):
    fake_dns(monkeypatch, answers)
    assert domain_receives_mail("info@pflegedienst-hassel.de") is expected
