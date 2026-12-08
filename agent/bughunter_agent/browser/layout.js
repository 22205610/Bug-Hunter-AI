// Deterministic layout checks (FR-22, ADR 0012): broken images, text drawn over other text,
// text that is cut off, and text too faint to read. Returns at most `limit` issues; each has
// a stable `selector` (tag, id, first class) so the same defect on many pages is one bug.
(limit) => {
  const issues = [];
  const MIN_CONTRAST = 1.3; // almost invisible; WCAG's minimum for normal text is 4.5

  const describe = (el) => {
    const parts = [];
    for (let node = el; node && node.nodeType === 1 && parts.length < 3; node = node.parentElement) {
      let part = node.tagName.toLowerCase();
      if (node.id) {
        parts.unshift(`${part}#${node.id}`);
        break;
      }
      const cls = [...node.classList].find((c) => !c.startsWith("bh-"));
      if (cls) part += `.${cls}`;
      parts.unshift(part);
    }
    return parts.join(" > ");
  };
  const visible = (el) => {
    const style = getComputedStyle(el);
    const box = el.getBoundingClientRect();
    return (
      style.visibility !== "hidden" &&
      style.display !== "none" &&
      Number(style.opacity) > 0.05 &&
      box.width > 2 && // 1x1 px is the "visually hidden" pattern for screen-reader text
      box.height > 2
    );
  };
  const text = (el) => (el.innerText || el.textContent || "").replace(/\s+/g, " ").trim().slice(0, 80);

  // 1. Broken images: loaded, but nothing to draw.
  for (const img of document.images) {
    if (img.complete && img.naturalWidth === 0 && visible(img)) {
      issues.push({
        kind: "broken-image",
        selector: describe(img),
        text: img.alt || "",
        detail: { src: img.currentSrc || img.getAttribute("src") || "" },
      });
    }
  }

  // The part of the page an element can show: its box cut by every ancestor that hides or
  // scrolls its overflow. Text outside it (a truncated label, the hidden columns of a scrolled
  // table) is not on screen, so it cannot overlap anything.
  const clips = new Map();
  const clipOf = (el) => {
    if (clips.has(el)) return clips.get(el);
    let area = { left: -Infinity, top: -Infinity, right: Infinity, bottom: Infinity };
    const parent = el.parentElement;
    if (parent) {
      area = { ...clipOf(parent) };
      const style = getComputedStyle(parent);
      if (style.overflowX !== "visible" || style.overflowY !== "visible") {
        const box = parent.getBoundingClientRect();
        if (style.overflowX !== "visible") {
          area.left = Math.max(area.left, box.left);
          area.right = Math.min(area.right, box.right);
        }
        if (style.overflowY !== "visible") {
          area.top = Math.max(area.top, box.top);
          area.bottom = Math.min(area.bottom, box.bottom);
        }
      }
    }
    clips.set(el, area);
    return area;
  };
  const shown = (rect, area) => {
    const left = Math.max(rect.left, area.left);
    const top = Math.max(rect.top, area.top);
    const right = Math.min(rect.right, area.right);
    const bottom = Math.min(rect.bottom, area.bottom);
    return { left, top, right, bottom, width: right - left, height: bottom - top };
  };

  // Elements that directly own visible text, with the on-screen boxes of their text lines.
  const owners = new Map();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const el = node.parentElement;
    if (!el || node.textContent.trim().length < 2 || ["SCRIPT", "STYLE", "NOSCRIPT"].includes(el.tagName)) continue;
    if (!visible(el)) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    const area = clipOf(el);
    const rects = [...range.getClientRects()]
      .map((r) => shown(r, area))
      .filter((r) => r.width > 2 && r.height > 2);
    if (!rects.length) continue;
    if (!owners.has(el)) owners.set(el, []);
    owners.get(el).push(...rects);
  }
  const elements = [...owners.keys()].slice(0, 400);

  // 2. Text over other text: glyph boxes of two unrelated elements overlap substantially.
  const seen = new Set();
  for (let i = 0; i < elements.length; i++) {
    for (let j = i + 1; j < elements.length; j++) {
      const a = elements[i];
      const b = elements[j];
      if (a.contains(b) || b.contains(a)) continue;
      let overlap = 0;
      for (const ra of owners.get(a)) {
        for (const rb of owners.get(b)) {
          const w = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
          const h = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
          if (w > 0 && h > 0) {
            const smaller = Math.min(ra.width * ra.height, rb.width * rb.height);
            overlap = Math.max(overlap, (w * h) / smaller);
          }
        }
      }
      const key = `${describe(a)}|${describe(b)}`;
      if (overlap > 0.25 && !seen.has(key)) {
        seen.add(key);
        issues.push({
          kind: "overlap",
          selector: key,
          text: `'${text(a)}' and '${text(b)}'`,
          detail: { overlap: Math.round(overlap * 100) / 100 },
        });
      }
    }
  }

  // 3. Text cut off: it is wider than its box and the overflow is hidden or ellipsised.
  for (const el of elements) {
    const style = getComputedStyle(el);
    const hides = ["hidden", "clip"].includes(style.overflowX) || style.textOverflow === "ellipsis";
    if (hides && el.scrollWidth > el.clientWidth + 2 && el.clientWidth > 0) {
      issues.push({
        kind: "clipped",
        selector: describe(el),
        text: text(el),
        detail: { needed_px: el.scrollWidth, shown_px: el.clientWidth },
      });
    }
  }

  // 4. Text that cannot be read: its colour is (almost) the background colour.
  // Colours are converted by drawing them, so every CSS format (rgb, oklch, lab, color())
  // becomes sRGB; reading the numbers out of the text only works for rgb().
  const paint = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  const rgba = (value) => {
    paint.clearRect(0, 0, 1, 1);
    paint.fillStyle = "rgba(0, 0, 0, 0)";
    paint.fillStyle = value;
    paint.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = paint.getImageData(0, 0, 1, 1).data;
    return [r, g, b, a / 255];
  };
  const luminance = ([r, g, b]) => {
    const lin = (c) => ((c /= 255) <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  };
  // The colour of the first layer under the text with a solid colour: what is painted below
  // the text's centre (ancestors and positioned panels alike), or its ancestors when it is off
  // screen. null when a picture or gradient is under it: what is behind the text is unknown.
  const fill = (node) => {
    const style = getComputedStyle(node);
    if (style.backgroundImage !== "none") return null;
    const c = rgba(style.backgroundColor);
    return c[3] > 0.5 ? c : undefined;
  };
  const background = (el) => {
    const box = el.getBoundingClientRect();
    const x = box.left + box.width / 2;
    const y = box.top + box.height / 2;
    const onScreen = x >= 0 && y >= 0 && x < innerWidth && y < innerHeight;
    const stack = onScreen ? document.elementsFromPoint(x, y) : [];
    const at = stack.indexOf(el);
    const layers = [];
    if (at >= 0) layers.push(...stack.slice(at));
    else for (let node = el; node; node = node.parentElement) layers.push(node);
    for (const node of layers) {
      const c = fill(node);
      if (c !== undefined) return c;
    }
    return [255, 255, 255, 1];
  };
  for (const el of elements) {
    const fg = rgba(getComputedStyle(el).color);
    const bg = background(el);
    if (!bg || fg[3] < 0.1) continue;
    const [hi, lo] = [luminance(fg), luminance(bg)].sort((x, y) => y - x);
    const contrast = (hi + 0.05) / (lo + 0.05);
    if (contrast < MIN_CONTRAST) {
      issues.push({
        kind: "invisible-text",
        selector: describe(el),
        text: text(el),
        detail: { contrast: Math.round(contrast * 100) / 100 },
      });
    }
  }

  return issues.slice(0, limit);
};
