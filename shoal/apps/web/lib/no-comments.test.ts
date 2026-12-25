import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";
import ts from "typescript";

interface Comment { text: string; position: number; documentsExport: boolean }

const root = path.resolve(import.meta.dirname, "../../..");
const { SyntaxKind } = ts;
const isScript = (file: string): boolean => /\.(ts|tsx|mts|mjs|js)$/.test(file);
const isJavaScript = (file: string): boolean => /\.m?js$/.test(file);
const isJsDoc = ({ kind }: ts.Node): boolean => kind >= SyntaxKind.FirstJSDocNode && kind <= SyntaxKind.LastJSDocNode;

const directive = /^\/\/\/\s*<reference\b|^(\/\/|\/\*)\s*(@ts-(expect-error|ignore)|eslint-(disable|enable))\b/;
const hasUrl = /https?:\/\//;
const upstreamFix = /^(\/\/|\/\*+)[\s*]*Upstream fix:/;
const typeAnnotation = /^\/\*\*[\s\S]*@(type|param|returns|typedef|template|satisfies|import)\b/;

const isAllowed = (file: string, { text, documentsExport }: Comment): boolean =>
  hasUrl.test(text) || upstreamFix.test(text) || directive.test(text) || documentsExport || (isJavaScript(file) && typeAnnotation.test(text));

function exportedStarts(source: ts.SourceFile): Set<number> {
  const names = new Set(source.statements.flatMap(statement =>
    ts.isExportDeclaration(statement) && !statement.moduleSpecifier && statement.exportClause && ts.isNamedExports(statement.exportClause)
      ? statement.exportClause.elements.map(({ propertyName, name }) => (propertyName ?? name).text) : []));
  const namesOf = (statement: ts.Statement): string[] => ts.isVariableStatement(statement)
    ? statement.declarationList.declarations.map(({ name }) => name.getText(source))
    : ts.isFunctionDeclaration(statement) || ts.isClassDeclaration(statement) || ts.isInterfaceDeclaration(statement) || ts.isTypeAliasDeclaration(statement) || ts.isEnumDeclaration(statement)
      ? [statement.name?.text ?? ""] : [];
  const isExported = (statement: ts.Statement): boolean => ts.isExportDeclaration(statement) || ts.isExportAssignment(statement)
    || (ts.canHaveModifiers(statement) && !!ts.getModifiers(statement)?.some(({ kind }) => kind === SyntaxKind.ExportKeyword))
    || namesOf(statement).some(name => names.has(name));
  return new Set(source.statements.filter(isExported).map(statement => statement.getStart(source)));
}

function commentsInScript(file: string, text: string): Comment[] {
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, file.endsWith(".tsx") ? ts.ScriptKind.TSX : isJavaScript(file) ? ts.ScriptKind.JS : ts.ScriptKind.TS);
  const exported = exportedStarts(source);
  const found: Comment[] = [];
  const visit = (node: ts.Node): void => {
    const children = node.getChildren(source).filter(child => !isJsDoc(child));
    if (children.length) return children.forEach(visit);
    if (node.kind === SyntaxKind.JsxText || node.kind === SyntaxKind.SyntaxList) return;
    const start = node.getStart(source);
    const scanner = ts.createScanner(ts.ScriptTarget.Latest, false, ts.LanguageVariant.Standard, text, undefined, node.pos, start - node.pos);
    for (let kind = scanner.scan(); kind !== SyntaxKind.EndOfFileToken; kind = scanner.scan()) {
      if (kind !== SyntaxKind.SingleLineCommentTrivia && kind !== SyntaxKind.MultiLineCommentTrivia) continue;
      const comment = scanner.getTokenText();
      const isDirectlyAbove = /^[ \t]*\r?\n?[ \t]*$/.test(text.slice(scanner.getTokenEnd(), start));
      found.push({ text: comment, position: scanner.getTokenStart(), documentsExport: comment.startsWith("/**") && isDirectlyAbove && exported.has(start) });
    }
  };
  visit(source);
  return found;
}

const cssToken = /"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'|url\(\s*[^"'\s)][^)]*\)|\/\*[\s\S]*?\*\//g;
const commentsInCss = (text: string): Comment[] => [...text.matchAll(cssToken)].filter(([token]) => token.startsWith("/*"))
  .map(match => ({ text: match[0], position: match.index, documentsExport: false }));

const refused = (file: string, text: string): string[] => (isScript(file) ? commentsInScript(file, text) : commentsInCss(text))
  .filter(comment => !isAllowed(file, comment))
  .map(comment => `${file}:${text.slice(0, comment.position).split("\n").length} ${comment.text.split("\n")[0]}`);

test("comment-like text in strings, templates, expressions and JSX is no comment", () => {
  assert.deepEqual(refused("a.tsx", [
    "const a = \"// no\", b = '/* no */', c = `// no ${a} /* no */`, d = /\\/\\*[/*]\\//;",
    "const e = <p title=\"// no\">// no /* no */ {a}</p>;",
  ].join("\n")), []);
  assert.deepEqual(refused("a.css", "a::before { content: \"/* no */\"; background: url(//host/*.png) }"), []);
});

test("every kind of comment outside the rule is found", () => {
  const found = (file: string, text: string) => refused(file, text).length;
  assert.equal(found("a.ts", "// one\nconst a = 1; // two\nf(/* three */ a); // four\n/** five */\nconst b = `${/* six */ a}`;\n// seven"), 7);
  assert.equal(found("a.tsx", "const a = <p>{/* one */}<b /* two */ />{a /* three */}</p>;"), 3);
  assert.equal(found("a.ts", "export interface A {\n  /** one */\n  b: string; // two\n}\n/** three */"), 3);
  assert.equal(found("a.ts", "/** one */\n\nexport const a = 1;\n// two\nexport const b = 2;"), 2);
  assert.equal(found("a.ts", "/** @type {string} */\nconst a = 1;"), 1);
  assert.equal(found("a.css", "/* one */ a { color: red /* two */ }"), 2);
});

test("a URL, an upstream fix, a directive and the documentation of an export may stay", () => {
  assert.deepEqual(refused("a.ts", [
    "/// <reference types=\"node\" />", "// See https://example.com", "// Upstream fix: the parser drops the last line.", "// @ts-expect-error",
    "/* eslint-disable no-empty */", "/** Counts. */", "export const a = 1;", "/** Adds. */", "function b() {}", "export { b };",
  ].join("\n")), []);
  assert.deepEqual(refused("a.mjs", "/** @type {string} */\nconst a = f();"), []);
  assert.deepEqual(refused("a.css", "/* Upstream fix: the property is inherited. */"), []);
});

test("no source file has a comment outside the rule", () => {
  const files = execFileSync("git", ["ls-files", "-z", "--cached", "--others", "--exclude-standard"], { cwd: root, encoding: "utf8", maxBuffer: 1 << 26 })
    .split("\0").filter(file => (isScript(file) || file.endsWith(".css")) && existsSync(path.join(root, file)));
  assert.ok(files.length > 300, `${files.length} files`);
  assert.deepEqual(files.flatMap(file => refused(file, readFileSync(path.join(root, file), "utf8"))), []);
});
