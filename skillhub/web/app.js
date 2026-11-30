"use strict";
const byId = id => document.getElementById(id);
const collections = byId("collections");
const detail = byId("detail");
const status = byId("launch-status");
const note = byId("catalog-status");
const startButtons = [...document.querySelectorAll(".start, .desktop-start")];
const desktopProject = byId("desktop-project");
function setProject(path = "") {
  desktopProject.value = path;
  byId("copy-feedback").textContent = "";
  byId("prepared-desktop").hidden = !path;
}
byId("copy-project").addEventListener("click", async () => {
  if (!desktopProject.value) return;
  try {
    await navigator.clipboard.writeText(desktopProject.value);
    byId("copy-feedback").textContent = "已复制项目路径";
  } catch {
    desktopProject.focus();
    desktopProject.select();
    byId("copy-feedback").textContent = "已选中路径，请按 Ctrl+C（Mac 上按 ⌘C）复制";
  }
});
const names = {codex: "Codex", claude: "Claude Code"};
let selected = null, pending = false;
const route = /^\/packs\/(commercial\/)?([a-z0-9][a-z0-9-]{0,63})$/.exec(location.pathname);
const packId = route?.[2], offline = Boolean(route?.[1]);
const choice = byId("pack-choice");
let packVersions = [];
choice.addEventListener("change", () => {
  const chosen = packVersions.find(entry => entry.version === choice.value);
  if (chosen && !pending) renderDetail(chosen, "usb");
});
if (packId) byId("pack-navigation").hidden = false;

function node(tag, className, copy) {
  const result = document.createElement(tag);
  if (className) result.className = className;
  if (copy !== undefined) result.textContent = copy;
  return result;
}
function setMode(state, label) {
  byId("mode").dataset.state = state;
  byId("mode-label").textContent = label;
}
function setNotice(copy, kind = "") {
  note.hidden = !copy;
  note.dataset.kind = kind;
  note.textContent = copy;
}
function retryNotice() {
  const retry = node("button", "quiet", "重试");
  retry.type = "button";
  retry.addEventListener("click", () => window.location.reload());
  note.append(document.createTextNode(" "), retry);
}
function setStatus(copy, kind = "") {
  status.hidden = !copy;
  status.dataset.kind = kind;
  status.textContent = copy;
}
function validEntry(entry) {
  return entry && /^[a-z0-9][a-z0-9-]{0,63}$/.test(entry.id) &&
    typeof entry.title === "string" && typeof entry.summary === "string" &&
    Array.isArray(entry.skills) && entry.skills.every(skill => skill &&
      typeof skill.id === "string" && typeof skill.title === "string" &&
      typeof skill.summary === "string" && Array.isArray(skill.clients));
}
function compatible(collection, client) {
  return collection.skills.some(skill => skill.clients.includes(client));
}
function syncActions() {
  for (const button of startButtons) {
    const client = button.dataset.client;
    const enabled = selected && compatible(selected, client);
    button.disabled = pending || !enabled;
    button.hidden = offline && client !== "codex";
    if (button.classList.contains("desktop-start")) continue;
    button.firstChild.nodeValue = pending && enabled ? "正在准备… " :
      enabled ? `在 ${names[client]} 中使用 ` : `${names[client]} 不可用 `;
  }
}
function renderDetail(collection, mode) {
  selected = collection;
  if (offline) {
    byId("desktop-mode").hidden = true;
    byId("launch-intro").textContent = collection.runtime === "video-v1" ?
      "首次使用需联网配置本地视频工具，并通过两段试渲染。之后复用已配置的环境，不改动预装技能。" :
      "此版本随盘授权，只在 Codex 命令行会话中加载，不改动预装技能。";
    byId("workspace-help").textContent = "留空使用用户目录下的 SkillPod-Output。请把成片和项目输出保存到该工作目录。";
  }
  document.title = `${collection.title} · SkillPod`;
  byId("current-pack").textContent = collection.title;
  byId("detail-title").textContent = collection.title;
  byId("detail-summary").textContent = collection.summary;
  const version = byId("pack-version");
  version.hidden = !collection.version;
  version.textContent = collection.version ? `版本 ${collection.version}` : "";
  const cases = (collection.cases || []).map(example => {
    const item = node("li");
    item.append(node("strong", "", example.title),
      node("p", "muted", `适用场景：${example.scenario}`),
      node("p", "case-result", `预期产出：${example.result}`));
    return item;
  });
  if (!cases.length) cases.push(node("li", "muted", "这个版本尚未附带案例，可先看下方的技能清单。"));
  byId("cases").replaceChildren(...cases);
  const items = collection.skills.map(skill => {
    const item = node("li");
    const clients = Object.keys(names).filter(key => skill.clients.includes(key)).map(key => names[key]);
    item.append(node("strong", "skill-name", skill.title),
      node("span", "skill-copy", skill.summary),
      node("span", "skill-clients", clients.length ? clients.join(" / ") : "未声明兼容客户端"));
    return item;
  });
  byId("skills").replaceChildren(...items);
  setStatus(mode === "demo" ? "演示模式：只预览，不安装或打开客户端。" : "");
  syncActions();
  detail.hidden = false;
  byId("detail-title").focus({preventScroll:true});
}
function renderStore(entries) {
  byId("store").hidden = false;
  byId("count").textContent = `${entries.length} 个技能包`;
  if (!entries.length) {
    return;
  }
  const cards = entries.map(collection => {
    const link = node("a", "card");
    link.href = "/packs/" + (collection.commercial ? "commercial/" : "") + encodeURIComponent(collection.id);
    const top = node("span", "card-top");
    const icon = node("span", "card-icon");
    icon.setAttribute("aria-hidden", "true");
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.5");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    const shape = document.createElementNS(svg.namespaceURI, "path");
    shape.setAttribute("d", "M12 4.5 3.5 9 12 13.5 20.5 9 12 4.5Zm-8.5 8.5L12 17.5l8.5-4.5m-17 4L12 21.5l8.5-4.5");
    svg.append(shape);
    icon.append(svg);
    top.append(icon, node("strong", "", collection.title));
    const bottom = node("span", "card-bottom");
    bottom.append(node("span", "", collection.commercial ? `${collection.available_versions} 个已授权版本` : `${collection.skills.length} 项技能`), node("span", "", "查看详情 →"));
    link.append(top, node("span", "card-copy", collection.summary), bottom);
    return link;
  });
  collections.replaceChildren(...cards);
}
async function loadPage() {
  setMode("loading", "正在读取");
  setNotice("正在读取技能包…");
  try {
    const response = await fetch(packId ? "/api/catalog/" + (offline ? "commercial/" : "") + encodeURIComponent(packId) : "/api/catalog",
      {cache:"no-store", credentials:"same-origin"});
    const data = await response.json();
    if (!response.ok) {
      const failure = new Error(typeof data.error === "string" ? data.error : "技能包不可用。");
      failure.status = response.status;
      throw failure;
    }
    if (!["demo", "usb"].includes(data.mode)) throw new Error("invalid mode");
    if (packId ? !validEntry(data.collection) || data.collection.id !== packId :
        !Array.isArray(data.collections) || !data.collections.every(validEntry)) throw new Error("invalid catalog");
    setMode(data.mode, data.mode === "demo" ? "演示模式" : "随盘目录");
    const warning = typeof data.warning === "string" ? data.warning : "";
    const empty = !packId && !data.collections.length ? "这只盘还没有可用的技能包。请联系发行方添加或恢复。" : "";
    setNotice([empty, warning].filter(Boolean).join(" "), warning ? "warning" : "");
    if (warning || empty) retryNotice();
    if (offline) {
      if (!Array.isArray(data.versions) || !data.versions.length || !data.versions.every(entry =>
          validEntry(entry) && entry.id === packId && entry.commercial === true && typeof entry.version === "string")) {
        throw new Error("invalid purchased versions");
      }
      packVersions = data.versions;
      choice.replaceChildren(...packVersions.map(entry => {
        const item = node("option", "", entry.version);
        item.value = entry.version;
        return item;
      }));
      choice.value = data.collection.version;
      byId("version-picker").hidden = packVersions.length < 2;
    }
    if (packId) renderDetail(data.collection, data.mode);
    else renderStore(data.collections);
  } catch (e) {
    setMode("error", "目录不可用");
    setNotice(e.status ? e.message : "没有读到有效目录。请确认 U 盘已插入，再重试。", "error");
    if (e.status !== 404) retryNotice();
  }
}
async function launch(client, desktop = false) {
  if (pending || !selected || !compatible(selected, client)) return;
  pending = true;
  setProject();
  byId("first-use").hidden = true;
  byId("workspace").disabled = true;
  choice.disabled = true;
  syncActions();
  setStatus(selected.runtime === "video-v1" ? "正在检查视频工具。首次配置及试渲染可能需要几分钟，请勿拔盘。" : `正在为 ${names[client]} 准备技能…`);
  const token = document.querySelector('meta[name="hub-csrf"]').content;
  try {
    const response = await fetch(offline ? "/api/commercial/launch" : desktop ? "/api/desktop" : "/api/launch", {
      method:"POST", credentials:"same-origin", cache:"no-store",
      headers:{"Content-Type":"application/json", "X-Hub-CSRF":token},
      body:JSON.stringify({collection:selected.id, revision:selected.revision || "", client, workspace:desktop ? "" : byId("workspace").value.trim(), ...(offline ? {version:selected.version} : {})})
    });
    const data = await response.json();
    const message = typeof data.message === "string" ? data.message : typeof data.error === "string" ? data.error : "";
    if (desktop && response.ok && data.status === "prepared" && typeof data.project === "string" && data.project) {
      setProject(data.project);
      setStatus(message || "桌面项目已准备，尚未打开客户端。");
      byId("first-use").hidden = false;
      desktopProject.focus();
      desktopProject.select();
    } else if (!desktop && response.ok && data.status === "process_started") {
      setStatus(message || "已启动客户端进程，尚未确认技能连接。");
      byId("first-use").hidden = offline;
    }
    else if (response.ok && data.status === "preview")
      setStatus(message || "演示完成，未开启真实客户端。");
    else setStatus(message || "没有开启会话。请检查客户端和 U 盘后重试。", "error");
  } catch {
    setStatus("启动请求未确认。请检查是否已有客户端窗口，再重试。", "error");
  } finally {
    pending = false;
    byId("workspace").disabled = false;
    choice.disabled = false;
    syncActions();
    const button = startButtons.find(button => button.dataset.client === client && button.classList.contains("desktop-start") === desktop);
    if (document.activeElement === document.body && button && !button.disabled) button.focus();
  }
}
for (const button of startButtons) button.addEventListener("click", () => launch(button.dataset.client, button.classList.contains("desktop-start")));
loadPage();
