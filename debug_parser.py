import sys
from services.document_parser import parse_folder

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
wanted = set(sys.argv[2:])
for doc in parse_folder(sys.argv[1]):
    if wanted and doc.name not in wanted:
        continue
    print("=" * 20, doc.name, "ok" if doc.ok else doc.error_code)
    print("tables:", len(doc.tables))
    for number, table in enumerate(doc.tables):
        print(f"-- table {number}: {len(table)} rows")
        for row in table[:4]:
            print([doc.text[s:e] for s, e in row])
    print(repr(doc.text[:600]))
