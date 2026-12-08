/*
PIM mapping impact report v1.
Input: CatalogReporting.dbo.QDB_Mapping_Statuses.
One mapping item = trimmed Text + trimmed Category; MappingType QDB or Other / Review is mapped.
Conflicting statuses within the SAME text/category stop the report.
Search and priority keys are inherited from the original report: full trimmed,
case/accent-sensitive text across the same 13 VIO columns, regardless of category.
Each category keeps its own status and matching counts. Shared cells/rows count
once in overall impact and description priority totals. Do not sum item counts.
Note Group displays the category. Category breaks otherwise identical sort ties.
Results: overall impact, description details, mapping items across descriptions.
Counts are application rows, not SUM(VIO). NULL descriptions remain a group.
Run the entire file in one session on your SQL Server. Source tables are read only.
*/
USE [CatalogReporting];
SET NOCOUNT ON;

DROP TABLE IF EXISTS #QdbImpactInput;
DROP TABLE IF EXISTS #QdbImpactDistinctNotes;
DROP TABLE IF EXISTS #QdbImpactNotes;
DROP TABLE IF EXISTS #QdbImpactNoteGroups;
DROP TABLE IF EXISTS #QdbImpactVio;
DROP TABLE IF EXISTS #QdbImpactCells;
DROP TABLE IF EXISTS #QdbImpactNoteRows;
DROP TABLE IF EXISTS #QdbImpactCoveredRows;
DROP TABLE IF EXISTS #QdbImpactNoteStats;
DROP TABLE IF EXISTS #QdbImpactDescriptions;
DROP TABLE IF EXISTS #QdbImpactDescriptionPotential;
DROP TABLE IF EXISTS #QdbImpactNoteDescriptions;
DROP TABLE IF EXISTS #QdbImpactNoteDescriptionColumns;

-- Snapshot the new input before reading VIO. The legacy input is not used.
SELECT
    LTRIM(RTRIM(CONVERT(nvarchar(max), [Text]))) COLLATE Latin1_General_100_BIN2 AS NoteText,
    LTRIM(RTRIM(CONVERT(nvarchar(max), [Category]))) COLLATE Latin1_General_100_BIN2 AS GroupName,
    CONVERT(bit, CASE WHEN [MappingType] COLLATE Latin1_General_100_BIN2 IN (N'QDB', N'Other / Review')
                     THEN 1 ELSE 0 END) AS IsMapped
INTO #QdbImpactInput
FROM [CatalogReporting].[dbo].[QDB_Mapping_Statuses];

IF NOT EXISTS (SELECT 1 FROM #QdbImpactInput)
    THROW 50001, 'QDB_Mapping_Statuses is empty. Refresh it first.', 1;
IF EXISTS (SELECT 1 FROM #QdbImpactInput
           WHERE NoteText IS NULL OR NoteText = N'' OR GroupName IS NULL OR GroupName = N'')
    THROW 50002, 'QDB_Mapping_Statuses contains blank Text or Category.', 1;

SELECT DISTINCT NoteText, GroupName, IsMapped
INTO #QdbImpactDistinctNotes
FROM #QdbImpactInput;
IF EXISTS (
    SELECT NoteText, GroupName FROM #QdbImpactDistinctNotes
    GROUP BY NoteText, GroupName HAVING COUNT_BIG(*) > 1
)
    THROW 50004, 'The same Text and Category has conflicting mapping statuses.', 1;

SELECT IDENTITY(int, 1, 1) AS NoteId, NoteText, GroupName, IsMapped,
       CONVERT(binary(32), HASHBYTES('SHA2_256', NoteText)) AS NoteHash
INTO #QdbImpactNotes
FROM #QdbImpactDistinctNotes;
CREATE UNIQUE CLUSTERED INDEX IX_QdbImpactNotes_Id ON #QdbImpactNotes (NoteId);
CREATE INDEX IX_QdbImpactNotes_Hash ON #QdbImpactNotes (NoteHash);

SELECT NoteId, GroupName AS NoteGroups INTO #QdbImpactNoteGroups
FROM #QdbImpactNotes;
CREATE UNIQUE CLUSTERED INDEX IX_QdbImpactNoteGroups_NoteId
ON #QdbImpactNoteGroups (NoteId);

-- Read the VIO view once; assign row IDs before expanding the searched columns.
SELECT
    IDENTITY(bigint, 1, 1) AS VioRowId,
    CONVERT(nvarchar(max), a.[Description]) COLLATE DATABASE_DEFAULT AS [Description],
    a.[BodyStyle], a.[BrakeType], a.[CarbNumber], a.[CarbType], a.[Color],
    a.[Connection Type], a.[Cylinder Head Type], a.[Emissions], a.[FootNote],
    a.[Lead Length], a.[Note], a.[OE Number], a.[Split Year]
INTO #QdbImpactVio
FROM [CatalogApplications].[dbo].[v_PIM_ApplicationVIO] AS a;

CREATE UNIQUE CLUSTERED INDEX IX_QdbImpactVio_Id ON #QdbImpactVio (VioRowId);

-- Store only matching cells. Hash indexes avoid indexing long note text.
SELECT n.NoteId, a.VioRowId, s.MatchColumn
INTO #QdbImpactCells
FROM #QdbImpactVio AS a
CROSS APPLY (VALUES
    ('BodyStyle',          CONVERT(nvarchar(max), a.[BodyStyle])),
    ('BrakeType',          CONVERT(nvarchar(max), a.[BrakeType])),
    ('CarbNumber',         CONVERT(nvarchar(max), a.[CarbNumber])),
    ('CarbType',           CONVERT(nvarchar(max), a.[CarbType])),
    ('Color',              CONVERT(nvarchar(max), a.[Color])),
    ('Connection Type',    CONVERT(nvarchar(max), a.[Connection Type])),
    ('Cylinder Head Type', CONVERT(nvarchar(max), a.[Cylinder Head Type])),
    ('Emissions',          CONVERT(nvarchar(max), a.[Emissions])),
    ('FootNote',           CONVERT(nvarchar(max), a.[FootNote])),
    ('Lead Length',        CONVERT(nvarchar(max), a.[Lead Length])),
    ('Note',               CONVERT(nvarchar(max), a.[Note])),
    ('OE Number',          CONVERT(nvarchar(max), a.[OE Number])),
    ('Split Year',         CONVERT(nvarchar(max), a.[Split Year]))
) AS s(MatchColumn, MatchValue)
CROSS APPLY (VALUES (
    LTRIM(RTRIM(s.MatchValue)) COLLATE Latin1_General_100_BIN2
)) AS c(CleanValue)
INNER JOIN #QdbImpactNotes AS n
    ON n.NoteHash = CONVERT(binary(32), HASHBYTES('SHA2_256', c.CleanValue))
   AND n.NoteText = c.CleanValue
WHERE c.CleanValue IS NOT NULL AND c.CleanValue <> N'';

CREATE UNIQUE CLUSTERED INDEX IX_QdbImpactCells_Key
ON #QdbImpactCells (NoteId, VioRowId, MatchColumn);

-- A note matching several columns on one row contributes one row, several cells.
SELECT NoteId, VioRowId, COUNT_BIG(*) AS MatchedCellCount
INTO #QdbImpactNoteRows
FROM #QdbImpactCells
GROUP BY NoteId, VioRowId;

CREATE UNIQUE CLUSTERED INDEX IX_QdbImpactNoteRows_Key
ON #QdbImpactNoteRows (NoteId, VioRowId);

-- Count each mapped physical VIO cell once across category mappings.
SELECT c.VioRowId, COUNT_BIG(*) AS MappedCellCount
INTO #QdbImpactCoveredRows
FROM (
    SELECT DISTINCT c.VioRowId, c.MatchColumn
    FROM #QdbImpactCells AS c
    INNER JOIN #QdbImpactNotes AS n ON n.NoteId = c.NoteId
    WHERE n.IsMapped = 1
) AS c
GROUP BY c.VioRowId;

CREATE UNIQUE CLUSTERED INDEX IX_QdbImpactCoveredRows_Id
ON #QdbImpactCoveredRows (VioRowId);

-- Retain descriptions with no match to any imported note.
SELECT
    IDENTITY(int, 1, 1) AS DescriptionId,
    [Description]
INTO #QdbImpactDescriptions
FROM (SELECT DISTINCT [Description] FROM #QdbImpactVio) AS d;

-- Prioritization metric: every matching cell in each description for ALL report notes.
SELECT v.[Description], COUNT_BIG(*) AS PotentialCells
INTO #QdbImpactDescriptionPotential
FROM (SELECT DISTINCT VioRowId, MatchColumn FROM #QdbImpactCells) AS c
INNER JOIN #QdbImpactVio AS v ON v.VioRowId = c.VioRowId
GROUP BY v.[Description];

-- Each detail count and column list is specific to its note AND description.
SELECT
    r.NoteId,
    v.[Description],
    COUNT_BIG(*) AS MatchedVioRowCount,
    SUM(r.MatchedCellCount) AS MatchedCellCount
INTO #QdbImpactNoteDescriptions
FROM #QdbImpactNoteRows AS r
INNER JOIN #QdbImpactVio AS v ON v.VioRowId = r.VioRowId
GROUP BY r.NoteId, v.[Description];

CREATE INDEX IX_QdbImpactNoteDescriptions_NoteId ON #QdbImpactNoteDescriptions (NoteId);

-- The preceding table has one row per note and description, including NULL groups.
SELECT NoteId, COUNT_BIG(*) AS DescriptionCount
INTO #QdbImpactNoteStats
FROM #QdbImpactNoteDescriptions
GROUP BY NoteId;

CREATE UNIQUE CLUSTERED INDEX IX_QdbImpactNoteStats_Id ON #QdbImpactNoteStats (NoteId);

SELECT
    NoteId,
    [Description],
    STRING_AGG(CONVERT(nvarchar(max), MatchColumn), N'; ')
        WITHIN GROUP (ORDER BY MatchColumn) AS MatchedColumns
INTO #QdbImpactNoteDescriptionColumns
FROM (
    SELECT DISTINCT c.NoteId, v.[Description], c.MatchColumn
    FROM #QdbImpactCells AS c
    INNER JOIN #QdbImpactVio AS v ON v.VioRowId = c.VioRowId
) AS d
GROUP BY NoteId, [Description];

CREATE INDEX IX_QdbImpactNoteDescriptionColumns_NoteId
ON #QdbImpactNoteDescriptionColumns (NoteId);

-- RESULT 1: Current mapped-note impact and potential impact of the entire list.
-- Completion covers the entire combined list, including notes with no VIO match.
;WITH ListTotals AS (
    SELECT
        COUNT_BIG(*) AS TotalNotes,
        SUM(CAST(IsMapped AS bigint)) AS MappedNotes
    FROM #QdbImpactNotes
), TagVioTotals AS (
    SELECT
        SUM(CONVERT(bigint, CASE WHEN s.NoteId IS NULL THEN 1 ELSE 0 END)) AS TagsWithoutVio,
        SUM(CONVERT(bigint, CASE WHEN s.NoteId IS NOT NULL THEN 1 ELSE 0 END)) AS TagsWithVio,
        SUM(CONVERT(bigint, CASE WHEN s.NoteId IS NOT NULL AND n.IsMapped = 1 THEN 1 ELSE 0 END)) AS MappedTagsWithVio
    FROM #QdbImpactNotes AS n
    LEFT JOIN #QdbImpactNoteStats AS s ON s.NoteId = n.NoteId
), CoveredTotals AS (
    SELECT
        COUNT_BIG(*) AS CoveredRows,
        COALESCE(SUM(r.MappedCellCount), CAST(0 AS bigint)) AS MatchedCells,
        COUNT_BIG(DISTINCT v.[Description])
            + COALESCE(MAX(CAST(CASE WHEN v.[Description] IS NULL
                                    THEN 1 ELSE 0 END AS bigint)), 0) AS Descriptions
    FROM #QdbImpactCoveredRows AS r
    INNER JOIN #QdbImpactVio AS v ON v.VioRowId = r.VioRowId
), VioTotals AS (
    SELECT COUNT_BIG(*) AS TotalVioRows FROM #QdbImpactVio
), AllListedNoteTotals AS (
    -- Include both mapped and unmapped notes; count shared VIO rows once.
    SELECT COUNT_BIG(DISTINCT VioRowId) AS PotentialRows
    FROM #QdbImpactNoteRows
), AllListedDescriptionTotals AS (
    -- Count each matching description once across the complete note list.
    SELECT COUNT_BIG(*) AS PotentialDescriptions
    FROM (SELECT DISTINCT [Description] FROM #QdbImpactNoteDescriptions) AS d
)
SELECT
    v.TotalVioRows AS [Total VIO Rows Searched],
    l.TotalNotes AS [Total Mapping Items In Combined QDB Mapping List],
    l.MappedNotes AS [Mapping Items Marked Mapped],
    CAST(100.0 * l.MappedNotes / NULLIF(l.TotalNotes, 0) AS decimal(6, 2))
        AS [Combined List Mapping Completion Percent],
    c.MatchedCells AS [Cells Containing Mapped Notes],
    c.CoveredRows AS [Unique VIO Rows Containing Mapped Notes],
    CAST(100.0 * c.CoveredRows / NULLIF(v.TotalVioRows, 0) AS decimal(6, 2))
        AS [Percent Of All VIO Rows Affected],
    c.Descriptions AS [Descriptions Containing Mapped Notes],
    a.PotentialRows AS [Unique VIO Rows Affected If All Notes In Combined QDB Mapping List Were Mapped],
    CAST(100.0 * a.PotentialRows / NULLIF(v.TotalVioRows, 0) AS decimal(6, 2))
        AS [Percent Of All VIO Rows Affected If All Notes In Combined QDB Mapping List Were Mapped],
    d.PotentialDescriptions AS [Unique Descriptions Affected If All Notes In Combined QDB Mapping List Were Mapped],
    t.TagsWithoutVio AS [Tags With No VIO Application Match],
    t.TagsWithVio AS [Tags With VIO Application Matches],
    t.MappedTagsWithVio AS [Mapped Tags With VIO Application Matches],
    CAST(100.0 * t.MappedTagsWithVio / NULLIF(t.TagsWithVio, 0) AS decimal(6, 2))
        AS [Mapping Completion Percent For Tags With VIO Application Matches]
FROM ListTotals AS l
CROSS JOIN CoveredTotals AS c
CROSS JOIN VioTotals AS v
CROSS JOIN AllListedNoteTotals AS a
CROSS JOIN AllListedDescriptionTotals AS d
CROSS JOIN TagVioTotals AS t;

-- RESULT 2: Selected detail columns plus potential matching cells for each description.
SELECT
    CASE
        WHEN n.NoteId IS NULL THEN 'Description With No Match To Combined QDB Mapping List Notes'
        WHEN nd.NoteId IS NULL THEN 'Note With No VIO Match'
        ELSE 'Note Found In Description'
    END AS [Report Row Type],
    CASE WHEN d.DescriptionId IS NOT NULL
         THEN COALESCE(d.[Description], '(No description)') END AS [VIO Description],
    CASE WHEN d.DescriptionId IS NOT NULL THEN COALESCE(p.PotentialCells, CAST(0 AS bigint)) END
        AS [This Description - Matching Cells If All Combined QDB Mapping List Notes Were Mapped],
    n.NoteText AS [Searched Note],
    ng.NoteGroups AS [Note Group],
    CASE WHEN n.NoteId IS NULL THEN NULL
         WHEN n.IsMapped = 1 THEN 'Mapped' ELSE 'Not Mapped' END AS [Mapping Status],
    CASE WHEN n.NoteId IS NULL THEN NULL
         WHEN s.NoteId IS NULL THEN 'No VIO Match' ELSE 'Found In VIO' END AS [VIO Match Status],

    CASE WHEN n.NoteId IS NOT NULL THEN COALESCE(nd.MatchedCellCount, CAST(0 AS bigint)) END
        AS [This Note In This Description - Matching Cells],
    CASE WHEN n.NoteId IS NOT NULL THEN COALESCE(nd.MatchedVioRowCount, CAST(0 AS bigint)) END
        AS [This Note In This Description - Unique Matching VIO Rows],
    CASE WHEN n.NoteId IS NOT NULL THEN COALESCE(dc.MatchedColumns, 'No VIO Match') END
        AS [This Note In This Description - Matching VIO Columns],

    CASE WHEN n.NoteId IS NOT NULL THEN COALESCE(s.DescriptionCount, CAST(0 AS bigint)) END
        AS [This Note Across All Descriptions - Number Of Descriptions]
FROM #QdbImpactNotes AS n
LEFT JOIN #QdbImpactNoteDescriptions AS nd ON nd.NoteId = n.NoteId
FULL OUTER JOIN #QdbImpactDescriptions AS d
    ON nd.NoteId IS NOT NULL
   AND (nd.[Description] = d.[Description]
        OR (nd.[Description] IS NULL AND d.[Description] IS NULL))
LEFT JOIN #QdbImpactNoteGroups AS ng ON ng.NoteId = n.NoteId
LEFT JOIN #QdbImpactNoteStats AS s ON s.NoteId = n.NoteId
LEFT JOIN #QdbImpactDescriptionPotential AS p
    ON d.DescriptionId IS NOT NULL
   AND (p.[Description] = d.[Description]
        OR (p.[Description] IS NULL AND d.[Description] IS NULL))
LEFT JOIN #QdbImpactNoteDescriptionColumns AS dc
    ON dc.NoteId = nd.NoteId
   AND (dc.[Description] = nd.[Description]
        OR (dc.[Description] IS NULL AND nd.[Description] IS NULL))
ORDER BY
    CASE WHEN d.DescriptionId IS NULL THEN 1 ELSE 0 END,
    COALESCE(p.PotentialCells, 0) DESC,
    d.[Description], n.IsMapped DESC,
    COALESCE(nd.MatchedVioRowCount, 0) DESC, n.NoteText, n.GroupName;

-- RESULT 3: One row per text/category mapping item, including unmatched items.
-- Sum matching cells, but count each matched application row only once per note.
;WITH NoteTotals AS (
    SELECT
        NoteId,
        SUM(MatchedCellCount) AS MatchedCellCount,
        COUNT_BIG(*) AS MatchedVioRowCount
    FROM #QdbImpactNoteRows
    GROUP BY NoteId
), NoteColumns AS (
    SELECT
        NoteId,
        STRING_AGG(CONVERT(nvarchar(max), MatchColumn), N'; ')
            WITHIN GROUP (ORDER BY MatchColumn) AS MatchedColumns
    FROM (
        SELECT DISTINCT NoteId, MatchColumn
        FROM #QdbImpactCells
    ) AS DistinctColumns
    GROUP BY NoteId
)
SELECT
    n.NoteText AS [Searched Note],
    ng.NoteGroups AS [Note Group],
    CASE WHEN n.IsMapped = 1 THEN 'Mapped' ELSE 'Not Mapped' END AS [Mapping Status],
    CASE WHEN t.NoteId IS NULL THEN 'No VIO Match' ELSE 'Found In VIO' END AS [VIO Match Status],
    COALESCE(t.MatchedCellCount, CAST(0 AS bigint)) AS [Matching Cells],
    COALESCE(t.MatchedVioRowCount, CAST(0 AS bigint)) AS [Unique Matching VIO Rows],
    COALESCE(c.MatchedColumns, N'No VIO Match') AS [Matching VIO Columns]
FROM #QdbImpactNotes AS n
LEFT JOIN #QdbImpactNoteGroups AS ng ON ng.NoteId = n.NoteId
LEFT JOIN NoteTotals AS t ON t.NoteId = n.NoteId
LEFT JOIN NoteColumns AS c ON c.NoteId = n.NoteId
ORDER BY
    COALESCE(t.MatchedCellCount, 0) DESC,
    COALESCE(t.MatchedVioRowCount, 0) DESC,
    n.NoteText, n.GroupName;

-- Release temporary storage. Run the entire file again for a fresh report.
DROP TABLE #QdbImpactNoteDescriptionColumns;
DROP TABLE #QdbImpactNoteDescriptions;
DROP TABLE #QdbImpactDescriptions;
DROP TABLE #QdbImpactDescriptionPotential;
DROP TABLE #QdbImpactNoteStats;
DROP TABLE #QdbImpactCoveredRows;
DROP TABLE #QdbImpactNoteRows;
DROP TABLE #QdbImpactCells;
DROP TABLE #QdbImpactVio;
DROP TABLE #QdbImpactNoteGroups;
DROP TABLE #QdbImpactNotes;
DROP TABLE #QdbImpactDistinctNotes;
DROP TABLE #QdbImpactInput;
