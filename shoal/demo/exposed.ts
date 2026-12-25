/** Lists the findings shown at the end of a recording. The numbers come from ../REEF-FINDINGS.md. */
export const exposed: string[][] = [
  ["What Reef needs", "20,000 messages", "200,000 messages"],
  ["Overlapping requests slow each other down: newest 20 messages, one client and four", "10 ms, 1.4 s", "46 ms, 10.7 s"],
  ["Text search with a list of channels reads every row: without the filter and with it", "10 ms, 1.1 s", "33 ms, 10.5 s"],
  ["A second condition turns off the fast path: one condition and two", "", "40 ms, 10.0 s"],
  ["Newest messages with a word, although the text index knows them", "1.0 s", "9.9 s"],
  ["No ranking and counting in one request", "", ""],
  ["Vector search compares every vector", "0.1 s", "0.8 s"],
  ["Deleting a channel stops all other writes for", "1.5 s", "12.3 s"],
  ["Finding misspelled or half-typed words reads every row", "0.16 s", "1.5 s"],
  ["Embedding providers: proxy settings, retries and error messages are missing", "", ""],
];
