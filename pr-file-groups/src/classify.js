// Sorts changed file paths into review groups using path rules.
// Loaded as a classic content script (exposes globalThis.PRFileGroups) and
// imported by the Node tests.
(function () {
  "use strict";

  // Checked in order: the first group with a matching rule wins.
  const GROUPS = [
    {
      id: "generated",
      label: "Generated",
      rules: [
        /(^|\/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|bun\.lockb?|Cargo\.lock|poetry\.lock|uv\.lock|Pipfile\.lock|composer\.lock|Gemfile\.lock|go\.sum|flake\.lock)$/,
        /\.(min\.(js|css)|map|snap|pb\.go|lock)$/,
        /(^|\/)(dist|build|out|vendor|generated|__generated__|gen)\//,
        /(_pb2(_grpc)?\.pyi?|\.generated\.\w+|\.gen\.\w+|\.g\.dart)$/,
        /(^|\/)migrations?\/versions?\//,
        /(^|\/)(openapi|schema)\.generated\./,
      ],
    },
    {
      id: "tests",
      label: "Tests",
      rules: [
        /(^|\/)(tests?|__tests__|spec|specs|e2e|testing|fixtures?|__mocks__|mocks?|testdata|cypress|playwright)\//,
        /(^|\/)test_[^/]+\.\w+$/,
        /(_test|_spec|\.test|\.spec|Test|Tests|Spec)\.\w+$/,
        /(^|\/)conftest\.py$/,
      ],
    },
    {
      id: "docs",
      label: "Docs",
      rules: [
        /\.(md|mdx|markdown|rst|adoc)$/i,
        // Only documentation files in docs folders; code there (a docs site's
        // components, say) is implementation.
        /(^|\/)(docs?|documentation)\/(.*\/)?[^/]+\.(md|mdx|markdown|rst|adoc|txt|png|jpe?g|gif|svg|webp|pdf)$/i,
        /(^|\/)(README|CHANGELOG|CONTRIBUTING|LICENSE|NOTICE|AUTHORS|CODEOWNERS)(\.\w+)?$/i,
      ],
    },
    {
      id: "config",
      label: "Configuration",
      rules: [
        /(^|\/)\.[^/]+$/, // dotfiles such as .eslintrc, .env.example, .gitignore
        /(^|\/)\.(github|circleci|husky|vscode|devcontainer|changeset)\//,
        /\.(ya?ml|toml|ini|cfg|conf|properties|env|lock)$/i,
        /(^|\/)(Dockerfile|Containerfile|Makefile|Procfile|Justfile|Taskfile|Brewfile|Gemfile|Pipfile|Vagrantfile)(\.[\w.-]+)?$/,
        /(^|\/)docker-compose[\w.-]*$/,
        /(^|\/)(package|tsconfig|jsconfig|composer|deno|biome|turbo|nx|lerna|vercel|renovate|app|manifest)(\.[\w-]+)?\.jsonc?$/,
        /(^|\/)[\w.-]+\.config\.(js|cjs|mjs|ts|cts|mts|json)$/,
        /(^|\/)(requirements[\w.-]*\.txt|setup\.py|setup\.cfg|pyproject\.toml|go\.mod|Cargo\.toml|build\.gradle(\.kts)?|settings\.gradle(\.kts)?|pom\.xml|alembic\.ini)$/,
        /(^|\/)(terraform|infra|deploy|deployment|k8s|helm|charts)\//,
        /\.(tf|tfvars|hcl)$/,
      ],
    },
    { id: "implementation", label: "Implementation", rules: [] }, // fallback
  ];

  const FALLBACK = "implementation";

  function classify(path) {
    for (const group of GROUPS) {
      if (group.rules.some((rule) => rule.test(path))) return group.id;
    }
    return FALLBACK;
  }

  // Returns the groups in display order (implementation first), each with
  // its matching paths, sorted. Empty groups are kept so the UI can show 0.
  function groupPaths(paths) {
    const order = ["implementation", "config", "docs", "tests", "generated"];
    const byId = new Map(order.map((id) => [id, []]));
    for (const path of paths) byId.get(classify(path)).push(path);
    return order.map((id) => ({
      id,
      label: GROUPS.find((g) => g.id === id).label,
      paths: byId.get(id).sort((a, b) => a.localeCompare(b)),
    }));
  }

  globalThis.PRFileGroups = { GROUPS, classify, groupPaths };
})();
