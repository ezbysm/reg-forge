"use strict";
// ==== 계산. 화면과 무관하며 tests/gen/test_html_doc.py가 그대로 돌린다 ====
// 주소와 값은 32비트를 넘을 수 있어 모두 BigInt다.

/** 넣어 둔 데이터를 계산하기 좋게 바꾼다. */
function prepare(doc) {
  for (const inst of doc.insts) inst.addr = BigInt(inst.addr);
  for (const map of Object.values(doc.maps)) {
    for (const reg of map.regs) {
      const words = [reg.n, reg.c, reg.t, reg.d];
      for (const f of reg.f) {
        f.r = f.r === undefined ? null : BigInt(f.r);
        if (f.n !== "reserved") words.push(f.n, f.c, f.t, f.d);
      }
      reg.text = words.filter(Boolean).join("\n").toLowerCase();
    }
  }
  return doc;
}

const ones = (width) => (1n << BigInt(width)) - 1n;
const widthOf = (f) => f.msb - f.lsb + 1;
const maskOf = (f) => ones(widthOf(f)) << BigInt(f.lsb);
const bitsOf = (value, f) => (value >> BigInt(f.lsb)) & ones(widthOf(f));
const hex = (value, digits = 1) =>
  "0x" + value.toString(16).toUpperCase().padStart(digits, "0");
const label = (inst, index) => (inst.dim > 1 ? `${inst.n}[${index}]` : inst.n);
const addressOf = (inst, reg, index) =>
  inst.addr + BigInt(index) * BigInt(inst.stride) + BigInt(reg.off);

/** 빈칸은 null, 숫자가 아니면 undefined. */
function parseNumber(text) {
  const t = text.replace(/[\s_]/g, "");
  if (!t) return null;
  return /^(0x[0-9a-f]+|0b[01]+|[0-9]+)$/i.test(t) ? BigInt(t) : undefined;
}

function describeAccess(rule) {
  const effect = { clear: "읽으면 0이 됨", set: "읽으면 모두 1이 됨" }[rule.read_effect];
  const write = {
    clear: "어떤 값을 써도 0이 됨", set: "어떤 값을 써도 모두 1이 됨",
    one_clear: "1을 쓴 비트가 0이 됨", one_set: "1을 쓴 비트가 1이 됨",
    one_toggle: "1을 쓴 비트가 뒤집힘", zero_clear: "0을 쓴 비트가 0이 됨",
    zero_set: "0을 쓴 비트가 1이 됨", zero_toggle: "0을 쓴 비트가 뒤집힘",
  }[rule.write_function];
  const kind = !rule.write ? "읽기 전용" : !rule.read ? "쓰기 전용" : write ? "" : "읽기/쓰기";
  const once = rule.write_once && "리셋 뒤 한 번만 쓸 수 있음";
  return [kind, effect, write, once].filter(Boolean).join(" · ");
}

/**
 * 레지스터에 쓸 값. state.read는 읽은 값(없으면 null), state.edits는 필드 번호 → 넣은 값.
 * 넣지 않은 필드에는 그 필드가 바뀌지 않는 값을 넣고, 그럴 수 없으면 notes로 알린다.
 * state.bad(틀린 값이 들어 있는 칸)가 있으면 value는 null이다.
 */
function writeValue(doc, reg, state) {
  const all = ones(doc.width);
  let value = state.read === null ? 0n : state.read & all;
  let reset = null;
  const found = { unknown: [], blind: [], clear: [], set: [], once: [], reads: [] };
  const parts = reg.f.map((f, n) => {
    if (f.r !== null) reset = (reset ?? 0n) | (f.r << BigInt(f.lsb));
    const rule = doc.access[f.sw];
    const read = state.read === null || !rule.read ? null : bitsOf(state.read, f);
    const kept = read ?? f.r ?? 0n;
    if (f.n === "reserved") return kept;
    if (rule.read_effect) found.reads.push(f.n);
    if (state.edits[n] !== undefined) return state.edits[n];
    if (!rule.write) return 0n;
    if (rule.write_once) found.once.push(f.n);
    if (rule.write_function === "clear" || rule.write_function === "set") {
      found[rule.write_function].push(f.n);
      return 0n;
    }
    if (rule.write_function.startsWith("one_")) return 0n;
    if (rule.write_function.startsWith("zero_")) return ones(widthOf(f));
    if (!rule.read) found.blind.push(f.n);
    else if (read === null && f.r === null) found.unknown.push(f.n);
    return kept;
  });
  reg.f.forEach((f, n) => {
    value = (value & ~maskOf(f)) | (parts[n] << BigInt(f.lsb));
  });
  const say = (names, text) => (names.length ? [`${names.join(", ")}: ${text}`] : []);
  const notes = [
    ...say(found.unknown, "리셋 값이 미지정이라 0으로 계산했습니다. 읽은 값을 넣으면 그대로 유지합니다."),
    ...say(found.blind, "읽을 수 없는 필드라 리셋 값(미지정이면 0)으로 계산했습니다. 다른 값을 썼었다면 직접 넣으세요."),
    ...say(found.clear, "이 레지스터에 쓰면 값과 상관없이 0이 됩니다."),
    ...say(found.set, "이 레지스터에 쓰면 값과 상관없이 모두 1이 됩니다."),
    ...say(found.once, "리셋 뒤 한 번만 쓸 수 있습니다. 지금 쓰면 이 값으로 고정됩니다."),
    ...say(found.reads, "이 레지스터를 읽으면 값이 바뀝니다."),
  ];
  if (state.bad && state.bad.size) value = null;
  return { value, notes, parts, reset, writable: reg.f.some((f) => doc.access[f.sw].write) };
}

/** 나눠 적은 필드 전체에 value를 쓸 때 레지스터마다의 주소와 값. */
function wideWrites(doc, inst, index, wide, value, stateOf) {
  const byReg = new Map();
  for (const [r, f, msb, lsb] of wide.p) {
    if (!byReg.has(r)) byReg.set(r, {});
    byReg.get(r)[f] = bitsOf(value, { msb, lsb });
  }
  return [...byReg].map(([r, edits]) => {
    const reg = doc.maps[inst.m].regs[r];
    const state = stateOf(reg) || { read: null, edits: {} };
    const merged = { ...state, edits: { ...state.edits, ...edits } };
    return { reg, address: addressOf(inst, reg, index), ...writeValue(doc, reg, merged) };
  });
}

const buildRows = (doc) =>
  doc.insts.flatMap((inst) => doc.maps[inst.m].regs.map((reg) => ({ inst, reg, index: 0 })));

/** 주소가 들어 있는 레지스터. 레지스터 중간의 바이트 주소도 된다. */
function lookup(doc, address) {
  const size = BigInt(doc.width / 8);
  for (const inst of doc.insts) {
    const from = address - inst.addr;
    if (from < 0n) continue;
    const index = inst.dim > 1 ? from / BigInt(inst.stride) : 0n;
    if (index >= BigInt(inst.dim)) continue;
    const off = from - index * BigInt(inst.stride);
    const reg = doc.maps[inst.m].regs.find((r) => off >= BigInt(r.off) && off < BigInt(r.off) + size);
    if (reg) return { inst, reg, index: Number(index), exact: true };
  }
  return null;
}

/** 단어를 모두 가진 레지스터. 0x로 시작하는 한 단어는 주소로 찾는다. */
function findRows(doc, rows, query, inst, sw) {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const isAddress = words.length === 1 && /^0x[0-9a-f_]+$/.test(words[0]);
  if (isAddress) {
    const hit = lookup(doc, parseNumber(words[0]));
    if (hit) return [hit];
  }
  const digits = isAddress && words[0].slice(2).replace(/_/g, "");
  return rows.filter((row) => {
    if (inst >= 0 && row.inst !== doc.insts[inst]) return false;
    if (sw && !row.reg.f.some((f) => f.sw === sw && f.n !== "reserved")) return false;
    if (isAddress) {
      return addressOf(row.inst, row.reg, 0).toString(16).padStart(8, "0").includes(digits);
    }
    const text = `${row.inst.n}.${row.reg.text}`.toLowerCase();
    return words.every((w) => text.includes(w));
  });
}

/** `timer[1].LOAD` → 행. 없으면 null. */
function findLink(doc, link) {
  const m = /^(\w+)(?:\[(\d+)\])?\.(\w+)$/.exec(link);
  const inst = m && doc.insts.find((i) => i.n === m[1]);
  const reg = inst && doc.maps[inst.m].regs.find((r) => r.n === m[3]);
  const index = Number((m && m[2]) || 0);
  return reg && index < inst.dim ? { inst, reg, index } : null;
}

// ==== 화면 ================================================================
/** 글자는 항상 텍스트 노드로 넣는다. 설명에 태그가 있어도 글자로만 보인다. */
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.flat().filter((c) => c || c === 0));
  return node;
}

function start() {
  const doc = prepare(JSON.parse(document.getElementById("data").textContent));
  const $ = (id) => document.getElementById(id);
  const ROW = 46; // CSS의 .row 높이와 같다
  const ADDRESS = 8, VALUE = doc.width / 4;
  const rows = buildRows(doc);
  const states = new Map(); // 링크 → { read, edits, bad }
  let picked = -1, shown = rows, current = null;

  const linkOf = (row) => `${label(row.inst, row.index)}.${row.reg.n}`;
  const stateOf = (link) => {
    if (!states.has(link)) states.set(link, { read: null, edits: {}, bad: new Set() });
    return states.get(link);
  };

  // ---- 목차와 목록 ----
  const entries = [null, ...doc.insts].map((inst, n) => {
    const count = el("span", { className: "count" });
    const name = inst ? inst.n + (inst.dim > 1 ? `[0…${inst.dim - 1}]` : "") : "전체";
    const button = el("button", { type: "button", title: inst ? doc.maps[inst.m].d || "" : "" },
      el("span", { className: "name" }, name), count,
      inst && el("span", { className: "addr" }, hex(inst.addr, ADDRESS)));
    button.onclick = () => { picked = n - 1; search(); };
    $("toc").append(button);
    return { inst, button, count };
  });

  function search() {
    const query = $("query").value, sw = $("access").value;
    const all = findRows(doc, rows, query, -1, sw);
    const counts = new Map();
    for (const row of all) counts.set(row.inst, (counts.get(row.inst) || 0) + 1);
    entries.forEach(({ inst, button, count }, n) => {
      const hits = inst ? counts.get(inst) || 0 : all.length;
      count.textContent = hits.toLocaleString();
      button.classList.toggle("none", !hits);
      button.setAttribute("aria-pressed", String(n - 1 === picked));
    });
    shown = picked < 0 ? all : findRows(doc, rows, query, picked, sw);
    $("found").textContent = `레지스터 ${shown.length.toLocaleString()}개`;
    $("space").style.height = `${shown.length * ROW}px`;
    $("empty").hidden = shown.length > 0;
    $("list").scrollTop = 0;
    draw();
  }

  /** 설명 자리에 보일 글자. 필드에서 찾았으면 그 필드를 보인다. */
  function summary(reg) {
    const words = $("query").value.toLowerCase().split(/\s+/).filter(Boolean), sw = $("access").value;
    const own = [reg.n, reg.c, reg.t, reg.d].join("\n").toLowerCase();
    const missing = words.filter((w) => !own.includes(w));
    const hit = (missing.length || sw) && reg.f.find((f) => {
      if (f.n === "reserved" || (sw && f.sw !== sw)) return false;
      const text = [f.n, f.c, f.t, f.d].join("\n").toLowerCase();
      return !missing.length || missing.some((w) => text.includes(w));
    });
    if (hit) return `${hit.n} [${range(hit)}] ${hit.sw} ${hit.t || hit.d || ""}`;
    return [reg.t, reg.d].filter(Boolean).join(" · ");
  }

  /** 보이는 줄만 만든다. */
  function draw() {
    const list = $("list");
    const first = Math.max(0, Math.floor(list.scrollTop / ROW) - 5);
    const last = Math.min(shown.length, first + Math.ceil(list.clientHeight / ROW) + 10);
    const made = [];
    for (let n = first; n < last; n++) {
      const row = shown[n];
      const many = row.inst.dim > 1 && !row.exact;
      const name = many ? `${row.inst.n}[0…${row.inst.dim - 1}]` : label(row.inst, row.index);
      const node = el("a", { className: "row", href: `#${linkOf(row)}` },
        el("span", { className: "name" }, el("span", { className: "inst" }, `${name}.`), row.reg.n),
        el("span", { className: "addr" }, hex(addressOf(row.inst, row.reg, row.index), ADDRESS)),
        el("span", { className: "text" }, summary(row.reg)));
      node.style.top = `${n * ROW}px`;
      if (current && current.inst === row.inst && current.reg === row.reg) {
        node.setAttribute("aria-current", "true");
      }
      made.push(node);
    }
    $("space").replaceChildren(...made);
  }

  // ---- 레지스터 하나 ----
  const range = (f) => (f.msb === f.lsb ? `${f.msb}` : `${f.msb}:${f.lsb}`);
  const shortHex = (value, width) => (width === 1 ? value.toString() : hex(value));

  function copyable(text) {
    const button = el("button", { type: "button", className: "copy", title: "눌러서 복사" }, text);
    button.onclick = async () => {
      try {
        await navigator.clipboard.writeText(button.textContent);
      } catch { // 파일로 연 문서에서 막는 브라우저가 있다
        getSelection().selectAllChildren(button);
        document.execCommand("copy");
      }
      button.classList.add("done");
      setTimeout(() => button.classList.remove("done"), 900);
    };
    return button;
  }

  /** 쓸 값. 틀린 입력이 있으면(null) 복사할 수 없게 한다. */
  function showValue(button, value) {
    button.disabled = value === null;
    button.textContent = value === null ? "입력한 값을 확인하세요" : hex(value, VALUE);
    return button;
  }

  /** 숫자 칸. 맞는 값이나 빈칸일 때만 넘긴다. */
  function numberInput(width, text, name, changed) {
    const input = el("input", { type: "text", value: text, spellcheck: false, autocomplete: "off" });
    input.setAttribute("aria-label", name);
    input.oninput = () => {
      const value = parseNumber(input.value);
      const good = value === null || (value !== undefined && value <= ones(width));
      input.setAttribute("aria-invalid", String(!good));
      input.title = good ? "" : `0부터 ${hex(ones(width))}까지의 숫자`;
      changed(good ? value : undefined);
    };
    return input;
  }

  function bitPicture(reg) {
    const picture = el("div", { className: "bits" });
    for (let top = doc.width - 1; top > 0; top -= 16) {
      const line = el("div", { className: "line" });
      for (let bit = top; bit > top - 16; bit--) line.append(el("span", { className: "bit" }, bit));
      for (let bit = top; bit > top - 16;) {
        const f = reg.f.find((x) => x.lsb <= bit && bit <= x.msb);
        let end = f ? Math.max(f.lsb, top - 15) : bit;
        while (!f && end > top - 15 && !reg.f.some((x) => x.lsb <= end - 1 && end - 1 <= x.msb)) end--;
        const used = f && f.n !== "reserved";
        const cell = el("span", { className: used ? "cell" : "cell gap", title: used ? `${f.n} [${range(f)}] ${f.sw}` : "" },
          used ? f.n : "");
        cell.style.gridColumn = `span ${bit - end + 1}`;
        line.append(cell);
        bit = end - 1;
      }
      picture.append(line);
    }
    return picture;
  }

  function open(row) {
    current = row;
    const { inst, reg, index } = row;
    const map = doc.maps[inst.m], link = linkOf(row), state = stateOf(link);
    const address = addressOf(inst, reg, index);
    state.bad.clear(); // 칸을 새로 그리면 틀린 값은 남지 않는다
    const value = copyable(""), notes = el("ul", { className: "notes" });
    const cells = [];
    const wides = map.wide.filter((w) => w.p.some(([r]) => map.regs[r] === reg));
    const updates = [];

    function refresh() {
      const result = writeValue(doc, reg, state);
      showValue(value, result.value);
      notes.replaceChildren(...result.notes.map((n) => el("li", {}, n)));
      cells.forEach(({ f, n, read, input }) => {
        const readable = doc.access[f.sw].read;
        read.textContent = state.read === null || !readable ? "–" : shortHex(bitsOf(state.read, f), widthOf(f));
        if (input) input.placeholder = shortHex(result.parts[n], widthOf(f));
      });
      updates.forEach((update) => update());
    }

    const whole = writeValue(doc, reg, { read: null, edits: {} });
    const unknown = reg.f.some((f) => f.r === null && f.n !== "reserved");
    const resetText = whole.reset === null ? "미지정"
      : hex(whole.reset, VALUE) + (unknown ? " (미지정 필드는 0으로 표시)" : "");

    const readInput = numberInput(doc.width, state.read === null ? "" : hex(state.read, VALUE), "읽은 값", (v) => {
      state.bad[v === undefined ? "add" : "delete"](readInput);
      state.read = v ?? null;
      refresh();
    });
    readInput.placeholder = "예: 0x1F";

    const body = el("tbody");
    [...reg.f.entries()].reverse().forEach(([n, f]) => {
      const reserved = f.n === "reserved", rule = doc.access[f.sw];
      const read = el("td", { className: "num" });
      let input = null;
      if (rule.write && !reserved) {
        const typed = state.edits[n];
        input = numberInput(widthOf(f), typed === undefined ? "" : hex(typed), `${f.n}에 쓸 값`, (v) => {
          state.bad[v === undefined ? "add" : "delete"](input);
          if (v === null || v === undefined) delete state.edits[n];
          else state.edits[n] = v;
          refresh();
        });
      }
      cells.push({ f, n, read, input });
      body.append(el("tr", { className: reserved ? "reserved" : "" },
        el("td", { className: "num" }, range(f)),
        el("td", { className: "name", title: reserved ? "" : f.c }, f.n),
        el("td", { title: describeAccess(rule) }, el("abbr", {}, f.sw),
          f.v && el("small", { title: "하드웨어가 값을 바꿀 수 있음" }, " HW")),
        el("td", { className: f.r === null ? "num unset" : "num" }, f.r === null ? "미지정" : shortHex(f.r, widthOf(f))),
        read, el("td", {}, input || "–"),
        el("td", { className: "text" }, f.t && el("strong", {}, f.t), f.t && f.d && "\n", f.d,
          !reserved && !["RO", "RW"].includes(f.sw) && el("em", {}, describeAccess(rule)))));
    });

    const clear = el("button", { type: "button" }, "입력 지우기");
    clear.onclick = () => { states.delete(link); open(row); };

    const detail = [
      el("h1", {}, el("span", { className: "inst" }, `${label(inst, index)}.`), reg.n),
      (reg.t || reg.d) && el("p", { className: "text" }, [reg.t, reg.d].filter(Boolean).join("\n")),
      el("dl", {},
        el("dt", {}, "주소"), el("dd", {}, copyable(hex(address, ADDRESS))),
        el("dt", {}, "오프셋"), el("dd", {}, `${hex(BigInt(reg.off), 3)} (맵 ${inst.m})`),
        el("dt", {}, "리셋 값"), el("dd", { className: whole.reset === null ? "unset" : "" }, resetText),
        el("dt", {}, "C 이름"), el("dd", {}, reg.c)),
      inst.dim > 1 && elementPicker(row),
      bitPicture(reg),
      el("div", { className: "calc" },
        el("label", {}, "읽은 값", readInput),
        whole.writable
          ? el("div", { className: "write" }, el("span", {}, "주소"), copyable(hex(address, ADDRESS)),
            el("span", {}, "쓸 값"), value)
          : el("div", { className: "write" }, "소프트웨어가 쓸 수 없는 레지스터입니다."),
        clear, notes),
      el("div", { className: "scroll" }, el("table", {},
        el("thead", {}, el("tr", {}, ["비트", "이름", "접근", "리셋", "읽은 값", "쓸 값", "설명"].map((t) => el("th", {}, t)))),
        body)),
      wides.map((wide) => widePanel(row, wide, updates)),
    ];
    $("detail").replaceChildren(...detail.flat().filter(Boolean));
    $("detail").scrollTop = 0;
    document.title = `${link} · ${doc.ip}`;
    refresh();
    draw();
  }

  function elementPicker({ inst, reg, index }) {
    const input = el("input", { type: "number", min: 0, max: inst.dim - 1, value: index });
    input.onchange = () => {
      const n = Math.min(inst.dim - 1, Math.max(0, Math.trunc(Number(input.value)) || 0));
      location.hash = linkOf({ inst, reg, index: n });
    };
    return el("label", { className: "element" }, `${inst.n}의 번호`, input, `0…${inst.dim - 1} · 간격 ${hex(BigInt(inst.stride))}`);
  }

  function widePanel({ inst, index }, wide, updates) {
    const map = doc.maps[inst.m];
    const writable = wide.p.every(([r, f]) => doc.access[map.regs[r].f[f].sw].write);
    const body = el("tbody"), notes = el("ul", { className: "notes" });
    let typed = null;
    const update = () => {
      const writes = wideWrites(doc, inst, index, wide, typed ?? 0n,
        (reg) => states.get(linkOf({ inst, reg, index })));
      body.replaceChildren(...writes.map((w) => {
        const spans = wide.p.filter(([r]) => map.regs[r] === w.reg).map(([, , msb, lsb]) => range({ msb, lsb }));
        return el("tr", {}, el("td", { className: "num" }, spans.join(", ")),
          el("td", { className: "name" }, el("a", { href: `#${linkOf({ inst, reg: w.reg, index })}` }, w.reg.n)),
          el("td", {}, copyable(hex(w.address, ADDRESS))),
          writable && el("td", {}, typed === null ? "–" : showValue(copyable(""), w.value)));
      }));
      notes.replaceChildren(...(typed === null ? [] : writes.flatMap((w) =>
        w.notes.map((n) => el("li", {}, `${w.reg.n} · ${n}`)))));
    };
    const input = writable && numberInput(wide.w, "", `${wide.n} 전체에 쓸 값`, (v) => { typed = v ?? null; update(); });
    updates.push(update);
    return el("section", {},
      el("h2", {}, `나눠 적은 필드 ${wide.n}[${wide.w - 1}:0]`),
      input && el("label", {}, "전체에 쓸 값", input),
      el("div", { className: "scroll" }, el("table", {},
        el("thead", {}, el("tr", {}, ["비트", "레지스터", "주소", writable && "쓸 값"].filter(Boolean).map((t) => el("th", {}, t)))),
        body)), notes);
  }

  // ---- 시작 ----
  function follow() {
    let link = location.hash.slice(1);
    try { link = decodeURIComponent(link); } catch { /* 잘못된 링크는 적힌 그대로 찾는다 */ }
    const row = findLink(doc, link);
    if (row) open(row);
    else if (link) {
      $("detail").replaceChildren(el("p", { className: "hint" }, `${link}: 이 문서에 없는 레지스터입니다.`));
    }
    return row;
  }

  function move(step) {
    const at = current ? shown.findIndex((r) => r.inst === current.inst && r.reg === current.reg) : -1;
    const n = Math.min(shown.length - 1, Math.max(0, at + step));
    if (!shown[n]) return;
    const list = $("list"), top = n * ROW;
    if (top < list.scrollTop) list.scrollTop = top;
    else if (top + ROW > list.scrollTop + list.clientHeight) list.scrollTop = top + ROW - list.clientHeight;
    location.hash = linkOf(shown[n]);
  }

  for (const [name, rule] of Object.entries(doc.access)) {
    $("access").append(el("option", { value: name }, `${name} · ${describeAccess(rule)}`));
  }
  $("query").oninput = search;
  $("access").onchange = search;
  $("list").onscroll = draw;
  addEventListener("resize", draw);
  addEventListener("hashchange", follow);
  addEventListener("keydown", (e) => {
    const typing = /^(INPUT|SELECT)$/.test(e.target.tagName);
    if (e.isComposing || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "/" && !typing) $("query").select();
    else if (e.target === $("query") && e.key === "Enter" && shown[0]) location.hash = linkOf(shown[0]);
    else if (e.target === $("query") && e.key === "Escape") { $("query").value = ""; search(); }
    else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && (!typing || e.target === $("query"))) {
      move(e.key === "ArrowDown" ? 1 : -1);
    } else return;
    e.preventDefault();
  });
  search();
  const first = follow();
  if (first) {
    const n = rows.findIndex((r) => r.inst === first.inst && r.reg === first.reg);
    $("list").scrollTop = Math.max(0, (n - 3) * ROW);
  }
}

if (typeof document !== "undefined") start();
