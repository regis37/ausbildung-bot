"""Deletes the files that sent and rejected applications no longer need, at the end of each run."""
from datetime import date

from ..config import Candidate
from ..services.cleanup import delete_unneeded_files
from .run_log import log


def clean_up_files(candidates: list[Candidate], today: date) -> None:
    for candidate in candidates:
        try:
            result = delete_unneeded_files(candidate, today)
        except Exception as error:  # the run still has its sent lists to write
            log(f"cleanup: {candidate.id}: {type(error).__name__}: {error}, retried next run")
            continue
        if result.cleaned:
            log(f"cleanup: {candidate.id}: unneeded files of {result.cleaned} sent or rejected application(s) deleted, {result.freed / 1_000_000:.1f} MB freed")
        if result.errors:
            log(f"cleanup: {candidate.id}: {len(result.errors)} application(s) not cleaned up, retried next run, e.g. {result.errors[0]}")
