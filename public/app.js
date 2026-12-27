const $ = (id) => document.getElementById(id);
const safe = (v) => String(v ?? "");
let session = null;
try {
  session = JSON.parse(localStorage.getItem("krikbuzz-session") || "null");
} catch {}
let match = null,
  lastSeq = 0,
  currentInning = 0,
  deliveries = [],
  messages = [],
  predictions = [],
  socket = null,
  reconnectTimer = null,
  retry = 500,
  signup = false;
const cacheKey = "krikbuzz-score";
const setText = (id, v) => ($(id).textContent = safe(v));
const status = (id, v, error = false) => {
  setText(id, v);
  $(id).classList.toggle("error", error);
};
function node(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = safe(text);
  return el;
}
async function api(path, { method = "GET", body, auth = true } = {}) {
  const res = await fetch(path, {
    method,
    headers: {
      ...(body ? { "Content-Type": "application/json" } : {}),
      ...(auth && session?.token ? { Authorization: "Bearer " + session.token } : {}),
    },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  let data;
  try {
    data = await res.json();
  } catch {
    data = { detail: "Unexpected server response" };
  }
  if (!res.ok)
    throw new Error(
      typeof data.detail === "string" ? data.detail : "Check the input and try again",
    );
  return data;
}
const root = "/api/matches/demo";
let replaying = false,
  renderScheduled = false,
  coachTimer = null,
  radarTimer = null,
  radarInFlight = false,
  radarSeq = -1,
  coachSeq = -1,
  coachRequest = 0,
  recapRange = null,
  recapRequest = 0,
  recoveredFromCache = false,
  connectedOnce = false;
const svgNS = "http://www.w3.org/2000/svg";
function svg(tag, attrs) {
  const el = document.createElementNS(svgNS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, safe(v));
  return el;
}
function renderMomentum(d) {
  if (d.asOfSeq < radarSeq) return;
  radarSeq = d.asOfSeq;
  $("radar-value").replaceChildren(
    document.createTextNode(d.points.length ? String(d.index) : "—"),
    node("span", null, "/100"),
  );
  setText("radar-label", d.label);
  $("meter-fill").style.left = d.index + "%";
  status(
    "momentum-reason",
    d.explanation +
      (d.source === "llm" ? " · AI-selected evidence" : " · deterministic indicator") +
      " · #" +
      d.asOfSeq,
  );
  const chart = $("momentum-chart");
  chart.replaceChildren();
  const title = svg("title", {});
  title.textContent =
    "Momentum radar: " + d.label + ", " + d.index + " of 100, as of delivery " + d.asOfSeq;
  chart.append(title);
  const X = 640,
    Y = 130,
    m = 15,
    w = X - m * 2,
    h = Y - m * 2,
    y = (v) => m + ((100 - v) / 100) * h;
  chart.append(
    svg("rect", { x: m, y: m, width: w, height: h / 2, fill: "#1b3c2e", opacity: ".35" }),
    svg("rect", { x: m, y: m + h / 2, width: w, height: h / 2, fill: "#492738", opacity: ".32" }),
  );
  for (const line of [0, 25, 50, 75, 100])
    chart.append(
      svg("line", {
        x1: m,
        y1: y(line),
        x2: X - m,
        y2: y(line),
        stroke: line === 50 ? "#a4adbc" : "#293c51",
        "stroke-dasharray": line === 50 ? "5 5" : "2 5",
        "stroke-width": 1,
      }),
    );
  if (d.points.length) {
    const x = (i) => (d.points.length === 1 ? X / 2 : m + (i * w) / (d.points.length - 1));
    const coords = d.points.map((p, i) => x(i) + "," + y(p.index)).join(" ");
    chart.append(
      svg("polyline", {
        points: coords,
        fill: "none",
        stroke: "#75efad",
        "stroke-width": "3",
        "stroke-linejoin": "round",
        "stroke-linecap": "round",
      }),
    );
    d.points.forEach((p, i) => {
      const relevant = p.event === "W" || p.event === "6" || i === d.points.length - 1;
      if (relevant) {
        const dot = svg("circle", {
          cx: x(i),
          cy: y(p.index),
          r: p.event === "W" ? 4 : 3.5,
          fill: p.event === "W" ? "#ff9eba" : p.event === "6" ? "#c4b5ff" : "#75efad",
        });
        const hint = svg("title", {});
        hint.textContent = "Delivery #" + p.seq + " (" + p.event + "): " + p.index;
        dot.append(hint);
        chart.append(dot);
      }
    });
  }
  const turns = $("momentum-turns");
  turns.replaceChildren();
  for (const t of d.turningPoints) {
    const chip = node("span", "highlight-chip");
    chip.append(
      node("b", null, (t.delta > 0 ? "+" : "") + t.delta + " pts · "),
      document.createTextNode("Over " + t.over + "." + t.ball + " (" + t.event + ") • #" + t.seq),
    );
    turns.append(chip);
  }
  refreshWhatIfChoices(d);
}

let whatIfKey = "", whatIfPending = false;
function refreshWhatIfChoices(d) {
  const sel = $("whatif-seq");
  if (!sel) return;
  const prior = sel.value;
  const eligible = new Map();
  for (const p of [...d.turningPoints, ...d.points.slice(-8).reverse()]) {
    if (p.legal && !eligible.has(p.seq)) eligible.set(p.seq, p);
  }
  const choices = [...eligible.values()];
  const key = choices.map(p => p.seq).join(",");
  if (key === whatIfKey) return;
  whatIfKey = key;
  // Do not disrupt native select interaction while the match advances.
  const focused = document.activeElement === sel;
  if (focused && prior) { whatIfKey = ""; return; }
  sel.replaceChildren();
  if (!choices.length) {
    sel.append(new Option("Waiting for a legal ball…", ""));
  } else {
    for (const p of choices) sel.append(new Option(
      "Over " + p.over + "." + p.ball + " • " + p.event + " • #" + p.seq, String(p.seq)
    ));
    if (eligible.has(Number(prior))) sel.value = prior;
  }
  sel.disabled = !choices.length;
  $("whatif-run").disabled = !choices.length || whatIfPending;
}
const signedDelta = (n) => (n > 0 ? "+" : "") + n;
$("whatif-form").onsubmit = async (event) => {
  event.preventDefault();
  const seq = $("whatif-seq").value;
  if (!seq || whatIfPending) return;
  whatIfPending = true;
  const outcome = $("whatif-outcome").value;
  const btn = $("whatif-run");
  btn.disabled = true;
  status("whatif-status", "Calculating the recorded snapshot…");
  try {
    const d = await api(root + "/what-if?seq=" + encodeURIComponent(seq) + "&outcome=" + encodeURIComponent(outcome));
    const cards = $("whatif-cards");
    cards.replaceChildren();
    for (const [label, snapshot] of [
      ["Actual · " + d.actualEvent, d.actual],
      ["What if · " + d.alternativeEvent, d.hypothetical]
    ]) {
      const card = node("div", "whatif-metric");
      card.append(node("span", "small-label", label),
        node("strong", null, d.team + " " + snapshot.score.runs + "/" + snapshot.score.wickets),
        node("p", "hint", snapshot.score.runRate + " RPO · Momentum " + snapshot.momentum + "/100"));
      if (snapshot.chase) {
        const chase = snapshot.chase;
        card.append(node("p", "hint", chase.runsNeeded + " needed from " + chase.ballsRemaining +
          " balls" + (chase.requiredRunRate !== null ? " · RRR " + chase.requiredRunRate : " · " + chase.state)));
      }
      cards.append(card);
    }
    $("whatif-results").hidden = false;
    status("whatif-status", "Pinned to delivery #" + d.asOfSeq + " · " + d.batter + " vs " + d.bowler);
    setText("whatif-delta", signedDelta(d.delta.runs) + " runs · " + signedDelta(d.delta.wickets) +
      " wickets · " + signedDelta(d.delta.momentum) + " momentum points");
    setText("whatif-assumption", d.assumption);
  } catch (e) {
    $("whatif-results").hidden = true;
    status("whatif-status", e.message, true);
  } finally {
    whatIfPending = false;
    btn.disabled = !$("whatif-seq").value;
  }
};
async function loadMomentum(explain = false) {
  if (radarInFlight && !explain) return;
  if (!explain) radarInFlight = true;
  try {
    const d = await api(root + "/momentum" + (explain ? "?explain=true" : ""));
    if (explain) {
      $("momentum-ai-answer").hidden = false;
      status(
        "momentum-ai-answer",
        (d.source === "llm" ? "AI-selected evidence: " : "Evidence snapshot: ") +
          d.explanation +
          " · delivery #" +
          d.asOfSeq,
      );
    } else renderMomentum(d);
  } catch (e) {
    if (explain) {
      $("momentum-ai-answer").hidden = false;
      status("momentum-ai-answer", e.message, true);
    } else status("momentum-reason", e.message, true);
  } finally {
    if (!explain) radarInFlight = false;
  }
}
function scheduleMomentum() {
  clearTimeout(radarTimer);
  radarTimer = setTimeout(() => loadMomentum(), 180);
}
$("momentum-ai").onclick = async () => {
  const btn = $("momentum-ai");
  btn.disabled = true;
  btn.textContent = "Analyzing…";
  try {
    await loadMomentum(true);
  } finally {
    btn.disabled = false;
    btn.textContent = "✦ Explain swing";
  }
};
async function showRecap(since, until, mode = "recent", explain = false) {
  if (until <= since) return;
  const ticket = ++recapRequest;
  recapRange = { since, until, mode };
  $("recap-ai").disabled = true;
  status(
    "recap-label",
    mode === "missed" ? "Replaying missed deliveries…" : "Calculating recent delivery recap…",
  );
  try {
    const d = await api(
      root + "/recap?since=" + since + "&until=" + until + (explain ? "&explain=true" : ""),
    );
    if (ticket !== recapRequest) return;
    $("recap-data").hidden = false;
    status(
      "recap-label",
      (mode === "missed"
        ? "Welcome back! " + d.deliveries + " deliveries happened while you were away."
        : "Recent match snapshot · " + d.deliveries + " deliveries") +
        " · #" +
        (d.fromSeq + 1) +
        "–#" +
        d.throughSeq,
    );
    const metrics = $("recap-metrics");
    metrics.replaceChildren();
    for (const [k, v] of [
      ["RUNS", d.runs],
      ["WICKETS", d.wickets],
      ["FOURS", d.fours],
      ["SIXES", d.sixes],
    ]) {
      const box = node("div", "metric-cell");
      box.append(node("span", "small-label", k), node("strong", null, v));
      metrics.append(box);
    }
    status(
      "recap-summary",
      d.summary +
        (d.topBatter
          ? " Top bat runs in this span: " +
            d.topBatter.names.join(", ") +
            " (" +
            d.topBatter.runs +
            ")."
          : "") +
        (d.source === "llm" ? " · AI-selected evidence" : ""),
    );
    const hl = $("recap-highlights");
    hl.replaceChildren();
    for (const h of d.highlights) {
      const item = node("span", "highlight-chip");
      item.append(node("b", null, h.kind + " · #" + h.seq + " "), document.createTextNode(h.text));
      hl.append(item);
    }
    $("recap-ai").disabled = false;
  } catch (e) {
    if (ticket === recapRequest) status("recap-label", e.message, true);
  } finally {
    if (ticket === recapRequest) $("recap-ai").disabled = false;
  }
}
$("recap-demo").onclick = () => {
  if (lastSeq > 0) showRecap(Math.max(0, lastSeq - 12), lastSeq, "recent");
};
$("recap-ai").onclick = () => {
  if (recapRange) showRecap(recapRange.since, recapRange.until, recapRange.mode, true);
};
async function loadCoach() {
  const ticket = ++coachRequest;
  try {
    const d = await api(root + "/prediction-coach");
    if (ticket !== coachRequest || d.asOfSeq < coachSeq) return;
    coachSeq = d.asOfSeq;
    status(
      "coach-sample",
      d.sampleSize +
        " completed simulated overs · " +
        (d.sampleContext || "historical sample") +
        ". Not a future guarantee.",
    );
    const el = $("coach-bars");
    el.replaceChildren();
    for (const p of d.probabilities) {
      const box = node("div", "coach-bar");
      const head = node("div", "coach-bar-head");
      head.append(
        node("span", null, p.bucket + " runs · " + p.count + " overs"),
        node("span", null, Math.round(p.probability * 100) + "%"),
      );
      const track = node("div", "coach-bar-track");
      track.setAttribute("role", "meter");
      track.setAttribute("aria-label", p.bucket + " runs");
      track.setAttribute("aria-valuemin", "0");
      track.setAttribute("aria-valuemax", "100");
      track.setAttribute("aria-valuenow", Math.round(p.probability * 100));
      const fill = node("div", "coach-bar-fill");
      fill.style.width = p.probability * 100 + "%";
      track.append(fill);
      box.append(head, track);
      el.append(box);
    }
    status("coach-advice", d.advice);
    const personal = $("coach-personal");
    personal.replaceChildren();
    if (d.personal) {
      const p = d.personal;
      personal.append(
        node(
          "strong",
          null,
          p.scored ? p.accuracy + "% exact · " + p.scored + " scored" : "Your coaching profile",
        ),
        node(
          "p",
          null,
          p.scored
            ? "Too low: " + p.tooLow + " · Too high: " + p.tooHigh + " · Adjacent: " + p.adjacent
            : "No scored predictions yet.",
        ),
        node("p", null, p.tip),
      );
    } else
      personal.append(
        node("p", null, "Sign in to see your prediction accuracy and directional bias."),
      );
  } catch (e) {
    if (ticket === coachRequest) status("coach-advice", e.message, true);
  }
}

function ballChip(b) {
  return node(
    "span",
    "ball " +
      (b.event === "W"
        ? "wicket"
        : b.event === "6"
          ? "six"
          : b.event === "4"
            ? "boundary"
            : !b.legal
              ? "extra"
              : ""),
    b.event,
  );
}
function renderScore(b) {
  const s = b.score;
  setText("score", s.runs + "/" + s.wickets);
  setText("overs", s.overs + " overs");
  setText("rr", Number(s.runRate).toFixed(2));
  setText("legal", s.legalBalls + " legal balls");
  setText("team-name", b.team);
  setText("team-short", b.teamShort);
  setText(
    "innings",
    "Match " + Math.ceil(b.innings / 2) + " · Innings " + (((b.innings - 1) % 2) + 1),
  );
  $("progress").style.width =
    Math.min(100, (s.legalBalls / (match?.oversPerInnings || 5) / 6) * 100) + "%";
  setText("latest", b.commentary || "Delivery recorded");
  setText("seq", "SEQ " + (b.seq ?? b.lastSeq ?? "—"));
  const chase = $("chase-line");
  chase.hidden = !b.chase && !b.matchResult;
  if (b.matchResult) chase.textContent = b.matchResult;
  else if (b.chase)
    chase.textContent =
      "Need " +
      b.chase.runsNeeded +
      " from " +
      b.chase.ballsRemaining +
      " · target " +
      b.chase.target;
}
function target(b) {
  return b.inningsComplete || b.over >= (match?.oversPerInnings || 5)
    ? { innings: b.innings + 1, over: 1 }
    : { innings: b.innings, over: b.over + 1 };
}
function renderPrediction() {
  const t = match?.nextPrediction;
  if (!t) {
    setText("predict-label", "Waiting for the next over…");
    return;
  }
  setText(
    "predict-label",
    "Match " +
      Math.ceil(t.innings / 2) +
      " · Innings " +
      (((t.innings - 1) % 2) + 1) +
      " · Over " +
      t.over +
      " (next)",
  );
  const picked = predictions.find((p) => p.innings === t.innings && p.over === t.over);
  document.querySelectorAll("[data-bucket]").forEach((el) => {
    el.disabled = Boolean(picked);
    el.classList.toggle("picked", picked?.bucket === el.dataset.bucket);
  });
  status(
    "predict-hint",
    picked
      ? "Locked in: " + picked.bucket + " runs. Results after over ends."
      : session
        ? "10 points exact · 3 adjacent. Choose your bucket."
        : "10 points exact · 3 adjacent. Sign in to play.",
  );
}
function renderFeed() {
  const el = $("feed");
  el.replaceChildren();
  if (!deliveries.length) el.append(node("p", "empty", "Waiting for the live match…"));
  for (const b of deliveries.slice(-60).reverse()) {
    const item = node("article", "feed-item");
    item.append(node("span", "over-label", b.over + "." + b.ball), ballChip(b));
    const detail = node("div");
    detail.append(
      node("strong", null, b.commentary || "Delivery recorded"),
      node(
        "p",
        "feed-meta",
        "Innings " +
          b.innings +
          " · " +
          b.teamShort +
          " " +
          b.score.runs +
          "/" +
          b.score.wickets +
          " · #" +
          b.seq +
          (b.commentarySource === "llm" ? " · AI" : ""),
      ),
    );
    item.append(detail);
    el.append(item);
  }
  setText("feed-count", lastSeq + " deliveries");
  const r = $("recent");
  r.replaceChildren(
    ...deliveries
      .filter((b) => b.innings === currentInning)
      .slice(-6)
      .map(ballChip),
  );
}
function applyBall(b) {
  if (!Number.isInteger(b.seq) || b.seq <= lastSeq) return;
  if (b.seq !== lastSeq + 1 && lastSeq !== 0) {
    setConnection("Replaying missed balls", false);
    socket?.close();
    return;
  }
  lastSeq = b.seq;
  currentInning = b.innings;
  deliveries.push(b);
  deliveries = deliveries.slice(-100);
  match = { ...match, nextPrediction: target(b), lastSeq: b.seq };
  if (!replaying) {
    queueRender();
    scheduleMomentum();
    if (b.overComplete || b.inningsComplete) scheduleCoach();
  }
}
function queueRender() {
  if (renderScheduled) return;
  renderScheduled = true;
  requestAnimationFrame(() => {
    renderScheduled = false;
    const b = deliveries.at(-1);
    if (b) {
      renderScore(b);
      renderFeed();
      renderPrediction();
      try {
        localStorage.setItem(
          cacheKey,
          JSON.stringify({ ball: b, deliveries: deliveries.slice(-30) }),
        );
      } catch {}
    }
  });
}
function scheduleCoach() {
  clearTimeout(coachTimer);
  coachTimer = setTimeout(() => loadCoach(), 250);
}
function applySnapshot(p) {
  deliveries = Array.isArray(p.recentBalls) ? p.recentBalls : [];
  lastSeq = p.throughSeq;
  currentInning = p.latestBall?.innings ?? 0;
  if (p.latestBall) {
    match = { ...match, nextPrediction: target(p.latestBall), lastSeq };
  }
  if (p.reset) {
    predictions = [];
    recoveredFromCache = false;
  }
}
function setConnection(t, online) {
  setText("connection", t);
  $("connection").classList.toggle("online", online);
}
function handle(e) {
  let p;
  try {
    p = JSON.parse(e.data);
  } catch {
    return;
  }
  if (p.type === "ball") applyBall(p);
  if (p.type === "snapshot") applySnapshot(p);
  if (p.type === "replay_complete") {
    replaying = false;
    queueRender();
    if (p.count > 0 && (recoveredFromCache || connectedOnce))
      showRecap(p.fromSeq, p.throughSeq, "missed");
    recoveredFromCache = false;
    connectedOnce = true;
    scheduleMomentum();
    scheduleCoach();
    loadBoard();
    loadChat();
    setConnection("Connected · LIVE", true);
  }
  if (p.type === "commentary") {
    const b = deliveries.find((x) => x.seq === p.seq);
    if (b) {
      b.commentary = p.commentary;
      b.commentarySource = p.source;
      renderFeed();
      if (b.seq === lastSeq) setText("latest", b.commentary);
    }
  }
  if (p.type === "leaderboard") {
    renderBoard(p.leaderboard);
    loadPredictions().catch(() => {});
    scheduleCoach();
  }
  if (p.type === "chat") {
    addMessage(p.message);
  }
}
function connect() {
  clearTimeout(reconnectTimer);
  if (socket && (socket.readyState === 0 || socket.readyState === 1)) return;
  const proto = location.protocol === "https:" ? "wss" : "ws";
  replaying = true;
  socket = new WebSocket(
    proto +
      "://" +
      location.host +
      "/ws?matchId=demo&since=" +
      lastSeq +
      "&sync=true&maxReplay=120",
  );
  socket.onopen = () => {
    retry = 500;
    setConnection("Synchronizing…", false);
  };
  socket.onmessage = handle;
  socket.onerror = () => socket?.close();
  socket.onclose = () => {
    setConnection("Reconnecting…", false);
    reconnectTimer = setTimeout(connect, retry);
    retry = Math.min(retry * 2, 10000);
  };
}
function renderBoard(list) {
  const el = $("board");
  el.replaceChildren();
  if (!list?.length) {
    el.append(node("p", "empty", "No predictions scored yet."));
    return;
  }
  list.slice(0, 10).forEach((p, i) => {
    const div = node("div", "ranking");
    div.append(
      node("span", "rank", "#" + (i + 1)),
      node("span", null, p.name),
      node("strong", null, p.points + " pts"),
    );
    el.append(div);
  });
}
async function loadBoard() {
  try {
    renderBoard((await api(root + "/leaderboard")).leaderboard);
  } catch (e) {
    $("board").replaceChildren(node("p", "empty", e.message));
  }
}
function addMessage(m) {
  if (messages.some((x) => x.id === m.id)) return;
  messages.push(m);
  messages.sort((a, b) => a.id - b.id);
  messages = messages.slice(-100);
  renderMessages();
}
function renderMessages() {
  const el = $("messages");
  el.replaceChildren();
  if (!messages.length) {
    el.append(node("p", "empty", "Start the conversation."));
    return;
  }
  for (const m of messages) {
    const box = node("div", "message");
    const info = node("div");
    const who = node("strong", null, m.name);
    const time = node(
      "time",
      null,
      new Date(m.created * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
    );
    info.append(who, time, node("p", null, m.text));
    box.append(node("span", "avatar", m.name.slice(0, 1).toUpperCase()), info);
    el.append(box);
  }
  el.scrollTop = el.scrollHeight;
}
async function loadChat() {
  try {
    const initial = (await api(root + "/chat")).messages;
    const combined = new Map([...initial, ...messages].map((m) => [m.id, m]));
    messages = [...combined.values()].sort((a, b) => a.id - b.id).slice(-100);
    renderMessages();
  } catch {}
}
async function loadPredictions() {
  if (!session) {
    predictions = [];
    renderPrediction();
    return;
  }
  try {
    predictions = (await api(root + "/predictions/me")).predictions;
    renderPrediction();
  } catch {}
}
function showAuth() {
  $("auth-dialog").showModal();
  $("email").focus();
}
function switchAuth(next) {
  signup = next;
  $("name-label").hidden = !signup;
  $("name").required = signup;
  $("password").autocomplete = signup ? "new-password" : "current-password";
  $("login-tab").classList.toggle("selected", !signup);
  $("signup-tab").classList.toggle("selected", signup);
  setText("auth-status", "");
}
$("login-tab").onclick = () => switchAuth(false);
$("signup-tab").onclick = () => switchAuth(true);
$("close-auth").onclick = () => $("auth-dialog").close();
function renderAccount() {
  setText("account", session ? session.user.name + " · Log out" : "Sign in ↗");
}
$("account").onclick = async () => {
  if (!session) showAuth();
  else if (confirm("Sign out of Krikbuzz Live?")) {
    try {
      await api("/api/auth/logout", { method: "POST" });
    } catch (e) {
      alert("Server sign-out could not be confirmed; clearing local session.");
    }
    session = null;
    localStorage.removeItem("krikbuzz-session");
    renderAccount();
    loadPredictions();
    loadCoach();
  }
};
$("auth-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const button = e.submitter;
  button.disabled = true;
  status("auth-status", "Signing in…");
  try {
    session = await api("/api/auth/" + (signup ? "signup" : "login"), {
      method: "POST",
      auth: false,
      body: {
        email: $("email").value,
        password: $("password").value,
        ...(signup ? { name: $("name").value } : {}),
      },
    });
    localStorage.setItem("krikbuzz-session", JSON.stringify(session));
    renderAccount();
    $("password").value = "";
    $("auth-dialog").close();
    loadPredictions();
    loadCoach();
  } catch (err) {
    status("auth-status", err.message, true);
  } finally {
    button.disabled = false;
  }
});
document.querySelectorAll("[data-bucket]").forEach(
  (btn) =>
    (btn.onclick = async () => {
      if (!session) {
        showAuth();
        return;
      }
      const t = match?.nextPrediction;
      if (!t) return;
      btn.disabled = true;
      status("predict-hint", "Saving prediction…");
      try {
        const response = await api(root + "/predictions", {
          method: "POST",
          body: { ...t, bucket: btn.dataset.bucket },
        });
        predictions.push(response.prediction);
        renderPrediction();
        loadBoard();
      } catch (e) {
        btn.disabled = false;
        status("predict-hint", e.message, true);
      }
    }),
);
$("chat-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!session) {
    showAuth();
    return;
  }
  const btn = e.submitter;
  btn.disabled = true;
  status("chat-status", "Checking message…");
  try {
    const r = await api(root + "/chat", { method: "POST", body: { text: $("chat-text").value } });
    addMessage(r.message);
    $("chat-text").value = "";
    status("chat-status", "Message sent.");
  } catch (err) {
    status("chat-status", err.message, true);
  } finally {
    btn.disabled = false;
  }
});
$("ask-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = e.submitter;
  btn.disabled = true;
  status("answer", "Checking stored match deliveries…");
  try {
    const r = await api(root + "/ask", { method: "POST", body: { question: $("question").value } });
    status("answer", r.answer + " · As of delivery #" + r.asOfSeq);
  } catch (err) {
    status("answer", err.message, true);
  } finally {
    btn.disabled = false;
  }
});
document.querySelectorAll(".suggestions button").forEach(
  (btn) =>
    (btn.onclick = () => {
      $("question").value = btn.textContent;
      $("ask-form").requestSubmit();
    }),
);
async function init() {
  renderAccount();
  try {
    const saved = JSON.parse(localStorage.getItem(cacheKey) || "null");
    if (saved?.ball) {
      recoveredFromCache = true;
      lastSeq = saved.ball.seq;
      currentInning = saved.ball.innings;
      deliveries = saved.deliveries;
      renderScore(saved.ball);
      renderFeed();
      setConnection("Cached · connecting", false);
    }
  } catch {}
  try {
    match = (await api("/api/matches")).matches[0];
    setText(
      "ai-status",
      match.aiEnabled
        ? "AI provider configured · verification pending"
        : "AI fallback mode · provider not configured",
    );
    if (match.aiEnabled)
      api("/api/ai/status")
        .then((d) => setText("ai-status", "Provider " + d.model + " · " + d.requests.lastResult))
        .catch(() => {});
    if (!lastSeq) {
      lastSeq = Math.max(0, match.lastSeq - 35);
      replaying = true;
      const history = await api(root + "/balls?since=" + lastSeq);
      history.balls.forEach(applyBall);
      replaying = false;
      queueRender();
    } else if (lastSeq > match.lastSeq) {
      lastSeq = 0;
      deliveries = [];
      recoveredFromCache = false;
    }
    if (!deliveries.length) renderScore({ ...match, seq: match.lastSeq });
    renderPrediction();
    loadBoard();
    loadChat();
    loadPredictions();
    scheduleMomentum();
    scheduleCoach();
  } catch (e) {
    setConnection("Offline · reconnecting", false);
    status("answer", "Waiting for the live service. Cached score may be shown.");
  }
  connect();
}
init();
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
