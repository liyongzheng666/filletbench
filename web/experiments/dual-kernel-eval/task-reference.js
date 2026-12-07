"use strict";

// Use the same browser-only reference library as the calibrated case viewer.
(() => {
  const data = window.FilletBenchTaskFigures;
  const mapsKey = "filletbench-reference-maps";
  let databasePromise;
  let cachedPdf;

  function store(mode, key, value) {
    databasePromise ||= new Promise((resolve, reject) => {
      const request = indexedDB.open("filletbench-local-references", 1);
      request.onupgradeneeded = () => request.result.createObjectStore("assets");
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    return databasePromise.then(db => new Promise((resolve, reject) => {
      const tx = db.transaction("assets", mode === "get" ? "readonly" : "readwrite");
      const assets = tx.objectStore("assets");
      const request = mode === "get" ? assets.get(key) : assets.put(value, key);
      tx.oncomplete = () => resolve(request.result);
      tx.onabort = () => reject(tx.error || request.error);
    }));
  }

  function mappings() {
    try { return JSON.parse(localStorage.getItem(mapsKey)) || {}; }
    catch { return {}; }
  }

  function element(parent, tag, text) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    parent.append(node);
    return node;
  }

  function preview(card, diagram) {
    if (!diagram) return;
    const canvas = document.createElement("canvas");
    canvas.width = 800;
    canvas.height = 520;
    const ctx = canvas.getContext("2d");
    ctx.scale(2, 2);
    const line = points => {
      ctx.beginPath();
      ctx.moveTo(points[0], points[1]);
      for (let i = 2; i < points.length; i += 2) ctx.lineTo(points[i], points[i + 1]);
    };
    ctx.fillStyle = "#f5f8fc";
    ctx.fillRect(0, 0, 400, 260);
    const colors = ["#b0cdec", "#94b6dc", "#c1d8f2", "#9fc1e7"];
    for (const [face, ...triangle] of diagram.faces) {
      line(triangle);
      ctx.closePath();
      ctx.fillStyle = colors[face];
      ctx.fill();
    }
    ctx.strokeStyle = "#4a6581";
    ctx.lineWidth = .85;
    for (const edge of diagram.edges) {
      line(edge);
      ctx.stroke();
    }
    ctx.strokeStyle = "#bd3048";
    ctx.lineWidth = 2.8;
    for (const target of diagram.targets) {
      line(target);
      ctx.stroke();
    }
    const figure = element(card, "figure");
    figure.className = "task-figure";
    const img = element(figure, "img");
    img.alt = "根据校准 CAD 生成的任务示意";
    img.src = canvas.toDataURL();
    element(figure, "figcaption", diagram.targets.length ? "CAD 任务示意 · 红线标记目标或限位" : "CAD 任务示意");
    return figure;
  }

  async function localPdf(record) {
    if (cachedPdf?.hash === record.hash) return cachedPdf.document;
    const module = await import("../../vendor/pdfjs/pdf.min.mjs");
    module.GlobalWorkerOptions.workerSrc = new URL("../../vendor/pdfjs/pdf.worker.min.mjs", location.href).href;
    const pending = module.getDocument({
      data: new Uint8Array(await record.blob.arrayBuffer()),
      standardFontDataUrl: new URL("../../vendor/pdfjs/standard_fonts/", location.href).href,
      isEvalSupported: false,
    }).promise;
    const previous = cachedPdf;
    cachedPdf = {hash: record.hash, document: pending};
    previous?.document.then(pdf => pdf.destroy()).catch(() => {});
    try { return await pending; }
    catch (error) {
      if (cachedPdf?.document === pending) cachedPdf = null;
      throw error;
    }
  }

  async function pdfImage(record, pageNumber, crop) {
    const pdf = await localPdf(record);
    if (!Number.isInteger(pageNumber) || pageNumber < 1 || pageNumber > pdf.numPages)
      throw new Error("参考页码超出文件范围");
    const page = await pdf.getPage(pageNumber);
    const viewport = page.getViewport({scale: Math.min(2, 1500 / page.getViewport({scale: 1}).width)});
    const canvas = document.createElement("canvas");
    canvas.width = Math.ceil(viewport.width);
    canvas.height = Math.ceil(viewport.height);
    await page.render({canvasContext: canvas.getContext("2d"), viewport}).promise;
    if (Array.isArray(crop) && crop.length === 4 &&
        crop.every(x => Number.isFinite(x) && x >= 0 && x <= 1) && crop[2] > crop[0] && crop[3] > crop[1]) {
      const [x0,y0,x1,y1] = crop;
      const reduced = document.createElement("canvas");
      reduced.width = Math.max(1, Math.round((x1-x0)*canvas.width));
      reduced.height = Math.max(1, Math.round((y1-y0)*canvas.height));
      reduced.getContext("2d").drawImage(canvas,x0*canvas.width,y0*canvas.height,
        reduced.width,reduced.height,0,0,reduced.width,reduced.height);
      return reduced.toDataURL();
    }
    return canvas.toDataURL();
  }

  function mount(card, number, variant) {
    if (!data) return;
    const diagram = preview(card, data.figures[number + "/" + variant]);
    const reference = data.references[number];
    if (!reference) return;
    const region = element(card, "div");
    region.className = "task-reference";
    const media = element(region, "div");
    const caption = element(region, "p");
    caption.className = "muted";
    caption.setAttribute("role", "status");
    const picker = element(region, "input");
    picker.type = "file";
    picker.accept = "application/pdf,image/png,image/jpeg,image/webp,image/gif";
    picker.hidden = true;
    const choose = element(region, "button", "载入本地参考图 / PDF");
    choose.type = "button";
    choose.onclick = () => picker.click();

    let renderVersion = 0;
    async function draw() {
      const version = ++renderVersion;
      const current = () => region.isConnected && version === renderVersion;
      const [image,pdf] = await Promise.all([store("get","image:"+reference.id),store("get","pdf")]);
      if (!current()) return;
      const mapping = mappings()[reference.id];
      media.replaceChildren();
      if (diagram) diagram.hidden = false;
      if (image?.blob && (mapping?.source === "image" || !pdf?.blob)) {
        const pic = element(media,"img");
        pic.alt = "当前案例的本地参考图";
        const url = URL.createObjectURL(image.blob);
        const release = () => URL.revokeObjectURL(url);
        pic.onload = release;
        pic.onerror = () => {
          release();
          pic.remove();
          if (current()) {
            caption.textContent = "本地图片无法显示";
            if (diagram) diagram.hidden = false;
          }
        };
        pic.src = url;
        if (diagram) diagram.hidden = true;
        caption.textContent = "原始参考 · 本地图片";
        return;
      }
      if (!pdf?.blob) {
        caption.textContent = "原始参考可在浏览器中载入";
        return;
      }
      const mapped = mapping?.source === "pdf" && mapping.pdfHash === pdf.hash;
      if (!mapped && reference.hash !== pdf.hash) {
        caption.textContent = "PDF 与此案例的校准版本不同。请在下方校准参考页设置页码。";
        return;
      }
      caption.textContent = "正在读取本地 PDF…";
      const page = mapped ? mapping.page : reference.page;
      const src = await pdfImage(pdf,page,mapped ? mapping.crop : reference.crop);
      if (!current()) return;
      const pic = element(media,"img");
      pic.alt = "当前案例的本地 PDF 参考图";
      pic.src = src;
      if (diagram) diagram.hidden = true;
      caption.textContent = "原始参考 · 本地 PDF 第 " + page + " 页";
    }
    function problem(error) {
      if (region.isConnected) caption.textContent = "无法读取本地参考：" + (error?.message || "浏览器存储不可用");
    }
    picker.onchange = async () => {
      const file = picker.files[0];
      if (!file) return;
      choose.disabled = true;
      try {
        const map = mappings();
        if (file.type === "application/pdf" || /\.pdf$/i.test(file.name)) {
          const bytes = await file.arrayBuffer();
          const digest = await crypto.subtle.digest("SHA-256",bytes);
          const hash = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2,"0")).join("");
          await store("put","pdf",{blob:file,name:file.name,hash});
          if (map[reference.id]?.pdfHash !== hash) map[reference.id] = {source:"pdf"};
          else map[reference.id].source = "pdf";
        } else if (file.type.startsWith("image/")) {
          await store("put","image:"+reference.id,{blob:file,name:file.name});
          map[reference.id] = {...map[reference.id],source:"image"};
        } else {
          throw new Error("请选择 PDF 或图片文件");
        }
        localStorage.setItem(mapsKey,JSON.stringify(map));
        await draw();
      } catch (error) { problem(error); }
      finally {
        choose.disabled = false;
        picker.value = "";
      }
    };
    draw().catch(problem);
  }

  window.FilletBenchTaskReference = {mount};
})();
