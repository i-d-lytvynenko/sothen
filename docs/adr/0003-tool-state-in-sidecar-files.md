# ADR-0003: Tool-written state lives in `state/<id>.yml`, never in authored files

## Status
Accepted

## Context
A tool that stores link and review stamps inside item files must re-save files that people or
agents wrote. That changes their formatting and forces an order between commands, such as
"run check before clear". Several people may edit items by hand on branches.

## Decision
After creating a file (`new`), the tool never writes an authored file. `clear` and `review` (and
later `verify` and component pins) write `state/<id>.yml`, one file per item, atomically. `check`
writes nothing.

## Consequences
### Positive
- Authored files keep exactly the formatting their writer chose; no reformat surprises.
- Hand editors never see fingerprints.
- Clearing or reviewing different items on two branches touches different files.
### Negative
- Two files per item; a deleted or renamed item leaves orphan state (`check` reports it).
### Neutral
- `state/` is committed with the ledger like any other file.

## Alternatives Considered
- **Stamps inside the item**: needs round-trip YAML editing (ruamel.yaml) of
  files people wrote, and every clear touches the authored file.
- **One lock file for all state**: adjacent-line edits from two branches conflict in git.
