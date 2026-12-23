/* Plays the recorded motion in rounds.json. It simulates nothing itself. */
{
  const $ = (id) => document.getElementById(id);
  const el = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };
  const number = (n) => Math.round(n).toLocaleString("en-US");
  const mix = (a, b, k) => a + (b - a) * k;
  const NAMES = { wood: "Timber", steel: "Steel" };
  const END = 8.5; // seconds: the slowest crate has settled
  const HOLD_COLOR = "#004488", BREAK_COLOR = "#a83f50";

  let data, round, index = 0, time = 0, ran = false, playing = null;
  let right = 0, asked = 0, counted = false; // a second look at the same valley adds nothing
  let cards = [];

  /** The recorded place of a body at a time, between two kept frames. */
  function at(path, t) {
    if (path.length === 1) return path[0];
    const f = Math.min(t * data.rate, path.length - 1), i = Math.floor(f);
    const a = path[i], b = path[Math.min(i + 1, path.length - 1)];
    return a.map((v, n) => mix(v, b[n], f - i));
  }

  function block(c, x0, x1, y0, y1, fill) {
    c.fillStyle = fill;
    c.fillRect(x0, y0, x1 - x0, y1 - y0);
  }

  function valley(c, view) {
    const { height: h, left_edge: l, right_edge: r, river } = round;
    const sky = c.createLinearGradient(0, view.top, 0, 0);
    sky.addColorStop(0, "#cfe0ee"); sky.addColorStop(1, "#f6fafc");
    block(c, view.left, view.right, view.bottom, view.top, sky);
    for (const [y, tone, pace] of [[h * 0.8, "#dbe6ee", 0.55], [h * 0.45, "#c6d4df", 0.8]]) {
      c.fillStyle = tone; c.beginPath(); c.moveTo(view.left, 0);
      for (let x = view.left; x <= view.right; x += 0.25)
        c.lineTo(x, y + 0.5 * Math.sin(x * pace) + 0.22 * Math.sin(x * pace * 2.7 + 1));
      c.lineTo(view.right, 0); c.fill();
    }
    block(c, view.left, view.right, view.bottom, 0, "#6f7f6c");
    const water = c.createLinearGradient(0, 0.3, 0, view.bottom);
    water.addColorStop(0, "#5fa3cf"); water.addColorStop(1, "#2a6a9c");
    block(c, river[0], river[1], view.bottom, 0.14, water);
    c.strokeStyle = "#ffffffaa"; c.lineWidth = 0.05;
    for (let x = river[0] + 0.4; x < river[1] - 0.5; x += 1.1) {
      c.beginPath(); c.moveTo(x, 0); c.lineTo(x + 0.45, 0); c.stroke();
    }
    for (const [x0, x1, edge] of [[view.left, l, l], [r, view.right, r]]) {
      const rock = c.createLinearGradient(0, h, 0, 0);
      rock.addColorStop(0, "#66727f"); rock.addColorStop(1, "#3f4a56");
      block(c, x0, x1, view.bottom, h, rock);
      c.strokeStyle = "#0f172226"; c.lineWidth = 0.05;
      for (let y = 0.7; y < h - 0.4; y += 0.85) {
        const back = edge === l ? -1 : 1, wave = 0.6 + 0.5 * Math.sin(y * 5);
        c.beginPath(); c.moveTo(edge, y); c.lineTo(edge + back * (1 + wave), y + 0.12); c.stroke();
      }
      block(c, x0, x1, h - 0.16, h, "#7d9674");
    }
    // The ramp that the crate comes down.
    c.fillStyle = "#4b5663"; c.beginPath();
    c.moveTo(-13.6, h); c.lineTo(-13.6, h + 1.45); c.lineTo(-8.5, h + 0.02); c.lineTo(-8.5, h); c.fill();
    const flag = r + 3;
    block(c, flag - 0.05, flag + 0.05, h, h + 2, "#2e3846");
    c.fillStyle = "#228833"; c.beginPath();
    c.moveTo(flag, h + 2); c.lineTo(flag + 1.1, h + 1.65); c.lineTo(flag, h + 1.3); c.fill();
  }

  function column(c, [x, foot, top, material]) {
    const w = material === "steel" ? 0.1 : 0.13;
    block(c, x - w, x + w, foot, top - 0.2, material === "steel" ? "#5b7189" : "#94744a");
    block(c, x - w, x - w / 3, foot, top - 0.2, "#ffffff2e");
    block(c, x - 0.3, x + 0.3, 0, 0.1, "#3f4a56");
  }

  function beam(c, piece, t, load) {
    const [x, y, angle] = at(piece.path, t), half = piece.length / 2 + 0.01;
    c.save(); c.translate(x, y); c.rotate(angle);
    // The recorded line is the walking surface; the depth below it is only drawn.
    if (piece.material === "steel") {
      block(c, -half, half, -0.24, 0.05, "#5b7189");
      block(c, -half, half, -0.02, 0.05, "#38506b"); block(c, -half, half, -0.24, -0.17, "#38506b");
    } else {
      block(c, -half, half, -0.2, 0.05, "#a98a5b");
      block(c, -half, half, 0, 0.05, "#c4a878"); block(c, -half, half, -0.12, -0.1, "#8a6d42");
    }
    if (load > 0) { c.globalAlpha = 0.75 * load; block(c, -half, half, -0.24, 0.05, BREAK_COLOR); }
    c.restore();
  }

  function crate(c, [x, y, angle]) {
    c.save(); c.translate(x, y); c.rotate(angle);
    c.fillStyle = "#0f1722"; c.beginPath(); c.arc(0, 0, 0.6, 0, 7); c.fill();
    c.fillStyle = "#ddaa33"; c.beginPath(); c.arc(0, 0, 0.53, 0, 7); c.fill();
    c.strokeStyle = "#0f1722"; c.lineWidth = 0.07;
    for (const a of [0, Math.PI / 2]) {
      c.beginPath(); c.moveTo(-0.53 * Math.cos(a), -0.53 * Math.sin(a));
      c.lineTo(0.53 * Math.cos(a), 0.53 * Math.sin(a)); c.stroke();
    }
    c.restore();
  }

  function draw(card) {
    const { canvas, design } = card, dpr = Math.min(window.devicePixelRatio || 1, 2);
    const wide = canvas.clientWidth;
    if (!wide) return;
    const view = { left: -10.6, right: round.right_edge + 5.4, bottom: -0.55, top: round.height + 2.5 };
    const scale = wide / (view.right - view.left), tall = Math.round((view.top - view.bottom) * scale);
    if (canvas.width !== Math.round(wide * dpr) || canvas.height !== Math.round(tall * dpr)) {
      canvas.width = Math.round(wide * dpr); canvas.height = Math.round(tall * dpr);
      canvas.style.height = `${tall}px`;
    }
    const c = canvas.getContext("2d");
    c.setTransform(scale * dpr, 0, 0, -scale * dpr, -view.left * scale * dpr, view.top * scale * dpr);
    valley(c, view);
    for (const x of design.columns) column(c, x);
    const frame = Math.min(Math.floor(time * data.rate), design.crate.length - 1);
    const broken = (span) => design.breaks.find((b) => span.pieces.includes(b.piece) && b.t <= time);
    for (const span of design.spans)
      for (const name of span.pieces)
        beam(c, design.pieces[name], time, broken(span) ? 1 : span.load[frame] || 0);
    crate(c, at(design.crate, time));

    // Labels in pixels: span lengths before the run, the load on a span during it.
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    const size = wide < 480 ? 12 : 14;
    c.font = `600 ${size}px Geist, ui-sans-serif, system-ui, "Segoe UI", Arial, sans-serif`;
    c.textAlign = "center"; c.textBaseline = "middle";
    const label = (text, x, y, color) => {
      const w = c.measureText(text).width + 10, px = (x - view.left) * scale, py = (view.top - y) * scale;
      c.fillStyle = "#ffffffe6"; c.beginPath(); c.roundRect(px - w / 2, py - size / 2 - 3, w, size + 6, 4); c.fill();
      c.fillStyle = color; c.fillText(text, px, py + 0.5);
    };
    for (const span of design.spans) {
      const x = (span.left + span.right) / 2, y = at(design.pieces[span.pieces[0]].path, 0)[1] - 0.24 - (size * 0.5 + 9) / scale;
      const gone = broken(span), load = span.load[frame] || 0;
      if (time === 0) label(`${(span.right - span.left).toFixed(1)} m`, x, y, "#0f1722");
      else if (gone) label("broke", x, y, BREAK_COLOR);
      else if (load > 0.05) label(`${Math.round(load * 100)}%`, x, y, load > 0.9 ? BREAK_COLOR : HOLD_COLOR);
    }
  }

  const drawAll = () => cards.forEach(draw);

  function why(design) {
    const b = design.breaks[0];
    if (design.held) return `Cost ${number(design.cost)}, score ${design.score}`;
    if (!b) return `The crate did not reach the flag, score ${design.score}`;
    const kn = (n) => (n / 1000).toFixed(1);
    if (b.reason === "bent") return `A ${b.span_m.toFixed(1)} m span bent at ${kn(b.moment_nm)} of ${kn(b.strength_nm)} kN·m, score ${design.score}`;
    if (b.reason === "tipped") return `The crate tipped a beam past its support, score ${design.score}`;
    return `A beam had no support at one end, score ${design.score}`;
  }

  function reveal() {
    let hits = 0, calls = 0;
    for (const card of cards) {
      const { design } = card;
      card.text.replaceChildren(el("b", { textContent: `${design.by}, ${design.note}` }), el("span", { textContent: why(design) }));
      card.side.replaceChildren(el("div", { className: design.held ? "verdict" : "verdict broke", textContent: design.held ? "Held" : "Broke" }));
      if (card.guess === null) continue;
      calls += 1;
      if (card.guess === design.held) hits += 1;
    }
    if (!counted) { right += hits; asked += calls; counted = true; }
    const last = index === data.rounds.length - 1;
    $("status").textContent = calls ? `${hits} of ${calls} right${last && asked > calls ? `, ${right} of ${asked} over all valleys` : ""}` : "";
    $("lesson").textContent = round.lesson || ""; $("lesson").hidden = !round.lesson;
    $("next").hidden = false;
    $("next").textContent = last ? "Start again" : "Next valley";
    $("next").className = "main"; $("run").className = "";
  }

  function seek(t) {
    time = Math.max(0, Math.min(t, END));
    $("time").value = time / END;
    drawAll();
  }

  function stop() { cancelAnimationFrame(playing); playing = null; }

  function run() {
    stop();
    ran = true;
    $("time").hidden = false; $("run").textContent = "Run again";
    cards.forEach((card) => card.side.querySelectorAll("button").forEach((b) => (b.disabled = true)));
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) { seek(END); reveal(); return; }
    $("grid").scrollIntoView({ block: "nearest" });
    const start = performance.now();
    const tick = (now) => {
      seek((now - start) / 1000);
      if (time < END) playing = requestAnimationFrame(tick);
      else { playing = null; reveal(); }
    };
    seek(0.001);
    playing = requestAnimationFrame(tick);
  }

  function load(n) {
    stop();
    index = n; round = data.rounds[n]; ran = counted = false;
    const timber = data.beams.wood, steel = data.beams.steel;
    const facts = [
      ["Crate", `${number(round.crate_kg)} kg`],
      ["Timber", `costs ${timber.cost} per meter, breaks at a bending moment of ${timber.strength_knm} kN·m`],
      ["Steel", `costs ${steel.cost} per meter, breaks at ${steel.strength_knm} kN·m`],
      ["River", "no column may stand in it"],
      ["Lowest cost", `${number(round.cheapest)} is the reference`],
    ];
    $("facts").replaceChildren(...facts.flatMap(([k, v]) => [el("dt", { textContent: k }), el("dd", { textContent: v })]));
    cards = round.designs.map((design, i) => {
      const letter = "ABCD"[i];
      const kinds = design.spans.map((s) => `${NAMES[design.pieces[s.pieces[0]].material].toLowerCase()} ${(s.right - s.left).toFixed(1)} m`).join(", ");
      const card = { design, guess: null, canvas: el("canvas", { ariaLabel: `Bridge ${letter}. Deck spans from left to right: ${kinds}.` }) };
      card.canvas.setAttribute("role", "img");
      card.text = el("div", {}, el("b", { textContent: `Bridge ${letter}` }), el("span", { textContent: `Cost ${number(design.cost)}` }));
      const pick = (holds, text) => {
        const button = el("button", { type: "button", textContent: text, ariaLabel: `Bridge ${letter} ${text.toLowerCase()}` });
        button.setAttribute("aria-pressed", "false");
        button.onclick = () => {
          card.guess = holds;
          for (const b of card.side.querySelectorAll("button")) b.setAttribute("aria-pressed", String(b === button));
        };
        return button;
      };
      card.side = el("div", {}, el("div", { className: "guess" }, pick(true, "Holds"), pick(false, "Breaks")));
      card.node = el("article", {}, card.canvas, el("div", { className: "row" }, card.text, card.side));
      return card;
    });
    $("grid").replaceChildren(...cards.map((card) => card.node));
    $("time").hidden = $("next").hidden = $("lesson").hidden = true;
    $("run").textContent = "Run the physics"; $("run").className = "main";
    $("status").textContent = `Valley ${n + 1} of ${data.rounds.length}`;
    seek(0);
  }

  $("run").onclick = run;
  $("next").onclick = () => {
    const n = (index + 1) % data.rounds.length;
    if (n === 0) right = asked = 0;
    load(n);
    window.scrollTo({ top: 0 });
  };
  $("time").oninput = (event) => { stop(); if (ran) reveal(); seek(event.target.value * END); };
  $("copy").onclick = async () => {
    try { await navigator.clipboard.writeText($("cmd").textContent); $("copy").textContent = "Copied"; }
    catch { getSelection().selectAllChildren($("cmd")); }
  };
  const sizes = new ResizeObserver(() => data && drawAll());
  sizes.observe($("grid"));

  fetch("rounds.json").then((r) => {
    if (!r.ok) throw new Error(`rounds.json: ${r.status}`);
    return r.json();
  }).then((loaded) => {
    data = loaded;
    load(0);
    // For scripts/record_comparison.py, which draws the page frame by frame.
    window.demo = { load, seek, reveal, end: END };
  }).catch((error) => { $("status").textContent = `The recorded runs did not load (${error.message}).`; });
}
