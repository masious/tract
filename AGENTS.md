## Source of truth

The documents under `docs/` are part of the product, not historical notes. Use the ownership table in [docs/index.md](docs/index.md) to find the authoritative document for a decision: [docs/spec.md](docs/spec.md) for behavior, [docs/roadmap.md](docs/roadmap.md) for delivery order and status, [docs/development.md](docs/development.md) for how to run, test and change the code. When documents appear to conflict, stop and reconcile them before implementing the affected behavior. Notify the user of obselete documents and suggest to update them.

Documentation is part of the definition of done:

- Update every existing document affected by a behavior, schema, permission, workflow, design-token, operational, or architectural change.
- If a substantial new feature has no natural owning document, create a focused document for it and add it to `docs/index.md`.
- Update [docs/roadmap.md](docs/roadmap.md) when scope or delivery status changes.
- Do not leave documentation cleanup as unspecified follow-up work.
- Keep documents focused and link to the owner instead of duplicating rules in several places.
