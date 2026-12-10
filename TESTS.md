# Test writing guidelines

## Write tests that check **observable behaviour**, not implementation details

Good tests assert on the **public contract** of a unit.

## Do **not** write tests that check implementation details

Avoid:

- Calling private methods directly (names starting with `_`).
- Asserting on internal variables, intermediate state, or the contents of private attributes.
- Using mocks to verify that method A called method B - test the observable result instead.
- Writing assertions that merely restate the source code logic (paraphrasing the implementation as a test).

**Heuristic:** if you could delete this test and the incorrect behaviour would still be caught by another test (or by the type checker / schema validation), the test is checking an implementation detail - skip it.
