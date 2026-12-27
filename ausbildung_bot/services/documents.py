import re
import string
from dataclasses import dataclass
from pathlib import Path

from .applications import safe_name

MAX_BYTES = 10 * 1024 * 1024
DOCUMENT = re.compile(r"^(\d+)([a-z]?)[_\- ](.+)\.pdf$", re.IGNORECASE)
LABELS = ("Lebenslauf", "Abiturzeugnis", "Schulzeugnis", "Sprachzertifikat", "Praktikumsbescheinigung", "Arbeitszeugnis", "Ausbildungsnachweis", "Motivationsschreiben")
PHOTO_TYPES = {b"\xff\xd8\xff": ".jpg", b"\x89PNG\r\n\x1a\n": ".png"}


class DocumentError(ValueError):
    pass


@dataclass(frozen=True)
class Document:
    name: str
    number: int
    letter: str
    label: str


def parse(name: str) -> Document | None:
    match = DOCUMENT.match(name)
    return Document(name, int(match.group(1)), match.group(2).lower(), match.group(3)) if match else None


def groups(folder: Path) -> list[list[Document]]:
    parsed = (parse(path.name) for path in folder.glob("*.pdf"))
    found = sorted((document for document in parsed if document), key=lambda document: (document.number, document.letter, document.name))
    grouped: dict[int, list[Document]] = {}
    for document in found:
        grouped.setdefault(document.number, []).append(document)
    return list(grouped.values())


def unattached(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.glob("*.pdf") if not parse(path.name))


def target_names(ordered: list[list[str]]) -> list[list[str]]:
    names = []
    for index, labels in enumerate(ordered, start=1):
        letters = string.ascii_lowercase if len(labels) > 1 else [""]
        names.append([f"{index:02d}{letter}_{label}.pdf" for letter, label in zip(letters, labels)])
    return names


def clean_label(label: str) -> str:
    cleaned = safe_name(label.strip())
    if not cleaned:
        raise DocumentError("give the document a name")
    return cleaned


def check_pdf(content: bytes) -> None:
    if len(content) > MAX_BYTES:
        raise DocumentError("the file is larger than 10 MB")
    if not content.startswith(b"%PDF-"):
        raise DocumentError("only PDF files can be attached")


def _rename(folder: Path, current: list[list[Document]], wanted: list[list[str]]) -> None:
    moves = [(doc.name, name) for docs, names in zip(current, wanted) for doc, name in zip(docs, names) if doc.name != name]
    for index, (old, _) in enumerate(moves):
        (folder / old).rename(folder / f".renaming-{index}.pdf")
    for index, (_, new) in enumerate(moves):
        (folder / f".renaming-{index}.pdf").rename(folder / new)


def _arrange(folder: Path, current: list[list[Document]], ordered: list[list[str]]) -> list[list[str]]:
    wanted = target_names(ordered)
    _rename(folder, current, wanted)
    return wanted


def add(folder: Path, content: bytes, label: str, translation_of: int | None = None) -> str:
    check_pdf(content)
    label = clean_label(label)
    folder.mkdir(parents=True, exist_ok=True)
    current = groups(folder)
    ordered = [[document.label for document in group] for group in current]
    if translation_of is not None:
        if not 0 <= translation_of < len(current):
            raise DocumentError("unknown document")
        ordered[translation_of].append(label)
        position = (translation_of, len(ordered[translation_of]) - 1)
    else:
        ordered.append([label])
        position = (len(ordered) - 1, 0)
    staging = folder / ".upload.pdf"
    staging.write_bytes(content)
    wanted = target_names(ordered)
    _rename(folder, current, [names[: len(group)] for names, group in zip(wanted, current)])
    final = wanted[position[0]][position[1]]
    staging.rename(folder / final)
    return final


def _find(current: list[list[Document]], name: str) -> tuple[int, int]:
    for group_index, group in enumerate(current):
        for doc_index, document in enumerate(group):
            if document.name == name:
                return group_index, doc_index
    raise DocumentError("unknown document")


def delete(folder: Path, name: str) -> None:
    current = groups(folder)
    if name in unattached(folder):
        (folder / name).unlink()
        return
    group_index, doc_index = _find(current, name)
    (folder / name).unlink()
    del current[group_index][doc_index]
    current = [group for group in current if group]
    _arrange(folder, current, [[document.label for document in group] for group in current])


def move(folder: Path, name: str, step: int) -> None:
    current = groups(folder)
    group_index, _ = _find(current, name)
    target = group_index + step
    if not 0 <= target < len(current):
        return
    current[group_index], current[target] = current[target], current[group_index]
    _arrange(folder, current, [[document.label for document in group] for group in current])


def replace(folder: Path, name: str, content: bytes) -> None:
    check_pdf(content)
    _find(groups(folder), name)
    staging = folder / ".upload.pdf"
    staging.write_bytes(content)
    staging.replace(folder / name)


def photo(folder: Path) -> str | None:
    return next((path.name for path in sorted(folder.glob("photo.*")) if path.suffix.lower() in (".jpg", ".jpeg", ".png")), None)


def set_photo(folder: Path, content: bytes) -> str:
    if len(content) > MAX_BYTES:
        raise DocumentError("the file is larger than 10 MB")
    suffix = next((suffix for magic, suffix in PHOTO_TYPES.items() if content.startswith(magic)), None)
    if suffix is None:
        raise DocumentError("the photo must be a JPEG or PNG image")
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("photo.*"):
        old.unlink()
    (folder / f"photo{suffix}").write_bytes(content)
    return f"photo{suffix}"

