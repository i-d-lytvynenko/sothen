# ADR-0010: Viewer renders on request, with a token-protected review button

## Status
Accepted

## Context
A viewer that builds static pages needs build directories and a swap step, and fixed ports clash
between projects. Each project should be served on its own automatic port, and reviewing should
happen while reading, with a "mark reviewed" button.

## Decision
- `ledger view` keeps a parsed snapshot, reloaded when any file's mtime changes; pages render on
  request and poll `/__version` to reload.
- The port is derived from the ledger path (stable bookmarks), next free port if taken.
- `POST /review/<id>` writes the review stamp; it requires a token generated at server start and
  embedded in the page, and an `Origin` matching the server. Bind 127.0.0.1 only.

## Consequences
### Positive
- No build directories, symlinks or half-written page sets.
- Reviewing happens while reading.
### Negative
- Rendering cost per request (well under 300 ms at 1,000 items with a cached snapshot).
### Neutral
- A failed parse shows the error on the page; the last good snapshot stays served.

## Alternatives Considered
- **Build pages and swap a symlink**: works; more moving parts than needed.
- **Static HTML on demand**: no live reload and no review button.
- **One server for all ledgers**: needs a registry of ledger paths.
