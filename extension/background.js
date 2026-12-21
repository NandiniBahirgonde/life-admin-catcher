// Right-click a selection -> "Catch dates in selection". The popup picks it up.
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "catch-selection",
    title: "Catch dates in selection",
    contexts: ["selection"],
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId !== "catch-selection") return;
  await chrome.storage.session.set({
    pending: { text: info.selectionText, url: tab?.url, title: tab?.title },
  });
  // openPopup is available from a user gesture in current Chrome; fall back to a badge hint.
  try {
    await chrome.action.openPopup();
  } catch {
    chrome.action.setBadgeText({ text: "1" });
  }
});
