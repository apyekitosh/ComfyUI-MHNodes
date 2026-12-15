import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

function addSegmentEditor(node, name) {
  let captions = {};
  let previewRequest;
  let requestCount = 0;
  let segments = [];
  let previewSource;
  let previews = new Map();
  let queued = false;

  const editor = document.createElement("div");
  Object.assign(editor.style, { display: "grid", gap: "6px", alignContent: "start", width: "100%" });

  const toolbar = document.createElement("div");
  Object.assign(toolbar.style, { display: "flex", gap: "6px" });
  const picker = document.createElement("select");
  picker.setAttribute("aria-label", "H3 segment");
  Object.assign(picker.style, { flex: "1", minWidth: "0" });
  const preview = document.createElement("button");
  preview.type = "button";
  const decodeAll = document.createElement("button");
  decodeAll.type = "button";
  decodeAll.textContent = "Decode all";
  toolbar.append(picker, preview, decodeAll);

  const video = document.createElement("video");
  Object.assign(video, { controls: true, playsInline: true, loop: true, hidden: true });
  Object.assign(video.style, { width: "100%", aspectRatio: "16 / 9", objectFit: "contain" });

  const caption = document.createElement("textarea");
  caption.setAttribute("aria-label", "Segment caption");
  caption.placeholder = "Caption for this segment";
  caption.rows = 3;
  Object.assign(caption.style, { width: "100%", boxSizing: "border-box", resize: "none" });

  const status = document.createElement("div");
  status.setAttribute("role", "status");
  editor.append(toolbar, video, caption, status);
  for (const field of [picker, preview, decodeAll, caption, video]) {
    field.addEventListener("pointerdown", (event) => event.stopPropagation());
    field.addEventListener("keydown", (event) => event.stopPropagation());
  }

  const clearVideo = () => {
    video.hidden = true;
    if (video.hasAttribute("src")) {
      video.removeAttribute("src");
      video.load();
    }
  };
  const resize = () => {
    const [width, height] = node.computeSize();
    if (node.size[1] < height) node.setSize([Math.max(width, node.size[0]), height]);
    node.setDirtyCanvas(true, true);
  };
  const refreshEditor = () => {
    picker.disabled = segments.length === 0;
    caption.disabled = picker.disabled;
    caption.value = captions[picker.value] ?? "";
    preview.textContent = picker.disabled ? "Load segments" : "Preview segment";
  };

  const showPreview = () => {
    const file = previews.get(picker.value);
    if (!file) {
      clearVideo();
      return;
    }
    const { filename, subfolder, type } = file;
    const url = api.apiURL(`/view?${new URLSearchParams({ filename, subfolder, type })}`);
    if (video.getAttribute("src") !== url) video.src = url;
    video.hidden = false;
  };

  const showReadyCount = () => {
    const ready = segments.filter(({ start, end }) => previews.has(`${start}:${end}`)).length;
    status.textContent = segments.length ? `${ready} of ${segments.length} previews ready` : "";
  };

  const widget = node.addDOMWidget(name, "MH_H3_SEGMENT_SETTINGS", editor, {
    serialize: true,
    getValue: () => JSON.stringify({ captions }),
    setValue(value) {
      captions = JSON.parse(value || "{}").captions ?? {};
      refreshEditor();
    },
  });
  widget.serializeValue = () => JSON.stringify({ captions, ...previewRequest });
  widget.computeLayoutSize = () => ({
    minWidth: 230,
    minHeight: 115 + (video.hidden ? 0 : Math.max(100, (node.size[0] - 20) * 9 / 16)),
  });

  picker.addEventListener("change", () => {
    refreshEditor();
    showPreview();
    showReadyCount();
    resize();
  });
  video.addEventListener("error", () => {
    if (!video.hasAttribute("src")) return;
    previews.delete(picker.value);
    clearVideo();
    status.textContent = "Preview unavailable. Decode this segment again.";
    resize();
  });
  caption.addEventListener("input", () => {
    if (!picker.value) return;
    if (caption.value) captions[picker.value] = caption.value;
    else delete captions[picker.value];
    node.graph?.change();
  });
  const queuePreview = async (decodeEverySegment) => {
    if (queued) return;
    queued = preview.disabled = decodeAll.disabled = true;
    // Each explicit request checks the files again, even if ComfyUI cached the last node output.
    previewRequest = { request: `${Date.now()}-${++requestCount}` };
    if (decodeEverySegment) previewRequest.decode_all = true;
    else if (picker.value) previewRequest.preview = picker.value;
    status.textContent = decodeEverySegment ? "Queuing all previews…" :
      (picker.value ? "Queuing preview…" : "Loading segments…");
    try {
      const accepted = await app.queuePrompt(0, 1, { queueNodeIds: [String(node.id)] });
      if (!accepted) status.textContent = "Check the node's connections and try again.";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      previewRequest = undefined;
      queued = preview.disabled = decodeAll.disabled = false;
    }
  };
  preview.addEventListener("click", () => queuePreview(false));
  decodeAll.addEventListener("click", () => queuePreview(true));

  const onExecuted = node.onExecuted;
  node.onExecuted = function (message) {
    const result = onExecuted?.apply(this, arguments);
    if (!Array.isArray(message?.h3_segments)) return result;

    const previous = picker.value;
    const source = message.h3_preview_source?.[0];
    if (source !== previewSource) {
      previewSource = source;
      previews.clear();
    }
    if (Array.isArray(message.h3_preview)) {
      previews = new Map(message.h3_preview.map(({ key, file }) => [key, file]));
    }
    segments = message.h3_segments;
    picker.replaceChildren(...segments.map(({ start, end }, index) =>
      new Option(`${index + 1} · Frames ${start + 1}–${end}`, `${start}:${end}`),
    ));
    if (segments.some(({ start, end }) => previous === `${start}:${end}`)) picker.value = previous;
    refreshEditor();
    showPreview();
    showReadyCount();
    if (message.h3_preview_message?.[0]) status.textContent = message.h3_preview_message[0];
    resize();
    return result;
  };

  const onConnectionsChange = node.onConnectionsChange;
  node.onConnectionsChange = function (type, index) {
    const result = onConnectionsChange?.apply(this, arguments);
    if (type === 1 && ["latent", "vae", "audio_vae"].includes(this.inputs?.[index]?.name)) {
      previews.clear();
      clearVideo();
      showReadyCount();
      resize();
    }
    return result;
  };

  refreshEditor();
  return { widget };
}

app.registerExtension({
  name: "MHNodes.SplitH3LatentToList",
  getCustomWidgets() {
    return { MH_H3_SEGMENT_SETTINGS: addSegmentEditor };
  },
});
