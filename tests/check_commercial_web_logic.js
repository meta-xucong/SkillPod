"use strict";
// Deterministic frontend contract when a native browser is not available.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

class Element {
  constructor() {
    this.dataset = {};
    this.firstChild = {};
    this.handlers = {};
    this.classList = {contains: () => false};
  }
  addEventListener(name, fn) { this.handlers[name] = fn; }
  replaceChildren(...children) { this.children = children; }
  append(...children) { this.children = [...(this.children || []), ...children]; }
  focus() {}
  setAttribute() {}
}

test("commercial UI renders purchased versions and launches the selected revision only", async () => {
  const ids = new Map();
  const element = id => {
    if (!ids.has(id)) ids.set(id, new Element());
    return ids.get(id);
  };
  const codex = new Element(), claude = new Element();
  codex.dataset.client = "codex";
  claude.dataset.client = "claude";
  element("workspace").value = "";
  const document = {
    getElementById: element,
    querySelectorAll: () => [codex, claude],
    querySelector: () => ({content: "local-test"}),
    createElement: () => new Element(),
  };
  const bundle = {commercial:true, id:"video-demo", title:"测试视频", summary:"新版", version:"2.0.0", revision:"a".repeat(64),
    skills:[{id:"demo",title:"Demo",summary:"Fixture",clients:["codex"]}]};
  const earlier = {...bundle, summary:"旧版", version:"1.0.0", revision:"b".repeat(64)};
  const calls = [];
  const request = async (url, options) => {
    calls.push([url, options]);
    const payload = url.startsWith("/api/catalog/") ? {mode:"usb", collection:bundle, versions:[bundle, earlier]} :
      {status:"process_started", message:"已确认当前版本"};
    return {ok:true, json:async () => payload};
  };
  const source = fs.readFileSync(path.join(__dirname, "../skillhub/web/app.js"), "utf8");
  await vm.runInNewContext(source, {document, location:{pathname:"/packs/commercial/video-demo"}, fetch:request});
  assert.equal(element("pack-choice").children.length, 2);
  assert.equal(element("pack-choice").value, "2.0.0");
  assert.equal(element("desktop-mode").hidden, true);
  assert.equal(claude.hidden, true);
  element("pack-choice").value = "1.0.0";
  element("pack-choice").handlers.change();
  assert.equal(element("detail-summary").textContent, "旧版");
  await codex.handlers.click();
  assert.equal(calls[1][0], "/api/commercial/launch");
  assert.deepEqual(JSON.parse(calls[1][1].body), {
    collection:"video-demo", client:"codex", workspace:"", version:"1.0.0", revision:"b".repeat(64)
  });
  assert.equal(element("launch-status").textContent, "已确认当前版本");
  assert.equal(element("first-use").hidden, true);
});
