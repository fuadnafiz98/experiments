export interface Piece { text: string; style: string }
interface Cell { character: string; style: string }

const colours: Record<number, string> = { 31: "text-destructive", 32: "text-success", 33: "text-warning", 34: "text-primary", 35: "text-primary", 36: "text-primary", 90: "text-muted-foreground", 91: "text-destructive", 92: "text-success", 93: "text-warning", 94: "text-primary", 95: "text-primary", 96: "text-primary" };

/** Keeps the lines of a terminal: it applies colours, line breaks and the cursor movements that build tools print. */
export class Screen {
  private lines: Cell[][] = [[]];
  private row = 0;
  private column = 0;
  private colour = "";
  private isBold = false;
  private isDim = false;
  private rest = "";

  constructor(private readonly columns: number, private readonly rows: number) {}

  print(text: string, style?: string): void {
    const whole = this.rest + text;
    const cut = whole.match(/\x1b(?:\[[0-9;?]*|\][^\x07\x1b]*|\(?)?$/);
    this.rest = cut ? cut[0] : "";
    for (const [, code, values, final, single] of whole.slice(0, whole.length - this.rest.length).matchAll(/(\x1b\[([0-9;?]*)([A-Za-z])|\x1b\][^\x07]*\x07|\x1b\(.|\x1b.)|([^])/gu)) {
      if (code) { if (final) this.control(final, values ?? ""); }
      else this.put(single!, style);
    }
  }

  private put(character: string, style?: string): void {
    if (character === "\n") { this.row++; this.column = 0; }
    else if (character === "\r") this.column = 0;
    else if (character === "\b") this.column = Math.max(0, this.column - 1);
    else if (character === "\t") this.column = Math.min(this.columns - 1, (Math.floor(this.column / 8) + 1) * 8);
    else if (character >= " ") {
      if (this.column >= this.columns) { this.row++; this.column = 0; }
      const line = this.line();
      while (line.length < this.column) line.push({ character: " ", style: "" });
      line[this.column++] = { character, style: style ?? [this.colour, this.isBold ? "font-semibold" : "", this.isDim ? "text-muted-foreground" : ""].filter(Boolean).join(" ") };
    }
    this.line();
  }

  private line(): Cell[] {
    while (this.lines.length <= this.row) this.lines.push([]);
    const surplus = this.lines.length - 4 * this.rows;
    if (surplus > 0) { this.lines.splice(0, surplus); this.row -= surplus; }
    return this.lines[this.row]!;
  }

  private control(final: string, values: string): void {
    const numbers = values.split(";").map(Number), first = numbers[0] || 0;
    if (final === "m") this.colourBy(numbers);
    else if (final === "K") { if (first === 0) this.line().splice(this.column); else if (first === 2) this.line().splice(0); }
    else if (final === "G") this.column = Math.max(1, first) - 1;
    else if (final === "A") this.row = Math.max(0, this.row - Math.max(1, first));
    else if (final === "B") { this.row += Math.max(1, first); this.line(); }
    else if (final === "C") this.column = Math.min(this.columns - 1, this.column + Math.max(1, first));
    else if (final === "D") this.column = Math.max(0, this.column - Math.max(1, first));
    else if (final === "J") { this.line().splice(this.column); this.lines.splice(this.row + 1); }
  }

  private colourBy(numbers: number[]): void {
    if (numbers[0] === 38 || numbers[0] === 48) return;
    for (const number of numbers) {
      if (number === 0) { this.colour = ""; this.isBold = this.isDim = false; }
      else if (number === 1) this.isBold = true;
      else if (number === 2) this.isDim = true;
      else if (number === 22) this.isBold = this.isDim = false;
      else if (number === 39) this.colour = "";
      else if (number >= 30 && number < 38 || number >= 90 && number < 98) this.colour = colours[number] ?? "";
    }
  }

  shown(): Piece[][] {
    const lines = this.lines.slice(0, Math.max(this.row, this.lines.findLastIndex(line => line.length > 0)) + 1);
    return lines.slice(-this.rows).map(line => line.reduce<Piece[]>((pieces, { character, style }) => {
      const last = pieces.at(-1);
      if (last?.style === style) last.text += character;
      else pieces.push({ text: character, style });
      return pieces;
    }, []));
  }
}

/** Returns when each piece of output appears in the film: a wait is cut to `gap` milliseconds, and the whole to `most`. */
export function shortened(times: number[], gap: number, most: number): number[] {
  let at = 0;
  const cut = times.map((time, index) => at += Math.min(gap, time - (times[index - 1] ?? 0)));
  const share = Math.min(1, most / (cut.at(-1) || 1));
  return cut.map(time => time * share);
}

const escape = /\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07|\x1b\(.|\r/g;

export const plainText = (output: [number, string][]): string => output.map(([, text]) => text).join("").replace(escape, "");
