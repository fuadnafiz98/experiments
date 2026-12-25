/**
 * Films a page. Chromium sends a picture whenever something changed, in 2560 by 1440 pixels. Each is kept as a file with its time, and
 * ffmpeg puts them together afterwards. Playwright's own video has 1280 by 720 pixels only, which is too few for the text of the app.
 */
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { writeFile } from "node:fs/promises";
import path from "node:path";

/** Chromium sends its pictures in the resolution of the device only when it is started with this. */
export const browserArguments = ["--force-device-scale-factor=2"];

/** `at` is in seconds since 1970. From `speeds[i].at` on the film plays at `speeds[i].speed`, and the strip says so. */
export interface Recording { frames: { file: string; at: number }[]; speeds: { at: number; speed: number }[]; endedAt: number }

/** At most this many pictures a second, so that taking them does not slow the app down. */
const framesPerSecond = 15;

export class Camera {
  private readonly recording: Recording = { frames: [], speeds: [], endedAt: 0 };
  private readonly writes: Promise<void>[] = [];
  private client: any;

  constructor(private readonly folder: string) {}

  async start(page: any): Promise<void> {
    rmSync(this.folder, { recursive: true, force: true });
    mkdirSync(this.folder, { recursive: true });
    this.client = await page.context().newCDPSession(page);
    this.client.on("Page.screencastFrame", ({ data, metadata, sessionId }: { data: string; metadata: { timestamp: number }; sessionId: number }) => {
      const file = `${String(this.recording.frames.length).padStart(6, "0")}.jpg`;
      this.recording.frames.push({ file, at: metadata.timestamp });
      this.writes.push(writeFile(path.join(this.folder, file), Buffer.from(data, "base64")));
      setTimeout(() => this.client?.send("Page.screencastFrameAck", { sessionId }).catch(() => undefined), 1_000 / framesPerSecond);
    });
    await this.client.send("Page.startScreencast", { format: "jpeg", quality: 92, maxWidth: 2560, maxHeight: 1440 });
  }

  /** From now on. The strip has to show the same number. */
  speed = (speed: number): void => void this.recording.speeds.push({ at: Date.now() / 1_000, speed });

  async stop(): Promise<void> {
    await this.client.send("Page.stopScreencast");
    this.client = undefined;
    this.recording.endedAt = Date.now() / 1_000;
    await Promise.all(this.writes);
    writeFileSync(path.join(this.folder, "recording.json"), JSON.stringify(this.recording));
  }
}

/** How long each picture stays, played at the speed that the strip showed at that time. */
export function durations({ frames, speeds, endedAt }: Recording): number[] {
  // A moment that spans a change of speed is split there.
  const played = (from: number, to: number): number => {
    const cuts = [from, ...speeds.map(({ at }) => at).filter(at => at > from && at < to), to];
    return cuts.slice(1).reduce((sum, end, index) => sum + (end - cuts[index]!) / (speeds.findLast(({ at }) => at <= cuts[index]!)?.speed ?? 1), 0);
  };
  return frames.map(({ at }, index) => Math.max(0, played(at, frames[index + 1]?.at ?? Math.max(at, endedAt))));
}

/** Puts a recording together as an mp4 and returns its length in seconds. */
export function assemble(folder: string, file: string): number {
  const recording = JSON.parse(readFileSync(path.join(folder, "recording.json"), "utf8")) as Recording;
  if (!recording.frames.length) throw new Error("The recording has no pictures.");
  const lengths = durations(recording);
  const list = path.join(folder, "frames.txt");
  // ffmpeg ignores the duration of the last entry unless the picture is named once more.
  writeFileSync(list, `ffconcat version 1.0\n${recording.frames.map((frame, index) => `file ${frame.file}\nduration ${lengths[index]!.toFixed(4)}`).join("\n")}\nfile ${recording.frames.at(-1)!.file}\n`);
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-f", "concat", "-i", list, "-fps_mode", "cfr", "-r", "25", "-c:v", "libx264", "-preset", "medium", "-tune", "stillimage", "-crf", "24", "-pix_fmt", "yuv420p", "-movflags", "+faststart", file]);
  return Number(execFileSync("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", file], { encoding: "utf8" }));
}
