(() => {
  const BAR_ID = "swp-pack-bar";

  function extractWorkshopId() {
    const params = new URLSearchParams(window.location.search);
    const id = (params.get("id") || "").trim();
    return /^\d+$/.test(id) ? id : "";
  }

  function extractAppId() {
    const breadcrumbLinks = document.querySelectorAll('.breadcrumbs a[href*="/app/"], a[href*="/app/"]');
    for (const link of breadcrumbLinks) {
      const match = (link.getAttribute("href") || "").match(/\/app\/(\d+)/);
      if (match) return match[1];
    }

    const appInput = document.querySelector('input[name="appid"]');
    if (appInput && /^\d+$/.test(appInput.value || "")) {
      return appInput.value;
    }

    const subBtn = document.getElementById("SubscribeItemBtn");
    if (subBtn) {
      const onclick = subBtn.getAttribute("onclick") || "";
      const match = onclick.match(/SubscribeItem\(\s*['"]?\d+['"]?\s*,\s*['"]?(\d+)['"]?/);
      if (match) return match[1];
    }

    return "";
  }

  function extractTitle() {
    const titleEl = document.querySelector(".workshopItemTitle");
    return titleEl ? titleEl.textContent.trim() : "";
  }

  function formatBytes(bytes) {
    if (typeof bytes !== "number" || bytes < 0) return "0 B";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
    return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  }

  function findMountTarget() {
    const subscribeArea = document.querySelector(".game_area_purchase_game");
    if (subscribeArea) return subscribeArea;

    const subBtn = document.getElementById("SubscribeItemBtn");
    if (subBtn && subBtn.parentElement) return subBtn.parentElement;

    return document.querySelector(".workshopItemDetailsHeader");
  }

  function buildUi() {
    const bar = document.createElement("div");
    bar.id = BAR_ID;
    bar.className = "swp-pack-bar";

    const button = document.createElement("button");
    button.type = "button";
    button.className = "swp-btn";
    button.textContent = "打包下载本地文件 (ZIP)";

    const status = document.createElement("span");
    status.className = "swp-status swp-status-info";
    status.textContent = "正在检查本地工坊文件...";
    status.title = status.textContent;

    bar.appendChild(button);
    bar.appendChild(status);

    return { bar, button, status };
  }

  function setStatus(statusEl, text, tone = "info") {
    statusEl.textContent = text;
    statusEl.title = text;
    statusEl.className = `swp-status swp-status-${tone}`;
  }

  function formatButtonText(format, busy = false) {
    const tag = format === "7z" ? "7Z" : "ZIP";
    return busy ? `正在打包 (${tag})...` : `打包下载本地文件 (${tag})`;
  }

  async function init() {
    const workshopId = extractWorkshopId();
    if (!workshopId) return;
    if (document.getElementById(BAR_ID)) return;

    const target = findMountTarget();
    if (!target) return;

    const { bar, button, status } = buildUi();
    target.insertAdjacentElement("afterend", bar);

    let currentFormat = "zip";
    chrome.storage.local.get({ defaultFormat: "zip" }, (items) => {
      currentFormat = items.defaultFormat === "7z" ? "7z" : "zip";
      if (!button.disabled) {
        button.textContent = formatButtonText(currentFormat, false);
      }
    });

    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== "local" || !changes.defaultFormat) return;
      currentFormat = changes.defaultFormat.newValue === "7z" ? "7z" : "zip";
      if (!button.disabled) {
        button.textContent = formatButtonText(currentFormat, false);
      }
    });

    const appId = extractAppId();
    const title = extractTitle();

    chrome.runtime.sendMessage(
      { type: "CHECK_WORKSHOP_ITEM", workshopId, appId },
      (res) => {
        if (chrome.runtime.lastError) {
          setStatus(status, "无法连接扩展后台，请刷新页面重试。", "error");
          return;
        }
        if (!res || !res.ok) {
          setStatus(
            status,
            res?.error || "本地助手未连接（Windows 请双击 install_win64.bat，Linux 请运行 install_linux.sh）",
            "error"
          );
          return;
        }
        if (res.found) {
          setStatus(
            status,
            `本地已就绪：${formatBytes(res.totalSize)}，${res.fileCount} 个文件 (AppID: ${res.appId})`,
            "ok"
          );
        } else {
          setStatus(status, "本地未找到文件（请先在 Steam 订阅并下载完成）", "warn");
        }
      }
    );

    button.addEventListener("click", () => {
      button.disabled = true;
      button.textContent = formatButtonText(currentFormat, true);
      setStatus(status, `正在打包为 ${currentFormat.toUpperCase()}...`, "info");

      chrome.runtime.sendMessage(
        {
          type: "PACK_AND_DOWNLOAD",
          workshopId,
          appId,
          title,
        },
        (res) => {
          button.disabled = false;
          button.textContent = formatButtonText(currentFormat, false);

          if (chrome.runtime.lastError) {
            setStatus(status, `扩展通信失败: ${chrome.runtime.lastError.message}`, "error");
            return;
          }
          if (!res || !res.ok) {
            setStatus(status, res?.error || "打包下载失败", "error");
            return;
          }

          setStatus(
            status,
            `已开始下载：${res.filename}（${formatBytes(res.size)}）`,
            "ok"
          );
        }
      );
    });
  }

  init();
})();
