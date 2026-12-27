from datetime import date

import yaml

from ausbildung_bot.config import Domain, _parse_candidate
from ausbildung_bot.services.candidates import NewCandidate, create_candidate, make_candidate_id, validate


def make_new(**overrides) -> NewCandidate:
    values = dict(
        first_name="Anna Lena",
        last_name="Muster",
        domain="nursing",
        german_level="b2",
        earliest_start=date(2027, 4, 1),
        mailbox_provider="gmail",
        mailbox_address="anna@example.org",
    )
    values.update(overrides)
    return NewCandidate(**values)


def test_id_is_lastname_then_firstname_without_accents():
    assert make_candidate_id("Zoé Marie", "Ngo Bâ") == "ngo-ba-zoe-marie"


def test_validation_reports_problems():
    errors = validate(make_new(domain="cooking", german_level="X", mailbox_address="bad"), ["nursing"])
    assert len(errors) == 3


def test_create_candidate_writes_loadable_profile(tmp_path):
    profile, documents = create_candidate(make_new(), tmp_path / "candidates", tmp_path / "documents")
    assert documents.is_dir()
    assert profile.name == "muster-anna-lena.yaml"
    domains = {"nursing": Domain("nursing", "Nursing", ["Pflegefachfrau"], ["Pflegefachmann/-frau"])}
    loaded = _parse_candidate(profile, domains)
    assert [search.query for search in loaded.searches] == ["Pflegefachfrau"]
    assert loaded.occupation_patterns == ["Pflegefachmann/-frau"]
    assert loaded.id == "muster-anna-lena"
    assert loaded.german_level == "B2"
    assert loaded.earliest_start == date(2027, 4, 1)
    assert yaml.safe_load(profile.read_text(encoding="utf-8"))["mailbox"]["provider"] == "gmail"


def test_extra_occupations_add_to_the_domain_for_one_candidate(tmp_path):
    profile, _ = create_candidate(make_new(), tmp_path / "candidates", tmp_path / "documents")
    data = yaml.safe_load(profile.read_text(encoding="utf-8"))
    data["extra_occupations"] = [{"search": "Altenpflegehelfer", "match": "Altenpflegehelfer/in"}]
    profile.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    domains = {"nursing": Domain("nursing", "Nursing", ["Pflegefachfrau"], ["Pflegefachmann/-frau"])}
    loaded = _parse_candidate(profile, domains)
    assert [search.query for search in loaded.searches] == ["Pflegefachfrau", "Altenpflegehelfer"]
    assert loaded.occupation_patterns == ["Pflegefachmann/-frau", "Altenpflegehelfer/in"]
    assert domains["nursing"].occupation_patterns == ["Pflegefachmann/-frau"]


def test_create_candidate_refuses_overwrite(tmp_path):
    create_candidate(make_new(), tmp_path / "c", tmp_path / "d")
    try:
        create_candidate(make_new(), tmp_path / "c", tmp_path / "d")
    except FileExistsError:
        return
    raise AssertionError("expected FileExistsError")
