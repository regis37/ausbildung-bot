from datetime import date


class InvalidChoice(ValueError):
    pass


def ask(label: str, default: str | None = None, required: bool = False) -> str:
    suffix = f" [{default}]" if default else ""
    while True:
        value = input(f"{label}{suffix}: ").strip()
        if not value and default is not None:
            return default
        if value or not required:
            return value
        print("  This field is required.")


def print_options(options: list[str]) -> None:
    width = len(str(len(options)))
    for index, option in enumerate(options, start=1):
        print(f"  {index:>{width}}. {option}")


def parse_choices(value: str, options: list[str], multiple: bool) -> list[str]:
    value = value.strip()
    if not value:
        return []
    if multiple and value.lower() == "all":
        return list(options)
    lookup = {option.lower(): option for option in options}
    chosen: list[str] = []
    for token in [part.strip() for part in value.split(",") if part.strip()]:
        if token.isdigit() and 1 <= int(token) <= len(options):
            option = options[int(token) - 1]
        elif token.lower() in lookup:
            option = lookup[token.lower()]
        else:
            raise InvalidChoice(token)
        if option not in chosen:
            chosen.append(option)
    if not multiple and len(chosen) > 1:
        raise InvalidChoice(value)
    return chosen


def choose(label: str, options: list[str], default: str | None = None, required: bool = True) -> str | None:
    print(f"{label}:")
    print_options(options)
    while True:
        value = ask("Choose a number", default, required=required and default is None)
        try:
            chosen = parse_choices(value, options, multiple=False)
        except InvalidChoice as error:
            print(f"  '{error}' is not in the list.")
            continue
        if chosen or not required:
            return chosen[0] if chosen else None
        print("  This field is required.")


def choose_many(label: str, options: list[str], default: list[str] | None = None, required: bool = False) -> list[str]:
    print(f"{label}:")
    print_options(options)
    default_text = ",".join(str(options.index(item) + 1) for item in default or [] if item in options) or None
    while True:
        value = ask("Choose numbers separated by commas, 'all', or leave empty", default_text)
        try:
            chosen = parse_choices(value, options, multiple=True)
        except InvalidChoice as error:
            print(f"  '{error}' is not in the list.")
            continue
        if chosen or not required:
            return chosen
        print("  Choose at least one option.")


def ask_list(label: str, default: list[str] | None = None) -> list[str]:
    default_text = ", ".join(default) if default else None
    value = ask(f"{label} (comma-separated)", default_text)
    return [item.strip() for item in value.split(",") if item.strip()]


def ask_date(label: str) -> date | None:
    while True:
        value = ask(f"{label} (YYYY-MM-DD, empty if unknown)")
        if not value:
            return None
        try:
            return date.fromisoformat(value)
        except ValueError:
            print("  Invalid date, expected format YYYY-MM-DD.")
