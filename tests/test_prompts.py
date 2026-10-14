import pytest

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
