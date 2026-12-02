# Understanding

## Corpus Overview
The corpus contains 20 Persian documents in PDF, Word, Excel, and plain-text formats. The documents cover corporate disclosures and official gazette notices, including board appointments, CEO changes, capital increases, shareholder meetings, auditor appointments, and securities-related announcements. Their layouts vary between structured tables and unstructured text. One Excel document contains primarily numerical financial statements, such as assets, liabilities, and shareholders' equity.

## Data to Extract
Organisations: Name, registration number, industry code (when available), national identifier, stock symbol, and shareholder organisations (companies that hold shares in the organisation).

**People:** Full name, national ID, position, appointment date (meeting resolution date), the organisation they represent, the company in which they hold the position, and indicators showing whether they hold executive positions in more than one or more than three companies.

These fields support identifying organisations and individuals and discovering relationships between companies, representatives, board members, shareholders, and auditors. Newspaper names should only be retained when explicitly designated as the official publication reference.

## Data to Exclude
Licence numbers, share prices and price changes, registered capital amounts, meeting times and locations, meeting agendas, publication footer details, unrelated legal information, and numerical financial statement data such as assets and liabilities.

## Selection Rationale
The selected fields directly support the main objective: discovering relationships between organisations and between people and organisations. They also provide relevant attributes for the planned database structure. Other information is excluded because it offers little value for this objective while increasing raw-data volume and database storage and management overhead.

## Questions Before Implementation
1. Should repeated appointments of the same person to the same position be retained as separate records?
2. How should relationships be handled when a person or organisation is mentioned without a national identifier or registration number?
3. Should shareholder, auditor, and company-representative relationships all be treated as equally important extraction targets?