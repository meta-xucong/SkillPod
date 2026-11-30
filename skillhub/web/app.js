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
  byId("prepared-desktop").hidden = !path;
}
const names = {codex: "Codex", claude: "Claude Code"};
let selected = null, pending = false;
const packId = /^\/packs\/([a-z0-9][a-z0-9-]{0,63})$/.exec(location.pathname)?.[1];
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
    if (button.classList.contains("desktop-start")) continue;
    button.firstChild.nodeValue = pending && enabled ? "正在准备… " :
      enabled ? `安装到 ${names[client]} ` : `${names[client]} 不可用 `;
  }
}
function renderDetail(collection, mode) {
  selected = collection;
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
    setNotice("这只盘还没有可用的技能包。请联系发行方添加。");
    return;
  }
  const cards = entries.map((collection, index) => {
    const link = node("a", "card");
    link.href = "/packs/" + encodeURIComponent(collection.id);
    const top = node("span", "card-top");
    top.append(node("strong", "", collection.title), node("span", "card-idx", String(index + 1).padStart(2, "0")));
    const bottom = node("span", "card-bottom");
    bottom.append(node("span", "", `${collection.skills.length} 项技能`), node("span", "", "查看详情 →"));
    link.append(top, node("span", "card-copy", collection.summary), bottom);
    return link;
  });
  collections.replaceChildren(...cards);
}
async function loadPage() {
  setMode("loading", "正在读取");
  setNotice("正在读取技能包…");
  try {
    const response = await fetch(packId ? "/api/catalog/" + encodeURIComponent(packId) : "/api/catalog",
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
    setNotice("");
    if (packId) renderDetail(data.collection, data.mode);
    else renderStore(data.collections);
  } catch (e) {
    setMode("error", "目录不可用");
    setNotice(e.status ? e.message : "没有读到有效目录。请确认 U 盘已插入，再重试。", "error");
    if (e.status === 404) return;
    const retry = node("button", "quiet", "重试");
    retry.type = "button";
    retry.addEventListener("click", loadPage);
    note.append(document.createTextNode(" "), retry);
  }
}
async function launch(client, desktop = false) {
  if (pending || !selected || !compatible(selected, client)) return;
  pending = true;
  setProject();
  byId("workspace").disabled = true;
  syncActions();
  setStatus(`正在为 ${names[client]} 准备技能…`);
  const token = document.querySelector('meta[name="hub-csrf"]').content;
  try {
    const response = await fetch(desktop ? "/api/desktop" : "/api/launch", {
      method:"POST", credentials:"same-origin", cache:"no-store",
      headers:{"Content-Type":"application/json", "X-Hub-CSRF":token},
      body:JSON.stringify({collection:selected.id, revision:selected.revision || "", client, workspace:desktop ? "" : byId("workspace").value.trim()})
    });
    const data = await response.json();
    const message = typeof data.message === "string" ? data.message : typeof data.error === "string" ? data.error : "";
    if (desktop && response.ok && data.status === "prepared" && typeof data.project === "string" && data.project) {
      setProject(data.project);
      setStatus(message || "桌面项目已准备，尚未打开客户端。", "success");
      desktopProject.focus();
      desktopProject.select();
    } else if (!desktop && response.ok && data.status === "opened")
      setStatus(message || "客户端已打开。请在新会话中确认技能可用。", "success");
    else if (response.ok && data.status === "preview")
      setStatus(message || "演示完成，未开启真实客户端。");
    else setStatus(message || "没有开启会话。请检查客户端和 U 盘后重试。", "error");
  } catch {
    setStatus("启动请求未确认。请检查是否已有客户端窗口，再重试。", "error");
  } finally {
    pending = false;
    byId("workspace").disabled = false;
    syncActions();
    const button = startButtons.find(button => button.dataset.client === client && button.classList.contains("desktop-start") === desktop);
    if (document.activeElement === document.body && button && !button.disabled) button.focus();
  }
}
for (const button of startButtons) button.addEventListener("click", () => launch(button.dataset.client, button.classList.contains("desktop-start")));
loadPage();
