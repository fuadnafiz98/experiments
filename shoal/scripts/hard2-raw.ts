import { appendFileSync, existsSync, mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { sha256 } from "./hard2-corpus";
import type { Request, Step } from "./hard2-types";

export interface RawResponse { status: number; type: string | null; ms: number; text: string }
/** Describes everything that was sent for one step. A step that reads further pages has one response for each. */
export interface Exchange {
  step: string; as: Step["as"]; request: Request; responses: RawResponse[];
  comparedWith?: string;
  race?: string;
  error?: string;
}
export interface RawProblem { step: string; text: string; late?: true; leak?: true }

/**
 * Sets the size limits of the raw file in bytes.
 * Flagged steps may use the whole size of a run. The others leave `reserved` of it free, so that many failures never crowd out a leak.
 */
export const caps = { response: 1_048_576, run: 67_108_864, reserved: 16_777_216 };

const parsed = (text: string): unknown => { try { return JSON.parse(text) as unknown; } catch { return text; } };

/**
 * Writes the raw responses of a run to a file.
 * The file has private content of the generated company, so it stays out of git. It never has a session, because neither cookies nor other
 * headers are written.
 */
export class RawFile {
  private bytes = 0;
  private steps = 0;
  private shortened = 0;

  constructor(readonly file: string, private readonly limits = caps) {
    if (existsSync(file)) throw new Error(`${path.basename(file)} exists already. Choose another --label, raw responses are not mixed.`);
    mkdirSync(path.dirname(file), { recursive: true });
    writeFileSync(file, "");
  }

  private stored({ text, ...response }: RawResponse, isFlagged: boolean): Record<string, unknown> {
    const size = Buffer.byteLength(text);
    const room = Math.max(0, Math.min(this.limits.response, this.limits.run - this.bytes - (isFlagged ? 0 : this.limits.reserved)));
    if (size <= room) {
      this.bytes += size;
      return { ...response, bytes: size, body: parsed(text) };
    }
    this.shortened++;
    const start = Buffer.from(text).subarray(0, room).toString();
    this.bytes += room;
    const steps = room ? (parsed(text) as { steps?: unknown } | null)?.steps : undefined;
    const log = steps === undefined ? "" : JSON.stringify(steps);
    const fits = log !== "" && Buffer.byteLength(log) <= Math.min(this.limits.response, this.limits.run - this.bytes);
    if (fits) this.bytes += Buffer.byteLength(log);
    return { ...response, bytes: size, sha256: sha256(text), cutTo: room, start, ...(fits ? { toolLog: steps } : {}) };
  }

  keep(scenario: string, problems: RawProblem[], exchanges: Exchange[]): void {
    const failed = new Set(problems.map(({ step }) => step));
    const compared = new Set(exchanges.flatMap(({ step, comparedWith }) => comparedWith && failed.has(step) ? [comparedWith] : []));
    const write = (step: string, own: RawProblem[], rest: Record<string, unknown>) => {
      this.steps++;
      appendFileSync(this.file, `${JSON.stringify({ scenario, step, flagged: own.some(({ leak }) => leak), problems: own, ...rest })}\n`);
    };
    const chosen = exchanges.filter(({ step, race }) => failed.has(step) || compared.has(step) || (race !== undefined && failed.has(race)));
    const problemsOf = ({ step, race }: Exchange) => problems.filter(problem => problem.step === step || problem.step === race);
    for (const exchange of [...chosen].sort((a, b) => Number(problemsOf(b).some(({ leak }) => leak)) - Number(problemsOf(a).some(({ leak }) => leak)))) {
      const own = problemsOf(exchange);
      const { step, as, request, responses, error } = exchange;
      write(step, own, { as, request, ...(own.length ? {} : { note: "It passed. Another step was compared with it." }), ...(error ? { error } : {}), responses: responses.map(response => this.stored(response, own.some(({ leak }) => leak))) });
    }
    for (const step of failed) if (!exchanges.some(exchange => exchange.step === step || exchange.race === step)) write(step, problems.filter(problem => problem.step === step), { note: "Nothing was sent.", responses: [] });
  }

  summary = () => ({ file: path.basename(this.file), steps: this.steps, bytes: this.bytes, shortened: this.shortened });
}
