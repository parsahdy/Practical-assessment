# Database design

The raw JSON files in data/raw_extractions are never changed. `database_builder.py`
rebuilds the whole SQLite file (entities.db) from them in one transaction, so
running it twice gives the same database.

| Table | Holds | Why |
|---|---|---|
| documents | one row per source file | relations store a document id instead of repeating the file name |
| persons | identity only: name, national code | a role depends on the company, so it is not stored here |
| organizations | identity only: name, registration number, industry code, national ID, stock symbol | one row per company |
| organization_names | every spelling of an organization's name | the same company is written differently across documents |
| person_organization_relationships | who, which role, at which organization, on what date, representing which organization, according to which document and position | answers "who is connected to whom" |
| organization_organization_relationships | source holds shares of / audits / inspects target; relationship_type and role say which.

Cleaning rules: Arabic and Persian letter variants and digits are unified;
organizations are keyed on their 11-digit national ID, people on their 10-digit
national code; without an ID, records are matched on the normalized name.