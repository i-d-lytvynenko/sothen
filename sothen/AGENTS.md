# Rules for this ledger

Before a task, run `sothen show` to see whether a past decision covers it. Run `sothen --help`
before editing this folder; it holds the workflow and the rules for every ledger.

## Project rules

Rules of this project that `sothen check` cannot enforce go here. Rules it can enforce, such as
required fields or allowed channels, go in sothen.toml.

- A decision about sothen that is costly to reverse and had real alternatives goes in as a
  question, with its options, criteria and the claims they rest on. `sothen --help` says how to
  change one.
- Before changing sothen's design, read the questions the change touches (`sothen view` shows
  them as pages).
- Write each claim for someone who was not there: name the thing it is about, and say what each
  number counts. Title a one-time test or event in the past tense ("In one test, ..."), so it
  does not read as a general rule.
- In item text, say what a person does ("when a claim is created"), not a command in the middle
  of a sentence; put a command in parentheses if it is needed.
- A person's statement goes in as a `said` entry in your words, not a quote of their message.
- Item text names no file that git does not track, since a reader of the ledger cannot open it.
- An evidence entry that names several options carries a note that holds for each of them; split
  the entry when part of the note fits only some.
- A claim about this repo's code follows the live or snapshot rule in the Code projects section
  of `sothen --help`.
- When building or working a design question, or adding an option to one, list the situations
  first, and how each option behaves in each: start, during, each way it ends,
  and what happens when there are several of each related item, such as several claims in one
  conflict or several questions citing one claim. The criteria cover what each option gives as
  well as what it costs, so an option's gains have a row to show them. Each option does something
  the current
  behaviour does not, apart from one baseline: the simplest mechanism that already exists. The
  baseline may win. An option that can be combined with another is part of the options, not a rival to them, and a gap every option
  shares is fixed before they are compared. An option whose only change is asking people or
  agents to read or search more, such as "grep every claim before adding one", is a workaround,
  and so is one that gives a field a new meaning, such as a status note in a title. Every cell
  of the matrix has evidence or an open check. For an empty cell, first look for a claim to cite
  for that option and criterion; write in the notes why the cell is empty only when no such claim
  can be made. A rule in sothen's own help counts as evidence only for how writers behave
  today, not for or against an option that would change the rule.
