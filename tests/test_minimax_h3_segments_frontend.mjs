import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

class Element {
  style = {};
  children = [];
  listeners = {};
  value = "";

  append(...children) { this.children.push(...children); }
  replaceChildren(...children) {
    this.children = children;
    this.value = children[0]?.value ?? "";
  }
  setAttribute() {}
  getAttribute(key) { return this[key]; }
  hasAttribute(key) { return key in this; }
  removeAttribute(key) { delete this[key]; }
  load() {}
  addEventListener(name, listener) { this.listeners[name] = listener; }
}

let extension;
let node;
const requests = [];
const app = {
  registerExtension(value) { extension = value; },
  async queuePrompt(position, amount, options) {
    requests.push({ options, settings: JSON.parse(node.widget.serializeValue()) });
    return true;
  },
};
const api = { apiURL: (url) => `/api${url}` };
const document = { createElement: () => new Element() };
class Option {
  constructor(text, value) { Object.assign(this, { text, value }); }
}

const source = readFileSync(new URL("../js/minimax_h3_segments.js", import.meta.url), "utf8")
  .replace(/^import .+;\r?\n/gm, "");
new Function("app", "api", "document", "Option", source)(app, api, document, Option);

const editor = extension.getCustomWidgets().MH_H3_SEGMENT_SETTINGS;
let edits = 0;
function makeNode(id) {
  return {
    id,
    size: [280, 200],
    graph: { change() { edits++; } },
    addDOMWidget(name, type, container, options) {
      this.widget = { container, options };
      return this.widget;
    },
    computeSize: () => [280, 200],
    setDirtyCanvas() {},
  };
}

node = makeNode(42);
const { widget } = editor(node, "segment_settings");
const [toolbar, video, caption] = widget.container.children;
const [picker, button, decodeAll] = toolbar.children;
assert.equal(button.textContent, "Load segments");
await button.listeners.click();
assert.deepEqual(requests[0].options, { queueNodeIds: ["42"] });
assert.deepEqual(requests[0].settings.captions, {});
assert.equal(requests[0].settings.preview, undefined);

const ranges = { h3_preview_source: ["source"], h3_segments: [{ start: 0, end: 39 }, { start: 34, end: 73 }, { start: 68, end: 90 }] };
node.onExecuted(ranges);
picker.value = "68:90";
picker.listeners.change();
caption.value = "Closing shot";
caption.listeners.input();
assert.equal(edits, 1);
const saved = widget.options.getValue();
assert.deepEqual(JSON.parse(saved), { captions: { "68:90": "Closing shot" } });

await button.listeners.click();
assert.equal(requests[1].settings.preview, "68:90");
assert.equal(JSON.parse(widget.serializeValue()).preview, undefined);
const clip = (key, filename) => ({ key, file: { filename, subfolder: "", type: "temp" } });
const lastClip = clip("68:90", "preview.mp4");
node.onExecuted({ ...ranges, h3_preview: [lastClip] });
assert.match(video.src, /\/api\/view\?filename=preview\.mp4&subfolder=&type=temp/);
assert.equal(video.hidden, false);
picker.value = "34:73";
picker.listeners.change();
assert.equal(video.hidden, true);
assert.equal(caption.value, "");
picker.value = "68:90";
picker.listeners.change();
assert.equal(video.hidden, false);
assert.equal(requests.length, 2);

await decodeAll.listeners.click();
assert.equal(requests[2].settings.decode_all, true);
assert.equal(JSON.parse(widget.serializeValue()).decode_all, undefined);
node.onExecuted({ ...ranges, h3_preview: [clip("0:39", "first.mp4"), clip("34:73", "middle.mp4"), lastClip] });
node.onExecuted(ranges);
picker.value = "34:73";
picker.listeners.change();
assert.match(video.src, /filename=middle\.mp4/);
assert.equal(requests.length, 3);
node.onExecuted({ ...ranges, h3_preview_source: ["different source"] });
assert.equal(video.hidden, true);

const restored = makeNode(43);
const reloaded = editor(restored, "segment_settings").widget;
reloaded.options.setValue(saved);
restored.onExecuted(ranges);
const [restoredToolbar, , restoredCaption] = reloaded.container.children;
const [restoredPicker] = restoredToolbar.children;
restoredPicker.value = "68:90";
restoredPicker.listeners.change();
assert.equal(restoredCaption.value, "Closing shot");
console.log("H3 segment selection, cached playback, Decode all and caption persistence passed.");
