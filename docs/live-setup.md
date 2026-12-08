# Live integration

The default demo works without PIM, SQL Server, or Outlook. Live mode is an integration reference for the original workflow, not a generic connector to every PIM product. It must be configured and tested against your own authorized deployment.

## Dependencies

```bash
python -m pip install -r requirements-live.txt
python -m playwright install chromium
```

Live mode requires Windows authentication to SQL Server, Microsoft ODBC Driver 18, and a configured classic Outlook account for sending. The public SQL connection validates the server certificate.

## Configuration

Set these environment variables before launching:

| Variable | Purpose |
|---|---|
| `QDB_PIM_ORIGIN` | Your PIM base URL, using a valid HTTPS connection |
| `QDB_PIM_USERNAME` | Your authorized account |
| `QDB_PIM_PASSWORD` | Its password, supplied at runtime |
| `QDB_SQL_SERVER` | Your SQL Server instance |
| `QDB_SQL_DATABASE` | Reporting database, default `CatalogReporting` |

Copy `src/categories.example.json` to `src/categories.json` and replace the example category ID with your own categories. Edit `src/email_settings.json` for your own sender/recipients. Never commit working credentials or operational configuration.

The PIM adapter expects the Tags login form and ASP.NET read endpoints `GetTagTempalteValues`, `GetMappings`, and `GetSavedQDB`. Adapt `fetch_all_mappings.py` and `open_authenticated_browser` if your PIM has a different interface.

The SQL report uses `CatalogReporting.dbo.QDB_Mapping_Statuses` and `CatalogApplications.dbo.v_PIM_ApplicationVIO`. Adjust those generic references to your schema before running live. The view must provide Description and the 13 searched fields named in the SQL. Changing the connection database variable alone does not rewrite these SQL references.

`QDB` and `Other / Review` count as mapped in this project's reporting rule. Other values do not. Categories remain separate, while text is searched across all 13 fields with exact case/accent-sensitive matching after ordinary-space trimming.

## Running

```bash
python app.py --live
```

Live mode replaces the dedicated mapping snapshot after validating a complete collection. Prior contents are backed up, replacement uses a transaction, and the SQL application lock prevents overlapping runs. Do not point this table at an unrelated dataset.

To retry only the impact report from the current SQL snapshot:

```bash
python src/qdb_impact_report.py
```

Email is submitted only after confirmation. A successful Outlook call means submitted to Outlook, not confirmed delivery. Ambiguous failures remain blocked against automatic duplicate sending.

## Optional SQL tests

Set `QDB_RUN_SQL_TESTS=1` only after configuring a test SQL connection, then run the test suite. The integration tests use connection-local fixture tables; they do not modify the production inputs.

## Public versus internal version

The public edition preserves the original collection, transactional publication, SQL analysis, and email review logic. Credentials and connections are externalized; the demo omits company branding. Actual workflow screenshots show the internal app, including its logo, with connection details and recipients hidden. A fictional-data demo and a portable openpyxl exporter are added for reproducibility. The original internal app uses a different Excel-generation runtime and has not been replaced by this public copy.
