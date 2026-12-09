export const sampleFiles: Record<string, string> = {
  "src/app.ts": `import { greet } from "./greet";

export function run(name: string) {
  return greet(name);
}
`,
  "src/greet.ts": `export function greet(name: string): string {
  return \u0060Hello, \u0024{name}!\u0060;
}
`,
  "tests/greet.test.ts": `import assert from "node:assert/strict";
import { test } from "node:test";
import { greet } from "../src/greet";

test("greets a visitor by name", () => {
  assert.equal(greet("Ada"), "Hello, Ada!");
});
`,
  "package.json": `{
  "name": "starter-kit",
  "type": "module",
  "scripts": { "test": "tsx --test tests/*.test.ts" }
}
`,
  "README.md": "# Starter Kit\n\nA tiny TypeScript greeting application.\n\nRun the tests with npm test.\n",
};
