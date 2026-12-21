# docs

| Folder | Contents |
| --- | --- |
| `design/` | **The source of truth**: `scout-design-spec.md`. Change it before anything else. |
| `specs/` | Eight specs derived from it, plus `tasks.md` |
| `adr/` | Architecture decision records, numbered |

## Order of change

Behaviour changes go: design spec → derived spec → code, in that order, in one
pull request. A change that contradicts the specs without updating them will be
sent back.

## Open questions

Every derived spec ends with an *Open questions* list — places where the design
spec is silent. **Answer them there before building against them.** Nothing in
`specs/` invents behaviour the design spec does not state.

## ADRs

Next number, same format: Status, Date, Source, Specs, Context, Decision,
Consequences (good and bad), Alternatives considered. They double as interview
material.
