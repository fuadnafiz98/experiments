/**
 * How scripts act as a person in a running Shoal: they sign in like everybody else and send the session cookie.
 *
 *   const session = await signIn("http://127.0.0.1:3000", "Quill Coppergate");
 *   await fetch(`${base}/api/search`, { method: "POST", headers: { ...session.headers, "Content-Type": "application/json" }, body });
 *   await context.addCookies([session.cookie]);     // Playwright. Load the page again afterwards.
 *
 * SHOAL_PASSPHRASE replaces the passphrase of the generated company.
 */

/** Everybody in the generated company shares it, see apps/web/lib/session.ts. */
const samplePassphrase = "shoal-sample";

/** @param {string} base @param {string} person id or full name */
export async function signIn(base, person, passphrase = process.env.SHOAL_PASSPHRASE ?? samplePassphrase) {
  const { people } = await answered(await fetch(`${base}/api/session`));
  const found = people.find(({ id, name }) => id === person || name === person);
  if (!found) throw new Error(`Nobody named ${person} can sign in at ${base}.`);
  const response = await fetch(`${base}/api/session`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ personId: found.id, passphrase }) });
  const { viewer } = await answered(response);
  const [name, value] = response.headers.getSetCookie()[0].split(";")[0].split("=");
  return { viewer, headers: { Cookie: `${name}=${value}` }, cookie: { name, value, url: base, httpOnly: true, sameSite: /** @type {const} */ ("Lax") } };
}

/** @param {Response} response */
async function answered(response) {
  if (!response.ok) throw new Error(`Signing in failed with status ${response.status}: ${await response.text()}`);
  return response.json();
}
