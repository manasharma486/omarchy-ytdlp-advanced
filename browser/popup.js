const byId = id => document.getElementById(id);
const statusBox = byId('status');
const current = {active: true, currentWindow: true};
chrome.tabs.query(current).then(([tab]) => {
  byId('site').textContent = tab?.title || 'Choose a web page';
});
async function queue(multiple) {
  byId('send').disabled = byId('many').disabled = true;
  let count = 0;
  try {
    if (multiple && !(await chrome.permissions.request({permissions:['tabs']}))) {
      statusBox.textContent = 'Reading selected tabs requires tabs permission.';
      return;
    }
    const tabs = await chrome.tabs.query(multiple ? {highlighted:true, currentWindow:true} : current);
    if (tabs.length > 30) {
      statusBox.textContent = 'Select up to 30 tabs at once.';
      return;
    }
    for (const tab of tabs) {
      const result = await chrome.runtime.sendNativeMessage('madn.ytdlp', {
        url: tab.url, mode: byId('mode').value, languages: byId('languages').value
      });
      if (result.ok) count++;
      statusBox.textContent = 'Queued ' + count + ' of ' + tabs.length + '.';
    }
  } catch {
    statusBox.textContent = 'Queued ' + count + '. Check the native host installation.';
  } finally {
    byId('send').disabled = byId('many').disabled = false;
  }
}
byId('send').onclick = () => queue(false);
byId('many').onclick = () => queue(true);
