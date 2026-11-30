# Practical assessment — Data & AI Engineer

## The problem

The `corpus` folder holds **20 Persian documents** from two public sources: corporate disclosures (PDF and a few other files) and official gazette notices (text). Several of the companies in them are connected to each other; a few documents belong to none of them. Formats, spelling and quality are deliberately uneven.

We want to know **which organisations, people, dates and amounts** appear in these documents and **who is connected to whom**, well enough to answer it with a query. What exactly is worth extracting, by what method, and what should be left aside, is your decision.

**The road to the answer matters more to us than the answer.** An unfinished solution that is honestly checked is worth more than a finished one that is not.

## Deliverables

Everything in **one Git repository**:

1. **`UNDERSTANDING.md`** — half a page at most, **committed before any code**. Look at the files yourself and write: what is in these 20 files, what you will extract and why, what you will leave aside, and the three questions you would ask us before starting.
2. **The program** — a script we can run with one command (for example `python run.py corpus/`) that does three things in order:
   - **reads** the 20 files;
   - **saves the raw extractions**, each value with its provenance (which file, where in it), as plain **JSON files** in a folder — one file per document is fine. If you already use MongoDB you may store them there instead, but it is not required;
   - **builds SQL tables** of your own design from those raw extractions: at least an organisations table, a people table and a "who is connected to whom" table. **SQLite is enough** (it is built into Python; the whole database is one file). PostgreSQL or SQL Server only if you already have one.

   **You do not need to install anything beyond Python.** Extraction method is free: rules and regex, a pre-trained NER model, a language model, or a mix. **We do not expect you to train a model**; 20 documents are not enough for that. Running the program twice must not duplicate data.

   *About the two storage layers.* They have different jobs:

   - **Raw layer (JSON files or MongoDB)** — one record per document, holding exactly what your extractor found, untouched: the text as it appears in the file, the type you assigned (organisation, person, date, amount…), and where it came from. For example, one entry might be: `{"doc": "doc_19.txt", "type": "person", "text": "منصور سلطاني", "position": 210}`. Nothing is cleaned or merged here. This is what lets you re-check or re-run without reading the PDFs again, and it keeps the original spelling as evidence.
   - **SQL layer (SQLite)** — the clean, de-duplicated version made for querying. Roughly: one row per organisation (keyed on its national ID when the documents give one, with every spelling of its name kept), one row per person (with the national code when given), and one row per relation (who, in what role, at which organisation, on what date, according to which document). The test of a good design: a question like *"which people appear in more than one organisation?"* should be one `SELECT`.
   - Creating the SQLite database is two lines of Python: `import sqlite3` and `sqlite3.connect("entities.db")`. The file it creates is the database; we open it the same way.

   The table design is yours. Say in `UNDERSTANDING.md` or a short `README.md` what each table holds and why.
3. **`CHECK.md`** — for each file, write what is really in it (yourself, by reading it), what your program found, what it got wrong and what it missed. Then totals per type (organisation, person, date, amount) and **three wrong extractions** with the reason each failed. If a file cannot be processed or cannot be tied to a company, say so; that is a correct answer.
4. **Process record**:
   - `ai-chats/` — the full export of every conversation you had with an AI tool, saved as **`.md` files**, one file per conversation (copy the conversation into a text file and name it after the tool and the date, for example `chatgpt-2026-11-26.md`);
   - `DECISIONS.md` — a dated log: what you tried, what did not work, what you checked and how;
   - a real Git history — small commits as you go, not one commit at the end;
   - a **3-minute recording** (video or audio, link; a phone is fine) in which you explain one decision and one place where you were wrong.

## Deadline

**72 hours** after receiving the email. More work earns no more credit.

## Use of AI

Allowed and expected. The one condition is **transparency**: attach the conversations and note in `DECISIONS.md` where you checked and corrected the tool's output. Hiding AI use is the only AI-related error.

## Submission

Reply to the email the task came from, in one of two ways:

- a **private** repository on **GitHub**, shared with our account **`sosaconf`** (email `sosaconf@gmail.com`): open your repository → *Settings* → *Collaborators* → *Add people* → enter `sosaconf` or `sosaconf@gmail.com` → choose our account → *Add*. On a repository under your personal account GitHub offers no access level and that is fine (we only read and never push); if the repository belongs to an organisation, choose *Read*. Then reply with the repository link; or
- a **zip of your project folder that includes the hidden `.git` folder** (so the commit history is kept), attached to your reply to the same email. If the zip is larger than 20 MB, put it on a file-sharing link and send the link instead.

Before you send the link, make sure every commit has been pushed; we can only see what is on the server, and a history that stops early reads as unfinished work.

**Do not fork our task repository** on GitHub: a fork of a public repository is always public. Create a new **private** repository of your own and copy the files into it. Please do not make your repository public. The documents are public disclosures and contain nothing confidential; your work remains yours.
