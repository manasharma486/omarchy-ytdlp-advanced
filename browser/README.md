# Chrome and Chromium extension

**Default Load unpacked folder**

```text
~/.config/omarchy/plugins/madn.ytdlp/browser
```

This optional Chromium Manifest V3 companion sends HTTP(S) URLs to the queue using local native messaging. It does not read cookies, inject scripts into websites or run a network listener. Sending a signed URL still places that link in local history.

1. Run `python3 ~/.config/omarchy/plugins/madn.ytdlp/browser/host.py install chromium` before loading the extension. This prepares the extension manifest and registers the native host. Adjust the path for a custom installation. Use `brave` or `chrome` for the corresponding standard Linux profile.
2. Open the browser's extensions page, enable Developer mode, and choose **Load unpacked**. Select the plugin's **browser** subfolder.
3. Open a page and choose **Send to Omarchy**. Pick a mode and queue the current tab. To queue up to 30 highlighted tabs, grant the optional tabs permission. A right click on a link, page or media item queues the URL in video mode. The menu uses the page URL for blob streams.

Queued links use the anonymous system engine by default. Inspect or queue privately accessible items in the desktop panel if needed. The browser badge reports queue submission, not download completion. A missing host error can indicate a nonstandard profile, a sandboxed browser or a moved installation. Run the install command again after moving the plugin. It writes the host manifest to the path it prints. Remove that file and remove the extension to uninstall.

The integration check `python3 tools/check_browser.py` uses Chromium and matching ChromeDriver, a disposable profile and a stub queue. The popup and native messaging have been tested on Chromium. Other Chromium-based browsers may require adjusted paths.
