chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => chrome.contextMenus.create({
    id: 'queue', title: 'Download with Omarchy', contexts: ['link', 'video', 'audio', 'page'],
    documentUrlPatterns: ['https://*/*', 'http://*/*']
  }));
});
chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId !== 'queue') return;
  let sent = false;
  try {
    const reply = await chrome.runtime.sendNativeMessage('madn.ytdlp',
      {url: [info.linkUrl, info.srcUrl, info.pageUrl].find(value => value && /^https?:/i.test(value)), mode: 'video'});
    sent = !!reply.ok;
  } catch { /* A missing host is shown in the badge. */ }
  chrome.action.setBadgeText({tabId: tab.id, text: sent ? 'OK' : '!'});
});
