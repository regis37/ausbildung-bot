class Message(str):
    """An English text with its values filled in. It remembers its pattern, so the web app can translate it.

    A value that has to be translated too (the name of a state) is a Message itself."""
    pattern: str
    values: dict

    def __new__(cls, pattern: str, /, **values) -> "Message":
        message = super().__new__(cls, pattern.format(**values) if values else pattern)
        message.pattern, message.values = pattern, values
        return message
