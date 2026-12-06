# 0016: PDF reports rendered in the API with WeasyPrint, from the HTML report

**Status:** Accepted, 2026-12-06

## Context
A run report is exported as one self-contained HTML file and as PDF (FR-31). Its content is
untrusted: titles, console messages, URLs and evidence come from the tested site or an LLM.
The API does not depend on the agent library (ADR 0007), so it cannot reuse the agent's own
report code, which works from an in-memory run result rather than from the database.

Options for the PDF:
- **Chromium in the worker** (it is already installed there). The API would queue a job and
  wait for it. But the worker runs at most two jobs, both may be busy with runs of up to
  15 minutes, so a download could wait that long, or need a second worker just for reports.
  Chromium would also execute any script that slipped into the document.
- **A PDF library that draws pages in code** (e.g. ReportLab). A second layout to keep in step
  with the HTML report.
- **WeasyPrint in the API.** Renders the same HTML and CSS into PDF in about half a second,
  with no browser and no JavaScript engine. Needs the Pango system library.

## Decision
- The API renders the report as HTML from the database (`bughunter_api.reports`): every value is
  HTML-escaped, a Content Security Policy forbids scripts and outside resources, and screenshots
  are embedded as `data:` URIs.
- The PDF is that same HTML rendered by WeasyPrint, in a worker thread, with a URL fetcher that
  allows only `data:` URIs: nothing is fetched from the network or the file system, even if
  markup got past the escaping. A test with a local HTTP listener proves it (and a positive
  control shows the default fetcher would have called it).
- The API image installs Pango and one font (DejaVu); CI installs Pango for the backend tests;
  on macOS developers run `brew install pango` (the Makefile adds Homebrew's library path).

## Consequences
- One report layout for both formats; the PDF cannot run code or leak requests.
- The API image grows by the Pango libraries (tens of MB).
- PDF rendering is CPU work in the API process; it runs in a thread so the event loop stays
  responsive. Very large reports would justify moving it to a background job later.
