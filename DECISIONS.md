# Project Decision Log

This document records the major technical and implementation decisions made throughout the assessment project, including initial approaches, alternatives considered, abandoned directions, and the final decisions.

The purpose is to make the development process transparent and explain why the current implementation follows its chosen approach.

---

## 1. Project Setup and Repository Structure

### Project initialization

- The assessment repository was cloned from the original repository.
- The original remote was renamed to `upstream`.
- A private GitHub repository was configured as `origin`.
- The local project uses a virtual environment for dependency isolation.
- Git commits are used to track development incrementally.

### Development approach

The project is being implemented incrementally rather than building the entire pipeline at once.

The main development areas are:

1. Document parsing.
2. Entity extraction.
3. Raw extraction storage.
4. Database construction.
5. Testing and manual validation.
6. Documentation and process recording.

This approach makes it easier to isolate problems and verify each stage before moving to the next one.

---

## 2. Understanding the Corpus and Defining Extraction Scope

### Initial document inspection

All 20 documents in the corpus were manually inspected before implementation.

The documents include:

- PDF files.
- Microsoft Word documents.
- Plain-text files.
- Excel spreadsheets.

The documents contain information about companies, people, corporate positions, appointments, shareholders, auditors, and organizational relationships.

However, not every document contains useful information for the extraction objectives.

### Extraction scope

The following information was selected for extraction.

**Organizations:**

- Organization name.
- Registration number.
- Industry code, when available.
- National identifier.
- Stock symbol.
- Shareholder organizations.

**People:**

- Full name.
- National ID.
- Position or corporate role.
- Appointment date.
- Organization where the person holds the position.
- Organization represented by the person, when available.
- Indicators concerning executive membership in more than one or more than three companies, when explicitly reported.

**Other information:**

- Newspaper names, but only when explicitly mentioned as the official publication reference for a notice.

### Excluded information

The following information was excluded from the extraction scope:

- License numbers.
- Share prices and price changes.
- Registered capital.
- Meeting times and locations.
- Meeting agendas.
- Newspaper names appearing only in document footers.
- Unrelated legal or litigation details.
- Numerical financial statement data.

The exclusion decision was based on relevance to the assessment objectives. Extracting unrelated information would increase implementation complexity and data volume without providing meaningful value for the intended analysis.

---

## 3. Document Parsing

### Parser and extractor separation

The document processing pipeline separates parsing from entity extraction.

The parser is responsible for reading a file and converting its contents into text.

The entity extractor is responsible for identifying relevant information from that text.

This separation allows changes to document-reading logic without requiring corresponding changes to entity-extraction logic.

### Parser selection

Different file formats require different parsing libraries.

The implementation uses format-specific parsing logic:

- PDF: `pdfplumber`
- DOCX: `python-docx`
- Excel: `openpyxl`
- TXT: Python's built-in file and encoding utilities.

### TXT encoding handling

Text files may use different character encodings.

The parser therefore:

1. Reads the file as bytes.
2. Checks for supported Unicode Byte Order Marks.
3. Uses UTF-8 decoding when appropriate.
4. Falls back to CP1256 when UTF-8 decoding fails.
5. Checks for suspicious binary content before treating the file as text.

This approach is intended to handle common Persian text encodings while avoiding silent decoding failures.

### DOCX parsing

The DOCX parser processes paragraphs and tables.

Document body elements are traversed in their XML order so that paragraphs and tables are not unnecessarily separated from their original sequence.

Merged table cells are handled to avoid repeatedly extracting the same underlying cell.

The parser also considers headers and footers.

A limitation remains: some Word elements, such as text boxes, images containing text, and certain embedded objects, may not be represented in the extracted text.

### Excel parsing

The Excel parser iterates through worksheets and their rows.

Cell values are converted to strings, while empty cells are represented as empty strings.

Tabs separate cells, and newline characters separate rows.

The decision was to preserve the spreadsheet's textual content in a simple representation rather than introducing a more complex spreadsheet-specific extraction model.

### PDF parsing

PDF documents can contain both ordinary text and structured tables.

`pdfplumber` was selected because it provides access to text positions and table structures.

The parser attempts to:

- Extract text outside detected tables.
- Detect and extract tables.
- Preserve the approximate reading order.
- Represent table cells using tab-separated text.
- Preserve table cell positions through character spans.

This approach is intended to retain more structural information than simply extracting all PDF text as one continuous string.

### Right-to-left text

Persian documents introduce additional complexity because their visual display order differs from their logical character order.

The implementation includes bidirectional text handling.

This behavior must be validated against actual document samples because bidirectional text transformations do not necessarily reverse every visually ordered PDF extraction correctly.

### TextBuilder and source positions

A text-building utility is used to assemble extracted text from multiple fragments.

It also tracks character positions.

The purpose is to retain references to the original parser-produced text when extracting entities.

A span is represented as:

`(start, end)`

The start position is inclusive, and the end position is exclusive.

Table metadata uses these spans to identify the positions of individual cells in the assembled text.

These positions refer to the parser-generated text, not the original file's byte offsets.

---

## 4. Text Normalization and Source Preservation

### Normalization strategy

Persian documents may contain inconsistent Unicode representations, different character forms, and spelling variations.

Normalization is useful for improving matching and extraction.

However, modifying the original text directly would make it impossible to preserve the exact source representation.

The chosen approach separates:

- Original parser-produced text.
- A normalized copy used for matching and extraction.

This allows the extraction process to benefit from normalization while retaining the original text for provenance.

### Unicode normalization

Unicode normalization is used to make certain character representations more consistent.

Compatibility normalization can improve matching, but it may also remove distinctions that are meaningful in some contexts.

Therefore, normalized text should be treated as a matching representation rather than a replacement for the source text.

### Source preservation

Extracted values should retain their original spelling and formatting whenever possible.

For example, if the source contains an unusual spelling or character sequence, the stored source value should not automatically be replaced with its normalized equivalent.

The extraction process uses source-position information to map matches back to the original parser-produced text.

This helps preserve the original mention while allowing normalized matching.

---

## 5. Entity Extraction

### Initial extraction direction: LLM-based extraction

An LLM-based extraction approach was initially considered.

The idea was to provide document text to a language model and ask it to identify organizations, people, dates, amounts, and relationships.

However, this approach introduces several concerns:

- Additional model dependencies.
- Potential API costs or local hardware requirements.
- Non-deterministic extraction results.
- More complicated validation.
- Difficulty guaranteeing consistent structured output.
- Additional effort required to evaluate extraction accuracy.

Considering the assessment's scope and the need for a reproducible implementation, the approach was reconsidered.

### Final extraction direction: Rule-based extraction

The implementation moved toward regular expressions and rule-based extraction.

The main reasons were:

- Predictable behavior.
- Easier debugging.
- Lower dependency complexity.
- Better control over extraction rules.
- Easier unit testing.
- No external model requirement.

This decision does not imply that rule-based extraction is universally better than LLM-based extraction.

It is a practical choice for the current assessment, where the corpus is limited and extraction behavior needs to be inspectable.

### Extraction organization

The extraction logic is separated into smaller functions responsible for specific tasks.

These include:

- Identifying organization mentions.
- Identifying people.
- Extracting nearby contextual information.
- Detecting likely organization names.
- Identifying the organization associated with a person's position.
- Extracting table headers and mapping columns.
- Extracting structured records from tables.
- Handling text segments outside tables.

This separation makes individual extraction rules easier to understand, test, and improve.

### Prose extraction

Some documents contain information in ordinary paragraphs rather than tables.

The extraction logic therefore examines surrounding text to identify relevant information.

Context windows are used to associate nearby information with detected entities.

For example, a person's name may appear near a national ID, position, appointment date, and organization name.

The extraction logic attempts to identify these relationships without assuming that all information appears in a fixed order.

### Table extraction

Some documents contain structured information in tables.

The extraction logic identifies table headers and maps columns to expected fields.

This is necessary because different documents may use different column names or arrangements.

The table extraction logic also handles rows and cells separately so that structured relationships are not lost unnecessarily.

### Organization associated with a person's position

A person may represent one organization while holding a position in another.

These are two different relationships.

The extraction model therefore distinguishes between:

- The organization where the person holds the position.
- The organization represented by that person, when explicitly stated.

This distinction is important for correctly representing corporate relationships.

### Shareholder organizations

Some documents identify organizations that hold shares in another organization.

These relationships are extracted separately from person-organization relationships.

The direction of the relationship is important:

- Shareholder organization: the organization that owns shares.
- Investee organization: the organization whose shares are owned.

### Cross-document deduplication

The extraction process preserves mentions from individual documents.

It does not attempt to remove repeated mentions across different documents during raw extraction.

For example, if the same person appears in three documents, the raw extraction results should preserve all three observations.

Deduplication and entity resolution belong to the structured-data stage rather than the raw extraction stage.

---

## 6. Raw Extraction Storage

### Raw data and structured data separation

The project separates raw extraction results from cleaned relational data.

The raw output preserves extraction results and their provenance.

The SQL database contains structured, cleaned, and query-ready records.

This separation is intended to prevent database normalization and entity resolution from destroying the original extraction observations.

### JSON output

Raw extraction results are stored as JSON.

The output is designed to preserve information associated with each document, including its source and extraction details.

Keeping documents separate makes it possible to trace extracted information back to its original document.

### Atomic file writing

Raw JSON files are written atomically.

The implementation uses a temporary file followed by an atomic replacement operation.

The purpose is to avoid leaving partially written output files if the writing process fails.

### Idempotency

Running the pipeline multiple times should not create duplicate output records or progressively corrupt existing results.

The pipeline therefore needs deterministic document processing and controlled output replacement.

The intended behavior is that processing the same input corpus repeatedly produces consistent results.

---

## 7. Database Design

The final database design uses SQLite and contains five tables.

The schema separates entities, relationships, and source documents.

### 7.1 `persons`

Stores individual people.

| Column | Type | Constraints |
|---|---|---|
| person_id | INTEGER | PRIMARY KEY |
| full_name | TEXT | NOT NULL |
| national_id | TEXT | UNIQUE, NULL allowed |

**Decisions:**

- `full_name` is not unique because different people may share the same name.
- `national_id` is nullable because some documents may not provide it.
- National IDs are stored as TEXT to preserve leading zeros.
- Corporate positions are not stored directly in this table because a person's role depends on the organization and the relationship being represented.

### 7.2 `organizations`

Stores organizations and their identifying information.

| Column | Type | Constraints |
|---|---|---|
| organization_id | INTEGER | PRIMARY KEY |
| name | TEXT | NOT NULL |
| registration_number | TEXT | NULL allowed |
| industry_code | TEXT | NULL allowed |
| national_identifier | TEXT | UNIQUE, NULL allowed |
| stock_symbol | TEXT | NULL allowed |

**Decisions:**

- Organization names are not unique because spelling variations and duplicate names may occur.
- Registration numbers and industry codes are not assumed to be globally unique.
- National identifiers are unique when available.
- Stock symbols are optional.

Shareholder information is not stored as a column in this table. It is represented through a separate organization-to-organization relationship table.

### 7.3 `person_organization_relationships`

Stores relationships between people and organizations.

| Column | Type | Constraints |
|---|---|---|
| relationship_id | INTEGER | PRIMARY KEY |
| person_id | INTEGER | NOT NULL, FOREIGN KEY |
| organization_id | INTEGER | NOT NULL, FOREIGN KEY |
| role | TEXT | NOT NULL |
| appointed_date | TEXT | NULL allowed |
| represented_organization_id | INTEGER | NULL, FOREIGN KEY |
| source_document_id | INTEGER | NOT NULL, FOREIGN KEY |
| source_position | INTEGER | NULL |

Foreign key references:

- `person_id` → `persons.person_id`
- `organization_id` → `organizations.organization_id`
- `represented_organization_id` → `organizations.organization_id`
- `source_document_id` → `documents.document_id`

**Decisions:**

- `organization_id` identifies the organization where the person holds the position.
- `represented_organization_id` identifies the organization represented by the person, when available.
- `role` describes the person's position.
- `appointed_date` stores the appointment date when available.
- `source_document_id` records where the relationship was observed.
- `source_position` can identify the corresponding location in the parser-produced text.

A person can have multiple roles and relationships with different organizations.

Repeated observations from different documents should not automatically be discarded.

### 7.4 `organization_organization_relationships`

Stores relationships between organizations.

| Column | Type | Constraints |
|---|---|---|
| relationship_id | INTEGER | PRIMARY KEY |
| shareholder_organization_id | INTEGER | NOT NULL, FOREIGN KEY |
| investee_organization_id | INTEGER | NOT NULL, FOREIGN KEY |
| relationship_type | TEXT | NOT NULL |
| source_document_id | INTEGER | NOT NULL, FOREIGN KEY |
| source_position | INTEGER | NULL |

Foreign key references:

- `shareholder_organization_id` → `organizations.organization_id`
- `investee_organization_id` → `organizations.organization_id`
- `source_document_id` → `documents.document_id`

**Decisions:**

The relationship is directional.

For example, if Organization A owns shares in Organization B:

- A is the shareholder.
- B is the investee.

The `relationship_type` field identifies the relationship, such as `shareholder`.

This design supports multiple types of relationships between organizations without adding a separate column for every possible relationship.

### 7.5 `documents`

Stores source document information.

| Column | Type | Constraints |
|---|---|---|
| document_id | INTEGER | PRIMARY KEY |
| file_name | TEXT | NOT NULL, UNIQUE |
| file_type | TEXT | NOT NULL |

The documents table provides a reference for the source of extracted relationships.

It also allows the database to distinguish between observations originating from different files.

### Relationship cardinalities

The final schema represents the following relationships:

- Person ↔ Organization: Many-to-Many through `person_organization_relationships`.
- Organization ↔ Organization: Many-to-Many through `organization_organization_relationships`.
- Document → Relationship observations: One-to-Many.

### Database implementation considerations

- SQLite is sufficient for the assessment.
- `INTEGER PRIMARY KEY` is used for generated identifiers.
- IDs and date values are stored as TEXT where appropriate.
- Foreign key enforcement must be enabled for each SQLite connection using `PRAGMA foreign_keys = ON`.
- Relationship records should not have restrictive uniqueness constraints that prevent preserving repeated observations from different source documents.
- Source documents must be inserted before relationship records that reference them.

The schema focuses on the information required by the assessment rather than attempting to model every possible corporate or financial relationship.

---

## 8. Testing and Validation

Testing is performed incrementally.

Parser tests verify that different file formats can be read and converted into text.

Extractor tests verify that relevant entities and relationships can be identified from representative text and table structures.

Tests are updated when extraction behavior changes.

The purpose of these tests is to catch regressions and ensure that improvements to one extraction rule do not unintentionally break existing behavior.

Automated tests do not replace manual verification against the original documents.

The final `CHECK.md` must document manual comparisons between actual document contents and program output.

---

## 9. Assessment Documentation and Process Record

The project includes the following documentation:

### `UNDERSTANDING.md`

Records the initial understanding of the corpus, extraction scope, exclusions, rationale, and questions identified before implementation.

### `DECISIONS.md`

Records technical decisions, alternative approaches, and changes made during development.

### `CHECK.md`

Records manual validation results, including:

- Per-document extraction comparisons.
- Missed and incorrect extractions.
- Extraction totals by entity type.
- Reasons for representative extraction errors.
- Documents that could not be processed.
- Documents that could not be associated with an organization.

### `ai-chats/`

Contains relevant AI-assisted development conversations in Markdown format.

### Git history

Incremental commits provide a record of implementation progress and major changes.

### Final recording

A short recording will explain at least one important technical decision and one mistake encountered during implementation.

---

## 10. Current Project Direction

The current implementation follows these principles:

1. Inspect documents before defining extraction rules.
2. Keep parsing and extraction responsibilities separate.
3. Support the file formats present in the corpus.
4. Preserve parser-produced source text and provenance.
5. Use rule-based extraction for the current assessment.
6. Keep raw extraction results separate from cleaned SQL data.
7. Preserve document-level observations instead of prematurely deduplicating them.
8. Represent people and organizations as separate entities.
9. Represent corporate relationships through dedicated relationship tables.
10. Make the pipeline reproducible and idempotent.
11. Validate extraction results against the original documents.

These decisions are specific to the current assessment and may be revisited if the corpus, requirements, or expected scale changes.