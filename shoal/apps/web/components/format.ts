import type { Citation, Id, MemoryRecord, SearchHit } from "../lib/contract";

const time = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
const day = new Intl.DateTimeFormat(undefined, { weekday: "long", day: "numeric", month: "long" });
const date = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", year: "numeric" });
const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
const compact = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
const whole = new Intl.NumberFormat();

export const formatTime = (ts: string) => time.format(new Date(ts));
export const formatDate = (ts: string) => date.format(new Date(ts));
export const formatDateTime = (ts: string) => dateTime.format(new Date(ts));
export const formatCompact = (value: number) => compact.format(value);
export const formatNumber = (value: number) => whole.format(value);
export const plural = (count: number, noun: string, many = `${noun}s`) => `${whole.format(count)} ${count === 1 ? noun : many}`;

export function formatMs(value: number | null): string {
  if (value === null) return "—";
  return value >= 1000 ? `${(value / 1000).toFixed(2)} s` : `${value.toFixed(value < 10 ? 1 : 0)} ms`;
}

export function formatBytes(value: number): string {
  if (value < 1000) return `${value} B`;
  const units = ["kB", "MB", "GB"];
  const power = Math.min(units.length, Math.floor(Math.log10(value) / 3));
  return `${(value / 1000 ** power).toFixed(1)} ${units[power - 1]}`;
}

export function formatDay(ts: string): string {
  const value = new Date(ts);
  const today = new Date();
  const midnight = (moment: Date) => new Date(moment.getFullYear(), moment.getMonth(), moment.getDate()).getTime();
  const days = Math.round((midnight(today) - midnight(value)) / 86_400_000);
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  return value.getFullYear() === today.getFullYear() ? day.format(value) : `${day.format(value)} ${value.getFullYear()}`;
}

export function initials(name: string): string {
  return name.split(/\s+/).map((part) => part[0] ?? "").slice(0, 2).join("").toUpperCase();
}

export type ChannelPane = { thread: Id } | { document: Id; quote?: string } | { ask: true } | { pins: true } | null;

export function channelHref(channelId: Id, pane: ChannelPane = null, messageId: Id | null = null): string {
  const query = new URLSearchParams();
  if (messageId) query.set("m", messageId);
  if (pane && "thread" in pane) query.set("thread", pane.thread);
  if (pane && "document" in pane) {
    query.set("document", pane.document);
    if (pane.quote) query.set("quote", pane.quote);
  }
  if (pane && "ask" in pane) query.set("ask", "1");
  if (pane && "pins" in pane) query.set("pins", "1");
  return `/c/${encodeURIComponent(channelId)}${query.size ? `?${query}` : ""}`;
}

export const threadHref = (threadId: Id) => `/t/${encodeURIComponent(threadId)}`;

export const recordInListHref = (recordId: Id) => `/memory?record=${encodeURIComponent(recordId)}`;

/** The longest unbroken line of a snippet or quote, which is enough to find its passage in the document again. */
function passageOf(quote: string): string {
  const lines = quote.replace(/<\/?mark>|…/g, "").split("\n").map((line) => line.trim());
  return lines.reduce((longest, line) => line.length > longest.length ? line : longest, "").slice(0, 160);
}

/** Where a search hit or a citation leads: the message, thread or document passage it was found in. */
export function sourceHref(source: SearchHit | Citation): string {
  const { scope, id, channelId, threadId } = source;
  if (scope === "documents") return channelHref(channelId, { document: id, quote: passageOf("quote" in source ? source.quote : source.snippet) });
  if (scope === "threads") return threadHref(id);
  if (scope === "memory") return threadId ? threadHref(threadId) : recordInListHref(id);
  return channelHref(channelId, threadId ? { thread: threadId } : null, id);
}

export function recordHref(record: MemoryRecord): string {
  return channelHref(record.channelId, record.threadId ? { thread: record.threadId } : null, record.sourceMessageId);
}
