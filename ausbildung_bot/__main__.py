import argparse
import sys

import requests

from .api import Job, JobSearchClient
from .config import OUTPUT_DIR, Candidate, load_candidates, load_scoring
from .history import History
from .report import write_report
from .scoring import ScoredJob, score_job


def collect_jobs(client: JobSearchClient, candidate: Candidate, days: int) -> list[Job]:
    unique: dict[str, Job] = {}
    for search in candidate.searches:
        try:
            jobs = client.search(search.query, search.location, search.radius_km, published_within_days=days)
        except requests.RequestException as error:
            print(f"  ! search '{search.query}' failed: {error}")
            continue
        print(f"  - '{search.query}': {len(jobs)} offers")
        for job in jobs:
            unique.setdefault(job.refnr, job)
    return list(unique.values())


def deduplicate(rows: list[tuple[ScoredJob, str]]) -> list[tuple[ScoredJob, str]]:
    seen: set[tuple[str, str, str]] = set()
    unique = []
    for row in rows:
        job = row[0].job
        key = (" ".join(job.employer.lower().split()), " ".join(job.title.lower().split()), job.city.lower())
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


def run_search(args: argparse.Namespace) -> int:
    rules = load_scoring()
    candidates = [c for c in load_candidates() if c.active]
    if args.candidate:
        candidates = [c for c in candidates if c.id == args.candidate]
    if not candidates:
        print("No active candidate found in candidates/*.yaml")
        return 1

    client = JobSearchClient()
    history = History()
    days = args.days or rules.get("published_within_days", 30)
    min_score = rules.get("min_score_to_list", 45)
    fetch_details = rules.get("fetch_descriptions", True) and not args.no_details
    results: dict[str, list[tuple[ScoredJob, str]]] = {}

    for candidate in candidates:
        print(f"\n{candidate.name} ({candidate.domain})")
        jobs = collect_jobs(client, candidate, days)
        fresh = [job for job in jobs if args.all or not history.seen(candidate.id, job.refnr)]
        print(f"  {len(fresh)} new offers to score")
        rows: list[tuple[ScoredJob, str]] = []
        for index, job in enumerate(fresh, start=1):
            prescore = score_job(job, candidate, rules)
            if prescore.excluded:
                history.record(candidate.id, job.refnr, job.employer, 0)
                continue
            if fetch_details:
                job.description = client.fetch_description(job)
                print(f"\r  details {index}/{len(fresh)}", end="", flush=True)
            scored = score_job(job, candidate, rules)
            history.record(candidate.id, job.refnr, job.employer, scored.score)
            if scored.excluded or scored.score < min_score:
                continue
            others = history.other_candidates_at_employer(candidate.id, job.employer)
            note = f"already used for: {', '.join(others)}" if others else ""
            rows.append((scored, note))
        if fresh and fetch_details:
            print()
        rows.sort(key=lambda row: row[0].score, reverse=True)
        rows = deduplicate(rows)
        limit = rules.get("max_offers_per_candidate", 40)
        print(f"  {len(rows)} offers kept (score >= {min_score}), top {min(limit, len(rows))} in main sheet")
        results[candidate.name] = rows[:limit]
        if rows[limit:]:
            results[f"{candidate.name} - more"] = rows[limit:]

    history.save()
    path = write_report(results, OUTPUT_DIR)
    print(f"\nReport: {path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="ausbildung_bot")
    sub = parser.add_subparsers(dest="command", required=True)
    search = sub.add_parser("search", help="find and score apprenticeship offers")
    search.add_argument("--candidate", help="only this candidate id")
    search.add_argument("--days", type=int, help="offers published within N days")
    search.add_argument("--all", action="store_true", help="include offers already seen")
    search.add_argument("--no-details", action="store_true", help="skip fetching full descriptions")
    sub.add_parser("probe", help="check which API endpoints respond")
    args = parser.parse_args()
    if args.command == "search":
        return run_search(args)
    if args.command == "probe":
        for line in JobSearchClient().probe(OUTPUT_DIR):
            print(line)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
