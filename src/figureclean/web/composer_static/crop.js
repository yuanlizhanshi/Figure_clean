// Crop in normalized, unrotated panel space. The image is always the full scene.
(() => {
  const dialog = $("crop-dialog"), view = $("crop-view");
  const fields = ["left", "top", "right", "bottom"].map(key => $("crop-" + key));
  const whole = [0, 0, 1, 1];
  let drafts = [], index = 0, drag = null;
  const clamp = (n, low, high) => Math.max(low, Math.min(high, n));
  const valid = ([l,t,r,b]) => l >= 0 && t >= 0 && r <= 1 && b <= 1 && r-l >= 1e-6 && b-t >= 1e-6;

  function detect(image) {
    // Composite transparency onto paper. Keep even isolated marks (dots, thin
    // ticks, superscripts). Do not discard small connected components.
    const surface = document.createElement("canvas");
    const scale = Math.min(1, 2400 / Math.max(image.naturalWidth, image.naturalHeight));
    const w = surface.width = Math.max(1, Math.round(image.naturalWidth * scale));
    const h = surface.height = Math.max(1, Math.round(image.naturalHeight * scale));
    const ctx = surface.getContext("2d");
    ctx.fillStyle = "white";
    ctx.fillRect(0, 0, w, h);
    ctx.drawImage(image, 0, 0, w, h);
    const data = ctx.getImageData(0, 0, w, h).data;
    let l = w, t = h, r = 0, b = 0;
    for (let y = 0, i = 0; y < h; y++) {
      for (let x = 0; x < w; x++, i += 4) {
        if (data[i] >= 252 && data[i+1] >= 252 && data[i+2] >= 252) continue;
        l = Math.min(l, x); t = Math.min(t, y);
        r = Math.max(r, x+1); b = Math.max(b, y+1);
      }
    }
    return r ? [l/w, t/h, r/w, b/h] : null;
  }

  function setWindow(panel, edges) {
    const full = fullPanel(panel);
    const [l,t,r,b] = edges;
    const dx = l*full.width - full.dx, dy = t*full.height - full.dy;
    const a = panel.rotation_deg * Math.PI / 180;
    panel.x_pt += dx*Math.cos(a) - dy*Math.sin(a);
    panel.y_pt += dx*Math.sin(a) + dy*Math.cos(a);
    panel.width_pt = full.width * (r-l);
    panel.height_pt = full.height * (b-t);
    if (edges.every((v,i) => v === whole[i])) delete panel.crop;
    else panel.crop = [...edges];
  }

  function auto(draft) {
    const pad = $("crop-pad").valueAsNumber * MM;
    if (!(pad >= 0)) return;
    if (!draft.ink) {
      draft.notice = "未检测到可见内容，保持原裁切。";
      return;
    }
    const [l,t,r,b] = draft.ink;
    const x = pad / draft.width, y = pad / draft.height;
    draft.edges = [Math.max(0,l-x), Math.max(0,t-y), Math.min(1,r+x), Math.min(1,b+y)];
    draft.notice = "请检查浅色线条、图例和坐标轴。";
    draft.automatic = true;
  }

  function draw() {
    const d = drafts[index], stage = $("crop-stage");
    const factor = Math.min((stage.clientWidth-24)/d.width, (stage.clientHeight-24)/d.height);
    const w = Math.max(1, Math.floor(d.width*factor)), h = Math.max(1, Math.floor(d.height*factor));
    const ratio = window.devicePixelRatio || 1;
    view.style.width = w + "px"; view.style.height = h + "px";
    view.width = Math.round(w*ratio); view.height = Math.round(h*ratio);
    const ctx = view.getContext("2d");
    ctx.scale(view.width/w, view.height/h);
    ctx.drawImage(d.image, 0, 0, w, h);
    const [l,t,r,b] = d.edges;
    ctx.fillStyle = "rgba(15,39,37,.42)";
    ctx.beginPath(); ctx.rect(0,0,w,h); ctx.rect(l*w,t*h,(r-l)*w,(b-t)*h); ctx.fill("evenodd");
    ctx.strokeStyle = "#008575"; ctx.lineWidth = 2;
    ctx.strokeRect(l*w,t*h,(r-l)*w,(b-t)*h);
    ctx.fillStyle = "white";
    for (const x of [l,(l+r)/2,r]) for (const y of [t,(t+b)/2,b]) {
      if (x !== l && x !== r && y !== t && y !== b) continue;
      ctx.fillRect(x*w-4,y*h-4,8,8); ctx.strokeRect(x*w-4,y*h-4,8,8);
    }
    const margins = [l*d.width,t*d.height,(1-r)*d.width,(1-b)*d.height];
    fields.forEach((f,i) => f.value = +(margins[i]/MM).toFixed(3));
    $("crop-name").textContent = d.panel.name + "  ·  " + (index+1) + " / " + drafts.length;
    $("crop-prev").disabled = index === 0;
    $("crop-next").disabled = index === drafts.length-1;
    $("crop-apply").disabled = !($("crop-pad").valueAsNumber >= 0);
    $("crop-summary").textContent =
      `可见尺寸  ${((r-l)*d.width/MM).toFixed(2)} × ${((b-t)*d.height/MM).toFixed(2)} mm　${d.notice}`;
  }

  function manual(edges) {
    Object.assign(drafts[index], {edges, automatic:false, notice:""});
    draw();
  }
  fields.forEach((field,i) => field.onchange = () => {
    const d = drafts[index], edges = [...d.edges];
    const n = field.valueAsNumber * MM / (i%2 ? d.height : d.width);
    edges[i] = i < 2 ? n : 1-n;
    if (valid(edges)) manual(edges);
    else {
      draw();
      $("crop-summary").textContent = "裁切超出范围，已保留上一个有效框。";
    }
  });
  $("crop-pad").oninput = () => {
    if (!($("crop-pad").valueAsNumber >= 0)) {
      $("crop-apply").disabled = true;
      $("crop-summary").textContent = "请输入大于或等于零的留白距离。";
      return;
    }
    drafts.filter(d => d.automatic).forEach(auto);
    draw();
  };
  $("crop-detect").onclick = () => { auto(drafts[index]); draw(); };
  $("crop-prev").onclick = () => { index--; draw(); };
  $("crop-next").onclick = () => { index++; draw(); };
  $("crop-full").onclick = () => manual([...whole]);
  $("crop-cancel").onclick = () => dialog.close();
  dialog.onclose = () => { drafts = []; drag = null; };
  window.addEventListener("resize", () => { if (dialog.open) draw(); });

  function pointer(e) {
    const rect = view.getBoundingClientRect();
    return [clamp((e.clientX-rect.left)/rect.width,0,1), clamp((e.clientY-rect.top)/rect.height,0,1)];
  }
  function hit(x,y) {
    const [l,t,r,b] = drafts[index].edges;
    const dx = 9/view.clientWidth, dy = 9/view.clientHeight;
    if (x<l-dx || x>r+dx || y<t-dy || y>b+dy) return "draw";
    const side = Math.abs(x-l)<dx ? "w" : Math.abs(x-r)<dx ? "e" : "";
    const row = Math.abs(y-t)<dy ? "n" : Math.abs(y-b)<dy ? "s" : "";
    return row + side || (l === 0 && t === 0 && r === 1 && b === 1 ? "draw" : "move");
  }
  view.onpointerdown = e => {
    if (e.button !== 0) return;
    const [x,y] = pointer(e);
    drag = {x,y, mode:e.shiftKey ? "draw" : hit(x,y), edges:drafts[index].edges};
    view.setPointerCapture(e.pointerId);
  };
  view.onpointermove = e => {
    const [x,y] = pointer(e);
    if (!drag) {
      const m = e.shiftKey ? "draw" : hit(x,y);
      view.style.cursor = m === "draw" ? "crosshair" : m === "move" ? m : m+"-resize";
      return;
    }
    let [l,t,r,b] = drag.edges;
    const m = drag.mode;
    if (m === "draw") {
      l = Math.min(x,drag.x); r = Math.max(x,drag.x);
      t = Math.min(y,drag.y); b = Math.max(y,drag.y);
    } else if (m === "move") {
      const dx = clamp(x-drag.x,-l,1-r), dy = clamp(y-drag.y,-t,1-b);
      l+=dx; r+=dx; t+=dy; b+=dy;
    } else {
      if (m.includes("w")) l=x;
      if (m.includes("e")) r=x;
      if (m.includes("n")) t=y;
      if (m.includes("s")) b=y;
    }
    if (valid([l,t,r,b]) && (r-l)*view.clientWidth >= 4 && (b-t)*view.clientHeight >= 4)
      manual([l,t,r,b]);
  };
  view.onlostpointercapture = () => { drag = null; };

  function selection() {
    const panels = chosen().filter(p => p.source_id && !p.locked && p.visible);
    if (!panels.length) throw Error("请选择可见且未锁定的 PDF 面板。");
    return panels;
  }
  async function open(automatic) {
    index = 0;
    const cache = new Map();
    drafts = [];
    for (const panel of selection()) {
      const image = await panelImage(panel);
      if (!cache.has(image)) cache.set(image, detect(image));
      const draft = {panel, image, ink:cache.get(image), ...fullPanel(panel),
        edges:[...(panel.crop || whole)], notice:""};
      if (automatic) auto(draft);
      drafts.push(draft);
    }
    $("crop-apply").textContent = drafts.length === 1 ? "应用裁切" : `应用到 ${drafts.length} 个面板`;
    dialog.showModal();
    draw();
  }
  $("crop-auto").onclick = safe(() => open(true));
  $("crop-edit").onclick = safe(() => open(false));
  $("crop-reset").onclick = safe(async () => {
    for (const p of selection()) if (p.crop) setWindow(p,whole);
    commit(); await render(); status("已恢复完整面板。");
  });
  $("crop-apply").onclick = safe(async () => {
    for (const d of drafts) {
      if (d.edges.some((v,i) => v !== (d.panel.crop || whole)[i])) setWindow(d.panel,d.edges);
    }
    dialog.close();
    commit(); await render();
    status("裁切已应用 · 可随时恢复原图。");
  });
})();
