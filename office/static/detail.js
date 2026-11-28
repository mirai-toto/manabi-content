// Word, kanji and sentence pages: tabs and filters, and editing in place.
//
// Editing: every tracked control carries its value before the edit in
// data-was. A changed field is marked, says what it was and offers Undo; the
// bar at the bottom lists the changes and saves once there is a reason.

const form = document.querySelector(".edit-form");
const labels = JSON.parse(document.getElementById("sense-labels")?.textContent || "{}");

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else node.setAttribute(key, value);
  }
  node.append(...children);
  return node;
}

// Tabs: language tabs show one panel; pill tabs filter a list by data-value.
document.addEventListener("click", (event) => {
  const tab = event.target.closest("[role=tab]");
  if (!tab) return;
  const list = tab.closest("[role=tablist]");
  for (const other of list.querySelectorAll("[role=tab]")) other.setAttribute("aria-selected", other === tab);
  if (list.dataset.filter) filterList(list);
  else for (const other of list.querySelectorAll("[role=tab]")) {
    document.getElementById(other.getAttribute("aria-controls")).hidden = other !== tab;
  }
});

function filterList(list) {
  const value = list.querySelector("[aria-selected=true]").dataset.value;
  for (const item of document.getElementById(list.dataset.filter).children) {
    item.hidden = Boolean(value) && item.dataset.value !== value;
  }
}
for (const list of document.querySelectorAll("[role=tablist][data-filter]")) filterList(list);

// A select that acts at once, like the JLPT level: ask why (the change is
// logged with it), else put it back.
for (const select of document.querySelectorAll("select[data-autosubmit]")) {
  const initial = select.value;
  select.addEventListener("change", () => {
    const reason = prompt(select.dataset.confirm.replace("{level}", select.value));
    if (reason && reason.trim()) {
      select.form.querySelector("[name=reason]").value = reason.trim();
      select.form.submit();
    } else select.value = initial;
  });
}

// Furigana: a live preview of {漢字|かんじ} markup.
for (const input of document.querySelectorAll("[data-ruby-preview]")) {
  const preview = document.getElementById(input.dataset.rubyPreview);
  const show = () => {
    preview.replaceChildren();
    let last = 0;
    for (const match of input.value.matchAll(/\{([^|}]*)\|([^}]*)\}/g)) {
      preview.append(input.value.slice(last, match.index), el("ruby", {}, match[1], el("rt", { text: match[2] })));
      last = match.index + match[0].length;
    }
    preview.append(input.value.slice(last));
  };
  input.addEventListener("input", show);
  show();
}

if (form) {
  // Chips: a list kept in one text column, joined by data-sep.
  function renderChips(editor) {
    const hidden = editor.querySelector("input[type=hidden]");
    const sep = editor.dataset.sep;
    const items = hidden.value.split(sep).filter(Boolean);
    editor.querySelector(".chip-list").replaceChildren(...items.map((item, i) => el("span", { class: "chip" }, item,
      el("button", { type: "button", class: "unchip", "aria-label": `Remove ${item}`, "data-index": i, text: "×" }))));
  }
  function setChips(editor, items) {
    const hidden = editor.querySelector("input[type=hidden]");
    hidden.value = items.join(editor.dataset.sep);
    renderChips(editor);
    hidden.dispatchEvent(new Event("input", { bubbles: true }));
  }
  for (const editor of form.querySelectorAll(".chips-edit")) {
    renderChips(editor);
    const input = editor.querySelector(".chip-input");
    const items = () => editor.querySelector("input[type=hidden]").value.split(editor.dataset.sep).filter(Boolean);
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === "," || event.key === "、") {
        event.preventDefault();
        const value = input.value.trim();
        if (value && !items().includes(value)) setChips(editor, [...items(), value]);
        input.value = "";
      } else if (event.key === "Backspace" && !input.value && items().length) {
        setChips(editor, items().slice(0, -1));
      }
    });
    editor.addEventListener("click", (event) => {
      const button = event.target.closest(".unchip");
      if (button) setChips(editor, items().filter((_, i) => i !== Number(button.dataset.index)));
      else if (event.target === editor) input.focus();
    });
  }

  // Senses: one card per sense, its labels as pills.
  function renderLabels(card) {
    const hidden = card.querySelector("input[name$=_labels]");
    const codes = hidden.value.split(",").filter(Boolean);
    card.querySelector(".sense-labels").replaceChildren(...codes.map((code) => {
      const label = labels[code];
      return el("span", { class: `tag label-${label ? label.group : "unknown"}`, title: label ? label.en.long : code },
        label ? label.en.short : code,
        el("button", { type: "button", class: "unpick", "aria-label": `Remove ${label ? label.en.long : code}`, "data-code": code, text: "×" }));
    }));
  }
  function setLabels(card, codes) {
    card.querySelector("input[name$=_labels]").value = codes.join(",");
    renderLabels(card);
    card.dispatchEvent(new Event("input", { bubbles: true }));
  }
  const cardValue = (card) => ({
    glosses: card.querySelector("textarea").value,
    labels: card.querySelector("input[name$=_labels]").value,
    note: card.querySelector("input[name$=_note]").value,
  });
  function setCard(card, value) {
    card.querySelector("textarea").value = value.glosses;
    card.querySelector("input[name$=_note]").value = value.note;
    card.querySelector(".sense-note").hidden = !value.note;
    setLabels(card, value.labels.split(",").filter(Boolean));
  }
  function grow(textarea) {
    textarea.style.height = "auto";
    textarea.style.height = textarea.scrollHeight + 2 + "px";
  }
  function renumber(panel) {
    let n = 0;
    for (const card of panel.querySelectorAll(".sense-card")) {
      card.querySelector(".sense-no").textContent = card.classList.contains("removed") ? "–" : ++n;
    }
  }
  for (const card of form.querySelectorAll(".sense-card")) renderLabels(card);
  for (const panel of form.querySelectorAll(".sense-panel")) renumber(panel);
  for (const textarea of form.querySelectorAll(".sense-card textarea")) grow(textarea);

  // The label picker: one popover, moved under the card it is opened from.
  const picker = el("div", { class: "label-popover", role: "dialog", "aria-label": "Add a label" },
    el("input", { type: "search", placeholder: "Search labels", "aria-label": "Search labels" }),
    el("ul", { role: "listbox" }),
    el("p", { class: "muted" }, "Enter adds the first match · ", el("a", { href: "/corrections/labels", text: "Manage labels" })));
  picker.hidden = true;
  const search = picker.querySelector("input");
  let pickingFor = null;
  function showMatches() {
    const q = search.value.trim().toLowerCase();
    const taken = cardValue(pickingFor).labels.split(",");
    const found = Object.entries(labels).filter(([code, l]) => !taken.includes(code) &&
      (!q || code.toLowerCase().includes(q) || l.en.short.toLowerCase().includes(q) || l.en.long.toLowerCase().includes(q)));
    picker.querySelector("ul").replaceChildren(...found.slice(0, 40).map(([code, l], i) =>
      el("li", { role: "option", "data-code": code, "aria-selected": i === 0 },
        el("span", { class: `tag label-${l.group}`, text: l.en.short }), el("span", { text: l.en.long }),
        el("span", { class: "muted", text: l.group }))));
  }
  function closePicker() {
    picker.hidden = true;
    pickingFor = null;
  }
  function pick(code) {
    const card = pickingFor;
    setLabels(card, [...cardValue(card).labels.split(",").filter(Boolean), code]);
    closePicker();
    card.querySelector(".add-label").focus();
  }
  search.addEventListener("input", showMatches);
  search.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      const first = picker.querySelector("li");
      if (first) pick(first.dataset.code);
    } else if (event.key === "Escape") closePicker();
  });
  picker.addEventListener("click", (event) => {
    const option = event.target.closest("li");
    if (option) pick(option.dataset.code);
  });
  document.addEventListener("click", (event) => {
    if (!picker.hidden && !picker.contains(event.target) && !event.target.closest(".add-label")) closePicker();
  });

  form.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    const card = event.target.closest(".sense-card");
    if (!button) return;
    if (button.matches(".unpick")) {
      setLabels(card, cardValue(card).labels.split(",").filter((c) => c && c !== button.dataset.code));
    } else if (button.matches(".add-label")) {
      pickingFor = card;
      button.after(picker);
      picker.hidden = false;
      search.value = "";
      showMatches();
      search.focus();
    } else if (button.matches(".add-note")) {
      card.querySelector(".sense-note").hidden = false;
      card.querySelector("input[name$=_note]").focus();
    } else if (button.matches(".move-up, .move-down")) {
      const sibling = button.matches(".move-up") ? card.previousElementSibling : card.nextElementSibling;
      if (sibling) button.matches(".move-up") ? sibling.before(card) : sibling.after(card);
      renumber(card.closest(".sense-panel"));
      card.dispatchEvent(new Event("input", { bubbles: true }));
      button.focus();
    } else if (button.matches(".remove-sense")) {
      const removed = !card.classList.contains("removed");
      card.classList.toggle("removed", removed);
      for (const input of card.querySelectorAll("textarea, input")) input.disabled = removed;
      button.setAttribute("aria-label", removed ? "Keep this sense" : "Remove this sense");
      renumber(card.closest(".sense-panel"));
      card.dispatchEvent(new Event("input", { bubbles: true }));
    } else if (button.matches(".add-sense")) {
      const panel = button.closest(".sense-panel");
      const fresh = panel.querySelector("template").content.firstElementChild.cloneNode(true);
      panel.querySelector(".sense-cards").append(fresh);
      renderLabels(fresh);
      renumber(panel);
      fresh.querySelector("textarea").focus();
      fresh.dispatchEvent(new Event("input", { bubbles: true }));
    } else if (button.matches(".undo")) {
      undo(button.closest(".field, .sense-card"));
    }
  });
  form.addEventListener("input", (event) => {
    if (event.target.matches(".sense-card textarea")) grow(event.target);
  });

  // Change tracking.
  const fields = [...form.querySelectorAll(".field")].filter((f) => f.querySelector("[data-was]"));
  const panels = [...form.querySelectorAll(".sense-panel")];
  for (const node of [...fields, ...form.querySelectorAll(".sense-card[data-was]")]) {
    node.append(el("p", { class: "was", hidden: "" }, el("span", { class: "tag warn", text: "changed" }),
      el("span", { class: "was-text" }, "Was: ", el("s")), el("button", { type: "button", class: "undo link", text: "Undo" })));
  }
  const control = (field) => field.querySelector("[data-was]");
  function undo(node) {
    if (node.matches(".sense-card")) {
      if (node.classList.contains("removed")) node.querySelector(".remove-sense").click();
      setCard(node, JSON.parse(node.dataset.was));
      grow(node.querySelector("textarea"));
      return;
    }
    const input = control(node);
    input.value = input.dataset.was;
    const editor = node.querySelector(".chips-edit");
    if (editor) renderChips(editor);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }
  const short = (codes) => codes.split(",").filter(Boolean).map((c) => labels[c]?.en.short || c).join(", ");
  const describe = (value) => value.glosses + (value.labels ? ` [${short(value.labels)}]` : "") + (value.note ? ` (${value.note})` : "");

  function update() {
    const changes = [];
    for (const field of fields) {
      const input = control(field);
      const changed = input.value !== input.dataset.was;
      field.classList.toggle("changed", changed);
      const was = field.querySelector(".was");
      was.hidden = !changed;
      was.querySelector("s").textContent = input.dataset.was || "(empty)";
      if (changed) changes.push(field.dataset.name);
    }
    for (const panel of panels) {
      const cards = [...panel.querySelectorAll(".sense-card")];
      let changed = 0;
      for (const card of cards.filter((c) => c.dataset.was)) {
        const was = JSON.parse(card.dataset.was);
        const gone = card.classList.contains("removed");
        const differs = !gone && JSON.stringify(cardValue(card)) !== JSON.stringify(was);
        card.classList.toggle("changed", differs);
        const line = card.querySelector(".was");
        line.hidden = !differs && !gone;
        line.querySelector(".tag").textContent = gone ? "removed" : "changed";
        line.querySelector(".was-text").hidden = gone;
        line.querySelector("s").textContent = describe(was);
        if (differs) changed++;
      }
      const kept = cards.filter((c) => !c.classList.contains("removed"));
      const removed = cards.filter((c) => c.dataset.was && c.classList.contains("removed")).length;
      const added = kept.filter((c) => !c.dataset.was && c.querySelector("textarea").value.trim()).length;
      const now = JSON.stringify(kept.filter((c) => c.querySelector("textarea").value.trim()).map(cardValue));
      const before = JSON.stringify(JSON.parse(panel.dataset.was));
      const differs = now !== before;
      document.querySelector(`[aria-controls="${panel.id}"]`)?.classList.toggle("has-changes", differs);
      if (differs) {
        const parts = [changed && `${changed} changed`, added && `${added} added`, removed && `${removed} removed`,
          !changed && !added && !removed && "reordered"].filter(Boolean);
        changes.push(`${panel.dataset.name}: ${parts.join(", ")}`);
      }
    }
    const reason = form.querySelector("[name=reason]").value.trim();
    const canSave = (changes.length > 0 || form.hasAttribute("data-existing")) && reason;
    form.querySelector(".edit-count").textContent =
      changes.length ? `${changes.length} change${changes.length > 1 ? "s" : ""}` : "No changes";
    form.querySelector(".edit-list").replaceChildren(...changes.map((c) => el("li", { text: c })));
    form.querySelector(".edit-save").disabled = !canSave;
    form.querySelector(".edit-hint").textContent = !changes.length && !form.hasAttribute("data-existing")
      ? "Change a field to save." : !reason ? "A reason is needed to save." : "";
    form.dataset.dirty = changes.length ? "yes" : "";
  }
  form.addEventListener("input", update);
  update();

  let submitting = false;
  form.addEventListener("submit", () => { submitting = true; });
  window.addEventListener("beforeunload", (event) => {
    if (form.dataset.dirty && !submitting) event.preventDefault();
  });
}
