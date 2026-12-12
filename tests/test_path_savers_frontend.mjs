// Core 3D viewer callbacks must see native identities while the real node type stays intact.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

let extension;
const calls = [];
function viewer(nativeName) {
  return {
    async nodeCreated(node) {
      assert.equal(node.constructor.comfyClass, nativeName);
      await Promise.resolve();
      assert.equal(node.constructor.comfyClass, nativeName);
      node.onExecuted = (output) => { node.lastOutput = output; };
      calls.push(nativeName);
    },
    getNodeMenuItems(node) {
      assert.equal(node.constructor.comfyClass, nativeName);
      return [{ content: "Native viewport menu" }];
    },
    onNodeOutputsUpdated(outputs) {
      for (const node of app.rootGraph._nodes) {
        if (node.constructor.comfyClass === nativeName) node.onExecuted(outputs[node.id]);
      }
    },
  };
}
const app = {
  registerExtension(value) { extension = value; },
  rootGraph: { _nodes: [] },
};
const window = { comfyAPI: {
  load3dWidgets: { load3dWidgets: { LOAD_3D(node) {
    assert.ok(["Save3DAdvanced", "SaveGaussianSplat"].includes(node.constructor.comfyClass));
    const widget = { name: "viewport_state" };
    node.widgets = [widget];
    return { widget };
  } } },
  load3d: { save3DAdvancedExtension: viewer("Save3DAdvanced") },
  load3dPreviewExtensions: { saveGaussianSplatExtension: viewer("SaveGaussianSplat") },
} };
const source = readFileSync(new URL("../js/path_savers.js", import.meta.url), "utf8")
  .replace(/^import \{ app \} from .*;\r?\n/, "");
new Function("app", "window", source)(app, window);

for (const [id, name] of [[1, "MH_Save3DToPath"], [2, "MH_SaveSplatToPath"]]) {
  class PathNode {}
  PathNode.comfyClass = name;
  const node = new PathNode();
  node.id = id;
  node.comfyClass = name;
  node.type = name;
  app.rootGraph._nodes.push(node);
  const data = { name, input: { required: { viewport_state: ["LOAD_3D", {}] } } };
  extension.beforeRegisterNodeDef(PathNode, data);
  assert.equal(data.input.required.viewport_state[0], "MH_PATH_SAVE_3D");
  assert.equal(extension.getCustomWidgets().MH_PATH_SAVE_3D(node).widget.name, "viewport_state");
  assert.equal(node.constructor, PathNode);
  await extension.nodeCreated(node);
  assert.equal(node.constructor, PathNode);
  assert.equal(node.type, name);
  assert.equal(extension.getNodeMenuItems(node).length, 1);
  assert.equal(node.constructor.comfyClass, name);
}
extension.onNodeOutputsUpdated({ 1: { "3d": "mesh" }, 2: { "3d": "splat" } });
assert.deepEqual(app.rootGraph._nodes[0].lastOutput, { "3d": "mesh" });
assert.deepEqual(app.rootGraph._nodes[1].lastOutput, { "3d": "splat" });
assert.deepEqual(calls, ["Save3DAdvanced", "SaveGaussianSplat"]);
assert.equal(app.rootGraph._nodes[0].constructor.comfyClass, "MH_Save3DToPath");

const native = window.comfyAPI.load3d.save3DAdvancedExtension;
native.nodeCreated = async () => { throw new Error("viewer failure"); };
await assert.rejects(extension.nodeCreated(app.rootGraph._nodes[0]), /viewer failure/);
assert.equal(app.rootGraph._nodes[0].constructor.comfyClass, "MH_Save3DToPath");
console.log("Native 3D/splat viewer setup, cached outputs, menus and identity restoration passed.");
