const HOST_NAME = "com.steam.workshop_packer";

const DEFAULT_SETTINGS = {
  defaultFormat: "zip",
  compressionLevel: 6,
  saveAs: false,
  includeRootFolder: true,
  customPaths: [],
};

// Map<downloadId, { port: chrome.runtime.Port, timerId: number }>
const activeDownloads = new Map();

function clampCompressionLevel(val) {
  const num = Number(val);
  if (!Number.isFinite(num)) return DEFAULT_SETTINGS.compressionLevel;
  return Math.max(0, Math.min(9, Math.round(num)));
}

function getSettings() {
  return new Promise((resolve) => {
    chrome.storage.local.get(DEFAULT_SETTINGS, (items) => {
      resolve({
        defaultFormat: items.defaultFormat === "7z" ? "7z" : "zip",
        compressionLevel: clampCompressionLevel(items.compressionLevel),
        saveAs: Boolean(items.saveAs),
        includeRootFolder: items.includeRootFolder !== false,
        customPaths: Array.isArray(items.customPaths) ? items.customPaths : [],
      });
    });
  });
}

function formatNativeError(rawMessage) {
  const msg = String(rawMessage || "");
  if (
    msg.includes("Specified native messaging host not found") ||
    msg.includes("Access to the specified native messaging host is forbidden") ||
    msg.includes("Native host has exited")
  ) {
    return (
      "本地助手未连接或未授权，请先运行对应系统的安装脚本（Windows 双击 native-host\\install_win64.bat，Linux 运行 native-host/install_linux.sh）。" +
      (msg ? ` (${msg})` : "")
    );
  }
  return msg || "调用本地助手失败";
}

function sendNativeOnce(payload) {
  return new Promise((resolve) => {
    try {
      chrome.runtime.sendNativeMessage(HOST_NAME, payload, (response) => {
        if (chrome.runtime.lastError) {
          resolve({
            ok: false,
            errorCode: "NATIVE_HOST_ERROR",
            error: formatNativeError(chrome.runtime.lastError.message),
          });
          return;
        }
        resolve(response || { ok: false, errorCode: "EMPTY_RESPONSE", error: "本地助手未返回有效数据" });
      });
    } catch (err) {
      resolve({
        ok: false,
        errorCode: "NATIVE_HOST_ERROR",
        error: formatNativeError(err?.message || err),
      });
    }
  });
}

function cleanupDownloadEntry(downloadId) {
  const entry = activeDownloads.get(downloadId);
  if (!entry) return;
  activeDownloads.delete(downloadId);
  if (entry.timerId) {
    clearTimeout(entry.timerId);
  }
  try {
    entry.port.postMessage({ action: "cleanup" });
  } catch {
    // Port may already be disconnected.
  }
  setTimeout(() => {
    try {
      entry.port.disconnect();
    } catch {
      // Ignore disconnect errors.
    }
  }, 500);
}

chrome.downloads.onChanged.addListener((delta) => {
  if (!delta || typeof delta.id !== "number") return;
  if (!activeDownloads.has(delta.id)) return;
  const state = delta.state?.current;
  if (state === "complete" || state === "interrupted") {
    cleanupDownloadEntry(delta.id);
  }
});

async function handlePackAndDownload(message) {
  const settings = await getSettings();
  const format = message.format === "7z" || message.format === "zip" ? message.format : settings.defaultFormat;

  return new Promise((resolve) => {
    let port;
    let settled = false;

    const finish = (result) => {
      if (settled) return;
      settled = true;
      resolve(result);
    };

    try {
      port = chrome.runtime.connectNative(HOST_NAME);
    } catch (err) {
      finish({
        ok: false,
        errorCode: "NATIVE_HOST_ERROR",
        error: formatNativeError(err?.message || err),
      });
      return;
    }

    port.onMessage.addListener((response) => {
      if (!response || !response.ok) {
        try {
          port.disconnect();
        } catch {
          // Ignore.
        }
        finish({
          ok: false,
          errorCode: response?.errorCode || "PACK_FAILED",
          error: response?.error || "打包失败",
        });
        return;
      }

      if (response.type === "ready" && response.downloadUrl) {
        chrome.downloads.download(
          {
            url: response.downloadUrl,
            filename: response.filename,
            saveAs: settings.saveAs,
          },
          (downloadId) => {
            if (chrome.runtime.lastError || typeof downloadId !== "number") {
              const errMsg = chrome.runtime.lastError?.message || "浏览器下载启动失败";
              try {
                port.postMessage({ action: "cleanup" });
                port.disconnect();
              } catch {
                // Ignore.
              }
              finish({
                ok: false,
                errorCode: "DOWNLOAD_FAILED",
                error: errMsg,
              });
              return;
            }

            // Safety fallback: clean up after 30 minutes if downloads.onChanged never fires.
            const timerId = setTimeout(() => cleanupDownloadEntry(downloadId), 30 * 60 * 1000);
            activeDownloads.set(downloadId, { port, timerId });

            finish({
              ok: true,
              downloadId,
              filename: response.filename,
              size: response.size,
              sourcePath: response.sourcePath,
              appId: response.appId,
              fileCount: response.fileCount,
            });
          }
        );
      }
    });

    port.onDisconnect.addListener(() => {
      if (!settled) {
        const lastErr = chrome.runtime.lastError?.message;
        finish({
          ok: false,
          errorCode: "NATIVE_HOST_DISCONNECTED",
          error: formatNativeError(lastErr || "本地助手意外断开连接"),
        });
      }
    });

    port.postMessage({
      action: "pack",
      workshopId: String(message.workshopId || ""),
      appId: String(message.appId || ""),
      title: String(message.title || ""),
      format,
      compressionLevel: settings.compressionLevel,
      customPaths: settings.customPaths,
      includeRootFolder: settings.includeRootFolder,
    });
  });
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || typeof message.type !== "string") {
    return false;
  }

  if (message.type === "PING_HOST") {
    getSettings().then((settings) => {
      sendNativeOnce({ action: "ping", customPaths: settings.customPaths }).then(sendResponse);
    });
    return true;
  }

  if (message.type === "CHECK_WORKSHOP_ITEM") {
    getSettings().then((settings) => {
      sendNativeOnce({
        action: "check",
        workshopId: String(message.workshopId || ""),
        appId: String(message.appId || ""),
        customPaths: settings.customPaths,
      }).then(sendResponse);
    });
    return true;
  }

  if (message.type === "PACK_AND_DOWNLOAD") {
    handlePackAndDownload(message).then(sendResponse);
    return true;
  }

  return false;
});
