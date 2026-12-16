import { test } from "node:test";
import assert from "node:assert/strict";
import "../src/classify.js";

const { classify, groupPaths } = globalThis.PRFileGroups;

const cases = {
  implementation: [
    "apps/materialsx-backend/src/apps/superadmin/api/user_delete.py",
    "apps/matgpt-backend/src/apps/chat/api/chat_api.py",
    "src/components/Button.tsx",
    "migrator/models/matgpt_checkpoints.py",
    "lib/latest.go",
    "src/contest/score.ts",
    "apps/web/materialsx-frontend/src/content/docs/docsContext.tsx",
    "docs/build.py",
  ],
  tests: [
    "apps/matgpt-backend/tests/test_checkpointing.py",
    "src/components/Button.test.tsx",
    "src/utils/date.spec.ts",
    "pkg/server/handler_test.go",
    "src/__tests__/App.tsx",
    "backend/conftest.py",
    "app/src/test/java/UserServiceTest.java",
    "e2e/approval.ts",
  ],
  config: [
    "package.json",
    "apps/web/tsconfig.json",
    ".github/workflows/ci.yml",
    "docker-compose.yml",
    "Dockerfile",
    "apps/web/vite.config.ts",
    ".env.example",
    "pyproject.toml",
    "requirements-dev.txt",
    "infra/main.tf",
    "alembic.ini",
  ],
  docs: ["README.md", "docs/architecture.md", "apps/web/CHANGELOG.md", "docs/diagram.png", "docs/guides/setup/notes.txt"],
  generated: [
    "package-lock.json",
    "pnpm-lock.yaml",
    "uv.lock",
    "go.sum",
    "src/api/__generated__/types.ts",
    "proto/user_pb2.py",
    "dist/index.js",
    "src/__snapshots__/App.test.tsx.snap",
    "migrator/migrations/versions/20261201_add_checkpoints.py",
  ],
};

for (const [group, paths] of Object.entries(cases)) {
  for (const path of paths) {
    test(`${path} -> ${group}`, () => assert.equal(classify(path), group));
  }
}

test("groupPaths keeps review order and sorts paths", () => {
  const groups = groupPaths(["b.py", "README.md", "a.py", "tests/test_a.py"]);
  assert.deepEqual(
    groups.map((g) => [g.id, g.paths]),
    [
      ["implementation", ["a.py", "b.py"]],
      ["config", []],
      ["docs", ["README.md"]],
      ["tests", ["tests/test_a.py"]],
      ["generated", []],
    ],
  );
});

test("folders written by a code generator are generated, whatever the file", () => {
  const base = "apps/web/materialsx-frontend/src/api/data-platform/";
  const paths = [
    `${base}.openapi-generator/CHECKSUMS`,
    `${base}.openapi-generator/FILES`,
    `${base}apis/FoldersApi.ts`,
    `${base}apis/index.ts`,
    `${base}models/DriveEventKind.ts`,
    `${base}runtime.ts`,
    "apps/web/materialsx-frontend/src/api/data-platform-client.ts",
    "apps/web/materialsx-frontend/src/content/docs/docsContext.tsx",
    "services/sdk/.openapi-generator-ignore",
    "services/sdk/models/Pet.ts",
  ];
  const groups = Object.fromEntries(PRFileGroups.groupPaths(paths).map((g) => [g.id, g.paths]));
  assert.deepEqual(groups.generated, paths.slice(0, 6).concat(paths.slice(8)).sort((a, b) => a.localeCompare(b)));
  assert.deepEqual(groups.implementation, [paths[6], paths[7]]);
  // Without the marker, the same files are ordinary code.
  assert.equal(PRFileGroups.classify(`${base}apis/FoldersApi.ts`), "implementation");
  // A marker at the top of the repository does not swallow the whole PR.
  assert.deepEqual(PRFileGroups.generatedRoots([".openapi-generator/FILES", "src/app.ts"]), []);
});
