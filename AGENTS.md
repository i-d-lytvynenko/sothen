# AGENT GUIDELINES

This document outlines the essential commands and code style guidelines for agents operating within this repository. Adhering to these conventions ensures consistency, maintainability, and high code quality.

## Design

Read the questions in `sothen/questions/` (`sothen view` shows them) before changing the design,
and `sothen new TYPE --help` before changing what users write in a ledger.

This repo keeps its own ledger in `sothen/`; the package is in `src/sothen/`. Run
`sothen --help` before editing the ledger.

When people or agents use sothen in an odd way, such as a status note in a title or a field used
for something it was not made for, take it as a sign that the proper way costs more: the help does
not say how, it takes more steps, or no command does it. Fix that cause rather than adding a rule
against the odd use, since each rule is one more thing to remember. When you design a feature,
make its proper use the one with the fewest steps.

## Documentation

Docs hold only what the code cannot tell a reader. There are three places, and each fact goes
in one of them:

- `README.md`: what the tool is for, install, the command list, how to run tests.
- Help text: what users write in `sothen/` and what `check` flags. `sothen new TYPE --help`
  and `sothen check --help` are generated from the field docstrings in `src/sothen/model.py` and
  the issue codes in `src/sothen/issues.py`; tests fail on a field or code without one.
  `sothen.toml` is explained by the comments `sothen init` writes (`config_template`). The
  workflow and rules for agents are in `sothen --help` (`src/sothen/cli.py`).
- The ledger in `sothen/`: a decision that is costly to reverse and had real alternatives goes
  in as a question, with its options, criteria and the claims they rest on. `sothen --help` says
  how to change one.

Do not write docs that restate the code: module lists, implementation notes, plans, progress notes or summaries of a session. Link to the source file
instead. If a fact needs a new doc file to live in, ask first.

## Code integrity

After each major code change, do the following:

- **Cover new functionality with tests**

  To read how to write tests, check [Test writing guidelines](TESTS.md).

- **Run the type checker**: the code must be clean under basedpyright.

- **Run the test suite** with pytest.

## Code Style Guidelines

Maintain consistency with existing code. When in doubt, examine surrounding code for prevalent patterns.

### Types
- Utilize Python's type hints (`typing` module) comprehensively.
- Pay close attention to Pyright's type checking hints and errors.
- Strive for explicit type annotations for all function arguments, return values, and significant variables.
- Always prefer enums over plain strings for both internal function usage and external interfaces.
- The project requires Python 3.12, so don't use deprecated types like `List`, `Dict`, `Optional`.

## Writing style

These rules apply to docs, comments, docstrings and commit messages:

- A comment earns its place by holding a decision a reader cannot recover from the code.
- No capitalised words for emphasis. Write like a reasonable person.
- Avoid rhetorical setups: no "not X, it is Y", no "the hard part is", no "the harder part was". Don't close a paragraph with a line that restates it in tidier form. State what happened.
- Cut asides that add emphasis rather than information. If a sentence would survive deletion with no fact lost, delete it.
- No date stamps in prose. Dates that are data (decision log rows, field values) stay.
- No em or en dashes, arrows, ellipsis characters or other special symbols in prose. Use plain punctuation. Code, identifiers, markdown syntax and UI text are exempt.
- Keep your notes concise. Don't try to record every step and its rationale.
- Use shorter words when possible: people prefer short and simple words (around 2 syllables). Also don't be afraid to reuse phrases, as otherwise you'll end up over-engineering synonyms.

## Commits

Use Conventional Commits (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`).

A breaking commit (`feat!:`, `fix!:`) ends with a `BREAKING CHANGE:` footer that says what users
must change. The release notes list it under Breaking changes.

---
**Note:** If you ever encounter something surprising or confusing in this project, please alert the developer working with you and indicate that this is the case in the `AGENTS.md` file to help prevent future agents from having the same issue.
