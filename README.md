# QDB Mapping & Catalog Impact Reporting

A desktop application that connects catalog mapping progress with vehicle application data, helping a team understand what is complete, what still needs attention, and where the remaining work could have the greatest impact.

The application brings data collection, SQL analysis, Excel reporting, and progress communication into one workflow.

**Python · SQL Server · Playwright · Desktop Automation**

## The Business Problem

Automotive catalogs contain notes that describe conditions affecting whether a part fits a vehicle. These notes may express the same condition in different ways, such as “w/ A.C.” and “With Air Conditioning.”

**QDB, the Qualifier Database, provides standardized descriptions and identifiers for these conditions.** Mapping catalog notes to QDB helps companies exchange fitment information more consistently. [About QDB](https://www.autocare.org/data-and-information/data-standards/databases/qualifier-database-qdb)

As this mapping work progresses, the team needs to answer more than “How many notes have we mapped?”

Some tags appear across many vehicle applications. Others have no matching applications in the dataset being analyzed. The same text can also have different mapping statuses in different categories.

A single completion percentage can hide those differences.

The challenge was to connect the mapping list with application data so the team could see both **progress and practical impact**.

## What I Built

I built a Windows desktop application that retrieves mapping information from the product information management system, analyzes it against vehicle application data in SQL Server, and generates reports for review.

From one **Run Report** action, the application:

1. Collects the current mapping information across PIM categories.
2. Refreshes a validated reporting snapshot in SQL Server.
3. Finds where the tags appear in vehicle applications.
4. Calculates current progress and potential application coverage.
5. Creates an Excel workbook with summary and detailed results.
6. Prepares a progress email for the user to review before sending.

The application reports on existing mappings. It does not make mapping decisions or change mappings in PIM.

## See the Workflow

![The internal QDB mapping report application](images/app-live.png?v=clean-capture-20261208)

![Email review showing actual aggregate mapping results](images/email-live.png?v=clean-capture-20261208)

These screenshots show a completed real run: PIM collection, SQL refresh, VIO impact analysis, verified Excel export, and email review. The email summary uses the actual results of that run. Figures have not been adjusted. Connection details, local paths, and recipients are hidden in the screenshot view, and email sending is disabled in that view.

**Downloadable examples use a separate fictional dataset.** No live report exports or underlying company data are provided as downloadable samples. [About the screenshots and demo data](docs/sample-data.md)

## How It Works

### Collect the Current Mapping Picture

The application opens a browser, signs into PIM, and retrieves the mapping records across its configured categories.

It gathers both the mapping status and the associated QDB details. These records are combined into one dataset, giving the reporting process a consistent starting point.

The collected data is checked before replacing the SQL reporting snapshot. If collection is incomplete or validation fails, the existing snapshot is preserved.

### Connect Tags to Vehicle Applications

SQL then searches the application dataset for the collected tag text.

This establishes which tags appear in applications, which descriptions they affect, and how frequently they occur.

Each text-and-category combination remains a separate mapping item. For example, “Early” in the **Note** category can be mapped while “Early” in **Split Year** still needs work. Keeping those records separate prevents one completed mapping from hiding another incomplete one.

The analysis also accounts for overlap. Several tags may affect the same application row, so overall coverage counts that row only once.

### Turn the Results Into Useful Reports

The application produces three Excel views:

| Report | What it helps the team understand |
|---|---|
| **Overall Impact** | How much is mapped, how much appears in applications, and how current coverage compares with potential coverage |
| **Description Details** | Where tags appear and which descriptions contain the greatest amount of matching data |
| **Mapping Items** | The status and application impact of each individual text-and-category mapping |

The detailed report preserves a priority order based on description-level matching activity. Users can filter for incomplete mappings while retaining that order.

This gives the team both a high-level progress summary and the supporting detail needed to investigate remaining work.

### Make Progress Easier to Communicate

After creating the workbook, the application prepares an email containing the latest metrics and attaches the report.

The user can review the recipients, edit the message, and confirm whether to send it.

This connects reporting with the next operational step: sharing the results with the people responsible for the mapping work.

## Why the Metrics Matter

The application separates three different measures of progress.

| Measure | Business question |
|---|---|
| **Overall mapping completion** | How much of the entire tag list is mapped? |
| **Completion among tags with application matches** | How much of the work appearing in the application dataset is mapped? |
| **Application coverage completion** | How much of the application-row coverage possible from this tag list has already been reached? |

These percentages describe different things.

A tag that appears in thousands of application rows counts as one mapping item, but its application impact is much larger than a tag with no matching applications.

Showing both perspectives helps the team understand the remaining workload without treating every tag as equally consequential.

The report also distinguishes **matching cells** from **unique application rows**. A tag can appear in several fields on the same row, so those measures are calculated separately. Application-row counts are not a sum of vehicle-population values.

## My Role

I developed the application and defined the reporting approach around the team’s mapping workflow.

My contribution covered:

- Automating retrieval from PIM.
- Building the SQL refresh and application-matching process.
- Defining counting rules that preserve category-specific status and avoid inflated totals.
- Designing the summary, detail, and priority views.
- Connecting Excel generation and email review to the desktop application.
- Adding validation and recovery behavior so failed runs do not appear successful.

The work combined business analysis with implementation: deciding what the team needed to measure, then building a repeatable process to produce it.

## Business Value

The application gives the team a consistent way to:

- Review mapping progress across categories.
- Separate tags with application matches from those without matches.
- See which descriptions and application rows are affected.
- Investigate incomplete mappings using supporting detail.
- Compare current coverage with the potential coverage of the complete tag list.
- Generate and share an updated report without manually assembling its components.

Its value comes from connecting information that would otherwise need to be reviewed separately: **mapping status, application usage, and reporting priorities**.

## Technical Overview

| Component | Responsibility |
|---|---|
| **Python and Tkinter** | Coordinate the workflow and provide the desktop interface |
| **Playwright and Requests** | Authenticate with PIM and retrieve mapping information |
| **SQL Server** | Store the reporting snapshot and calculate matching, coverage, and priorities |
| **Excel export and verification** | Produce the workbook and check it against the result data |
| **Outlook integration** | Submit the reviewed email after explicit confirmation |

The workflow validates data before publication, protects the SQL refresh with a transaction, and verifies the exported workbook. Report generation can also be retried from the current SQL snapshot without repeating data collection.

The public package uses a portable Python Excel exporter so visitors do not need the development environment used for the internal application.

## Try the Public Demo

The demo uses fictional records and makes no company-system connections. Email sending is disabled in both the interface and submission function.

With Python 3.11 or later and Tkinter installed:

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Click **Run Report** to generate the workbook and open the email review. Results are saved in a new folder under `outputs/`.

For a command-line demonstration without a desktop window:

```bash
python app.py --headless-demo
```

The sample records illustrate shared application matches, category-specific mapping statuses, and tags with no application match. They do not contain licensed QDB extracts or company exports.

You can also inspect the [small demo workbook](samples/QDB_Mapping_Impact_Report.xlsx) and [demo email preview](samples/email_preview.html). These reproducible outputs use eight fictional tags and six fictional application rows, so their figures differ from the actual results shown in the screenshots.

## Project Files

| Location | Contents |
|---|---|
| `app.py` | Demo-first application entry point |
| `src/` | Desktop interface, collection, SQL publication, reporting, and email modules |
| `sql/mapping_impact.sql` | Production reporting logic with generic database references |
| `samples/` | Fictional demo inputs and their generated workbook and email preview |
| `tests/` | Offline checks and optional SQL integration tests |
| `docs/live-setup.md` | Connection configuration and integration requirements |

## Testing and Live Integration

Run the offline tests with:

```bash
python -m unittest discover -s tests -v
```

SQL integration tests are opt-in and require a configured SQL Server. Email tests mock submission and do not send messages.

The demo uses a small Python analysis engine to illustrate the counting rules without SQL Server. The live workflow uses the SQL script; the demo does not reproduce all SQL Server collation behavior.

Live mode is available with `python app.py --live` after configuring your own authorized systems. See [live setup](docs/live-setup.md). The source and downloadable examples contain no company credentials, server addresses, recipient lists, live report exports, or underlying company datasets.
