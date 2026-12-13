# Architecture decision records

| ADR | Decision | Status |
|---|---|---|
| [0001](0001-own-storage-layer.md) | Own storage layer | Accepted |
| [0002](0002-yaml-files-strict-types.md) | One YAML file per item, strict types | Accepted |
| [0003](0003-tool-state-in-sidecar-files.md) | Tool-written state in `state/<id>.yml` | Accepted |
| [0004](0004-random-short-ids.md) | Random short IDs with a type prefix | Accepted |
| [0005](0005-sources-inline-or-item.md) | Source inline or as an item; quote stays on the claim | Accepted |
| [0006](0006-one-question-type-two-modes.md) | One question type, `choose` and `explain`; findings are claims | Accepted |
| [0007](0007-dependency-engine.md) | One dependency engine with semantic fingerprints | Accepted |
| [0008](0008-derived-basis-and-gating.md) | Claim strength is a derived basis category | Accepted |
| [0009](0009-declarative-profiles.md) | Declarative `ledger.toml` profiles | Superseded by 0011 |
| [0010](0010-viewer-render-on-request.md) | Viewer renders on request; token-protected review | Accepted |
| [0011](0011-project-parts-are-claims.md) | Parts of a project are claims; no components and no profiles | Accepted |
| [0012](0012-tool-reads-only-the-ledger.md) | The tool reads only the ledger and never runs project code | Accepted |
