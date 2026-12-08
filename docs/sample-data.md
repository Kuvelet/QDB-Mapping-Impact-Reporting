# Screenshots and demo data

## Actual workflow screenshots

The screenshots show the real run completed on December 8, 2026: collection, SQL refresh, VIO impact calculation, verified Excel export, and email review. The email screenshot uses that run's unchanged aggregate results. The data and counts are real; they have not been scaled or replaced with fictional figures. No email was sent.

The internal app's screenshot view hides connection details, local paths, and recipients. It does not change the workflow or report figures. Email sending is disabled in that view.

The live report workbook, its detailed exports, and the underlying company data are not included as downloadable samples.

## Fictional downloadable demo

`samples/mappings.json` and `samples/applications.json` contain eight fictional tags and six fictional application rows. Running the offline demo calculates all three report tables from these records. `QDB_Mapping_Impact_Report.xlsx` and `email_preview.html` are its saved outputs.

The examples cover category-specific mapping statuses, overlapping application matches, and tags with no application match. Their counts are reproducible from the included inputs and are separate from the actual results shown in the screenshots.

The demo makes no company-system connections. Its recipients use example addresses, and email sending is disabled. Generic source code is included so the workflow can be studied and adapted without providing operational credentials or company datasets.
