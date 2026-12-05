# Gateway console

Scope: the explicitly approved admin UI stretch milestone. Uses React, TypeScript, Vite, Tailwind CSS, the official shadcn/ui Button, and Lucide icons.

Direction: a quiet infrastructure workspace, with warm white surfaces, graphite navigation, and teal actions. Solid surfaces and clear hierarchy keep operational data easy to scan. System sans-serif text keeps the interface local and avoids external font requests; monospace is reserved for timings and JSON.

Information: Overview → Providers → Teams & budgets → Playground. Use existing `/metrics`, `/ready`, `/admin/status`, `/v1/models`, and `/v1/chat/completions` endpoints. Admin data requires an admin key; completions require a team key. No secret is included in the built frontend.

Data rules: show missing data as unavailable, never as zero. Counters are process totals; spend windows are UTC. Configuration and circuit state are not active health checks. Request history is only the current tab's playground activity. Do not fabricate trend charts or uptime percentages.

Interaction: semantic navigation, labeled controls, a native modal dialog, visible keyboard focus, inline errors, disabled busy controls, responsive tables, and reduced-motion support. Pause polling when the document is hidden; allow auto-refresh to be turned off.

Sources: the installed UI/UX Pro Max skill guided hierarchy and accessibility. The approved visual direction overrides its generic glassmorphism suggestion. Button source: https://ui.shadcn.com/r/styles/new-york/button.json (shadcn/ui, MIT). Icons: lucide-react (ISC).
