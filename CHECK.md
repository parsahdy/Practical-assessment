# CHECK.md

## 1. Execution Summary

The extraction pipeline was executed using:

```powershell
python run.py
```

The program completed extraction and database construction for the supported documents.

### Execution results

| Metric | Result |
|---|---:|
| Total corpus documents | 20 |
| Successfully extracted documents | 18 |
| Failed documents | 2 |
| Raw extraction records | 110 |
| Organizations in database | 60 |
| Persons in database | 15 |
| Person–organization relationships | 15 |
| Organization–organization relationships | 6 |

### Failed documents

Two documents could not be processed:

| Document | Stage | Error | Explanation |
|---|---|---|---|
| `doc_03.xls` | Parsing | `UNSUPPORTED_TYPE` | The current implementation does not support the legacy `.xls` format. |
| `doc_08.pdf` | Parsing | `NO_TEXT` | No extractable text was found. The document may be scanned or contain no usable text layer. |

These documents were not included in the 18 successfully extracted documents.

The raw extraction output was saved in:

```text
data/raw_extractions/
```

The SQLite database was saved in:

```text
data/entities.db
```

---

## 2. Extraction Quality Review

The following examples were manually compared against the extracted records and the expected document content.

### 2.1 Incorrect organization extractions

The following records from `doc_01.docx` were incorrectly classified as organizations:

| Extracted text | Position | Problem |
|---|---:|---|
| `سازمان مورد بررسی قرار گرفت` | 280 | A sentence fragment, not an organization name. |
| `سازمان بلامانع` | 523 | A sentence fragment, not an organization name. |
| `شرکت	محل پذیرش	تعداد` | 689 | Table header text, not an organization name. |
| `شرکت یا طرح مرتبط` | 1954 | A generic table label, not a specific organization. |

These errors indicate that the organization extraction rules can identify organization-related keywords without sufficiently verifying whether the surrounding text represents an actual organization name.

The first two examples suggest that the presence of the word `سازمان` can trigger extraction even when it appears in ordinary prose.

The last two examples indicate that table headers and generic labels can also be incorrectly treated as organization names.

### 2.2 Correct organization extractions

The following examples were correctly extracted:

| Document | Extracted organization name | Position |
|---|---|---:|
| `doc_01.docx` | `شرکت تأمین سرمایه سپهر` | 1405 |
| `doc_06.pdf` | `ﺷﺮﮐﺖ ﭘﺨﺶ داروﻳﻲ اﮐﺴﯿﺮ` | 55 |
| Not specified in the supplied execution details | `شرکت  تأمین سرمایه کاردان` | 13 |

These examples show that the extractor can identify organization names in both Word and PDF documents.

The second example also demonstrates that extracted text may contain presentation-form characters or other Unicode variations. The extractor currently preserves the extracted representation rather than necessarily converting every name into a canonical form.

---

## Initial Manual Validation Report

This section summarizes the first manual review of the extraction output. The review identified recurring false positives, missed entities, incorrect field associations, and limitations in handling tabular data.

### 1. Incorrect Extractions

At least 27 incorrect or malformed organization extractions were identified in the reviewed examples.

The main error patterns were:

- **Generic text extracted as organization names:** Phrases such as "سازمان بورس و اوراق بهادار تصميمات ذيل اتخاذ شد", "شرکت معتبر خواهد بود", and "شرکت مطابق اساسنامه" were incorrectly classified as organizations.
- **Table headers extracted as organization names:** Examples include "شرکت محل پذیرش تعداد" and "شرکت یا طرح مرتبط".
- **Concatenated or duplicated cells:** Some PDF table cells were merged into a single organization name. In other cases, the same organization name was extracted twice because it appeared in adjacent columns.
- **Incomplete organization names:** For example, the organization name in `doc_04.pdf` and `doc_12.pdf` included text from an adjacent cell.

These issues were observed in `doc_01`, `doc_02`, `doc_04`, `doc_05`, `doc_07`, `doc_09`, `doc_10`, `doc_11`, `doc_12`, `doc_13`, `doc_14`, `doc_18`, `doc_19`, and `doc_20`.

### 2. Missing Entities and Attributes

The review also identified several important omissions:

- **People missing from tables:** Names and related information in management tables were not extracted in `doc_05`, `doc_09`, `doc_14`, and `doc_16`. In `doc_19`, several people appointed as board members and their national IDs were also missed.
- **Incorrect role assignment:** In `doc_15`, people appointed as members of the general assembly's board of directors were assigned company roles, although the document only identified them as meeting officials.
- **Missing organization identifiers:** Some organization national identifiers were not extracted, particularly when introduced by abbreviations such as "ش م". In `doc_20`, an organization's national identifier was present but remained missing from the output.
- **Missing person national IDs:** In `doc_10`, the abbreviation "ک م" preceding a person's national ID was not recognized.
- **Incomplete organization extraction:** In `doc_13`, the company's national identifier and other available attributes were missed, and its name was not fully extracted.

### 3. Relationship Extraction Limitations

An important limitation was discovered in the original relationship model: organization-to-organization relationships had effectively been reduced to shareholding relationships.

However, the documents contain other relationship types, including:

- Main auditor and alternate auditor relationships (`doc_07`, `doc_10`, and `doc_18`).
- Organizations acting as legal representatives of board members.
- Shareholder relationships, which were successfully extracted in the reviewed example from `doc_15`.

For example, `doc_07` identifies two auditing institutions as the main and alternate auditors of another company. Their names were extracted, but their roles in relation to that company were not.

This indicates that organization relationships should support different relationship types rather than only shareholding.

### 4. File-Level Review Summary

| File | Main findings |
|---|---|
| `doc_01.docx` | Five false-positive organization extractions. |
| `doc_02.txt` | Incorrect organization name and incorrect organization association for extracted people. |
| `doc_04.pdf` | Organization name merged with adjacent table content. |
| `doc_05.txt` | False-positive organization name; CEO information missing from a table. |
| `doc_07.txt` | False-positive organization names; auditor relationships missing. |
| `doc_09.pdf` | False-positive organization name, duplicated table-cell values, and missing people from a management table. |
| `doc_10.txt` | False-positive organization names; organization and person identifiers missed; auditor relationship missing. |
| `doc_11.txt` | One false-positive organization extraction; the remaining reviewed output was reported as correct. |
| `doc_12.pdf` | Organization name merged with adjacent table content. |
| `doc_13.pdf` | Incomplete organization extraction and missing available organization attributes. |
| `doc_14.pdf` | False-positive and duplicated organization extractions; people in the management table were missed. |
| `doc_15.pdf` | Meeting officials were assigned company roles incorrectly; shareholder extraction was successful in the reviewed example. |
| `doc_16.pdf` | CEO information missing from a table. |
| `doc_18.txt` | False-positive organization names and missing auditor relationships. |
| `doc_19.txt` | False-positive organization name; several board members and their representative organizations were missed. |
| `doc_20.txt` | False-positive organization names and a missing organization national identifier. |

### 5. Main Error Categories

The reviewed examples reveal four recurring weaknesses:

1. **Entity recognition:** Generic phrases and table headers are sometimes classified as organization names.
2. **Table extraction:** Information in PDF and text-based tables is frequently incomplete, duplicated, or incorrectly combined.
3. **Attribute recognition:** Identifiers introduced by abbreviations are not consistently recognized.
4. **Relationship modeling:** The current extraction logic does not adequately represent all organization-to-organization relationships or distinguish meeting roles from company positions.

This was an initial manual review, not a complete verification of every extracted record in all 20 documents. The findings above are limited to the files and examples examined in this review.

## 3. Database Results

The database contains the following records after execution:

| Table | Number of records |
|---|---:|
| `documents` | 18 |
| `persons` | 15 |
| `organizations` | 60 |
| `person_organization_relationships` | 15 |
| `organization_organization_relationships` | 6 |

The database contains more organization records than person records. However, the organization count should not be interpreted as the number of correctly identified unique organizations.

The incorrect extractions described above indicate that at least some organization records may represent sentence fragments or generic table labels rather than actual organizations.

A further entity-resolution and extraction-quality review is therefore necessary before treating the database organization count as an accurate count of real organizations.

---

## 4. Unresolved Items

The program reported the following unresolved extraction items:

| Unresolved category | Count |
|---|---:|
| `name_not_found` | 4 |
| `shareholder_type_unknown` | 1 |

These items indicate that some extracted information could not be fully resolved into the expected structured representation.

The program also reported:

| Category | Count |
|---|---:|
| Person records without a relationship (`no_role`) | 3 |

These three person records were extracted without an associated role or person–organization relationship.

They should not automatically be considered incorrect person extractions. A person may be mentioned in a document without holding a position or having an explicitly stated organizational relationship.

---

## 5. Per-Document Review Status

The available manual comparison examples and execution results provide the following document-level evidence:

| Document | Program result | Manual review findings |
|---|---|---|
| `doc_01.docx` | Successfully processed | Both correct and incorrect organization extractions were identified. Four false organization records are documented in Section 2.1. |
| `doc_06.pdf` | Successfully processed | A correct organization extraction was identified. |
| `doc_03.xls` | Failed | Not processed because the legacy `.xls` format is unsupported. |
| `doc_08.pdf` | Failed | No extractable text was found. |

The execution summary confirms that 18 documents were processed successfully and two failed.

Detailed manual comparison results for the other 16 successfully processed documents were not available in the execution information used to prepare this report. Their individual extraction accuracy, missed entities, and document-specific findings are therefore not claimed here.

---

## 6. Extraction Totals and Limitations

The execution summary provides the number of records stored in each database table, but it does not provide a complete breakdown of raw extraction records by entity type.

The following figures are confirmed:

| Entity or relationship type | Available count |
|---|---:|
| Raw extraction records, all types | 110 |
| Persons stored in the database | 15 |
| Organizations stored in the database | 60 |
| Person–organization relationships | 15 |
| Organization–organization relationships | 6 |

The exact number of extracted dates and amounts is not available in the supplied execution summary.

Furthermore, database record counts and raw extraction record counts represent different stages of the pipeline. They should not be treated as interchangeable.

The current report therefore does not claim that 60 organizations were all correctly identified, or that all expected dates and amounts were successfully extracted.

---

## 7. Unprocessable and Unassociated Documents

### Unprocessable documents

Two documents could not be processed:

- `doc_03.xls`: Unsupported legacy Excel format.
- `doc_08.pdf`: No extractable text found.

These documents are explicitly excluded from the successful extraction count.

### Documents without an associated organization

The supplied execution summary does not identify which documents contain no associated organization.

Therefore, no document is classified as unassociated solely on the basis of the available execution output.

This distinction is important: a document may be successfully parsed and contain extractable information while still having no identifiable organization associated with it.

---

## 8. Main Observations

The execution demonstrates that the pipeline can process multiple supported document formats, produce raw extraction records, and populate a relational SQLite database.

However, the manual examples reveal several limitations:

1. **False-positive organization extraction:** Generic phrases containing words such as `شرکت` or `سازمان` may be incorrectly classified as organization names.

2. **Table-header extraction:** Column headings and generic table labels may be extracted as entities.

3. **Name normalization:** Persian Unicode presentation forms and spacing variations can result in different textual representations of organization names.

4. **Incomplete entity resolution:** Some extracted names or shareholder relationships remain unresolved.

5. **Incomplete document coverage:** Two documents could not be processed because of format and text-extraction limitations.

6. **Missing relationship information:** Three person records were extracted without an associated role.

Overall, the pipeline successfully processed 18 out of 20 documents, generated 110 raw extraction records, and populated the database. Nevertheless, the documented false positives and unresolved items show that successful execution does not necessarily mean that all extracted entities are accurate or complete.