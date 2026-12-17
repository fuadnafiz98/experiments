// Records an annotated tour of Memory Garden from the running app.
//   rm -rf .cloudflare/state && npm run dev     (in another terminal; a fresh simulator)
//   npm run tour:video                          (TOUR_URL defaults to http://localhost:5173)
// Writes docs/videos/memory-garden-tour.mp4 at the repository root (needs ffmpeg),
// or keeps the raw .webm when ffmpeg is missing.
import { createRequire } from "node:module";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readdirSync, renameSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const base = process.env.TOUR_URL ?? "http://localhost:5173";
const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), "../../../..");
const outDir = join(repoRoot, "docs/videos");
const out = join(outDir, "memory-garden-tour.mp4");
const size = { width: 1440, height: 900 };

// ---------------------------------------------------------------- seed before recording
async function ensureSeeded() {
  const headers = { "content-type": "application/json", origin: base };
  const login = await fetch(`${base}/api/garden/session`, { method: "POST", headers, body: JSON.stringify({ user: "maya" }) });
  const cookie = login.headers.get("set-cookie")?.split(";")[0];
  if (!cookie) throw new Error("Could not sign in. Is the dev server running with Memory Garden enabled?");
  const repos = await fetch(`${base}/api/garden/artifacts/namespaces/memory-maya/repos`, { headers: { cookie } }).then((response) => response.json());
  if (Array.isArray(repos.result) && repos.result.some((repo) => repo.name === "checkout-app")) return;
  console.log("Seeding the demo workspaces…");
  const seeded = await fetch(`${base}/api/garden/seed`, { method: "POST", headers: { ...headers, cookie } });
  if (!seeded.ok) throw new Error(`Seeding failed: ${seeded.status} ${await seeded.text()}`);
}

// ---------------------------------------------------------------- overlays drawn in the page
// A cursor that follows the mouse, a caption bar and a highlight ring. They use the
// design system's own color tokens and the page's font.
const overlayScript = () => {
  const install = () => {
    if (document.getElementById("tour-cursor")) return;
    const style = document.createElement("style");
    style.textContent = `
      #tour-cursor { position: fixed; z-index: 2147483647; width: 18px; height: 18px; margin: -9px 0 0 -9px; border-radius: 9999px;
        background: color-mix(in srgb, var(--foreground) 35%, transparent); border: 2px solid var(--background);
        box-shadow: 0 0 0 1px var(--foreground); pointer-events: none; transition: transform 120ms ease; left: -40px; top: -40px; }
      #tour-cursor.down { transform: scale(0.7); }
      #tour-caption { position: fixed; z-index: 2147483646; left: 50%; bottom: 28px; transform: translateX(-50%); max-width: 920px;
        padding: 14px 20px; border-radius: 14px; background: var(--foreground); color: var(--background); font-size: 17px; line-height: 1.45;
        pointer-events: none; opacity: 0; transition: opacity 250ms ease; }
      #tour-caption.on { opacity: 1; }
      #tour-caption b { display: block; font-size: 12px; letter-spacing: 0.06em; text-transform: uppercase; opacity: 0.65; margin-bottom: 2px; font-weight: 500; }
      #tour-caption code { font-family: var(--font-mono, monospace); font-size: 15px; }
      #tour-ring { position: fixed; z-index: 2147483645; border-radius: 12px; border: 3px solid var(--foreground);
        box-shadow: 0 0 0 4px var(--background); pointer-events: none; opacity: 0; transition: all 250ms ease; }
      #tour-ring.on { opacity: 1; }
      #tour-card { position: fixed; inset: 0; z-index: 2147483646; display: flex; flex-direction: column; align-items: center; justify-content: center;
        gap: 14px; background: var(--background); color: var(--foreground); text-align: center; opacity: 0; transition: opacity 400ms ease; pointer-events: none; }
      #tour-card.on { opacity: 1; }
      #tour-card h1 { font-size: 44px; font-weight: 600; margin: 0; }
      #tour-card p { font-size: 20px; margin: 0; max-width: 760px; opacity: 0.7; line-height: 1.5; }`;
    document.head.append(style);
    for (const id of ["tour-cursor", "tour-caption", "tour-ring", "tour-card"]) {
      const element = document.createElement("div");
      element.id = id;
      document.body.append(element);
    }
    const cursor = document.getElementById("tour-cursor");
    addEventListener("mousemove", (event) => {
      cursor.style.left = `${event.clientX}px`;
      cursor.style.top = `${event.clientY}px`;
    }, true);
    addEventListener("mousedown", () => cursor.classList.add("down"), true);
    addEventListener("mouseup", () => cursor.classList.remove("down"), true);
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", install);
  else install();
};

// ---------------------------------------------------------------- recording
await ensureSeeded();
const videoDir = mkdtempSync(join(tmpdir(), "memory-garden-tour-"));
const browser = await chromium.launch();
const context = await browser.newContext({ viewport: size, recordVideo: { dir: videoDir, size } });
await context.addInitScript(overlayScript);
const page = await context.newPage();

const pause = (ms) => page.waitForTimeout(ms);
const main = () => page.locator("main");

async function caption(step, text, ms = 3200) {
  console.log(`· ${step}`);
  await page.evaluate(
    ([step, text]) => {
      const element = document.getElementById("tour-caption");
      element.innerHTML = `<b>${step}</b>${text}`;
      element.classList.add("on");
    },
    [step, text],
  );
  await pause(ms);
}
async function hideCaption() {
  await page.evaluate(() => document.getElementById("tour-caption")?.classList.remove("on"));
}
async function ring(locator, pad = 6) {
  const target = locator.first();
  await target.scrollIntoViewIfNeeded();
  const box = await target.boundingBox();
  if (!box) return;
  await page.evaluate(
    ([x, y, w, h]) => {
      const element = document.getElementById("tour-ring");
      Object.assign(element.style, { left: `${x}px`, top: `${y}px`, width: `${w}px`, height: `${h}px` });
      element.classList.add("on");
    },
    [box.x - pad, box.y - pad, box.width + pad * 2, box.height + pad * 2],
  );
}
async function unring() {
  await page.evaluate(() => document.getElementById("tour-ring")?.classList.remove("on"));
}
async function card(title, text, ms) {
  await page.evaluate(
    ([title, text]) => {
      const element = document.getElementById("tour-card");
      element.innerHTML = `<h1>${title}</h1><p>${text}</p>`;
      element.classList.add("on");
    },
    [title, text],
  );
  await pause(ms);
}
async function hideCard() {
  await page.evaluate(() => document.getElementById("tour-card")?.classList.remove("on"));
  await pause(500);
}
/** Moves the visible cursor to the element, then clicks it. */
async function click(locator, options = {}) {
  const target = locator.first();
  await target.waitFor({ state: "visible", timeout: 60_000 });
  await target.scrollIntoViewIfNeeded();
  const box = await target.boundingBox();
  if (box) await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 18 });
  await pause(250);
  await target.click(options);
}
const tab = (name) => click(main().getByRole("tab", { name, exact: true }));
const waitText = (text, timeout = 60_000) => page.getByText(text).first().waitFor({ timeout });

const recordingStarted = Date.now();
await page.goto(`${base}/garden`);
// 0. Title. The card goes up first; sign-in and loading happen behind it, and the
// frames before it are trimmed off.
await card("Memory Garden", "Agent memory that is versioned, reviewable and repairable, kept as git repositories in Cloudflare Artifacts. Recorded from the running app on the local Artifacts simulator.", 0);
const trimSeconds = (Date.now() - recordingStarted) / 1000 + 0.3;
await page.mouse.move(720, 450);
await page.getByLabel("Demo user").selectOption("maya");
await page.locator("[data-workspace]").waitFor();
await page.locator("[data-timeline-commit]").waitFor({ timeout: 30_000 });
await page.locator("[data-patch], text=Only the session log changed.").first().waitFor({ timeout: 30_000 }).catch(() => {});
await pause(4500);
await hideCard();

// 1. Workspaces
await ring(page.locator("aside"));
await caption("Workspaces", "Each workspace keeps its agent memory in its own Artifacts repository. <code>listReposAcross</code> reads three namespaces; the two Maya has no grant for come back as named errors.", 4800);
await unring();

// 2. Timeline
await ring(page.locator("[data-timeline-commit]").locator(".."), 4);
await caption("Timeline", "Every agent session is a commit: the prompt, what it learned and the memory files it changed.", 3500);
await unring();
await click(main().locator("[data-slot=\"slider-thumb\"]"));
await page.keyboard.press("Home");
await caption("Timeline", "Press Play to step through the sessions with <code>listCommits</code> and <code>getCommitDiff</code>. The tree on the right is the memory at that commit.", 1200);
await click(main().getByRole("button", { name: "Play" }));
await pause(6500);
await click(main().getByRole("button", { name: "Pause" }));
await hideCaption();

// 3. An agent writes through git
await ring(main().getByRole("button", { name: "Run an agent session" }));
await caption("Agents write through git", "The Worker mints a write token for this one repository, valid for 300 seconds. A local runner commits and pushes with it, then the token is revoked.", 3800);
await unring();
await click(main().getByRole("button", { name: "Run an agent session" }));
await waitText("Agent session committed");
await pause(1200);
await tab("Activity");
await page.locator('[data-push-status="received"]').waitFor({ timeout: 30_000 });
await ring(page.locator('[data-activity="token.minted"]'));
await caption("Activity", "The mint is logged with its id, scope and lifetime. The browser never sees the token.", 3800);
await ring(page.locator('[data-push-status="received"]'));
await caption("Live updates", "Artifacts sends a push event to a Workflow. The page invalidates <code>artifactsTags.repo</code> and every view re-reads.", 4000);
await unring();

// 4. Dream: the messy branch
await tab("Dream");
await click(main().getByRole("button", { name: /^dream\/2026-11-23$/ }));
await waitText("This dream deletes facts without merging them");
await ring(page.getByText("This dream deletes facts without merging them").locator("../.."));
await caption("Dream review", "An interrupted dream from last month. <code>compareBranches</code> shows it deleted a fact without saying where it went.", 4200);
await unring();
await click(main().getByRole("button", { name: "Discard" }));
await waitText("Discarded dream/2026-11-23");
await hideCaption();

// 5. Dream now
await ring(main().getByRole("button", { name: "Dream now" }));
await caption("Dreaming", "A scripted, nightly-style consolidation writes a <code>dream/</code> branch, never main. No API key needed.", 3000);
await unring();
await click(main().getByRole("button", { name: "Dream now" }));
await waitText(/^dream: write report for /);
await pause(800);
await ring(page.getByRole("list", { name: "Dream commits" }));
await caption("Dreaming", "One commit per step: merge duplicate facts, promote repeated mistakes to lessons, drop stale items, write a report.", 4500);
await unring();
await click(main().getByRole("button", { name: "Review in Kumo compare" }));
await page.locator("[data-artifacts-root]").waitFor();
await pause(2500);
await caption("Kumo compare", "The same branch in the Kumo Artifacts block's Compare view, diffed from the merge base.", 4000);
await tab("Dream");
await click(main().getByRole("button", { name: "Approve and merge" }));
await waitText(/Merged dream\/.* into main/);
await caption("Approved", "Approving merges the dream into main and deletes the branch.", 2600);

// 6. Forks
await tab("Forks");
await page.getByRole("table", { name: "Scorecard" }).waitFor();
await caption("Fork experiments", "<code>forkRepo</code> copies the workspace; a different strategy runs on the copy, and the original stays untouched.", 2500);
await click(main().getByRole("button", { name: "Fork and try aggressive" }));
await waitText(/Forked to checkout-app--aggressive/);
await page.waitForFunction(() => document.querySelectorAll('table[aria-label="Scorecard"] thead th').length > 2, null, { timeout: 30_000 });
await pause(800);
await ring(page.getByRole("table", { name: "Scorecard" }));
await caption("Scorecard", "The aggressive strategy folds old session logs into an archive. Files, duplicates, lessons and diff size side by side.", 4500);
await unring();

// 7. Retro
await tab("Retro");
await page.locator("[data-retro-file] [data-line]").first().waitFor({ timeout: 30_000 });
await caption("Retro", "Select the lines that are wrong with <code>useCodeSelection</code>, and say why.", 2200);
await click(page.locator('[data-line="6"]'));
await click(page.locator('[data-line="8"]'), { modifiers: ["Shift"] });
await pause(600);
await click(page.getByLabel("Note"));
await page.getByLabel("Note").pressSequentially("This lesson is too vague to act on. Name the exact command.", { delay: 28 });
await click(main().getByRole("button", { name: "Add to agent context" }));
await page.getByLabel("Prompt for the next agent").waitFor();
await ring(page.getByLabel("Prompt for the next agent"));
await caption("Agent context", "<code>useAgentContextTray</code> turns the selection and note into the prompt the next agent would receive.", 4200);
await unring();
await click(main().getByRole("button", { name: "Commit as correction" }));
await waitText("Correction committed");
await caption("Correction", "Committed as a correction file, linked from the lesson it cites.", 2400);

// 8. Health
await tab("Health");
await page.getByText("Churning").first().waitFor({ timeout: 60_000 });
await ring(page.getByRole("table", { name: "Churn" }));
await caption("Memory health", "Read from history in the Worker: files rewritten again and again, lessons that were added and removed, values that flip back.", 4200);
await page.mouse.wheel(0, 650);
await pause(1200);
await page.locator("[data-last-changed='facts'] tbody tr td button").first().waitFor({ timeout: 60_000 });
await ring(page.locator("[data-last-changed='facts']"));
await caption("Last changed", "<code>lastChanges</code> finds the newest commit that touched each file.", 3500);
await unring();
await page.mouse.wheel(0, -2000);
await pause(800);
await click(main().getByRole("button", { name: "Roll back to known-good" }));
await page.getByRole("alertdialog").waitFor();
await caption("Known-good", "Roll back to the <code>known-good</code> tag. It is a new commit, so nothing leaves history.", 2800);
await click(page.getByRole("alertdialog").getByRole("button", { name: "Roll back" }));
await waitText("Rolled back to known-good");
await hideCaption();

// 9. Connections
await tab("Connections");
await page.waitForFunction(() => Number(document.querySelector("[data-graph-nodes]")?.getAttribute("data-graph-nodes")) > 10, null, { timeout: 30_000 });
await caption("Connections", "An index of paths, links and keywords, rebuilt in the Worker after every write. Lines are Markdown links between memory files.", 3200);
const node = page.locator("[data-node]").nth(8);
const nodeBox = await node.boundingBox();
if (nodeBox) await page.mouse.move(nodeBox.x + nodeBox.width / 2, nodeBox.y + nodeBox.height / 2, { steps: 18 });
await pause(1500);
await click(page.getByLabel("Search memory"));
await page.getByLabel("Search memory").pressSequentially("payments", { delay: 60 });
await page.locator("[data-hit]").first().waitFor();
await pause(1200);
await caption("Search", "Matching documents stand out in the graph. Click one to open it in the Kumo block.", 1500);
await click(page.locator("[data-hit]").first());
await page.locator("[data-artifacts-root]").waitFor();
await pause(3000);
await hideCaption();

// 10. Access as Sam
await caption("Access", "Sam may read Maya's checkout-app memory but not change it.", 1800);
await Promise.all([
  page.waitForResponse((response) => response.url().endsWith("/api/garden/session") && response.request().method() === "GET"),
  page.getByLabel("Demo user").selectOption("sam"),
]);
// Sam reads memory-sam and one workspace in memory-maya; only memory-priya is refused.
await page.waitForFunction(() => document.querySelectorAll("[data-namespace-error]").length === 1, null, { timeout: 30_000 });
await pause(800);
await click(page.locator("aside").getByRole("button", { name: /checkout-app/ }));
await waitText("Read only");
await ring(page.getByText("Read only"));
await caption("Access", "Read only: the write buttons are off, and the Worker refuses his writes anyway.", 3000);
await unring();
await tab("Access");
await click(main().getByRole("button", { name: "Run all" }));
await page.waitForFunction(() => document.querySelectorAll("[data-probe-match]").length === 8, null, { timeout: 90_000 });
await caption("Access checks", "Signed out 401, another user's memory 403, a write to a read-only workspace 403, a token minted in the browser 403, and a push with another repository's token refused.", 5500);
await hideCaption();

// 11. End
await card("Memory Garden", "artifacts-explorer/ in this repository · npm run dev, then open /garden", 4000);

await context.close();
await browser.close();

// ---------------------------------------------------------------- save
mkdirSync(outDir, { recursive: true });
const raw = join(videoDir, readdirSync(videoDir).find((name) => name.endsWith(".webm")));
try {
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-ss", trimSeconds.toFixed(2), "-i", raw, "-c:v", "libx264", "-preset", "slow", "-crf", "30", "-pix_fmt", "yuv420p", "-r", "25", "-movflags", "+faststart", out]);
  console.log(`Wrote ${out}`);
} catch {
  const fallback = out.replace(/\.mp4$/, ".webm");
  renameSync(raw, fallback);
  console.log(`ffmpeg failed or is missing; wrote ${fallback}`);
}
rmSync(videoDir, { recursive: true, force: true });
