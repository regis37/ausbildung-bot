import pytest

from ausbildung_bot.catalog import Domain, Occupation, default_search_term, load_catalog, save_catalog
from ausbildung_bot.prompts import InvalidChoice, parse_choices

OPTIONS = ["Bayern", "Sachsen", "Thüringen"]


def test_parse_numbers_and_names():
    assert parse_choices("1, thüringen", OPTIONS, multiple=True) == ["Bayern", "Thüringen"]


def test_parse_all():
    assert parse_choices("all", OPTIONS, multiple=True) == OPTIONS


def test_parse_rejects_unknown_value():
    with pytest.raises(InvalidChoice):
        parse_choices("Berlin", OPTIONS, multiple=True)


def test_single_choice_rejects_several_values():
    with pytest.raises(InvalidChoice):
        parse_choices("1,2", OPTIONS, multiple=False)


def test_default_search_term_strips_gender_suffixes():
    assert default_search_term("Metallbauer/in - Konstruktionstechnik") == "Metallbauer"
    assert default_search_term("Pflegefachmann/-frau") == "Pflegefachmann"


def test_catalog_round_trip(tmp_path):
    path = tmp_path / "occupations.yaml"
    domain = Domain("metal", "Metalworking", [Occupation("Konstruktionsmechaniker/in", "Konstruktionsmechaniker")])
    save_catalog({"metal": domain}, path)
    loaded = load_catalog(path)
    assert loaded["metal"].occupation_names() == ["Konstruktionsmechaniker/in"]
    assert loaded["metal"].search_terms(["Konstruktionsmechaniker/in"]) == ["Konstruktionsmechaniker"]


def test_default_search_term_drops_parentheses():
    assert default_search_term("Pflegefachmann/-frau (Ausbildung)") == "Pflegefachmann"
