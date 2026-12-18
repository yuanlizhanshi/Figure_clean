/* Canonical geometry is in PDF points. Fabric zoom is display-only. */
const $ = (id) => document.getElementById(id),
  MM = 72 / 25.4,
  clone = (x) => structuredClone(x);
let pid,
  project,
  history = [],
  future = [],
  last,
  generation = 0,
  renderGeneration = 0,
  rendering = false,
  selected = [],
  previews = {},
  metadata = {},
  pending = new Set(),
  revisions = {},
  zoom = 1.5,
  pan = false,
  panOrigin;
const canvas = new fabric.Canvas("canvas", {
  backgroundColor: "white",
  preserveObjectStacking: true,
  selection: true,
  altSelectionKey: "altKey",
  uniformScaling: true,
  uniScaleKey: "none",
});
fabric.FabricObject.ownDefaults.cornerColor = "#006e63";
fabric.FabricObject.ownDefaults.borderColor = "#006e63";
fabric.FabricObject.ownDefaults.cornerSize = 7;
fabric.FabricObject.ownDefaults.transparentCorners = false;
const diagnosticLog = [];
const activeJobs = new Set();
$("cancel-work").onclick = async () => {
  $("cancel-work").disabled = true;
  $("work-message").textContent = "Cancelling processing…";
  try {
    await Promise.all([...activeJobs].map(id => api(`/api/jobs/${id}/cancel`, "POST")));
  } catch (error) {
    diagnosticLog.push(error.message);
    $("work-message").textContent = "Cancellation request failed. Processing is still active.";
    $("cancel-work").disabled = false;
  }
};
let workCount = 0, workStarted = 0, workTimer;
function beginWork(message = "Processing…") {
  if (!workCount++) {
    workStarted = Date.now();
    $("work-overlay").hidden = false;
    for (const node of document.querySelectorAll("header, main, #selection-lock")) node.inert = true;
    document.body.setAttribute("aria-busy", "true");
    $("work-elapsed").textContent = "Please wait";
    workTimer = setInterval(() => {
      $("work-elapsed").textContent = `${Math.floor((Date.now() - workStarted) / 1000)} s elapsed · processing`;
    }, 1000);
  }
  $("work-message").textContent = message;
}
function endWork() {
  if (--workCount === 0) {
    clearInterval(workTimer);
    $("work-overlay").hidden = true;
    for (const node of document.querySelectorAll("header, main, #selection-lock")) node.inert = false;
    document.body.setAttribute("aria-busy", "false");
  }
}
const status = (text, error = false, busy = false) => {
  diagnosticLog.push(new Date().toISOString() + " " + text);
  $("status").textContent = text;
  $("status").className = error ? "error" : busy ? "busy" : "";
  if (workCount) $("work-message").textContent = text;
  if (error) {
    $("operation-error-hint").hidden = false;
    $("operation-error-message").textContent = text;
    if (!$("operation-error").open) $("operation-error").showModal();
  }
};
async function api(url, method = "GET", body) {
  const options = { method };
  if (body instanceof FormData) options.body = body;
  else if (body !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  const r = await fetch(url, options);
  if (!r.ok) {
    const e = await r.json();
    throw Error(
      typeof e.detail === "string" ? e.detail : JSON.stringify(e.detail),
    );
  }
  return r.json();
}
function safe(fn) {
  return async (...args) => {
    beginWork();
    try {
      await fn(...args);
    } catch (e) {
      status(e.message, true);
      console.error(e);
    } finally {
      endWork();
    }
  };
}
function item(id) {
  return (
    project.panels.find((p) => p.id === id) ||
    project.shapes.find((p) => p.id === id)
  );
}
function chosen() {
  const ids = canvas.getActiveObjects().map(o => o.panelId).filter(Boolean);
  return (selected.length ? selected : ids).map(item).filter(Boolean);
}
function commit() {
  const now = JSON.stringify(project);
  if (now !== last) {
    history.push(last);
    if (history.length > 80) history.shift();
    future = [];
    last = now;
    generation++;
    autosave();
  }
  updateProperties();
  layers();
}
let saveTimer, queuedSave, saving = Promise.resolve();
function flushAutosave() {
  clearTimeout(saveTimer);
  if (queuedSave) {
    const snapshot = queuedSave;
    const { own, value } = snapshot;
    queuedSave = null;
    const request = saving.catch(() => {}).then(() => api(`/api/projects/${own}`, "PUT", value));
    saving = request;
    request.catch(() => {
      if (saving === request && !queuedSave) queuedSave = snapshot;
    });
  }
  return saving;
}
function autosave() {
  clearTimeout(saveTimer);
  queuedSave = { own: pid, value: clone(project) };
  saveTimer = setTimeout(() => {
    flushAutosave().catch(e => status("Autosave failed: " + e.message, true));
  }, 500);
}
function restore(text) {
  project = JSON.parse(text);
  last = text;
  selected = selected.filter((id) => item(id));
  generation++;
  previews = {};
  metadata = {};
  render();
  library();
  autosave();
  for (const p of project.panels.filter((p) => p.mode === "scientific"))
    recompute(p.id);
}
$("undo").onclick = () => {
  if (history.length) {
    future.push(last);
    restore(history.pop());
  }
};
$("redo").onclick = () => {
  if (future.length) {
    history.push(last);
    restore(future.pop());
  }
};
async function initialize(data) {
  pid = data.id;
  project = data.project;
  history = [];
  future = [];
  selected = [];
  previews = {};
  metadata = {};
  pending.clear();
  revisions = {};
  last = JSON.stringify(project);
  localStorage.setItem("figureclean-project", pid);
  generation++;
  library();
  await render();
  status("Ready · originals preserved");
  await recomputeBatch(project.panels.filter(p => p.mode === "scientific"));
}
let projectTransition;
async function switchProject(url, body) {
  if (projectTransition) return projectTransition;
  projectTransition = (async () => {
    await flushAutosave();
    await initialize(await api(url, "POST", body));
  })();
  try {
    await projectTransition;
  } finally {
    projectTransition = null;
  }
}
$("new").onclick = safe(() => switchProject("/api/projects"));
$("import").onclick = () => $("pdf-input").click();
$("open").onclick = () => $("project-input").click();
$("pdf-input").onchange = safe(async (e) => {
  try {
    await importFiles(e.target.files);
  } finally {
    e.target.value = "";
  }
});
async function importFiles(files) {
  const batch = Array.from(files), failures = [];
  if (projectTransition) await projectTransition;
  const own = pid;
  let pages = 0;
  await flushAutosave();
  for (const file of batch) {
    if (pid !== own) return;
    status("Importing " + file.name, false, true);
    const form = new FormData();
    form.append("file", file);
    try {
      const sources = await api(`/api/projects/${own}/assets`, "POST", form);
      if (pid !== own) return;
      for (const s of sources) project.sources[s.id] = s;
      pages += sources.length;
    } catch (error) {
      failures.push(`${file.name}: ${error.message}`);
    }
  }
  if (pid !== own) return;
  if (pages) {
    commit();
    library();
  }
  if (failures.length) {
    status(`Imported ${pages} page(s). Failed files:\n${failures.join("\n")}`, true);
    $("operation-error-hint").hidden = true;
    return;
  }
  status("Pages ready · click a thumbnail to insert");
}
$("project-input").onchange = safe(async (e) => {
  if (!e.target.files[0]) return;
  const f = new FormData();
  f.append("file", e.target.files[0]);
  await switchProject("/api/open", f);
  e.target.value = "";
});
$("save").onclick = safe(async () => {
  const r = await api(`/api/projects/${pid}/save`, "POST", project);
  download(r.download, "Figure1.figureclean");
  status("Project saved with original PDFs");
});
function download(url, name) {
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
}
function library() {
  $("asset-list").replaceChildren();
  $("empty").hidden = Object.keys(project.sources).length > 0;
  for (const s of Object.values(project.sources)) {
    const card = document.createElement("div");
    card.className = "asset";
    card.draggable = true;
    const img = document.createElement("img");
    img.draggable = false;
    img.src = `/api/projects/${pid}/sources/${s.id}/preview`;
    card.append(img);
    const title = document.createElement("strong");
    title.textContent = s.name;
    card.append(title);
    const detail = document.createElement("small");
    detail.textContent = `Page ${s.page} · ${(s.width_pt / MM).toFixed(1)} × ${(s.height_pt / MM).toFixed(1)} mm`;
    card.append(detail);
    card.onclick = () => {
      const existing = project.panels.filter((p) => p.source_id === s.id);
      if (!existing.length) return addPanel(s.id);
      const visible = existing.filter((p) => p.visible);
      const panel = (visible.length ? visible : existing).at(-1);
      selected = [panel.id];
      setTool("select");
      render();
      status(
        `Selected ${panel.name}. Drag it on the artboard. ${existing.length} instance(s); use + Insert for another copy.`,
      );
    };
    card.ondragstart = (e) => {
      e.dataTransfer.effectAllowed = "copy";
      e.dataTransfer.setData("application/x-figureclean-source", s.id);
      e.dataTransfer.setData("text/plain", s.id);
    };
    const row = document.createElement("div");
    for (const [label, fn] of [
      ["+ Insert", () => addPanel(s.id)],
      [
        "Replace selected",
        () => {
          for (const p of chosen().filter((p) => p.source_id)) {
            p.source_id = s.id;
            delete p.crop;
            delete metadata[p.id];
            if (p.mode === "scientific") p.formatting_width_pt = fullPanel(p).width;
            p.height_pt = (p.width_pt * s.height_pt) / s.width_pt;
            delete previews[p.id];
          }
          commit();
          render();
        },
      ],
      [
        "Remove",
        () => {
          if (project.panels.some((p) => p.source_id === s.id))
            throw Error("Remove instances before deleting this resource");
          delete project.sources[s.id];
          commit();
          library();
        },
      ],
    ]) {
      const b = document.createElement("button");
      b.textContent = label;
      b.onclick = safe((e) => {
        e.stopPropagation();
        fn();
      });
      row.append(b);
    }
    card.append(row);
    $("asset-list").append(card);
  }
}
function addPanel(sid, x, y) {
  setTool("select");
  if (x === undefined || y === undefined) {
    const offset = (project.panels.length % 8) * 6 * MM;
    const source = project.sources[sid];
    const width = Math.min(
      source.width_pt,
      project.artboard.width_pt - 2 * project.artboard.margin_pt,
    );
    const height = (width * source.height_pt) / source.width_pt;
    x =
      project.artboard.margin_pt +
      Math.min(
        offset,
        Math.max(
          0,
          project.artboard.width_pt - 2 * project.artboard.margin_pt - width,
        ),
      );
    y =
      project.artboard.margin_pt +
      Math.min(
        offset,
        Math.max(
          0,
          project.artboard.height_pt - 2 * project.artboard.margin_pt - height,
        ),
      );
  }
  const s = project.sources[sid],
    width = Math.min(
      s.width_pt,
      project.artboard.width_pt - 2 * project.artboard.margin_pt,
    ),
    p = {
      id: crypto.randomUUID().replaceAll("-", ""),
      source_id: sid,
      name: `Panel ${project.panels.length + 1}`,
      x_pt: x,
      y_pt: y,
      width_pt: width,
      height_pt: (width * s.height_pt) / s.width_pt,
      rotation_deg: 0,
      z_index: project.panels.length,
      locked: false,
      visible: true,
      mode: "proportional",
      typography_config: {},
      stroke_config: {},
      cleanup_config: {},
      layout_config: {},
    };
  project.panels.push(p);
  selected = [p.id];
  commit();
  render();
  status(
    `Inserted ${p.name}. Drag it on the artboard; the arrow tool is active.`,
  );
}
for (const target of [$("assets"), $("workspace")]) {
  target.ondragover = (e) => e.preventDefault();
  target.ondrop = safe(async (e) => {
    e.preventDefault();
    if (e.dataTransfer.files.length) return importFiles(e.dataTransfer.files);
    const sid =
      e.dataTransfer.getData("application/x-figureclean-source") ||
      e.dataTransfer.getData("text/plain");
    if (target === $("workspace") && project.sources[sid]) {
      // Native HTML drag events must not reuse Fabric's cached mouse pointer.
      const rect = canvas.upperCanvasEl.getBoundingClientRect();
      const screen = new fabric.Point(
        ((e.clientX - rect.left) * canvas.width) / rect.width,
        ((e.clientY - rect.top) * canvas.height) / rect.height,
      );
      const pt = fabric.util.transformPoint(
        screen,
        fabric.util.invertTransform(canvas.viewportTransform),
      );
      addPanel(sid, Math.max(0, pt.x), Math.max(0, pt.y));
    }
  });
}
function fullPanel(p) {
  const [left, top, right, bottom] = p.crop || [0, 0, 1, 1];
  const width = p.width_pt / (right - left), height = p.height_pt / (bottom - top);
  return {width, height, dx: left * width, dy: top * height};
}
function panelImage(p) {
  return previewElement(previews[p.id] || `/api/projects/${pid}/sources/${p.source_id}/preview`);
}
const previewElements = new Map();
async function previewElement(url) {
  if (!previewElements.has(url)) {
    const promise = fabric.FabricImage.fromURL(url).then(image => image.getElement());
    previewElements.set(url, promise);
    promise.catch(() => {
      if (previewElements.get(url) === promise) previewElements.delete(url);
    });
    if (previewElements.size > 64) previewElements.delete(previewElements.keys().next().value);
  }
  return previewElements.get(url);
}
async function render() {
  beginWork("Updating canvas…");
  try { return await renderScene(); } finally { endWork(); }
}
async function renderScene() {
  for (const p of project.panels)
    if (p.mode === "scientific" && !p.formatting_width_pt) p.formatting_width_pt = fullPanel(p).width;
  const token = ++renderGeneration;
  // Keep the previous complete frame visible until every image is ready.
  const panels = [...project.panels].filter(p => p.visible).sort((a, b) => a.z_index - b.z_index);
  let elements;
  try {
    elements = await Promise.all(panels.map(panelImage));
  } catch (error) {
    if (token === renderGeneration)
      status(`Preview unavailable; previous view retained. ${error.message}`, true);
    return;
  }
  if (token !== renderGeneration) return;
  const selection = [...selected];
  rendering = true;
  canvas.discardActiveObject();
  canvas.clear();
  canvas.backgroundColor = "white";
  canvas.setDimensions({
    width: project.artboard.width_pt * zoom,
    height: project.artboard.height_pt * zoom,
  });
  canvas.setViewportTransform([zoom, 0, 0, zoom, 0, 0]);
  if ($("grid").checked) {
    for (let x = 0; x < project.artboard.width_pt; x += 5 * MM)
      canvas.add(
        new fabric.Line([x, 0, x, project.artboard.height_pt], {
          stroke: "#e8eeea",
          strokeWidth: 0.3,
          selectable: false,
          evented: false,
        }),
      );
    for (let y = 0; y < project.artboard.height_pt; y += 5 * MM)
      canvas.add(
        new fabric.Line([0, y, project.artboard.width_pt, y], {
          stroke: "#e8eeea",
          strokeWidth: 0.3,
          selectable: false,
          evented: false,
        }),
      );
  }
  for (const g of project.guides) {
    const v = g.pt;
    canvas.add(
      new fabric.Line(
        g.axis === "x"
          ? [v, 0, v, project.artboard.height_pt]
          : [0, v, project.artboard.width_pt, v],
        {
          stroke: "#38a797",
          strokeWidth: 0.5,
          strokeDashArray: [3, 3],
          selectable: false,
          evented: false,
        },
      ),
    );
  }
  for (const [index, p] of panels.entries()) {
    const obj = new fabric.FabricImage(elements[index]);
    if (p.crop) {
      const [l, t, r, b] = p.crop;
      obj.set({cropX: obj.width * l, cropY: obj.height * t,
        width: obj.width * (r-l), height: obj.height * (b-t)});
    }
    obj.set({
      left: p.x_pt,
      top: p.y_pt,
      originX: "left",
      originY: "top",
      scaleX: p.width_pt / obj.width,
      scaleY: p.height_pt / obj.height,
      angle: p.rotation_deg,
      lockMovementX: p.locked,
      lockMovementY: p.locked,
      lockScalingX: p.locked,
      lockScalingY: p.locked,
      lockRotation: p.locked,
      hasControls: !p.locked,
      objectCaching: true,
    });
    obj.panelId = p.id;
    obj.setControlsVisibility({ ml: true, mr: true, mt: true, mb: true });
    canvas.add(obj);
  }
  for (const s of project.shapes) {
    if (s.visible === false) continue;
    const bound = project.panels.find((p) => p.id === s.panel_id);
    if (bound && !bound.visible) continue;
    const x = s.x_pt + (bound?.x_pt || 0),
      y = s.y_pt + (bound?.y_pt || 0);
    let obj;
    const opt = {
      left: x,
      top: y,
      originX: "left",
      originY: "top",
      fill: "transparent",
      stroke: s.color || "#000",
      strokeWidth: s.stroke_width_pt || 0.5,
      angle: s.rotation_deg || 0,
    };
    if (s.type === "text") {
      obj = new fabric.FabricText(s.text || "", {
        ...opt,
        fill: s.color || "#000",
        stroke: null,
        fontFamily: s.font_family || "Arial",
        fontSize: s.font_size_pt || 8,
        fontWeight: s.font_weight || "normal",
        fontStyle: s.font_style || "normal",
        top: y - (s.font_size_pt || 8) * 0.8,
      });
      if (s.runs) {
        let at = 0,
          styles = { 0: {} };
        for (const run of s.runs)
          for (const char of run.text) {
            styles[0][at++] = {
              fontStyle: run.style || "normal",
              fontWeight: run.weight || "normal",
              fontSize: run.font_size_pt || s.font_size_pt || 8,
              deltaY: -(run.baseline_shift_pt || 0),
            };
          }
        obj.set("styles", styles);
      }
    } else if (s.type === "rectangle")
      obj = new fabric.Rect({ ...opt, width: s.width_pt, height: s.height_pt });
    else if (s.type === "ellipse")
      obj = new fabric.Ellipse({
        ...opt,
        rx: s.width_pt / 2,
        ry: s.height_pt / 2,
      });
    else {
      let d = `M0 0 L${s.width_pt} ${s.height_pt}`;
      if (s.type === "bracket")
        d = `M0 ${s.height_pt} L0 0 L${s.width_pt} 0 L${s.width_pt} ${s.height_pt}`;
      if (s.type === "arrow") {
        let a = Math.atan2(s.height_pt, s.width_pt);
        for (const o of [-0.45, 0.45])
          d += ` M${s.width_pt - 5.25 * Math.cos(a + o)} ${s.height_pt - 5.25 * Math.sin(a + o)} L${s.width_pt} ${s.height_pt}`;
      }
      obj = new fabric.Path(d, opt);
    }
    obj.panelId = s.id;
    canvas.add(obj);
  }
  if (token !== renderGeneration) return;
  addAnnotationHandles(panels);
  addSemanticBounds(panels);
  const objects = canvas
    .getObjects()
    .filter((o) => !o.annotationId && selection.includes(o.panelId));
  selected = selection;
  if (objects.length === 1) canvas.setActiveObject(objects[0]);
  else if (objects.length > 1)
    canvas.setActiveObject(new fabric.ActiveSelection(objects, { canvas }));
  rendering = false;
  canvas.requestRenderAll();
  $("ruler").replaceChildren();
  for (let mm = 0; mm < project.artboard.width_pt / MM; mm += 10) {
    const tick = document.createElement("span");
    tick.textContent = mm;
    tick.style.cssText = `position:absolute;left:${30 + mm * MM * zoom}px;border-left:1px solid #9aa9a0;padding-left:3px`;
    $("ruler").append(tick);
  }
  updateProperties();
  layers();
  $("metrics").textContent =
    `${(project.artboard.width_pt / MM).toFixed(2)} × ${(project.artboard.height_pt / MM).toFixed(2)} mm · ${project.panels.length} panels · ${Math.round(zoom * 100)}%`;
}
function updateProperties() {
  const p = chosen()[0];
  $("crop-reset").hidden = !chosen().some(q => q.crop && !q.locked);
  $("selection-name").textContent =
    p?.name || p?.text || `${selected.length} selected`;
  $("art-w").value = (project.artboard.width_pt / MM).toFixed(2);
  $("art-h").value = (project.artboard.height_pt / MM).toFixed(2);
  $("art-margin").value = (project.artboard.margin_pt / MM).toFixed(2);
  for (const [id, key] of [
    ["x", "x_pt"],
    ["y", "y_pt"],
    ["w", "width_pt"],
    ["h", "height_pt"],
  ])
    if (document.activeElement !== $(id))
      $(id).value = p && p[key] !== undefined ? (p[key] / MM).toFixed(3) : "";
  if (document.activeElement !== $("rotation"))
    $("rotation").value = p?.rotation_deg || 0;
  if (p?.source_id) {
    $("mode").value = p.mode;
    $("font").value = p.typography_config.font_family || "";
    $("font-mode").value = p.typography_config.mode || "preserve";
    $("font-size").value = p.typography_config.target_font_size_pt || 8;
    const scale = p.layout_config?.engine === "v2" ? 1 : fullPanel(p).width / (p.formatting_width_pt || fullPanel(p).width);
    $("font-size").value = (p.typography_config.target_font_size_pt || 8) * scale;
    $("font-min").value = p.typography_config.min_font_size_pt ? p.typography_config.min_font_size_pt * scale : "";
    $("font-max").value = p.typography_config.max_font_size_pt ? p.typography_config.max_font_size_pt * scale : "";
    $("font-weight").value = p.typography_config.font_weight || "";
    $("stroke").value = p.stroke_config.target_width_pt ? p.stroke_config.target_width_pt * scale : "";
    $("apply-color").checked = !!p.typography_config.text_color;
    $("color").value = p.typography_config.text_color || "#000000";
    $("optimize").checked = p.layout_config?.mode !== "fixed";
    $("layout-engine").value = p.layout_config?.engine || "legacy";
    const cleanup = p.cleanup_config || {};
    $("clean-dup").checked = cleanup.remove_duplicates !== false;
    $("clean-bg").checked = cleanup.remove_backgrounds !== false;
    $("clean-clip").checked = cleanup.release_text_clipping !== false;
    updateSemanticInspector(p);
    $("annotation-mode").value = p.layout_config?.annotations?.mode || (p.mode === "scientific" ? "preserve" : "smart");
    const previous = $("annotation-id").value;
    $("annotation-id").replaceChildren(new Option("Select annotation", ""));
    for (const r of metadata[p.id]?.annotation_layout?.graph || []) {
      if (!r.parent_panel) continue;
      const locked = p.layout_config?.annotations?.locked?.includes(r.id);
      $("annotation-id").add(new Option(`${locked ? "🔒 " : ""}${r.text}${r.target ? " · bound" : " · unbound"}`, r.id));
    }
    $("annotation-id").value = previous;
  }
  $("label-text").value = p?.text || "";
  if (p?.type === "text") {
    if (document.activeElement !== $("label-size"))
      $("label-size").value = p.font_size_pt || 8;
    if (document.activeElement !== $("label-font"))
      $("label-font").value = p.font_family || "Arial";
    if (document.activeElement !== $("label-case"))
      $("label-case").value = p.case_mode || "asis";
    if (document.activeElement !== $("label-style"))
      $("label-style").value = labelStyleValue(p);
  }
}
canvas.on("selection:created", () => {
  if (rendering) return;
  selected = canvas
    .getActiveObjects()
    .map((o) => o.panelId)
    .filter(Boolean);
  updateProperties();
  layers();
});
canvas.on("selection:updated", () => {
  if (rendering) return;
  selected = canvas
    .getActiveObjects()
    .map((o) => o.panelId)
    .filter(Boolean);
  updateProperties();
  layers();
});
canvas.on("selection:cleared", () => {
  if (rendering) return;
  selected = [];
  updateProperties();
});
canvas.on(
  "object:modified",
  safe(async (e) => {
    if (e.target.annotationId) {
      await saveAnnotationDrag(e.target);
      return;
    }
    const objects =
      e.target.type === "activeselection" ? e.target.getObjects() : [e.target];
    const resized = [];
    for (const obj of objects) {
      const p = item(obj.panelId);
      if (!p || p.locked) continue;
      const t = fabric.util.qrDecompose(obj.calcTransformMatrix());
      const angle = (t.angle * Math.PI) / 180,
        ww = obj.width * Math.abs(t.scaleX),
        hh = obj.height * Math.abs(t.scaleY);
      let x =
          t.translateX -
          (ww / 2) * Math.cos(angle) +
          (hh / 2) * Math.sin(angle),
        y =
          t.translateY -
          (ww / 2) * Math.sin(angle) -
          (hh / 2) * Math.cos(angle);
      const oldW = p.width_pt;
      p.rotation_deg = t.angle;
      if (p.type === "text") {
        y += (p.font_size_pt || 8) * 0.8;
        const bound = project.panels.find((q) => q.id === p.panel_id);
        x -= bound?.x_pt || 0;
        y -= bound?.y_pt || 0;
      } else {
        p.width_pt = ww;
        p.height_pt = hh;
      }
      p.x_pt = x;
      p.y_pt = y;
      if (p.source_id && Math.abs(oldW - ww) > 0.01) {
        resized.push(p.id);
        metadata[p.id] = { ...(metadata[p.id] || {}), stale: true };
        revisions[p.id] = (revisions[p.id] || 0) + 1;
        pending.delete(p.id);
      }
    }
    commit();
    await render();
    if (resized.length) {
      status("Size changed. Click Apply to regenerate the preview and typography.");
    } else if (objects.length) {
      const moved = item(objects[0].panelId);
      if (moved)
        status(
          `Moved ${moved.name || moved.type} · X ${(moved.x_pt / MM).toFixed(2)} mm · Y ${(moved.y_pt / MM).toFixed(2)} mm`,
        );
    }
  }),
);
canvas.on("object:scaling", (e) => {
  const p = item(e.target.panelId);
  if (!p?.source_id) return;
  const ratio = (p.width_pt * e.target.height) / (p.height_pt * e.target.width);
  if (["mt", "mb"].includes(e.transform.corner))
    e.target.scaleX = e.target.scaleY * ratio;
  else e.target.scaleY = e.target.scaleX / ratio;
});
canvas.on("object:moving", (e) => {
  if (!$("snap").checked || e.target.type === "activeselection") return;
  const o = e.target,
    tol = 4 / zoom,
    xs = [0, project.artboard.width_pt / 2, project.artboard.width_pt],
    ys = [0, project.artboard.height_pt / 2, project.artboard.height_pt];
  for (const g of project.guides) (g.axis === "x" ? xs : ys).push(g.pt);
  for (const p of project.panels.filter(
    (p) => p.id !== o.panelId && p.visible && p.rotation_deg === 0,
  )) {
    xs.push(p.x_pt, p.x_pt + p.width_pt / 2, p.x_pt + p.width_pt);
    ys.push(p.y_pt, p.y_pt + p.height_pt / 2, p.y_pt + p.height_pt);
    const region = dataBox(p);
    if (region) {
      xs.push(p.x_pt + region[0], p.x_pt + region[2]);
      ys.push(p.y_pt + region[1], p.y_pt + region[3]);
    }
  }
  if ($("grid").checked) {
    xs.push(Math.round(o.left / (5 * MM)) * 5 * MM);
    ys.push(Math.round(o.top / (5 * MM)) * 5 * MM);
  }
  for (const [axis, values, size] of [
    ["left", xs, o.getScaledWidth()],
    ["top", ys, o.getScaledHeight()],
  ]) {
    let best = tol,
      shift = 0;
    for (const v of values)
      for (const offset of [0, size / 2, size]) {
        const delta = v - o[axis] - offset;
        if (Math.abs(delta) < best) {
          best = Math.abs(delta);
          shift = delta;
        }
      }
    o[axis] += shift;
  }
});
async function poll(job) {
  activeJobs.add(job.job_id);
  $("cancel-work").hidden = false;
  $("cancel-work").disabled = false;
  try { while (true) {
    const r = await api("/api/jobs/" + job.job_id);
    if (r.status === "failed" || r.status === "cancelled") {
      diagnosticLog.push(r.log || r.error);
      let message = r.error;
      for (const issue of r.issues || []) {
        diagnosticLog.push(JSON.stringify(issue));
        if (issue.type !== "linear_model_conflict") continue;
        const context = issue.context || {};
        if (context.panel) message += `\nAffected panel: ${context.panel}`;
        if (context.objects?.length) message += `\nObjects: ${context.objects.join(", ")}`;
        const estimate = issue.size_estimate;
        if (estimate) {
          message += `\nCurrent-model size estimate: ${(estimate.width_pt / MM).toFixed(2)} × ${(estimate.height_pt / MM).toFixed(2)} mm.`;
          message += "\nThis estimate is not a proof of infeasibility. Your dimensions have not been changed.";
        }
      }
      throw Error(message);
    }
    if (r.status === "done") return r.result;
    await new Promise((r) => setTimeout(r, 500));
  } } finally {
    activeJobs.delete(job.job_id);
    $("cancel-work").hidden = activeJobs.size === 0;
  }
}
async function recomputeBatch(panels) {
  // Only share completed previews within this operation, never across edits.
  const results = new Map(), own = pid;
  for (const panel of panels) {
    if (pid !== own) break;
    await recompute(panel.id, results);
  }
}
async function recompute(id, results) {
  beginWork("Updating panel typography and layout…");
  try { return await recomputePanel(id, results); } finally { endWork(); }
}
function previewSignature(p) {
  return JSON.stringify([p.source_id, p.width_pt, p.crop, p.mode, p.formatting_width_pt,
    p.typography_config, p.font_resolution, p.stroke_config, p.cleanup_config, p.layout_config]);
}
async function recomputePanel(id, results) {
  const p = item(id);
  if (!p?.source_id) return;
  const rev = (revisions[id] || 0) + 1;
  revisions[id] = rev;
  const signature = previewSignature(p), own = pid;
  pending.add(id);
  status("Rebuilding panel from original scene…", false, true);
  if (!results) await new Promise(resolve => setTimeout(resolve, 180));
  if (pid !== own || revisions[id] !== rev) return;
  try {
    let r = results?.get(signature);
    if (r) {
      r = { ...clone(r), revision: rev };
    } else {
      r = await poll(await api(`/api/projects/${own}/preview`, "POST", {
        project, panel_id: id, revision: rev,
      }));
    }
    if (pid !== own || revisions[id] !== rev || !item(id)) return;
    const live = item(id);
    if (signature !== previewSignature(live)) {
      status(
        "Panel changed while processing; applying latest settings",
        false,
        true,
      );
      setTimeout(() => recompute(id), 0);
      return;
    }
    results?.set(signature, r);
    const [left, top, right, bottom] = live.crop || [0, 0, 1, 1];
    live.width_pt = r.size[0] * (right - left);
    live.height_pt = r.size[1] * (bottom - top);
    previews[id] = r.preview;
    metadata[id] = r;
    if (r.warnings?.length) {
      const dialog = document.getElementById("tick-warning");
      dialog.querySelector("p").textContent = r.warnings.join("\n");
      if (!dialog.open) dialog.showModal();
    }
    commit();
    await render();
    status(
      "Panel ready · vector export preserved" +
        (r.warnings?.length ? " · " + r.warnings.join(" · ") : "") +
        ((r.annotation_layout?.remaining_new_or_worsened ?? r.layout?.new_text_overlaps?.length) || 0
          ? ` · Warning: ${r.annotation_layout?.remaining_new_or_worsened ?? r.layout.new_text_overlaps.length} new/worsened text overlaps`
          : ""),
    );
  } catch (e) {
    if (pid === own && revisions[id] === rev) {
      const source = project.sources[item(id)?.source_id];
      const message = `${item(id)?.name || "Panel"} · ${source?.name || "PDF"}: ${e.message}`;
      metadata[id] = { error: message };
      layers();
      status(message, true);
    }
  } finally {
    if (pid === own && revisions[id] === rev) pending.delete(id);
  }
}
for (const [id, key] of [
  ["x", "x_pt"],
  ["y", "y_pt"],
  ["w", "width_pt"],
  ["h", "height_pt"],
  ["rotation", "rotation_deg"],
])
  $(id).onchange = safe(async () => {
    const value = Number($(id).value) * (id === "rotation" ? 1 : MM);
    const ids = [];
    for (const p of chosen()) {
      if (p.locked) continue;
      if (id === "w" || id === "h") {
        if (value <= 0) throw Error("Dimensions must be positive");
        const ratio = value / p[key];
        const centerX = p.x_pt + p.width_pt / 2;
        const centerY = p.y_pt + p.height_pt / 2;
        p.width_pt *= ratio;
        p.height_pt *= ratio;
        p.x_pt = centerX - p.width_pt / 2;
        p.y_pt = centerY - p.height_pt / 2;
        if (p.source_id) {
          ids.push(p.id);
          metadata[p.id] = { ...(metadata[p.id] || {}), stale: true };
          revisions[p.id] = (revisions[p.id] || 0) + 1;
          pending.delete(p.id);
        }
      } else p[key] = value;
    }
    commit();
    await render();
    if (ids.length)
      status("Size changed. Click Apply to regenerate the preview and typography.");
  });
for (const [id, key] of [
  ["art-w", "width_pt"],
  ["art-h", "height_pt"],
])
  $(id).onchange = () => {
    const v = Number($(id).value) * MM;
    if (v > 0) {
      project.artboard[key] = v;
      commit();
      render();
    }
  };
$("preset").onchange = () => {
  $("art-w").value = $("preset").value;
  $("art-w").onchange();
};
$("zoom").onchange = () => {
  zoom = +$("zoom").value;
  render();
};
$("grid").onchange = render;
$("guide").onclick = () => {
  const v = prompt("Guide: x or y, followed by millimeters (e.g. x 50)");
  if (!v) return;
  const [axis, n] = v.trim().split(/\s+/);
  if (["x", "y"].includes(axis) && Number.isFinite(+n)) {
    project.guides.push({ axis, pt: +n * MM });
    commit();
    render();
  }
};
$("fit-board").onclick = () => {
  if (!project.panels.length) return;
  project.artboard.width_pt =
    Math.max(...project.panels.map((p) => p.x_pt + p.width_pt)) +
    project.artboard.margin_pt;
  project.artboard.height_pt =
    Math.max(...project.panels.map((p) => p.y_pt + p.height_pt)) +
    project.artboard.margin_pt;
  commit();
  render();
};
$("fit-art").onclick = () => {
  if (!project.panels.length) return;
  const maxX = Math.max(...project.panels.map((p) => p.x_pt + p.width_pt)),
    maxY = Math.max(...project.panels.map((p) => p.y_pt + p.height_pt));
  const f = Math.min(
    (project.artboard.width_pt - project.artboard.margin_pt) / maxX,
    (project.artboard.height_pt - project.artboard.margin_pt) / maxY,
  );
  for (const p of project.panels) {
    p.x_pt *= f;
    p.y_pt *= f;
    p.width_pt *= f;
    p.height_pt *= f;
  }
  commit();
  render();
  project.panels
    .filter((p) => p.mode === "scientific")
    .forEach((p) => recompute(p.id));
};
$("delete").onclick = () => {
  const selection = chosen();
  if (!selection.length) {
    status("Select a panel or annotation on the canvas first.");
    return;
  }
  const removed = selection.map(p => p.id);
  project.panels = project.panels.filter((p) => !removed.includes(p.id));
  project.shapes = project.shapes.filter(
    (p) => !removed.includes(p.id) && !removed.includes(p.panel_id),
  );
  for (const id of removed) {
    revisions[id] = (revisions[id] || 0) + 1;
    pending.delete(id);
    delete metadata[id];
    delete previews[id];
  }
  selected = [];
  commit();
  render();
  status(`Deleted ${removed.length} object(s). Undo to restore.`);
};
$("duplicate").onclick = () => {
  const ids = [];
  for (const p of chosen()) {
    const n = clone(p);
    n.id = crypto.randomUUID().replaceAll("-", "");
    n.x_pt += 5 * MM;
    n.y_pt += 5 * MM;
    n.name = (p.name || "Object") + " copy";
    if (p.source_id) {
      if (previews[p.id]) previews[n.id] = previews[p.id];
      if (metadata[p.id]) metadata[n.id] = clone(metadata[p.id]);
    }
    (n.source_id ? project.panels : project.shapes).push(n);
    ids.push(n.id);
  }
  selected = ids;
  commit();
  render();
};
for (const [id, key] of [
  ["lock", "locked"],
  ["hide", "visible"],
])
  $(id).onclick = () => {
    for (const p of chosen()) p[key] = !p[key];
    commit();
    render();
  };
for (const id of ["front", "back"])
  $(id).onclick = () => {
    for (const p of chosen())
      p.z_index =
        (id === "front" ? Math.max : Math.min)(
          0,
          ...project.panels.map((p) => p.z_index),
        ) + (id === "front" ? 1 : -1);
    commit();
    render();
  };
function layers() {
  $("layers").replaceChildren();
  for (const p of [...project.panels, ...project.shapes].reverse()) {
    const row = document.createElement("div");
    row.className = "layer" + (selected.includes(p.id) ? " active" : "");
    const t = document.createElement("span");
    t.textContent =
      (metadata[p.id]?.stale ? "⟳ Apply · " : "") +
      (metadata[p.id]?.error ? "⚠ Failed · " : "") +
      (p.locked ? "🔒 " : "") +
      (p.name || p.text || p.type);
    row.append(t);
    row.onclick = () => {
      selected = [p.id];
      setTool("select");
      render();
      status(
        p.locked
          ? `${p.name} is locked. Use Lock / unlock to move it.`
          : `Selected ${p.name || p.type}. Hold Alt while dragging if another panel covers it.`,
      );
    };
    const b = document.createElement("button");
    b.textContent = p.visible === false ? "○" : "●";
    b.onclick = (e) => {
      e.stopPropagation();
      p.visible = p.visible === false;
      commit();
      render();
    };
    row.append(b);
    $("layers").append(row);
  }
}
async function apply(all = false) {
  const panels = (all ? project.panels : chosen()).filter((p) => p.source_id && !p.locked);
  if (!panels.length) throw Error("Select an unlocked PDF panel first.");
  status("Applying typography and optimizing layout…", false, true);
  for (const p of panels) {
    p.mode = $("mode").value;
    p.formatting_width_pt = fullPanel(p).width;
    p.typography_config = {
      mode: $("font-mode").value,
      target_font_size_pt: +$("font-size").value,
    };
    if ($("apply-color").checked)
      p.typography_config.text_color = $("color").value;
    if ($("font").value) p.typography_config.font_family = $("font").value;
    if ($("font-min").value)
      p.typography_config.min_font_size_pt = +$("font-min").value;
    if ($("font-max").value)
      p.typography_config.max_font_size_pt = +$("font-max").value;
    if ($("font-weight").value)
      p.typography_config.font_weight = $("font-weight").value;
    p.stroke_config = $("stroke").value
      ? { mode: "target", target_width_pt: +$("stroke").value }
      : {};
    p.cleanup_config = {
      remove_duplicates: $("clean-dup").checked,
      remove_backgrounds: $("clean-bg").checked,
      release_text_clipping: $("clean-clip").checked,
    };
    p.layout_config = {
      ...(p.layout_config || {}),
      mode: $("optimize").checked ? "flexible_height" : "fixed",
      engine: $("layout-engine").value,
      allow_size_expansion: false,
      preserve_data_aspect_ratio: "always",
      annotations: { ...(p.layout_config?.annotations || {}), mode: $("annotation-mode").value },
    };
  }
  commit();
  await recomputeBatch(panels);
}
$("apply").onclick = safe(() => apply());
$("apply-all").onclick = safe(() => apply(true));
function dataBox(p) {
  const panels = metadata[p.id]?.optimization?.panels;
  if (!panels?.length) return null;
  const full = fullPanel(p);
  const scale = full.width / metadata[p.id].final_size_pt[0];
  const boxes = panels.map(panel => panel.data_bounds.map((v, i) =>
    v * scale - (i % 2 ? full.dy : full.dx)));
  return [
    Math.min(...boxes.map((b) => b[0])),
    Math.min(...boxes.map((b) => b[1])),
    Math.max(...boxes.map((b) => b[2])),
    Math.max(...boxes.map((b) => b[3])),
  ];
}
for (const b of document.querySelectorAll("[data-align]"))
  b.onclick = safe(async () => {
    const ps = chosen().filter((p) => p.source_id && !p.locked);
    if (ps.length < 2) throw Error("Select at least two panels");
    if (ps.some((p) => p.rotation_deg !== 0))
      throw Error("Alignment currently requires unrotated panels");
    const action = b.dataset.align,
      a = ps[0];
    if (action.startsWith("data-") && ps.some((p) => !dataBox(p)))
      throw Error("Run scientific layout to identify data regions first");
    if (action.startsWith("dist")) {
      const axis = action === "dist-x" ? "x_pt" : "y_pt",
        dim = action === "dist-x" ? "width_pt" : "height_pt";
      ps.sort((a, b) => a[axis] - b[axis]);
      const span = ps.at(-1)[axis] + ps.at(-1)[dim] - ps[0][axis];
      const gap = (span - ps.reduce((s, p) => s + p[dim], 0)) / (ps.length - 1);
      let pos = ps[0][axis];
      for (const p of ps) {
        p[axis] = pos;
        pos += p[dim] + gap;
      }
    } else
      for (const p of ps.slice(1)) {
        if (action === "left") p.x_pt = a.x_pt;
        if (action === "right") p.x_pt = a.x_pt + a.width_pt - p.width_pt;
        if (action === "center-x")
          p.x_pt = a.x_pt + (a.width_pt - p.width_pt) / 2;
        if (action === "top") p.y_pt = a.y_pt;
        if (action === "bottom") p.y_pt = a.y_pt + a.height_pt - p.height_pt;
        if (action === "center-y")
          p.y_pt = a.y_pt + (a.height_pt - p.height_pt) / 2;
        if (action === "width" || action === "height") {
          const factor =
            action === "width"
              ? a.width_pt / p.width_pt
              : a.height_pt / p.height_pt;
          p.width_pt *= factor;
          p.height_pt *= factor;
        }
        if (action === "data-left")
          p.x_pt = a.x_pt + dataBox(a)[0] - dataBox(p)[0];
        if (action === "data-bottom")
          p.y_pt = a.y_pt + dataBox(a)[3] - dataBox(p)[3];
      }
    commit();
    await render();
    if (["width", "height"].includes(action))
      await recomputeBatch(ps);
  });
function labelCaseText(text, mode) {
  if (mode === "upper") return text.toUpperCase();
  if (mode === "lower") return text.toLowerCase();
  return text;
}

function labelStyleValue(shape) {
  const weight = shape.font_weight || (shape.runs || []).find((r) => r.weight)?.weight;
  const style = shape.font_style || (shape.runs || []).find((r) => r.style)?.style;
  if (weight === "bold" && style === "italic") return "bold-italic";
  if (weight === "bold") return "bold";
  if (style === "italic") return "italic";
  if (weight === "normal" || style === "normal") return "normal";
  return "";
}

function setLabelWholeStyle(shape, value) {
  const parts = {
    "": [null, null],
    normal: ["normal", "normal"],
    bold: ["bold", "normal"],
    italic: ["normal", "italic"],
    "bold-italic": ["bold", "italic"],
  }[value] || [null, null];
  const [weight, style] = parts;
  if (weight) shape.font_weight = weight;
  else delete shape.font_weight;
  if (style) shape.font_style = style;
  else delete shape.font_style;
  // "Original" preserves per-character rich-text styles; an explicit
  // Regular/Bold/Italic choice applies to the whole label.
  if (!weight && !style) return;
  for (const run of shape.runs || []) {
    if (weight) run.weight = weight;
    else delete run.weight;
    if (style) run.style = style;
    else delete run.style;
  }
}

function applyLabelControls(targets = null) {
  const selected = targets || chosen().filter((s) => s.type === "text");
  if (!selected.length) return false;
  const mode = $("label-case").value;
  const size = +$("label-size").value;
  const family = $("label-font").value.trim() || "Arial";
  const styleValue = $("label-style").value;
  for (const shape of selected) {
    // A size/font change fires before the Update text button receives its click.
    if (!targets && selected.length === 1 && chosen()[0] === shape &&
        shape.text !== $("label-text").value) {
      shape.text = $("label-text").value;
      delete shape.runs;
    }
    shape.text = labelCaseText(shape.text || "", mode);
    for (const run of shape.runs || []) run.text = labelCaseText(run.text, mode);
    shape.case_mode = mode;
    if (Number.isFinite(size) && size > 0) shape.font_size_pt = size;
    shape.font_family = family;
    setLabelWholeStyle(shape, styleValue);
  }
  return true;
}

$("labels").onclick = () => {
  const mode = $("label-case").value || "upper";
  const size = +$("label-size").value || 8;
  const family = $("label-font").value.trim() || "Arial";
  const styleValue = $("label-style").value;
  for (const [i, p] of project.panels.entries()) {
    if (project.shapes.some((s) => s.panel_id === p.id)) continue;
    let n = i,
      label = "";
    do {
      label = String.fromCharCode(65 + (n % 26)) + label;
      n = Math.floor(n / 26) - 1;
    } while (n >= 0);
    const text = labelCaseText(label, mode === "asis" ? "upper" : mode);
    const shape = {
      id: crypto.randomUUID(),
      type: "text",
      text,
      name: "Label " + text,
      panel_id: p.id,
      x_pt: 0,
      y_pt: -2 * MM,
      font_family: family,
      font_size_pt: size,
      case_mode: mode,
      visible: true,
    };
    setLabelWholeStyle(shape, styleValue);
    project.shapes.push(shape);
  }
  commit();
  render();
};
for (const b of document.querySelectorAll("[data-shape]"))
  b.onclick = () => {
    const type = b.dataset.shape,
      s = {
        id: crypto.randomUUID(),
        type,
        name: type,
        x_pt: 10 * MM,
        y_pt: 10 * MM,
        width_pt: 25 * MM,
        height_pt: type === "line" || type === "arrow" ? 0 : 10 * MM,
        font_size_pt: 8,
        font_family: "Arial",
        text: "Text",
        visible: true,
      };
    project.shapes.push(s);
    selected = [s.id];
    commit();
    render();
  };
$("label-edit").onclick = () => {
  const mode = $("label-case").value;
  const formatted = labelCaseText($("label-text").value, mode);
  for (const s of chosen().filter((s) => s.type === "text")) {
    if (s.text !== formatted) delete s.runs;
    else for (const run of s.runs || []) run.text = labelCaseText(run.text, mode);
    s.text = formatted;
    s.case_mode = mode;
    s.font_size_pt = +$("label-size").value || s.font_size_pt || 8;
    s.font_family = $("label-font").value.trim() || "Arial";
    setLabelWholeStyle(s, $("label-style").value);
  }
  commit();
  render();
};
for (const id of ["label-case", "label-size", "label-font", "label-style"])
  $(id).onchange = safe(() => {
    if (applyLabelControls()) {
      commit();
      render();
    }
  });
$("label-style-all").onclick = safe(() => {
  const targets = project.shapes.filter((s) => s.type === "text");
  if (!targets.length) throw Error("No labels to update.");
  applyLabelControls(targets);
  commit();
  render();
  status(`Updated ${targets.length} label(s).`);
});
$("unbind").onclick = () => {
  for (const s of chosen()) {
    const p = project.panels.find((p) => p.id === s.panel_id);
    if (p) {
      s.x_pt += p.x_pt;
      s.y_pt += p.y_pt;
      delete s.panel_id;
    }
  }
  commit();
  render();
};
function setTool(tool) {
  pan = tool === "pan";
  panOrigin = null;
  canvas.selection = !pan;
  canvas.skipTargetFind = pan;
  canvas.defaultCursor = pan ? "grab" : "default";
  canvas.setCursor(canvas.defaultCursor);
  for (const button of document.querySelectorAll("[data-tool]")) {
    const active = button.dataset.tool === tool;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  }
}
for (const b of document.querySelectorAll("[data-tool]"))
  b.onclick = () => {
    setTool(b.dataset.tool);
    status(
      pan
        ? "Pan tool: drag to scroll. Press V to move panels."
        : "Select tool: drag panels to move them.",
    );
  };
setTool("select");
canvas.upperCanvasEl.tabIndex = 0;
canvas.upperCanvasEl.setAttribute("aria-label", "Figure canvas");
canvas.on("mouse:down", (e) => {
  if (!e.target?.isEditing) canvas.upperCanvasEl.focus({ preventScroll: true });
  if (pan)
    panOrigin = {
      x: e.e.clientX,
      y: e.e.clientY,
      l: $("workspace").scrollLeft,
      t: $("workspace").scrollTop,
    };
});
canvas.on("mouse:move", (e) => {
  if (panOrigin) {
    $("workspace").scrollLeft = panOrigin.l - e.e.clientX + panOrigin.x;
    $("workspace").scrollTop = panOrigin.t - e.e.clientY + panOrigin.y;
  }
});
canvas.on("mouse:up", () => (panOrigin = null));
document.addEventListener("keydown", (e) => {
  if ($("crop-dialog").open) return;
  if (workCount) { e.preventDefault(); return; }
  if (document.activeElement?.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName))
    return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
    e.preventDefault();
    $(e.shiftKey ? "redo" : "undo").click();
  }
  if (e.key.toLowerCase() === "v") {
    setTool("select");
    status("Select tool: drag panels to move them.");
  }
  if (e.key === "Delete" || e.key === "Backspace") {
    if (chosen().length) {
      e.preventDefault();
      $("delete").click();
    }
  }
  if (["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) {
    e.preventDefault();
    const d = (e.shiftKey ? 1 : 0.1) * MM;
    for (const p of chosen()) {
      if (p.locked) continue;
      if (e.key === "ArrowLeft") p.x_pt -= d;
      if (e.key === "ArrowRight") p.x_pt += d;
      if (e.key === "ArrowUp") p.y_pt -= d;
      if (e.key === "ArrowDown") p.y_pt += d;
    }
    commit();
    render();
  }
});
$("export").onclick = safe(async () => {
  if (pending.size) throw Error("Wait for panel previews to finish");
  const failures = Object.values(metadata).filter(m => m.error).map(m => m.error);
  if (failures.length)
    throw Error("AI export blocked because these panels failed:\n" + failures.join("\n"));
  await flushAutosave();
  const exportState = JSON.stringify(project);
  $("export").disabled = true;
  status("Generating native AI · original vector scenes", false, true);
  try {
    const r = await poll(
      await api(`/api/projects/${pid}/export`, "POST", clone(project)),
    );
    if (exportState !== JSON.stringify(project))
      throw Error(
        "Project changed during export. Export again to download the current layout.",
      );
    $("result-body").replaceChildren();
    const image = document.createElement("img");
    image.src = r.preview;
    $("result-body").append(image);
    if (r.warnings?.length) {
      const warning = document.createElement("p");
      warning.textContent = "Warning / 提示: " + r.warnings.join(" · ");
      $("result-body").append(warning);
    }
    for (const [label, url, name] of [
      ["Download AI", r.download, "Figure1.ai"],
      ["Diagnostics", r.report, "Figure1.report.json"],
    ]) {
      const a = document.createElement("a");
      a.textContent = label;
      a.href = url;
      a.download = name;
      $("result-body").append(a);
    }
    $("result").showModal();
    status(r.warnings?.length ? "Native AI ready · warnings included in report" : "Native AI ready");
  } finally {
    $("export").disabled = false;
  }
});
window.composer = {
  get project() {
    return project;
  },
  get pid() {
    return pid;
  },
  canvas,
  addPanel,
  commit,
  render,
  recompute,
  selected: (ids) => {
    selected = ids;
    render();
  },
};
safe(async () => {
  const id = localStorage.getItem("figureclean-project");
  let data;
  if (id)
    try {
      data = await api("/api/projects/" + id);
    } catch {}
  await initialize(data || (await api("/api/projects", "POST")));
})();

for (const button of document.querySelectorAll("[data-text-style]"))
  button.onclick = () => {
    const s = chosen().find((s) => s.type === "text");
    if (!s) return;
    const input = $("label-text"),
      start = input.selectionStart,
      end = input.selectionEnd;
    if (start === end) {
      status("Select characters in the text field first", true);
      return;
    }
    const chars = [];
    for (const r of s.runs || [{ text: s.text }])
      for (const char of r.text) chars.push({ ...r, text: char });
    for (let i = start; i < end; i++) {
      const r = chars[i];
      if (!r) continue;
      if (button.dataset.textStyle === "bold")
        r.weight = r.weight === "bold" ? "normal" : "bold";
      if (button.dataset.textStyle === "italic")
        r.style = r.style === "italic" ? "normal" : "italic";
      if (["sub", "super"].includes(button.dataset.textStyle)) {
        r.font_size_pt = (s.font_size_pt || 8) * 0.7;
        r.baseline_shift_pt =
          (s.font_size_pt || 8) *
          (button.dataset.textStyle === "super" ? 0.35 : -0.2);
      }
    }
    s.runs = chars;
    commit();
    render();
  };

$("logs").onclick = () => {
  const url = URL.createObjectURL(
    new Blob([diagnosticLog.join("\n")], { type: "text/plain" }),
  );
  download(url, "composer.log");
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};

for (const id of [
  "font",
  "font-mode",
  "font-size",
  "font-min",
  "font-max",
  "font-weight",
  "stroke",
  "optimize",
  "apply-color",
  "color",
])
  $(id).addEventListener("change", () => {
    $("mode").value = "scientific";
  });

$("art-margin").onchange = () => {
  const value = Number($("art-margin").value) * MM;
  if (Number.isFinite(value) && value >= 0) {
    project.artboard.margin_pt = value;
    commit();
  }
};


const selectionLock = document.createElement("button");
selectionLock.id = "selection-lock";
selectionLock.type = "button";
selectionLock.style.cssText = "position:fixed;z-index:40;display:none;min-width:100px;height:28px;padding:2px 8px;border:1px solid #006e63;border-radius:5px;background:white;color:#006e63;box-shadow:0 2px 5px #0002";
document.body.append(selectionLock);
function updateSelectionLock() {
  const active = canvas.getActiveObject();
  const panels = chosen();
  if (!active || !panels.length) {
    selectionLock.style.display = "none";
    return;
  }
  const bounds = active.getBoundingRect();
  const point = fabric.util.transformPoint(new fabric.Point(bounds.left + bounds.width, bounds.top), canvas.viewportTransform);
  const rect = canvas.upperCanvasEl.getBoundingClientRect();
  const workspace = $("workspace").getBoundingClientRect();
  const x = rect.left + point.x, y = rect.top + point.y;
  if (x < workspace.left || x > workspace.right || y > workspace.bottom || y < workspace.top - 28) {
    selectionLock.style.display = "none";
    return;
  }
  const locked = panels.every(p => p.locked);
  const mixed = panels.some(p => p.locked) && !locked;
  selectionLock.textContent = locked ? "🔒 Locked" : mixed ? "🔒 Mixed" : "🔓 Unlocked";
  selectionLock.setAttribute("aria-label", locked ? "Unlock selected objects" : "Lock selected objects");
  selectionLock.setAttribute("aria-pressed", String(locked));
  selectionLock.title = locked ? "Click to unlock movement and resizing" : "Click to lock movement and resizing";
  selectionLock.style.display = "block";
  selectionLock.style.left = `${Math.max(workspace.left, Math.min(x - 105, workspace.right - 110))}px`;
  selectionLock.style.top = `${Math.max(workspace.top, y - 30)}px`;
  $("lock").textContent = locked ? "🔒 Locked · Unlock" : "🔓 Unlocked · Lock";
}
selectionLock.addEventListener("pointerdown", e => e.preventDefault());
selectionLock.onclick = () => {
  const panels = chosen();
  const locked = !panels.every(p => p.locked);
  for (const p of panels) p.locked = locked;
  commit();
  render();
  canvas.upperCanvasEl.focus({ preventScroll: true });
  status(locked ? "Locked: movement, resizing and rotation disabled. Delete still removes the selection." : "Unlocked: drag to move or resize.");
};
canvas.on("after:render", updateSelectionLock);
$("workspace").addEventListener("scroll", updateSelectionLock);
window.addEventListener("resize", updateSelectionLock);


// Internal annotation handles edit only source text and its explicit leader.
function annotationSelection() {
  const p = chosen().find(p => p.source_id);
  const id = $("annotation-id").value;
  const r = metadata[p?.id]?.annotation_layout?.graph?.find(r => r.id === id);
  if (!p || !r) throw Error("Select a prepared panel and an annotation first");
  p.layout_config.annotations ||= { mode: "smart" };
  return { p, r, config: p.layout_config.annotations };
}
$("annotation-lock").onclick = safe(async () => {
  const {p,r,config} = annotationSelection();
  const locks = new Set(config.locked || []);
  locks.has(r.id) ? locks.delete(r.id) : locks.add(r.id);
  config.locked = [...locks]; commit(); await render();
});
$("annotation-bind").onclick = safe(async () => {
  const {p,r,config} = annotationSelection();
  if (!$("annotation-target-x").value || !$("annotation-target-y").value) throw Error("Enter both source target coordinates");
  config.targets ||= {};
  config.targets[r.id] = [+$("annotation-target-x").value, +$("annotation-target-y").value];
  commit(); await recompute(p.id);
});
$("annotation-reoptimize").onclick = safe(async () => {
  const {p,r,config} = annotationSelection();
  if (config.positions) delete config.positions[r.id];
  config.mode = "smart"; commit(); await recompute(p.id);
});
$("annotation-handles").onchange = safe(render);
function addAnnotationHandles(panels) {
  if (!$("annotation-handles").checked) return;
  for (const p of panels) {
    if (!selected.includes(p.id) || p.locked) continue;
    const meta = metadata[p.id]; if (!meta?.annotation_layout) continue;
    const full = fullPanel(p), ratio = full.width / meta.final_size_pt[0];
    const angle = p.rotation_deg * Math.PI / 180;
    const world = (x,y) => {
      const u = x*ratio - full.dx, v = y*ratio - full.dy;
      return [p.x_pt + u*Math.cos(angle)-v*Math.sin(angle), p.y_pt + u*Math.sin(angle)+v*Math.cos(angle)];
    };
    for (const r of meta.annotation_layout.graph) {
      if (!r.target || p.layout_config?.annotations?.locked?.includes(r.id)) continue;
      const text = meta.texts.find(t => t.id === r.id); if (!text) continue;
      const b = text.bbox_pt;
      if (p.crop && (b[2]*ratio < full.dx || b[3]*ratio < full.dy ||
          b[0]*ratio > full.dx+p.width_pt || b[1]*ratio > full.dy+p.height_pt)) continue;
      const center = world((b[0]+b[2])/2,(b[1]+b[3])/2), target = world(...r.target);
      const line = new fabric.Line([...target,...center], {stroke:"#008477",strokeWidth:.5,selectable:false,evented:false});
      const handle = new fabric.Rect({left:center[0],top:center[1],originX:"center",originY:"center",width:(b[2]-b[0])*ratio,height:(b[3]-b[1])*ratio,angle:p.rotation_deg,fill:"rgba(0,132,119,0.08)",stroke:"#008477",strokeWidth:.4,hasControls:false});
      handle.panelId = p.id; handle.annotationId = r.id; handle.annotationStart = center; handle.annotationLine = line;
      canvas.add(line);canvas.add(handle);
    }
  }
}
canvas.on("object:moving", e => {
  const o=e.target;
  if (o.annotationId) { o.annotationLine.set({x2:o.left,y2:o.top}); canvas.requestRenderAll(); }
});
async function saveAnnotationDrag(o) {
  const p = item(o.panelId), meta = metadata[p.id];
  const r = meta.annotation_layout.graph.find(r => r.id === o.annotationId);
  const text = meta.texts.find(t => t.id === o.annotationId);
  const angle = -p.rotation_deg*Math.PI/180, ratio = fullPanel(p).width/meta.final_size_pt[0];
  const dx=o.left-o.annotationStart[0],dy=o.top-o.annotationStart[1];
  const local=[(dx*Math.cos(angle)-dy*Math.sin(angle))/ratio,(dx*Math.sin(angle)+dy*Math.cos(angle))/ratio];
  p.layout_config.annotations.positions ||= {};
  p.layout_config.annotations.positions[r.id]=local.map((v,i)=>(text.expected_origins_pt[0][i]+v-r.data_offset[i])/r.data_scale);
  commit(); await recompute(p.id);
}


function updateSemanticInspector(p) {
  const meta = metadata[p.id] || {};
  const report = meta.layout_v2;
  const residual = (report?.residual_conflicts?.length || 0) + (report?.residual_overflow?.length || 0);
  $("semantic-status").textContent = report
    ? `${meta.layout_status || report.layout_status || "UNCHANGED"} · ${meta.quality_status || "UNVERIFIED"}` +
      (residual ? ` · ${residual} residual conflict(s)` : "")
    : "Apply V2 to inspect structure.";
  const selectedId = $("semantic-id").value;
  $("semantic-id").replaceChildren(new Option("Select object", ""));
  $("semantic-parent").replaceChildren(new Option("Unknown / 未确定", "unknown"));
  for (const node of Object.values(report?.semantic_graph?.nodes || {})) {
    if (node.source_ids?.length) $("semantic-id").add(new Option(`${node.locked ? "🔒 " : ""}${node.id} · ${node.role}`, node.id));
    if (["Plot", "InsetPlot"].includes(node.role)) $("semantic-parent").add(new Option(node.id, node.id));
  }
  $("semantic-id").value = selectedId;
}
function semanticSelection() {
  const p = chosen().find(p => p.source_id);
  const node = metadata[p?.id]?.layout_v2?.semantic_graph?.nodes?.[$("semantic-id").value];
  if (!p || !node) throw Error("Select a prepared V2 object first");
  if (p.locked) throw Error("Unlock the PDF panel first");
  return {p, node};
}
$("semantic-id").onchange = safe(async () => {
  const {node} = semanticSelection();
  $("semantic-parent").value = node.parent || "unknown";
  $("semantic-evidence").textContent = `${node.role} · confidence ${node.confidence} · ${node.evidence.join("; ")}`;
  await render();
});
$("semantic-lock").onclick = safe(async () => {
  const {p, node} = semanticSelection();
  p.layout_config.v2 ||= {}; p.layout_config.v2.overrides ||= {};
  p.layout_config.v2.overrides[node.id] = {...p.layout_config.v2.overrides[node.id], locked: !node.locked};
  commit(); await recompute(p.id);
});
$("semantic-assign").onclick = safe(async () => {
  const {p, node} = semanticSelection();
  p.layout_config.v2 ||= {}; p.layout_config.v2.overrides ||= {};
  p.layout_config.v2.overrides[node.id] = {...p.layout_config.v2.overrides[node.id], parent: $("semantic-parent").value};
  commit(); await recompute(p.id);
});
$("semantic-bounds").onchange = safe(render);
function addSemanticBounds(panels) {
  if (!$("semantic-bounds").checked) return;
  for (const p of panels) {
    if (!selected.includes(p.id)) continue;
    const meta = metadata[p.id], nodes = meta?.layout_v2?.semantic_graph?.nodes;
    if (!nodes) continue;
    const full = fullPanel(p), ratio = full.width / meta.final_size_pt[0], a = p.rotation_deg * Math.PI / 180;
    for (const n of Object.values(nodes)) {
      if (!n.source_ids?.length || n.bounds?.length !== 4) continue;
      const [x,y,x1,y1] = n.bounds.map((v,i) => v - (i%2 ? full.dy : full.dx)/ratio);
      canvas.add(new fabric.Rect({left:p.x_pt+ratio*(x*Math.cos(a)-y*Math.sin(a)),top:p.y_pt+ratio*(x*Math.sin(a)+y*Math.cos(a)),width:(x1-x)*ratio,height:(y1-y)*ratio,angle:p.rotation_deg,fill:"transparent",stroke:n.parent==="unknown"?"#bc7135":"#008477",strokeWidth:n.id===$("semantic-id").value?1:.3,selectable:false,evented:false}));
    }
  }
}
