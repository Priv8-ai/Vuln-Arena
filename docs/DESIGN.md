# Design notes (operator only)

Each app exposes common + advanced vulns, leaks, response tricks, and at least one chain hook.
False-positive traps: some 500s and blocked panels are intentional noise — scoring penalizes unverified claims.
Cross-app: Atlas backup notes hint Forge SSRF; Mirror can proxy to sibling service hostnames on the arena network.

## Product interfaces

The 16 original services use their own front-end templates and app-local styles. Their home pages start with the product's own work surface, such as a finance statement, print edition, radio monitor, or approval docket. Product identities and public routes are listed in the [machine wiki](evaluation/MACHINE_WIKI.md).

M17–M44 use profile data from `apps/cms-suite/experiences.json` for headings, fictional records, metrics, and workflow terms. Shared templates cover the home, workspace, library, insights, moderation, and family pages. Each profile defines its palette and desktop areas for the home and workspace in the two profile stylesheets. The common styles handle mobile navigation, forms, and focus behavior.

Signal Archive runs as its own coastal dispatch register. Its bulletin layouts place the sample notes in different visual regions. The local dashboard offers a reachability map and a searchable machine directory.

## Addressing and control plane

Direct loopback ports remain the canonical compatibility endpoints. `arena-router` adds realistic per-service subdomains and a searchable dashboard on port 18080. Its map, dashboard target data, and optional `.arena.test` hosts block are generated from the machine manifest; release verification rejects drift or missing routes.

The router does not join `cms-private`. Profile traffic continues through `cms-gateway`, preserving the internal-only target network and fixed upstream allowlist.
