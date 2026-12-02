import json
import os
import tempfile
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

DEFAULT_OUTPUT_DIR = Path(r"D:\python\Practical assessment\data\raw_extractions")


def save_raw_extractions(
    records: Iterable[dict],
    output_dir: str | Path = DEFAULT_OUTPUT_DIR,
    documents: Iterable[str] = (),
) -> list[Path]:
    """Save raw records as one JSON file per document and return the file paths.

    records:   extractor output; each record has a "doc" key.
    documents: names of all successfully parsed documents. A document with no
               records still gets a file containing [], so that a result left
               by an earlier run can never survive.

    Idempotent: a file is always rewritten completely, never appended to.
    """
    by_document: dict[str, list[dict]] = defaultdict(list)
    for name in documents:
        by_document[name]  # makes sure the document gets a file
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("doc"), str):
            raise ValueError(f"record without a valid 'doc' field: {record!r}")
        by_document[record["doc"]].append(record)

    folder = Path(output_dir)
    folder.mkdir(parents=True, exist_ok=True)

    paths = []
    for name, items in by_document.items():
        path = folder / f"{name}.json"  # doc_14.pdf -> doc_14.pdf.json
        content = json.dumps(items, ensure_ascii=False, indent=2) + "\n"
        _write_atomically(path, content.encode("utf-8"))
        paths.append(path)
    return paths


def _write_atomically(path: Path, data: bytes) -> None:
    """Write to a temporary file, then replace the target in one step."""
    if path.exists() and path.read_bytes() == data:
        return  # nothing changed
    handle, temp_name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as temp_file:
            temp_file.write(data)
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise