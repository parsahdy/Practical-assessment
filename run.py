"""Entry point: folder of documents -> raw JSON files -> SQLite database."""
import argparse
import sys
from collections import Counter
from pathlib import Path

from services.database_builder import DEFAULT_DB_PATH, build_database
from services.entity_extractor import extract
from services.document_parser import parse_folder
from services.raw_storage import DEFAULT_OUTPUT_DIR, save_raw_extractions

DEFAULT_CORPUS_DIR = Path(r"D:\python\Practical assessment\corpus")


def run(corpus_dir=DEFAULT_CORPUS_DIR, raw_dir=DEFAULT_OUTPUT_DIR,
        db_path=DEFAULT_DB_PATH) -> dict:
    all_records: list[dict] = []
    extracted: list[str] = []   # documents that were parsed and extracted
    unresolved: list[dict] = []
    failed: list[dict] = []

    # 1) parse each file with its own parser, 2) extract the raw entities
    for document in parse_folder(corpus_dir):
        if not document.ok:
            failed.append({
                "doc": document.name, "stage": "parse",
                "code": document.error_code, "message": document.error_message,
            })
            continue
        try:
            records, document_unresolved = extract(
                document.name, document.text, document.tables
            )
        except Exception as exc:  # one bad document must not stop the others
            failed.append({
                "doc": document.name, "stage": "extract",
                "code": type(exc).__name__, "message": str(exc),
            })
            continue
        all_records.extend(records)
        unresolved.extend(document_unresolved)
        extracted.append(document.name)

    if not extracted:
        raise RuntimeError("no document could be processed; nothing was written")

    # 3) save the untouched raw extractions: one JSON file per document
    written = set(save_raw_extractions(all_records, raw_dir, documents=extracted))
    stale = sorted(p.name for p in Path(raw_dir).glob("*.json") if p not in written)

    # 4) build the clean SQL database from the raw files
    summary = build_database(raw_dir, db_path)

    return {
        "documents_extracted": len(extracted),
        "raw_records": len(all_records),
        "failed": failed,
        "unresolved": unresolved,
        "stale_raw_files": stale,
        "database": summary,
    }


def _print_report(report: dict, raw_dir, db_path) -> None:
    database = report["database"]
    print(f"documents extracted : {report['documents_extracted']}")
    print(f"raw records         : {report['raw_records']}")
    print(f"raw folder          : {raw_dir}")
    print(f"database            : {db_path}")
    for table in (
        "documents", "persons", "organizations",
        "person_organization_relationships",
        "organization_organization_relationships",
    ):
        print(f"  {table}: {database[table]}")

    if report["failed"]:
        print(f"\nfailed documents ({len(report['failed'])}):")
        for item in report["failed"]:
            print(f"  {item['doc']} [{item['stage']}] {item['code']}: {item['message']}")
    if report["unresolved"]:
        reasons = Counter(item["reason"] for item in report["unresolved"])
        print(f"\nunresolved items: {dict(reasons)}")
    if database["skipped_person_records"]:
        reasons = Counter(item["reason"] for item in database["skipped_person_records"])
        print(f"person records without a relation: {dict(reasons)}")
    if database["conflicts"]:
        print(f"conflicting organization values: {len(database['conflicts'])}")
    if report["stale_raw_files"]:
        print(
            "\nwarning: raw files not written in this run (still used for the "
            f"database): {report['stale_raw_files']}"
        )


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Persian text on a Windows console
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    arguments = argparse.ArgumentParser(description=__doc__)
    arguments.add_argument("corpus", nargs="?", default=DEFAULT_CORPUS_DIR,
                           help="folder that contains the documents")
    arguments.add_argument("--raw-dir", default=DEFAULT_OUTPUT_DIR,
                           help="folder for the raw JSON files")
    arguments.add_argument("--db", default=DEFAULT_DB_PATH,
                           help="path of the SQLite database file")
    options = arguments.parse_args(argv)

    try:
        report = run(options.corpus, options.raw_dir, options.db)
    except (NotADirectoryError, FileNotFoundError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _print_report(report, options.raw_dir, options.db)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())