# QDB Mapping & Catalog Impact Reporting

**A desktop reporting application that connects catalog mapping progress with vehicle application data, showing what is complete, what still needs attention, and where the remaining work appears in the catalog.**

I built the application to bring data collection, SQL analysis, report generation, and progress communication into one workflow. It retrieves mapping information from the product information management (PIM) system, relates it to application records, and produces reports and an email summary for review.

## The business problem

Automotive catalogs contain notes describing conditions that affect whether a part fits a vehicle. **QDB, the Qualifier Database**, provides standardized descriptions and identifiers for these conditions. Mapping catalog notes to QDB helps make fitment information more consistent.

The team needed to understand more than the percentage of notes already mapped. Some notes appear across many application records; others have no match in the dataset being analyzed. The same text can also have different mapping statuses in different categories.

Mapping status and application usage existed in separate places. Bringing them together makes it possible to distinguish the remaining mapping workload from the application coverage associated with that work.

## What I built

The Windows application retrieves current mapping records, publishes a validated SQL reporting snapshot, finds those notes in application data, and generates a workbook with summary and detailed results. It then prepares an email for the user to review and explicitly confirm before sending.

A concrete case is the text **“Early”** appearing in both the **Note** and **Split Year** categories. One can be mapped while the other still needs attention. The application keeps these as separate mapping items, while counting shared application rows only once in overall coverage.

The application reports on existing mappings. Mapping decisions and changes in PIM remain with the team.

## See the workflow

![The internal QDB mapping report application](images/app-live.png?v=clean-capture-20261208)

![Email review showing actual aggregate mapping results](images/email-live.png?v=clean-capture-20261208)

These screenshots show a completed real run, including PIM collection, SQL refresh, application analysis, verified workbook export, and email review. The displayed aggregate results were not adjusted. Connection details, local paths, and recipients are hidden in this view, where sending is disabled. No email was sent for the screenshots.

## How it works

1. **Collect current mappings.** The application authenticates with PIM and retrieves mapping records across the configured categories, including status and associated QDB details.
2. **Publish a validated snapshot.** It checks category completeness and record counts, stages the collected data, and verifies it before replacing the dedicated SQL reporting table.
3. **Find application matches.** SQL compares tag text against 13 application fields, preserving each text-and-category combination as a separate mapping item.
4. **Calculate progress and coverage.** The analysis separates mapped and unmapped items, records matching cells and unique application rows, and compares current coverage with the potential coverage of the full tag list.
5. **Create and verify reports.** Three workbook views present the overall picture and the underlying detail. The exporter checks the saved workbook against the query results.
6. **Review the message.** The user reviews recipients, edits the message, and decides whether to submit the report through Outlook.

| Workbook view | What it helps the team understand |
|---|---|
| Overall Impact | Mapping completion and current versus potential application coverage |
| Description Details | Where tags appear, with descriptions ordered by matching activity |
| Mapping Items | Status and application matches for each text-and-category item |

### Counting rules that make the results useful

The report distinguishes completion across the entire mapping list, completion among items with application matches, and the share of potential application-row coverage already reached.

Matching cells and unique rows are different measures: one note can appear in several fields on the same row. Overall coverage also removes overlap between notes. The report's VIO terminology refers to the source application dataset; the output counts application records, not a sum of vehicle-population values.

Under the project's reporting rule, `QDB` and `Other / Review` statuses count as mapped. That classification describes workflow status, not independent validation that every fitment decision is correct.

## Technologies and system design

| Technology | Role |
|---|---|
| Python and Tkinter | Desktop interface and workflow coordination |
| Playwright and Requests | Browser authentication and retrieval from PIM |
| SQL Server and pyodbc | Snapshot publication, matching, deduplication, and coverage calculations |
| Workbook export and verification | Turn query results into checked report files; the public exporter uses openpyxl |
| Outlook integration | Submit the reviewed email after explicit confirmation |

```mermaid
flowchart LR
    PIM[PIM mappings] --> Collection[Python collection]
    Collection --> Snapshot[Validated SQL snapshot]
    Applications[Application data] --> Analysis[SQL impact analysis]
    Snapshot --> Analysis
    Analysis --> Workbook[Verified workbook]
    Workbook --> Review[Email review]
    Review -->|User confirms| Outlook[Outlook]
```

The collection and publication workflow holds a SQL application lock to prevent overlapping refreshes. Incomplete collection is rejected before publication. A backup, staging checks, and a transaction protect replacement of the reporting snapshot.

The report can be regenerated from the current SQL snapshot without repeating PIM collection. Workbook validation checks headers, row order, counts, and cell values before final publication.

Email submission has its own saved state. If an attempt has an uncertain outcome, the application requires checking Outlook before sending again. Outlook acceptance records submission, not confirmed inbox delivery.

## My contribution

I developed the application and defined the reporting approach around the team's mapping workflow. This included PIM retrieval, SQL publication, application matching, category-specific counting rules, report views, the desktop interface, and email review.

I also added validation and recovery behavior so incomplete collection or export failures do not appear as successful reports.

PIM supplies the mapping records, QDB supplies the industry reference framework, and the application dataset supplies existing catalog records. My work connects these inputs and makes their relationship visible through reporting.

## Why it matters

The application gives the team a consistent way to see mapping progress alongside actual application usage. Users can investigate incomplete mappings, identify descriptions with substantial matching activity, and share an updated report without separately assembling its components.

The screenshots demonstrate the completed workflow. The reported coverage measures describe the analyzed dataset; they are not evidence of increased sales, improved fitment accuracy, or measured time savings.

## Current scope

Collection, SQL refresh, application analysis, workbook generation, and email review are implemented. Matching uses full text after ordinary-space trimming, with case- and accent-sensitive comparisons across the configured fields. It does not infer equivalent wording or automatically choose a QDB mapping.

The public repository preserves the collection, publication, SQL analysis, and email-review logic with credentials and connections externalized. It also contains an added fictional-data illustration and portable exporter. The original internal application uses a different workbook-generation runtime and has not been replaced by this public copy. Downloadable examples are separate from the real results shown above.

Offline tests cover reporting rules and workflow behavior; optional SQL integration tests require a configured test connection. Mocked email tests do not send messages, and the small Python illustration does not reproduce all SQL Server collation behavior.

## Technical review

| Area | Source |
|---|---|
| PIM collection | [fetch_all_mappings.py](src/fetch_all_mappings.py) |
| Workflow and snapshot publication | [qdb_status_workflow.py](src/qdb_status_workflow.py), [qdb_status_sql.py](src/qdb_status_sql.py) |
| Matching and coverage rules | [mapping_impact.sql](sql/mapping_impact.sql) |
| Report generation | [qdb_impact_report.py](src/qdb_impact_report.py) |
| Email review and submission state | [qdb_email.py](src/qdb_email.py) |
| Verification | [Tests](tests) |
| Public and internal differences | [Screenshot and sample-data notes](docs/sample-data.md), [integration reference](docs/live-setup.md) |

This repository presents a company-specific implementation for technical review. Authorized reconstruction depends on the original system contracts and configured data sources. Environment details remain in the linked integration reference; offline checks use `python -m unittest discover -s tests -v`.

Built by [Can Kuvelet](https://kuvelet.github.io/portfolio/).
