// Collect visible, interactive elements in reading order (agent-design §4).
// Returns raw descriptors; Python computes the stable IDs and calls window.__bhAssignIds(ids).
(maxElements) => {
  const SELECTOR = [
    "a[href]", "button", "input", "select", "textarea",
    "[role=button]", "[role=link]", "[role=tab]", "[role=menuitem]", "[role=checkbox]",
    "[onclick]", "[contenteditable=''], [contenteditable=true]",
  ].join(",");
  const PAYMENT = /card.?number|cc-?(number|csc|exp)|cvv|cvc|iban|expir/i;
  const clean = (s, n) => (s || "").replace(/\s+/g, " ").trim().slice(0, n);

  const visible = (el) => {
    if (el.type === "hidden") return false;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const st = getComputedStyle(el);
    return st.visibility !== "hidden" && st.display !== "none" && Number(st.opacity) !== 0;
  };

  const roleOf = (el) => {
    const explicit = el.getAttribute("role");
    if (explicit) return explicit;
    const tag = el.tagName.toLowerCase();
    if (tag === "a") return "link";
    if (tag === "button") return "button";
    if (tag === "select") return "combobox";
    if (tag === "textarea" || el.isContentEditable) return "textbox";
    if (tag === "input") {
      const t = (el.type || "text").toLowerCase();
      if (["submit", "button", "reset", "image"].includes(t)) return "button";
      if (t === "checkbox" || t === "radio") return t;
      if (t === "number") return "spinbutton";
      if (t === "search") return "searchbox";
      return "textbox";
    }
    return "button";
  };

  const labelOf = (el) => {
    const aria = el.getAttribute("aria-label");
    if (aria) return aria;
    const by = el.getAttribute("aria-labelledby");
    if (by) {
      const text = by.split(/\s+/).map((id) => document.getElementById(id)?.innerText || "").join(" ");
      if (text.trim()) return text;
    }
    if (el.id) {
      const label = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (label && label.innerText.trim()) return label.innerText;
    }
    const wrapping = el.closest("label");
    if (wrapping && wrapping.innerText.trim()) return wrapping.innerText;
    const tag = el.tagName.toLowerCase();
    if (tag === "input" && ["submit", "button", "reset"].includes(el.type)) return el.value;
    if (el.placeholder) return el.placeholder;
    const text = el.innerText;
    if (text && text.trim()) return text;
    const img = el.querySelector("img[alt]");
    if (img) return img.alt;
    return el.title || el.name || "";
  };

  const all = [...document.querySelectorAll(SELECTOR)].filter(visible);
  const vh = window.innerHeight;
  const ranked = all.map((el, order) => {
    const r = el.getBoundingClientRect();
    return { el, order, top: r.top + window.scrollY, inView: r.bottom > 0 && r.top < vh };
  });
  let chosen = ranked;
  if (ranked.length > maxElements) {
    chosen = [...ranked.filter((x) => x.inView), ...ranked.filter((x) => !x.inView)].slice(0, maxElements);
  }
  chosen.sort((a, b) => a.order - b.order);

  const forms = [...document.forms];
  const formInfo = forms.map((form, i) => {
    const fields = [...form.elements];
    const isPayment = fields.some((f) =>
      PAYMENT.test([f.name, f.id, f.getAttribute("autocomplete"), labelOf(f)].join(" ")));
    let action = "";
    try { action = new URL(form.action, location.href).pathname; } catch (e) { action = ""; }
    return { index: i, name: clean(form.getAttribute("name") || form.id || form.getAttribute("aria-label") || action, 100), is_payment: isPayment };
  });

  const elements = chosen.map(({ el }) => {
    const tag = el.tagName.toLowerCase();
    const form = el.form || el.closest("form");
    const out = {
      role: roleOf(el),
      tag,
      label: clean(labelOf(el), 200),
      form_index: form ? forms.indexOf(form) : null,
    };
    if (tag === "input") out.type = (el.type || "text").toLowerCase();
    if (tag === "a") {
      out.href = el.href.slice(0, 2048);
      try { out.href_path = new URL(el.href).pathname; } catch (e) { out.href_path = ""; }
    }
    if ((tag === "input" || tag === "textarea") && el.type !== "password" && el.value) {
      out.value = el.value.slice(0, 200);
    }
    if (tag === "select") {
      out.options = [...el.options].slice(0, 50).map((o) => clean(o.text, 100));
      out.value = clean(el.selectedOptions[0]?.text, 200);
    }
    if (el.required) out.required = true;
    if (el.disabled) out.disabled = true;
    // The browser refuses to submit a validating form while a field breaks its constraints.
    if (el.willValidate && form && !form.noValidate && el.validity && !el.validity.valid) {
      out.invalid = clean(el.validationMessage, 200) || "invalid";
    }
    const c = {};
    for (const attr of ["min", "max", "pattern"]) if (el.getAttribute(attr) !== null) c[attr] = el.getAttribute(attr);
    for (const attr of ["minlength", "maxlength"]) {
      const v = el.getAttribute(attr);
      if (v !== null && /^\d+$/.test(v)) c[attr] = Number(v);
    }
    if (Object.keys(c).length) out.constraints = c;
    return out;
  });

  const messageSel = "[role=alert], [role=status], [aria-live], .error, .alert, .toast, .invalid-feedback, .notice";
  const messages = [...new Set([...document.querySelectorAll(messageSel)]
    .filter(visible).map((m) => clean(m.innerText, 300)).filter(Boolean))].slice(0, 20);

  const chosenEls = chosen.map((x) => x.el);
  window.__bhAssignIds = (ids) => {
    document.querySelectorAll("[data-bh-id]").forEach((el) => el.removeAttribute("data-bh-id"));
    ids.forEach((id, i) => chosenEls[i].setAttribute("data-bh-id", id));
  };

  return {
    title: clean(document.title, 300),
    viewport: {
      width: window.innerWidth,
      height: window.innerHeight,
      scroll_y: Math.max(0, Math.round(window.scrollY)),
      page_height: Math.max(1, document.documentElement.scrollHeight),
    },
    elements,
    forms: formInfo,
    messages,
  };
}
