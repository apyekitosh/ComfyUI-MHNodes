import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

// The segment editor for Split H3 Latent to List: a timeline of the segments, the selected one's
// preview and caption, and two actions. Styled from ComfyUI's own theme variables, so it follows
// light and dark themes and reads as part of the node rather than a page dropped into it.

const css = (element, styles) => Object.assign(element.style, styles);
const ACCENT = "var(--primary-background, #3b82f6)";
const MUTED = "var(--descrip-text, #999)";
const LINE = "var(--border-color, #4a4a4a)";
const FIELD = "var(--comfy-input-bg, #222)";
const TEXT = "var(--input-text, #ddd)";
// Shades of the theme's own text colour, so the timeline reads in light and dark themes alike.
const tint = (percent) => `color-mix(in srgb, ${TEXT} ${percent}%, transparent)`;
const LANE = 10;
const FPS = 24;

const key = ({ start, end }) => `${start}:${end}`;

function button(label, title) {
  const element = document.createElement("button");
  element.type = "button";
  element.textContent = label;
  element.title = title;
  css(element, {
    background: FIELD, color: TEXT, border: `1px solid ${LINE}`, borderRadius: "4px",
    padding: "3px 10px", font: "inherit", fontSize: "12px", cursor: "pointer", whiteSpace: "nowrap",
  });
  return element;
}

function addSegmentEditor(node, name) {
  let captions = {};
  let previewRequest;
  let requestCount = 0;
  let segments = [];
  let current = "";
  let previewSource;
  let previews = new Map();
  let queued = false;

  const editor = document.createElement("div");
  css(editor, { display: "flex", flexDirection: "column", gap: "6px", width: "100%",
                fontSize: "12px", color: TEXT, boxSizing: "border-box" });

  // Timeline: the whole latent as one bar, segments on two alternating lanes so overlaps show.
  const timeline = document.createElement("div");
  timeline.setAttribute("role", "listbox");
  timeline.setAttribute("aria-label", "Segments");
  css(timeline, { position: "relative", height: `${LANE * 2 + 6}px`, borderRadius: "4px",
                  background: FIELD, border: `1px solid ${LINE}`, overflow: "hidden" });

  // The selected segment: stepping arrows around its range.
  const navigation = document.createElement("div");
  css(navigation, { display: "flex", alignItems: "center", gap: "6px" });
  const previous = button("‹", "Previous segment");
  const next = button("›", "Next segment");
  for (const arrow of [previous, next]) css(arrow, { padding: "0 7px", fontSize: "14px", lineHeight: "18px" });
  const label = document.createElement("div");
  css(label, { flex: "1", textAlign: "center", fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap",
               overflow: "hidden", textOverflow: "ellipsis" });
  navigation.append(previous, label, next);

  // Preview: a fixed frame, so the node doesn't jump when a video arrives.
  const stage = document.createElement("div");
  css(stage, { position: "relative", width: "100%", aspectRatio: "16 / 9", borderRadius: "4px",
               background: "rgba(0, 0, 0, 0.35)", border: `1px solid ${LINE}`, overflow: "hidden" });
  const video = document.createElement("video");
  Object.assign(video, { controls: true, playsInline: true, loop: true, hidden: true });
  css(video, { position: "absolute", inset: "0", width: "100%", height: "100%", objectFit: "contain" });
  const hint = document.createElement("div");
  css(hint, { position: "absolute", inset: "0", display: "flex", alignItems: "center",
              justifyContent: "center", color: MUTED, textAlign: "center", padding: "0 12px" });
  stage.append(video, hint);

  const caption = document.createElement("textarea");
  caption.className = "comfy-multiline-input";
  caption.setAttribute("aria-label", "Segment caption");
  caption.rows = 3;
  css(caption, { width: "100%", boxSizing: "border-box", borderRadius: "4px", padding: "4px 6px",
                 border: `1px solid ${LINE}`, resize: "none" });

  const footer = document.createElement("div");
  css(footer, { display: "flex", alignItems: "center", gap: "6px" });
  const status = document.createElement("div");
  status.setAttribute("role", "status");
  css(status, { flex: "1", color: MUTED, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" });
  const preview = button("Preview", "Decode this segment's preview");
  const decodeAll = button("Decode all", "Decode every segment's preview");
  footer.append(status, preview, decodeAll);

  editor.append(timeline, navigation, stage, caption, footer);
  for (const field of [timeline, previous, next, preview, decodeAll, caption, video]) {
    field.addEventListener("pointerdown", (event) => event.stopPropagation());
    field.addEventListener("keydown", (event) => event.stopPropagation());
  }

  const indexOf = (value) => segments.findIndex((segment) => key(segment) === value);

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

  const drawTimeline = () => {
    const total = segments.length ? segments[segments.length - 1].end : 0;
    timeline.replaceChildren(...segments.map((segment, index) => {
      const block = document.createElement("div");
      const selected = key(segment) === current;
      const ready = previews.has(key(segment));
      block.setAttribute("role", "option");
      block.setAttribute("aria-selected", String(selected));
      block.title = `Segment ${index + 1} · frames ${segment.start + 1}–${segment.end}` +
        (ready ? " · preview ready" : "") + (captions[key(segment)] ? " · captioned" : "");
      css(block, {
        position: "absolute", boxSizing: "border-box", cursor: "pointer",
        left: `${(segment.start / total) * 100}%`, width: `${((segment.end - segment.start) / total) * 100}%`,
        top: `${2 + (index % 2) * (LANE + 2)}px`, height: `${LANE}px`, borderRadius: "3px",
        // Selected in the accent; the rest outlined, filled once their preview is ready.
        border: `1px solid ${selected ? ACCENT : tint(55)}`,
        background: selected ? ACCENT : tint(ready ? 45 : 12),
      });
      block.addEventListener("click", () => select(key(segment)));
      return block;
    }));
  };

  const showPreview = () => {
    const file = previews.get(current);
    if (!file) {
      clearVideo();
      hint.textContent = !segments.length ? "Run the node, or press Preview, to load its segments."
        : node.inputs?.find((input) => input.name === "vae")?.link == null
          ? "Connect the H3 video VAE to preview segments."
          : "No preview yet. Press Preview.";
      hint.hidden = false;
      return;
    }
    const { filename, subfolder, type } = file;
    const url = api.apiURL(`/view?${new URLSearchParams({ filename, subfolder, type })}`);
    if (video.getAttribute("src") !== url) video.src = url;
    video.hidden = false;
    hint.hidden = true;
  };

  const showReadyCount = () => {
    const ready = segments.filter((segment) => previews.has(key(segment))).length;
    status.textContent = segments.length ? `${ready} of ${segments.length} previews ready` : "";
  };

  const refresh = () => {
    const index = indexOf(current);
    const empty = index < 0;
    caption.disabled = empty;
    caption.value = empty ? "" : captions[current] ?? "";
    caption.placeholder = empty ? "Captions appear here once segments load"
      : `Caption for segment ${index + 1}`;
    previous.disabled = empty || index === 0;
    next.disabled = empty || index === segments.length - 1;
    for (const arrow of [previous, next]) arrow.style.opacity = arrow.disabled ? "0.35" : "1";
    if (empty) {
      label.textContent = "No segments yet";
      label.style.color = MUTED;
    } else {
      const { start, end } = segments[index];
      label.textContent = `${index + 1} / ${segments.length} · frames ${start + 1}–${end} · ` +
        `${((end - start) / FPS).toFixed(2)} s`;
      label.style.color = TEXT;
    }
    preview.textContent = segments.length ? "Preview" : "Load segments";
    drawTimeline();
    showPreview();
    showReadyCount();
  };

  function select(value) {
    if (indexOf(value) < 0) return;
    current = value;
    refresh();
    resize();
  }

  const widget = node.addDOMWidget(name, "MH_H3_SEGMENT_SETTINGS", editor, {
    serialize: true,
    getValue: () => JSON.stringify({ captions }),
    setValue(value) {
      captions = JSON.parse(value || "{}").captions ?? {};
      refresh();
    },
  });
  widget.serializeValue = () => JSON.stringify({ captions, ...previewRequest });
  // Timeline, navigation, caption and footer, plus the 16:9 stage at the node's width.
  widget.computeLayoutSize = () => ({
    minWidth: 260,
    minHeight: 150 + Math.max(90, (node.size[0] - 20) * 9 / 16),
  });

  previous.addEventListener("click", () => select(key(segments[indexOf(current) - 1] ?? {})));
  next.addEventListener("click", () => select(key(segments[indexOf(current) + 1] ?? {})));
  video.addEventListener("error", () => {
    if (!video.hasAttribute("src")) return;
    previews.delete(current);
    clearVideo();
    refresh();
    status.textContent = "Preview unavailable. Decode this segment again.";
  });
  caption.addEventListener("input", () => {
    if (!current) return;
    if (caption.value) captions[current] = caption.value;
    else delete captions[current];
    drawTimeline();
    node.graph?.change();
  });

  const queuePreview = async (decodeEverySegment) => {
    if (queued) return;
    queued = preview.disabled = decodeAll.disabled = true;
    // Each explicit request checks the files again, even if ComfyUI cached the last node output.
    previewRequest = { request: `${Date.now()}-${++requestCount}` };
    if (decodeEverySegment) previewRequest.decode_all = true;
    else if (current) previewRequest.preview = current;
    status.textContent = decodeEverySegment ? "Queuing all previews…" :
      (current ? "Queuing preview…" : "Loading segments…");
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

    const source = message.h3_preview_source?.[0];
    if (source !== previewSource) {
      previewSource = source;
      previews.clear();
    }
    if (Array.isArray(message.h3_preview)) {
      previews = new Map(message.h3_preview.map(({ key: segment, file }) => [segment, file]));
    }
    segments = message.h3_segments;
    if (indexOf(current) < 0) current = segments.length ? key(segments[0]) : "";
    refresh();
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
      refresh();
      resize();
    }
    return result;
  };

  refresh();
  return { widget };
}

app.registerExtension({
  name: "MHNodes.SplitH3LatentToList",
  getCustomWidgets() {
    return { MH_H3_SEGMENT_SETTINGS: addSegmentEditor };
  },
});
