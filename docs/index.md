# Documentation

These documents are part of the product. Each topic has exactly one owner below; other documents link to the owner instead of repeating it. Project-wide rules for contributors and agents are in [AGENTS.md](../AGENTS.md).

## Ownership

| Document | Owns | Change it when |
|---|---|---|
| [spec.md](spec.md) | What the system does: problem, decisions (`Dn`), source data findings, data model, tenant isolation, seed rules, API contract, UI screens, acceptance criteria (`ACn`), non-goals. | Behavior, schema, permissions, API shape or UI content changes, or an open question is answered. |
| [roadmap.md](roadmap.md) | Order of delivery: the 13 phases, what each builds, its "Done when" checks, status table, and the hand-off note written at the end of each phase. | A phase starts or finishes, scope moves between phases, or later work is scheduled. |
| [development.md](development.md) | How to work on the code as it stands today: prerequisites, the compose stack, setup, commands, environment variables, database roles, migrations, the three test suites, the table of which test covers which acceptance criterion, troubleshooting. | A command, variable, fixture, tool or setup step is added or changed. |
| [README.md](../README.md) | The shortest way to run the system: one command, the address, how to stop, what to do when a port is taken. Nothing else; it links here for the rest. | The run command, a published port or the address changes. |
| [frontend.md](frontend.md) | How the React app is built: structure, the API client and session handling, routes, the shared components, design tokens, frontend test helpers. | A shared component, token, route or frontend convention is added or changed. |

## Which document answers what

| Question | Go to |
|---|---|
| Should the system do X? What does this endpoint return? | [spec.md](spec.md) |
| Which constraint, policy or grant must exist? | [spec.md](spec.md), "Data Model" and "Tenant isolation" |
| What do I build next, and how do I know it is finished? | [roadmap.md](roadmap.md) |
| What did the previous phase leave for me? | [roadmap.md](roadmap.md), the hand-off note under that phase |
| How do I just run it? | [README.md](../README.md) |
| How do I start the database, run the tests, add a migration? | [development.md](development.md) |
| Which test proves ACn? | [development.md](development.md), "Acceptance criteria and their tests" |
| Why was it built this way, and what is left out? | [spec.md](spec.md), "Decisions" and "Non-goals"; [roadmap.md](roadmap.md), "Later" |
| Which component do I use for a table or a status? How do I call the API from a screen? | [frontend.md](frontend.md) |

If two documents disagree, spec.md wins on behavior and roadmap.md wins on order. Fix the other document in the same change.
