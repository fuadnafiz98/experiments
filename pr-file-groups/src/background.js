// A pull request's changed files opened directly get the panel from the
// manifest's content scripts. This covers the other way in: GitHub's in-page
// navigation from another page, which boot.js reports.
chrome.runtime.onMessage.addListener((message, sender) => {
  if (message?.type !== "prfg-load" || !sender.tab) return;
  const target = { tabId: sender.tab.id, frameIds: [sender.frameId ?? 0] };
  chrome.scripting.insertCSS({ target, files: ["src/content.css"] });
  chrome.scripting.executeScript({ target, files: ["src/classify.js", "src/file-icons.js", "src/content.js"] });
});
