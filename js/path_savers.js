import { app } from "../../scripts/app.js";

// Core's 3D viewer extensions select nodes by their native class IDs. Reuse those
// extensions with a temporary, per-instance identity; never change the registered type.
const viewers = {
  MH_Save3DToPath: ["Save3DAdvanced", "load3d", "save3DAdvancedExtension"],
  MH_SaveSplatToPath: ["SaveGaussianSplat", "load3dPreviewExtensions", "saveGaussianSplatExtension"],
};

function nativeViewer(node) {
  const entry = viewers[node.comfyClass ?? node.constructor.comfyClass];
  if (!entry) return;
  const [nativeName, module, name] = entry;
  const extension = window.comfyAPI?.[module]?.[name];
  return extension && { nativeName, extension };
}

function alias(node, nativeName) {
  const descriptor = Object.getOwnPropertyDescriptor(node, "constructor");
  const original = node.constructor;
  Object.defineProperty(node, "constructor", {
    configurable: true,
    value: new Proxy(original, {
      get(target, key, receiver) {
        return key === "comfyClass" ? nativeName : Reflect.get(target, key, receiver);
      },
    }),
  });
  return () => {
    if (descriptor) Object.defineProperty(node, "constructor", descriptor);
    else delete node.constructor;
  };
}

function allNodes(graph, seen = new Set()) {
  if (!graph || seen.has(graph)) return [];
  seen.add(graph);
  const nodes = Array.from(graph.nodes ?? graph._nodes ?? []);
  return nodes.flatMap((node) => [node, ...allNodes(node.subgraph, seen)]);
}

app.registerExtension({
  name: "MHNodes.PathSavers",

  beforeRegisterNodeDef(nodeType, nodeData) {
    if (!viewers[nodeData.name]) return;
    // Core's LOAD_3D widget uses a native-ID allowlist to choose "viewport_state"
    // versus "image". Give only these nodes a wrapper around that same widget.
    const input = nodeData.input?.required?.viewport_state;
    if (input?.[0] === "LOAD_3D") input[0] = "MH_PATH_SAVE_3D";
  },

  getCustomWidgets() {
    return {
      MH_PATH_SAVE_3D(node, ...args) {
        const [nativeName] = viewers[node.comfyClass ?? node.constructor.comfyClass];
        const widget = window.comfyAPI.load3dWidgets.load3dWidgets.LOAD_3D;
        const restore = alias(node, nativeName);
        try {
          return widget(node, ...args);
        } finally {
          restore();
        }
      },
    };
  },

  async nodeCreated(node) {
    const viewer = nativeViewer(node);
    if (!viewer) return;
    const restore = alias(node, viewer.nativeName);
    try {
      await viewer.extension.nodeCreated?.(node, app);
    } finally {
      restore();
    }
  },

  getNodeMenuItems(node) {
    const viewer = nativeViewer(node);
    if (!viewer) return [];
    const restore = alias(node, viewer.nativeName);
    try {
      return viewer.extension.getNodeMenuItems?.(node, app) ?? [];
    } finally {
      restore();
    }
  },

  onNodeOutputsUpdated(outputs) {
    const restores = [];
    const extensions = new Set();
    try {
      for (const node of allNodes(app.rootGraph ?? app.graph)) {
        const viewer = nativeViewer(node);
        if (!viewer) continue;
        restores.push(alias(node, viewer.nativeName));
        extensions.add(viewer.extension);
      }
      for (const extension of extensions) extension.onNodeOutputsUpdated?.(outputs);
    } finally {
      restores.reverse().forEach((restore) => restore());
    }
  },
});
