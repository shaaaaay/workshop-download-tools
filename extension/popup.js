const DEFAULT_SETTINGS = {
  defaultFormat: "zip",
  compressionLevel: 6,
  saveAs: false,
  includeRootFolder: true,
  customPaths: [],
};

const ARC_FULL_LENGTH = 141.3717;
const CIRCUMFERENCE = 188.4956;

const extIdBadge = document.getElementById("extIdBadge");
const hostStatus = document.getElementById("hostStatus");
const sevenZipStatus = document.getElementById("sevenZipStatus");
const librariesList = document.getElementById("librariesList");
const recheckBtn = document.getElementById("recheckBtn");

const defaultFormatEl = document.getElementById("defaultFormat");
const compressionKnob = document.getElementById("compressionKnob");
const knobArc = document.getElementById("knobArc");
const knobDial = document.getElementById("knobDial");
const knobLevelText = document.getElementById("knobLevelText");
const knobDescText = document.getElementById("knobDescText");
const knobDecBtn = document.getElementById("knobDecBtn");
const knobIncBtn = document.getElementById("knobIncBtn");

const saveAsEl = document.getElementById("saveAs");
const includeRootFolderEl = document.getElementById("includeRootFolder");
const customPathsEl = document.getElementById("customPaths");
const saveTip = document.getElementById("saveTip");

let currentCompressionLevel = DEFAULT_SETTINGS.compressionLevel;
let saveTipTimer = null;
let customPathsTimer = null;

function showSaveTip(text) {
  saveTip.textContent = text;
  if (saveTipTimer) clearTimeout(saveTipTimer);
  saveTipTimer = setTimeout(() => {
    saveTip.textContent = "修改后自动保存";
  }, 1500);
}

function saveSettings({ recheck = false } = {}) {
  const customPaths = customPathsEl.value
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean);

  chrome.storage.local.set(
    {
      defaultFormat: defaultFormatEl.value === "7z" ? "7z" : "zip",
      compressionLevel: currentCompressionLevel,
      saveAs: saveAsEl.checked,
      includeRootFolder: includeRootFolderEl.checked,
      customPaths,
    },
    () => {
      showSaveTip("已自动保存");
      if (recheck) {
        checkHost();
      }
    }
  );
}

function clampLevel(val) {
  const num = Number(val);
  if (!Number.isFinite(num)) return DEFAULT_SETTINGS.compressionLevel;
  return Math.max(0, Math.min(9, Math.round(num)));
}

function describeCompressionLevel(level) {
  if (level === 0) return "仅存储 (最快)";
  if (level <= 3) return "快速压缩";
  if (level <= 6) return "标准压缩";
  if (level <= 8) return "高压缩率";
  return "极限压缩 (最慢)";
}

function setCompressionLevel(level, { save = false } = {}) {
  const clamped = clampLevel(level);
  const changed = clamped !== currentCompressionLevel;
  currentCompressionLevel = clamped;

  const ratio = clamped / 9;
  const activeLen = (ratio * ARC_FULL_LENGTH).toFixed(2);
  const angle = (-135 + ratio * 270).toFixed(1);

  knobArc.setAttribute("stroke-dasharray", `${activeLen} ${CIRCUMFERENCE.toFixed(2)}`);
  knobDial.setAttribute("transform", `rotate(${angle} 40 40)`);
  compressionKnob.setAttribute("aria-valuenow", String(clamped));
  knobLevelText.textContent = `Lv.${clamped}`;
  knobDescText.textContent = describeCompressionLevel(clamped);

  if (save && changed) {
    saveSettings();
  }
}

function setupKnobInteractions() {
  let dragStartY = 0;
  let dragStartLevel = 0;
  let dragging = false;

  compressionKnob.addEventListener("pointerdown", (e) => {
    dragging = true;
    dragStartY = e.clientY;
    dragStartLevel = currentCompressionLevel;
    compressionKnob.setPointerCapture(e.pointerId);
    compressionKnob.focus();
  });

  compressionKnob.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    const deltaY = dragStartY - e.clientY;
    const stepDelta = Math.round(deltaY / 14);
    setCompressionLevel(dragStartLevel + stepDelta, { save: true });
  });

  const endDrag = () => {
    dragging = false;
  };
  compressionKnob.addEventListener("pointerup", endDrag);
  compressionKnob.addEventListener("pointercancel", endDrag);

  compressionKnob.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      const delta = e.deltaY < 0 ? 1 : -1;
      setCompressionLevel(currentCompressionLevel + delta, { save: true });
    },
    { passive: false }
  );

  compressionKnob.addEventListener("keydown", (e) => {
    if (e.key === "ArrowUp" || e.key === "ArrowRight") {
      e.preventDefault();
      setCompressionLevel(currentCompressionLevel + 1, { save: true });
    } else if (e.key === "ArrowDown" || e.key === "ArrowLeft") {
      e.preventDefault();
      setCompressionLevel(currentCompressionLevel - 1, { save: true });
    } else if (e.key === "Home") {
      e.preventDefault();
      setCompressionLevel(0, { save: true });
    } else if (e.key === "End") {
      e.preventDefault();
      setCompressionLevel(9, { save: true });
    }
  });

  knobDecBtn.addEventListener("click", () => {
    setCompressionLevel(currentCompressionLevel - 1, { save: true });
  });
  knobIncBtn.addEventListener("click", () => {
    setCompressionLevel(currentCompressionLevel + 1, { save: true });
  });
}

function showExtensionId() {
  const id = chrome.runtime.id || "";
  extIdBadge.textContent = id ? `ID: ${id.slice(0, 8)}...` : "ID: 未知";
  extIdBadge.title = id ? `完整 ID: ${id}（点击复制）` : "";
  extIdBadge.addEventListener("click", async () => {
    if (!id) return;
    try {
      await navigator.clipboard.writeText(id);
      showSaveTip("已复制扩展 ID");
    } catch {
      // Ignore clipboard failure.
    }
  });
}

function loadSettings() {
  chrome.storage.local.get(DEFAULT_SETTINGS, (items) => {
    defaultFormatEl.value = items.defaultFormat === "7z" ? "7z" : "zip";
    setCompressionLevel(items.compressionLevel);
    saveAsEl.checked = Boolean(items.saveAs);
    includeRootFolderEl.checked = items.includeRootFolder !== false;
    customPathsEl.value = Array.isArray(items.customPaths) ? items.customPaths.join("\n") : "";
  });
}

function checkHost() {
  hostStatus.textContent = "正在检测本地助手...";
  hostStatus.className = "status-text";
  sevenZipStatus.textContent = "";
  librariesList.textContent = "";

  chrome.runtime.sendMessage({ type: "PING_HOST" }, (res) => {
    if (chrome.runtime.lastError || !res || !res.ok) {
      hostStatus.textContent = res?.error || chrome.runtime.lastError?.message || "未连接到本地助手";
      hostStatus.className = "status-text error";
      sevenZipStatus.textContent = "Windows 请双击 native-host\\install_win64.bat；Linux 请运行 native-host/install_linux.sh。";
      return;
    }

    hostStatus.textContent = `已连接本地助手 (v${res.version})`;
    hostStatus.className = "status-text ok";

    if (res.capabilities?.["7z"]) {
      sevenZipStatus.textContent = `格式支持: ZIP、7Z (${res.capabilities.sevenZipBackend})`;
    } else {
      sevenZipStatus.textContent = "格式支持: ZIP（未检测到 7z 命令或 py7zr，暂不可打包 7Z）";
    }

    const libs = Array.isArray(res.steamLibraries) ? res.steamLibraries : [];
    if (libs.length > 0) {
      librariesList.textContent = `已识别 Steam 库 (${libs.length}):\n${libs.join("\n")}`;
    } else {
      librariesList.textContent = "未自动识别到 Steam 库，请在下方添加自定义路径。";
    }
  });
}

defaultFormatEl.addEventListener("change", () => saveSettings());
saveAsEl.addEventListener("change", () => saveSettings());
includeRootFolderEl.addEventListener("change", () => saveSettings());

customPathsEl.addEventListener("input", () => {
  if (customPathsTimer) clearTimeout(customPathsTimer);
  customPathsTimer = setTimeout(() => {
    saveSettings({ recheck: true });
  }, 400);
});

customPathsEl.addEventListener("change", () => {
  if (customPathsTimer) clearTimeout(customPathsTimer);
  saveSettings({ recheck: true });
});

recheckBtn.addEventListener("click", checkHost);

setupKnobInteractions();
showExtensionId();
loadSettings();
checkHost();
