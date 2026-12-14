const $ = id => document.getElementById(id);
const player = $("player");
const JSONH = { "Content-Type": "application/json" };

let token = localStorage.getItem("ep_token");
let me = null, registering = false;
let lectures = [], segs = [], current = null, activeIdx = -1;
let cardsList = [], cardIdx = 0;
let cardsDeck = [], cardsKnown = 0, cardFlipped = false, cardHinted = false;
let quizIndex = 0, quizAnswered = 0, quizCorrect = 0;
let flipCurrentCard = null, stepCurrentCard = null;
let uploadJobs = [];

const fmt = s => { s = Math.floor(s); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };
const shortName = file => file.replace(/^[0-9a-f]{8}_/, "");
function errText(d, fallback) { return d && typeof d.detail === "string" ? d.detail : fallback; }

async function api(path, opts = {}) {
  opts.headers = Object.assign({}, opts.headers, token ? { Authorization: "Bearer " + token } : {});
  const r = await fetch(path, opts);
  if (r.status === 401) { logout(); throw new Error("Please log in again."); }
  return r;
}

async function logout() {
  try { await fetch("/auth/logout", { method: "POST" }); } catch (_) {}
  localStorage.removeItem("ep_token");
  location.reload();
}
$("logout").onclick = logout;

/* ---------- Continue where you left off (localStorage) ---------- */
function lastKey() { return me ? "ep_last_" + me.username : "ep_last"; }

function saveProgress() {
  if (!me || !current || !player.currentTime) return;
  localStorage.setItem(lastKey(), JSON.stringify({
    file: current.file, course: current.course, time: Math.floor(player.currentTime),
  }));
}

function readProgress() {
  try {
    const raw = localStorage.getItem(lastKey());
    return raw ? JSON.parse(raw) : null;
  } catch (_) { return null; }
}

/* ---------- Views: Home vs Lecture vs Faculty ---------- */
function showHome() {
  $("homeView").hidden = false;
  $("lectureView").hidden = true;
  $("facultyView").hidden = true;
  $("revisionView").hidden = true;
  $("lecturePicker").hidden = true;
  closeLecturePicker();
  $("homeBtn").classList.add("active");
  $("revisionBtn").classList.remove("active");
  $("facultyBtn").classList.remove("active");
  renderHome();
}

function showLectureView() {
  $("homeView").hidden = true;
  $("lectureView").hidden = false;
  $("facultyView").hidden = true;
  $("revisionView").hidden = true;
  $("lecturePicker").hidden = false;
  $("homeBtn").classList.remove("active");
  $("revisionBtn").classList.remove("active");
  $("facultyBtn").classList.remove("active");
}

function showRevisionView() {
  $("homeView").hidden = true;
  $("lectureView").hidden = true;
  $("facultyView").hidden = true;
  $("revisionView").hidden = false;
  $("lecturePicker").hidden = true;
  closeLecturePicker();
  $("homeBtn").classList.remove("active");
  $("revisionBtn").classList.add("active");
  $("facultyBtn").classList.remove("active");
  loadRevisionView();
}

function showFacultyView() {
  if (!me || me.role === "student") return;
  $("homeView").hidden = true;
  $("lectureView").hidden = true;
  $("facultyView").hidden = false;
  $("revisionView").hidden = true;
  $("lecturePicker").hidden = true;
  closeLecturePicker();
  $("homeBtn").classList.remove("active");
  $("revisionBtn").classList.remove("active");
  $("facultyBtn").classList.add("active");
  renderFacultyLectures();
  loadPending();
  loadFacultyInsights();
}

function lectureNotesCount(file) {
  if (!me) return 0;
  try {
    const raw = localStorage.getItem("ep_notes_" + me.username + "_" + file);
    return raw ? JSON.parse(raw).length : 0;
  } catch (_) { return 0; }
}

function renderHome(errorMsg = "", loading = false) {
  const status = $("homeStatus");
  const cont = $("continueCard");
  const due = $("dueCard");
  const listBox = $("coursesList");
  status.innerHTML = ""; cont.hidden = true; cont.innerHTML = ""; cont.className = "card continue";
  due.hidden = true; due.innerHTML = ""; listBox.innerHTML = "";
  listBox.className = "course-group";

  if (loading) {
    const p = document.createElement("p"); p.className = "empty"; p.textContent = "Loading your courses and lectures...";
    status.appendChild(p); return;
  }
  if (errorMsg) {
    const box = document.createElement("div"); box.className = "errbox";
    const span = document.createElement("span"); span.textContent = errorMsg;
    const btn = document.createElement("button"); btn.className = "btn-ghost"; btn.type = "button"; btn.textContent = "Retry";
    btn.onclick = loadLectures;
    box.appendChild(span); box.appendChild(btn); status.appendChild(box); return;
  }

  const byCourse = new Map();
  if (me && Array.isArray(me.courses)) {
    me.courses.forEach(c => { if (c) byCourse.set(c, []); });
  }
  lectures.forEach(l => {
    if (!byCourse.has(l.course)) byCourse.set(l.course, []);
    byCourse.get(l.course).push(l);
  });

  const head = document.createElement("div"); head.className = "home-head";
  const left = document.createElement("div");
  const welcome = document.createElement("h2");
  welcome.textContent = "Your courses";
  const sub = document.createElement("p"); sub.className = "home-sub";
  sub.textContent = byCourse.size + " course(s) · " + lectures.length + " lecture(s)";
  left.appendChild(welcome); left.appendChild(sub);
  head.appendChild(left);

  let filterInput = null;
  if (lectures.length > 1) {
    filterInput = document.createElement("input");
    filterInput.type = "search"; filterInput.className = "home-filter";
    filterInput.placeholder = "Filter lectures...";
    filterInput.setAttribute("aria-label", "Filter lectures");
    head.appendChild(filterInput);
  }
  status.appendChild(head);

  const saved = readProgress();
  const match = saved && lectures.find(l => l.file === saved.file);
  updateHero(byCourse, match, saved);

  api("/revision").then(r => r.ok ? r.json() : null).then(rev => {
    if (!rev || (!rev.due_count && !rev.mastery.length)) return;
    due.hidden = false;
    due.innerHTML = "";
    const row = document.createElement("div"); row.className = "lecture-item"; row.style.borderTop = "0"; row.style.padding = "0";
    const info = document.createElement("div"); info.className = "lecture-info";
    const title = document.createElement("strong");
    title.textContent = rev.due_count > 0
      ? "Due for revision: " + rev.due_count + " concept(s)"
      : "All caught up on revision";
    const sub = document.createElement("span"); sub.className = "note";
    sub.textContent = rev.mastery.length + " concept(s) tracked with SM-2";
    info.appendChild(title); info.appendChild(sub);
    const btn = document.createElement("button"); btn.className = "btn-ghost"; btn.type = "button";
    btn.textContent = rev.due_count > 0 ? "Review due items" : "View mastery";
    btn.onclick = showRevisionView;
    row.appendChild(info); row.appendChild(btn);
    due.appendChild(row);
  }).catch(() => {});

  if (!byCourse.size) {
    const p = document.createElement("p"); p.className = "empty";
    p.textContent = me && me.role !== "student"
      ? "No courses or lectures yet. Open Faculty to upload your first lecture."
      : "No courses or lectures yet. Ask your faculty to enrol you in a course.";
    listBox.appendChild(p); return;
  }

  const renderCourses = query => {
    listBox.innerHTML = "";
    const q = (query || "").trim().toLowerCase();
    let anyShown = false;

    byCourse.forEach((items, course) => {
      const filtered = q
        ? items.filter(l => shortName(l.file).toLowerCase().includes(q) || course.toLowerCase().includes(q))
        : items;
      if (q && !filtered.length) return;
      anyShown = true;

      const group = document.createElement("div"); group.className = "card course-group";
      const ch = document.createElement("div"); ch.className = "course-head";
      const title = document.createElement("h3"); title.className = "course-title"; title.textContent = course;
      const cnt = document.createElement("span"); cnt.className = "note";
      cnt.textContent = items.length + (items.length === 1 ? " lecture" : " lectures");
      ch.appendChild(title); ch.appendChild(cnt);
      group.appendChild(ch);

      if (!filtered.length) {
        const emp = document.createElement("p"); emp.className = "empty";
        emp.textContent = "No lectures uploaded in this course yet.";
        group.appendChild(emp);
      } else {
        const ul = document.createElement("div"); ul.className = "lecture-list";
        filtered.forEach(l => {
          const row = document.createElement("div"); row.className = "lecture-item";
          const info = document.createElement("div"); info.className = "lecture-info";
          const name = document.createElement("span"); name.className = "lecture-name"; name.textContent = shortName(l.file);
          const meta = document.createElement("div"); meta.className = "lecture-meta";
          const notesN = lectureNotesCount(l.file);
          const isLast = match && match.file === l.file && saved.time > 0;
          if (isLast) {
            const sp = document.createElement("span"); sp.textContent = "Last watched: " + fmt(saved.time);
            meta.appendChild(sp);
          }
          if (notesN > 0) {
            const sn = document.createElement("button"); sn.className = "linkbtn"; sn.type = "button";
            sn.textContent = notesN + (notesN === 1 ? " saved note" : " saved notes");
            sn.onclick = () => openLecture(l.file, 0, "tabNotes");
            meta.appendChild(sn);
          }
          info.appendChild(name);
          if (meta.children.length) info.appendChild(meta);

          const acts = document.createElement("div"); acts.className = "lecture-actions";
          const watchBtn = document.createElement("button"); watchBtn.className = "btn-ghost"; watchBtn.type = "button";
          watchBtn.textContent = l.kind === "lecture" ? "Watch" : "Read";
          watchBtn.onclick = () => openLecture(l.file);
          const askBtn = document.createElement("button"); askBtn.className = "cite"; askBtn.type = "button"; askBtn.textContent = "Ask";
          askBtn.onclick = () => openLecture(l.file, 0, "tabAsk");
          const quizBtn = document.createElement("button"); quizBtn.className = "cite"; quizBtn.type = "button"; quizBtn.textContent = "Quiz";
          quizBtn.onclick = () => openLecture(l.file, 0, "tabQuiz");
          acts.appendChild(watchBtn); acts.appendChild(askBtn); acts.appendChild(quizBtn);

          row.appendChild(info); row.appendChild(acts);
          ul.appendChild(row);
        });
        group.appendChild(ul);
      }
      listBox.appendChild(group);
    });

    if (!anyShown && q) {
      const emp = document.createElement("p"); emp.className = "empty";
      emp.textContent = "No lectures match '" + query.trim() + "'.";
      listBox.appendChild(emp);
    }
  };

  renderCourses("");
  if (filterInput) filterInput.addEventListener("input", () => renderCourses(filterInput.value));
}

async function openLecture(file, resumeAt = 0, tabId = "tabTranscript") {
  showLectureView();
  $("lectureSel").value = file;
  await chooseLecture();
  resetStudyViews(false);
  selectTab(tabId);
  if (resumeAt > 0) {
    if (player.readyState < 1) {
      await new Promise(resolve => player.addEventListener("loadedmetadata", resolve, { once: true }));
    }
    player.currentTime = resumeAt;
  }
}

/* ---------- Lecture loading & transcript ---------- */
async function loadLectures(selectFile) {
  renderHome("", true);
  try {
    const r = await api("/lectures");
    if (!r.ok) throw new Error("server returned " + r.status);
    lectures = await r.json();
  } catch (e) {
    renderHome("Could not load lectures: " + e.message);
    return;
  }

  const sel = $("lectureSel"), qf = $("qfile"), fgf = $("facGenFile");
  sel.innerHTML = "";
  if (qf) qf.innerHTML = "";
  if (fgf) fgf.innerHTML = "";
  lectures.forEach(l => {
    const label = l.course + ": " + shortName(l.file);
    const o = document.createElement("option"); o.value = l.file; o.textContent = label; o.dataset.course = l.course;
    sel.appendChild(o);
    [qf, fgf].forEach(target => {
      if (target) {
        const qo = document.createElement("option"); qo.value = l.file; qo.textContent = label; qo.dataset.course = l.course;
        target.appendChild(qo);
      }
    });
  });

  if (!lectures.length) {
    sel.innerHTML = "<option>No lectures yet</option>";
    renderAllPickers();
    current = null; segs = [];
    if (!$("facultyView").hidden) renderFacultyLectures(); else showHome();
    return;
  }
  renderAllPickers();
  if (!$("facultyView").hidden) {
    renderFacultyLectures();
  } else if (selectFile) {
    await openLecture(selectFile);
  } else {
    showHome();
  }
}

async function chooseLecture() {
  const sel = $("lectureSel");
  const opt = sel.options[sel.selectedIndex];
  syncLecturePicker();
  if (!opt || !opt.dataset.course) return;
  const meta = lectures.find(l => l.file === opt.value);
  const kind = meta ? (meta.kind || "lecture") : "lecture";
  current = { file: opt.value, course: opt.dataset.course, kind };
  $("videoTitle").textContent = current.course + ": " + shortName(current.file);
  $("videoStatus").textContent = kind === "lecture" ? "" : (kind === "pdf" ? "PDF document" : "Slide deck");
  if (kind === "lecture") {
    $("docStage").hidden = true;
    if ($("docOpenRaw")) $("docOpenRaw").hidden = true;
    player.hidden = false;
    player.src = "/media/" + encodeURIComponent(current.file);
  } else {
    player.pause();
    player.removeAttribute("src");
    player.load();
    player.hidden = true;
    $("docStage").hidden = false;
    if ($("docOpenRaw")) {
      $("docOpenRaw").href = "/media/" + encodeURIComponent(current.file);
      $("docOpenRaw").hidden = kind !== "pdf";
    }
    $("docCounter").textContent = "Loading...";
    $("docBody").textContent = "";
  }

  const box = $("transcriptList");
  const tl = $("timeline");
  $("tsearch").value = "";
  $("tmatch").textContent = "";
  box.innerHTML = "";
  tl.innerHTML = ""; tl.hidden = true;
  const loading = document.createElement("p"); loading.className = "empty"; loading.textContent = "Loading content...";
  box.appendChild(loading);

  try {
    const r = await api("/segments?file=" + encodeURIComponent(current.file));
    if (!r.ok) throw new Error("server returned " + r.status);
    segs = await r.json();
    box.innerHTML = "";
    if (!segs.length) {
      const p = document.createElement("p"); p.className = "empty"; p.textContent = "No segments for this material yet.";
      box.appendChild(p);
      if (kind !== "lecture") {
        $("docCounter").textContent = kind === "pdf" ? "PDF document" : "Slide deck";
        $("docBody").textContent = "No readable text found in this file.";
        $("docPrev").disabled = true; $("docNext").disabled = true;
      }
    } else {
      tl.hidden = segs.length <= 1;
      segs.forEach((s, i) => {
        const d = document.createElement("div"); d.className = "seg"; d.id = "seg" + i; d.tabIndex = 0;
        const loc = s.start != null ? fmt(s.start) : (s.page ? "p. " + s.page : (s.slide ? "s. " + s.slide : "—"));
        const t = document.createElement("span"); t.className = "t"; t.textContent = loc;
        const body = document.createElement("div"); body.className = "seg-body";
        const p = document.createElement("p"); p.textContent = s.text;
        const sb = document.createElement("button"); sb.className = "linkbtn seg-save"; sb.type = "button";
        sb.textContent = "Save to notes";
        sb.onclick = ev => {
          ev.stopPropagation();
          saveNote({ text: s.text, time: s.start ?? null, kind: "transcript" });
          sb.textContent = "Saved to notes";
        };
        body.appendChild(p); body.appendChild(sb);
        d.appendChild(t); d.appendChild(body);
        if (s.start != null) {
          d.onclick = () => seek(s.start);
          d.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); seek(s.start); } };
        } else {
          d.onclick = () => showDocPage(i);
          d.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); showDocPage(i); } };
        }
        box.appendChild(d);

        if (segs.length > 1) {
          const snippet = s.text.trim().split(/\s+/).slice(0, 4).join(" ");
          const mk = document.createElement("button");
          mk.type = "button"; mk.className = "tl-mark"; mk.id = "tl" + i;
          mk.textContent = loc + " " + snippet;
          mk.title = loc + " — " + s.text.slice(0, 80);
          mk.onclick = () => (s.start != null ? seek(s.start) : showDocPage(i));
          tl.appendChild(mk);
        }
      });
      if (kind !== "lecture") showDocPage(0);
      const emptyFilter = document.createElement("p");
      emptyFilter.id = "tfilterEmpty"; emptyFilter.className = "empty"; emptyFilter.hidden = true;
      box.appendChild(emptyFilter);
    }
  } catch (e) {
    box.innerHTML = "";
    const err = document.createElement("div"); err.className = "errbox"; err.textContent = "Could not load content: " + e.message;
    box.appendChild(err);
  }
  activeIdx = -1;
}

function seek(t) { player.currentTime = t; player.play(); }

async function openDocSource(file, page, slide) {
  if (!current || current.file !== file) {
    const sel = $("lectureSel");
    if (![...sel.options].some(o => o.value === file && o.dataset.course)) return;
    sel.value = file;
    await chooseLecture();
  }
  selectTab("tabTranscript");
  const idx = segs.findIndex(s => (page && s.page === page) || (slide && s.slide === slide));
  if (idx >= 0) {
    if (activeIdx >= 0) $("seg" + activeIdx)?.classList.remove("active");
    $("seg" + idx)?.classList.add("active");
    $("seg" + idx)?.scrollIntoView({ block: "center", behavior: "smooth" });
    activeIdx = idx;
  }
}

async function playSource(file, t) {
  if (!current || current.file !== file) {
    const sel = $("lectureSel");
    if (![...sel.options].some(o => o.value === file && o.dataset.course)) return;
    sel.value = file;
    await chooseLecture();
  }
  if (player.readyState < 1) {
    await new Promise(resolve => player.addEventListener("loadedmetadata", resolve, { once: true }));
  }
  seek(t);
}

player.addEventListener("error", () => {
  $("videoStatus").textContent = "Video could not be loaded. Check your connection and try again.";
});

player.addEventListener("timeupdate", () => {
  saveProgress();
  let idx = -1;
  segs.forEach((s, i) => { if (player.currentTime >= s.start) idx = i; });
  if (idx !== activeIdx) {
    if (activeIdx >= 0) {
      $("seg" + activeIdx)?.classList.remove("active");
      $("tl" + activeIdx)?.classList.remove("active");
      $("tl" + activeIdx)?.removeAttribute("aria-current");
    }
    $("seg" + idx)?.classList.add("active");
    $("seg" + idx)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    const tlEl = $("tl" + idx);
    if (tlEl) {
      tlEl.classList.add("active");
      tlEl.setAttribute("aria-current", "true");
      tlEl.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
    }
    activeIdx = idx;
  }
});

$("tsearch").addEventListener("input", () => {
  const q = $("tsearch").value.trim().toLowerCase();
  if (!segs.length) return;
  let shown = 0;
  segs.forEach((s, i) => {
    const el = $("seg" + i);
    const hit = !q || s.text.toLowerCase().includes(q);
    if (el) el.hidden = !hit;
    if (hit) shown++;
  });
  $("tmatch").textContent = q ? (shown + " of " + segs.length + " blocks match") : "";
  const emp = $("tfilterEmpty");
  if (emp) {
    emp.hidden = shown > 0;
    if (!shown) emp.textContent = "No transcript blocks match '" + $("tsearch").value.trim() + "'.";
  }
});

document.addEventListener("keydown", e => {
  const tag = (e.target && e.target.tagName) || "";
  const inInput = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (e.target && e.target.isContentEditable);
  if (inInput || $("lectureView").hidden) return;

  if (e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey) {
    e.preventDefault();
    selectTab("tabAsk");
    $("q").focus();
    return;
  }

  if (!$("quizPane").hidden && !$("cardArea").hidden && cardsDeck.length) {
    if (e.key === " ") {
      e.preventDefault();
      if (flipCurrentCard) flipCurrentCard();
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      if (stepCurrentCard) stepCurrentCard(1);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      if (stepCurrentCard) stepCurrentCard(-1);
    }
  }
});

/* ---------- Tabs ---------- */
const TABS = [
  ["tabTranscript", "transcriptPane"],
  ["tabAsk", "askPane"],
  ["tabQuiz", "quizPane"],
  ["tabNotes", "notesPane"],
];

function selectTab(tabId) {
  TABS.forEach(([tId, pId]) => {
    const active = tId === tabId;
    $(tId).classList.toggle("active", active);
    $(tId).setAttribute("aria-selected", String(active));
    $(pId).hidden = !active;
  });
  if (tabId === "tabQuiz") {
    if ($("subQuiz").classList.contains("active")) loadNextQuiz(); else loadFlashcards();
  }
  if (tabId === "tabNotes") renderNotes();
}

TABS.forEach(([tId]) => { $(tId).onclick = () => selectTab(tId); });
$("homeBtn").onclick = showHome;
$("revisionBtn").onclick = showRevisionView;
$("facultyBtn").onclick = showFacultyView;

/* ---------- Ask & citations ---------- */
function addMsg(text, cls) {
  const d = document.createElement("div"); d.className = "msg " + cls; d.textContent = text;
  $("log").appendChild(d); $("log").scrollTop = $("log").scrollHeight;
  return d;
}

function appendBeyond(parent, extra, label) {
  const b = document.createElement("div"); b.className = "beyond";
  const h = document.createElement("h3"); h.textContent = "Beyond the lecture";
  const p = document.createElement("p"); p.textContent = extra;
  const n = document.createElement("p"); n.className = "note"; n.textContent = label || "";
  b.appendChild(h); b.appendChild(p); b.appendChild(n);
  parent.appendChild(b);
}

$("ask").addEventListener("submit", async e => {
  e.preventDefault();
  if (!current) { addMsg("Choose or upload a lecture first.", "bot nf"); return; }
  const q = $("q").value.trim(); if (!q) return;
  const course = current.course;
  $("q").value = "";
  addMsg(q, "user");
  const wait = addMsg("Searching the lecture. The first question can take a minute.", "bot");
  try {
    const res = await api("/ask", { method: "POST", headers: JSONH,
      body: JSON.stringify({ q, course, k: 3, mode: "hybrid" }) });
    if (!res.ok) throw new Error("server returned " + res.status);
    const data = await res.json();
    wait.textContent = "";
    if (!data.found) {
      wait.className = "msg bot nf";
      wait.textContent = data.answer;
      if (data.removed > 0) {
        const n = document.createElement("p"); n.className = "note";
        n.textContent = data.removed + " sentence(s) removed because the lecture sources did not support them.";
        wait.appendChild(n);
      }
      if (data.can_try_general) {
        const gb = document.createElement("button"); gb.className = "cite try-general"; gb.type = "button";
        gb.textContent = "Answer from general knowledge";
        gb.onclick = async () => {
          gb.disabled = true; gb.textContent = "Asking AI model...";
          try {
            const gr = await api("/ask_general", { method: "POST", headers: JSONH, body: JSON.stringify({ q, course }) });
            if (!gr.ok) throw new Error("server returned " + gr.status);
            const g = await gr.json();
            gb.remove();
            if (g.extra) appendBeyond(wait, g.extra, g.extra_label);
            else { const n = document.createElement("p"); n.className = "note"; n.textContent = g.message || "General-knowledge answer unavailable."; wait.appendChild(n); }
          } catch (gerr) {
            gb.disabled = false; gb.textContent = "Answer from general knowledge";
            const n = document.createElement("p"); n.className = "note"; n.textContent = "Failed: " + gerr.message; wait.appendChild(n);
          }
          $("log").scrollTop = $("log").scrollHeight;
        };
        wait.appendChild(gb);
      }
      $("log").scrollTop = $("log").scrollHeight;
      return;
    }

    const layer1 = document.createElement("div"); layer1.className = "ans-layer";
    const lh = document.createElement("h4"); lh.className = "ans-head"; lh.textContent = "From the lecture";
    const lt = document.createElement("p"); lt.className = "ans-text"; lt.textContent = data.answer;
    layer1.appendChild(lh); layer1.appendChild(lt);

    const used = new Set([...data.answer.matchAll(/\[(\d+)\]/g)].map(m => +m[1]));
    const box = document.createElement("div"); box.className = "cites";
    const lectureFiles = new Set([...$("lectureSel").options].filter(o => o.dataset.course).map(o => o.value));
    data.citations.filter(c => used.has(c.n)).forEach(c => {
      const item = document.createElement("div"); item.className = "cite-item";
      const b = document.createElement("button"); b.className = "cite"; b.type = "button";
      const name = shortName(c.file);
      if (c.start != null && lectureFiles.has(c.file)) {
        const prefix = lectures.length > 1 ? name + ", " : "";
        b.textContent = "Source " + c.n + ": " + prefix + "play " + fmt(c.start) + "–" + fmt(c.end);
        b.onclick = () => playSource(c.file, c.start);
      } else {
        const loc = c.slide ? "slide " + c.slide : (c.page ? "page " + c.page : (c.start != null ? fmt(c.start) + "–" + fmt(c.end) : ""));
        b.textContent = "Source " + c.n + ": " + name + (loc ? ", " + loc : "");
        if ((c.page || c.slide) && lectureFiles.has(c.file)) {
          b.onclick = () => openDocSource(c.file, c.page, c.slide);
        } else {
          b.disabled = true;
        }
      }
      item.appendChild(b);
      if (c.text) {
        const tog = document.createElement("button"); tog.className = "linkbtn cite-toggle"; tog.type = "button";
        tog.textContent = "Show source text"; tog.setAttribute("aria-expanded", "false");
        const pre = document.createElement("p"); pre.className = "src-text"; pre.hidden = true; pre.textContent = c.text;
        tog.onclick = () => {
          pre.hidden = !pre.hidden;
          tog.textContent = pre.hidden ? "Show source text" : "Hide source text";
          tog.setAttribute("aria-expanded", String(!pre.hidden));
        };
        item.appendChild(tog); item.appendChild(pre);
      }
      box.appendChild(item);
    });
    if (box.children.length) layer1.appendChild(box);

    const notes = {
      "llm": "Written by an AI model from the lecture sources. Check the sources before relying on it.",
      "unverified": "Written by an AI model, but automatic verification was unavailable. Check the sources before relying on it.",
      "extractive-fallback": "The AI model was unavailable, so these are sentences taken directly from the lecture.",
    };
    const parts = [];
    if (data.removed > 0) parts.push(data.removed + " sentence(s) removed because the lecture sources did not support them.");
    else if (data.verified) parts.push("Verified against the cited lecture sources (0 sentences removed).");
    if (notes[data.mode]) parts.push(notes[data.mode]);
    if (parts.length) {
      const n = document.createElement("p"); n.className = "note"; n.textContent = parts.join(" ");
      layer1.appendChild(n);
    }
    const firstTimeCite = data.citations.find(c => used.has(c.n) && c.start != null);
    const saveAnsBtn = document.createElement("button"); saveAnsBtn.className = "cite"; saveAnsBtn.type = "button";
    saveAnsBtn.textContent = "Save to notes";
    saveAnsBtn.onclick = () => {
      saveNote({ text: data.answer, time: firstTimeCite ? firstTimeCite.start : null, kind: "answer" });
      saveAnsBtn.textContent = "Saved to notes";
    };
    layer1.appendChild(saveAnsBtn);
    wait.appendChild(layer1);
    if (data.extra) appendBeyond(wait, data.extra, data.extra_label);
  } catch (err) {
    wait.textContent = "The question failed: " + err.message + ". Check that the server is running and try again.";
    wait.className = "msg bot nf";
  }
  $("log").scrollTop = $("log").scrollHeight;
});

/* ---------- Quiz & flashcards ---------- */
function scopeQuery() {
  const base = "course=" + encodeURIComponent(current.course);
  return $("quizScope").value === "lecture" ? base + "&file=" + encodeURIComponent(current.file) : base;
}

function resetStudyViews(refetch = true) {
  cardsList = []; cardsDeck = []; cardIdx = 0; cardsKnown = 0;
  cardFlipped = false; cardHinted = false;
  quizIndex = 0; quizAnswered = 0; quizCorrect = 0;
  flipCurrentCard = null; stepCurrentCard = null;
  $("quizArea").innerHTML = "";
  $("cardArea").innerHTML = "";
  if (refetch && !$("quizPane").hidden) {
    if ($("subQuiz").classList.contains("active")) loadNextQuiz(); else loadFlashcards();
  }
  if (refetch && !$("notesPane").hidden) renderNotes();
}

async function loadNextQuiz() {
  const area = $("quizArea");
  area.innerHTML = "";
  if (!current) { const p = document.createElement("p"); p.className = "empty"; p.textContent = "Choose a lecture first."; area.appendChild(p); return; }
  const loading = document.createElement("p"); loading.className = "empty"; loading.textContent = "Loading question...";
  area.appendChild(loading);
  try {
    const r = await api("/quiz/next?" + scopeQuery());
    const d = await r.json();
    if (!r.ok) throw new Error(errText(d, "Could not load quiz."));
    area.innerHTML = "";
    const emptyMsg = $("quizScope").value === "lecture"
      ? "No approved questions for this lecture yet. Ask your faculty."
      : "No approved questions yet. Ask your faculty.";
    if (!d.item) { const p = document.createElement("p"); p.className = "empty"; p.textContent = d.message || emptyMsg; area.appendChild(p); return; }
    quizIndex += 1;
    const prog = document.createElement("div"); prog.className = "note";
    prog.textContent = "Question " + quizIndex + " · Score: " + quizCorrect + "/" + quizAnswered;
    area.appendChild(prog);
    if (d.item.file && d.item.file !== current.file) {
      const src = document.createElement("div"); src.className = "note"; src.textContent = "From: " + shortName(d.item.file); area.appendChild(src);
    }
    const qEl = document.createElement("div"); qEl.textContent = d.item.question; qEl.style.fontWeight = "600";
    area.appendChild(qEl);
    const fb = document.createElement("div");
    const optBtns = [];
    d.item.options.forEach((opt, idx) => {
      const b = document.createElement("button"); b.className = "qopt"; b.type = "button"; b.textContent = opt;
      b.onclick = async () => {
        optBtns.forEach(x => x.disabled = true);
        try {
          const ar = await api("/quiz/" + d.item.id + "/answer", { method: "POST", headers: JSONH, body: JSON.stringify({ choice: idx }) });
          const ad = await ar.json();
          if (!ar.ok) throw new Error(errText(ad, "Could not submit answer."));
          quizAnswered += 1;
          if (ad.correct) quizCorrect += 1;
          prog.textContent = "Question " + quizIndex + " · Score: " + quizCorrect + "/" + quizAnswered;
          fb.className = "qfb" + (ad.correct ? "" : " wrong");
          fb.innerHTML = "";
          const s = document.createElement("strong"); s.textContent = ad.correct ? "Correct!" : "Not quite. Correct answer: " + d.item.options[ad.correct_index];
          const ex = document.createElement("div"); ex.textContent = ad.explanation;
          fb.appendChild(s); fb.appendChild(ex);
          if (ad.start != null) {
            const pb = document.createElement("button"); pb.className = "cite"; pb.type = "button";
            const prefix = ad.file && ad.file !== current.file ? shortName(ad.file) + ", " : "";
            pb.textContent = "Play the source (" + prefix + fmt(ad.start) + "–" + fmt(ad.end) + ")";
            pb.onclick = () => playSource(ad.file, ad.start);
            fb.appendChild(pb);
          }
          const nb = document.createElement("button"); nb.className = "btn"; nb.type = "button"; nb.textContent = "Next question";
          nb.onclick = loadNextQuiz;
          fb.appendChild(nb);
          area.appendChild(fb);
        } catch (e) {
          fb.className = "errbox"; fb.textContent = "Failed: " + e.message; area.appendChild(fb);
        }
      };
      optBtns.push(b); area.appendChild(b);
    });
  } catch (e) {
    area.innerHTML = "";
    const err = document.createElement("div"); err.className = "errbox"; err.textContent = "Could not load quiz: " + e.message;
    area.appendChild(err);
  }
}

async function loadFlashcards() {
  const area = $("cardArea");
  area.innerHTML = "";
  cardsList = []; cardsDeck = []; cardIdx = 0; cardsKnown = 0;
  cardFlipped = false; cardHinted = false;
  if (!current) { const p = document.createElement("p"); p.className = "empty"; p.textContent = "Choose a lecture first."; area.appendChild(p); return; }
  const loading = document.createElement("p"); loading.className = "empty"; loading.textContent = "Loading flashcards...";
  area.appendChild(loading);
  try {
    const r = await api("/flashcards?" + scopeQuery());
    const d = await r.json();
    if (!r.ok) throw new Error(errText(d, "Could not load flashcards."));
    cardsList = d.cards || [];
    cardsDeck = cardsList.slice();
    cardIdx = 0; cardsKnown = 0; cardFlipped = false; cardHinted = false;
    renderCard();
  } catch (e) {
    area.innerHTML = "";
    const err = document.createElement("div"); err.className = "errbox"; err.textContent = "Could not load flashcards: " + e.message;
    area.appendChild(err);
  }
}

function renderCard(focusCard = false) {
  const area = $("cardArea");
  area.innerHTML = "";
  const emptyMsg = $("quizScope").value === "lecture"
    ? "No flashcards could be made from this lecture."
    : "No flashcards available yet.";
  if (!cardsList.length) {
    flipCurrentCard = null; stepCurrentCard = null;
    const p = document.createElement("p"); p.className = "empty"; p.textContent = emptyMsg; area.appendChild(p); return;
  }
  if (!cardsDeck.length) {
    flipCurrentCard = null; stepCurrentCard = null;
    const done = document.createElement("div"); done.className = "fcard flipped";
    const msg = document.createElement("strong"); msg.textContent = "All " + cardsList.length + " cards reviewed.";
    const restart = document.createElement("button"); restart.className = "btn"; restart.type = "button"; restart.textContent = "Study deck again";
    restart.onclick = () => { cardsDeck = cardsList.slice(); cardIdx = 0; cardsKnown = 0; cardFlipped = false; cardHinted = false; renderCard(true); };
    done.appendChild(msg); done.appendChild(restart); area.appendChild(done);
    return;
  }

  const idx = ((cardIdx % cardsDeck.length) + cardsDeck.length) % cardsDeck.length;
  const c = cardsDeck[idx];
  const prog = document.createElement("div"); prog.className = "note";
  prog.textContent = "Card " + (idx + 1) + " of " + cardsDeck.length + " · Known: " + cardsKnown + "/" + cardsList.length + " · Space: flip · Arrows: prev/next";
  const bar = document.createElement("div"); bar.className = "fbar";
  const fill = document.createElement("div"); fill.className = "fbar-fill";
  fill.style.width = Math.round((cardsKnown / cardsList.length) * 100) + "%";
  bar.appendChild(fill);
  area.appendChild(prog); area.appendChild(bar);

  if (c.file && c.file !== current.file) {
    const src = document.createElement("div"); src.className = "note"; src.textContent = "From: " + shortName(c.file); area.appendChild(src);
  }

  const box = document.createElement("div");
  box.className = "fcard" + (cardFlipped ? " flipped" : "");
  box.tabIndex = 0;
  box.setAttribute("role", "button");
  box.setAttribute("aria-pressed", String(cardFlipped));

  const sideLbl = document.createElement("span"); sideLbl.className = "fcard-side";
  sideLbl.textContent = cardFlipped ? "Answer (click or press Space to flip back)" : "Prompt (click or press Space to flip)";
  box.appendChild(sideLbl);

  if (!cardFlipped) {
    const qTxt = document.createElement("div"); qTxt.textContent = c.card;
    box.appendChild(qTxt);
    if (cardHinted && c.hint) {
      const hTxt = document.createElement("div"); hTxt.className = "note"; hTxt.textContent = "Hint: " + c.hint;
      box.appendChild(hTxt);
    }
  } else {
    const aTxt = document.createElement("div"); aTxt.className = "fcard-ans"; aTxt.textContent = c.answer;
    const fTxt = document.createElement("div"); fTxt.textContent = c.full || c.card.replace("____", c.answer);
    box.appendChild(aTxt); box.appendChild(fTxt);
  }

  const doFlip = () => { cardFlipped = !cardFlipped; renderCard(true); };
  const doStep = delta => { cardIdx = idx + delta; cardFlipped = false; cardHinted = false; renderCard(true); };
  flipCurrentCard = doFlip;
  stepCurrentCard = doStep;
  box.onclick = doFlip;

  const row = document.createElement("div"); row.className = "qrow";
  if (!cardFlipped) {
    const showBtn = document.createElement("button"); showBtn.className = "btn"; showBtn.type = "button"; showBtn.textContent = "Flip card";
    showBtn.onclick = doFlip;
    row.appendChild(showBtn);
    if (c.hint && !cardHinted) {
      const hintBtn = document.createElement("button"); hintBtn.className = "btn-ghost"; hintBtn.type = "button"; hintBtn.textContent = "Hint";
      hintBtn.onclick = () => { cardHinted = true; renderCard(true); };
      row.appendChild(hintBtn);
    }
  } else {
    const againBtn = document.createElement("button"); againBtn.className = "btn-ghost"; againBtn.type = "button"; againBtn.textContent = "Review again";
    againBtn.onclick = () => {
      recordFlashcardSM2(c, 2);
      const [item] = cardsDeck.splice(idx, 1);
      cardsDeck.push(item);
      cardIdx = idx; cardFlipped = false; cardHinted = false;
      renderCard(true);
    };
    const gotBtn = document.createElement("button"); gotBtn.className = "btn"; gotBtn.type = "button"; gotBtn.textContent = "Got it";
    gotBtn.onclick = () => {
      recordFlashcardSM2(c, 4);
      cardsDeck.splice(idx, 1);
      cardsKnown += 1;
      cardIdx = idx; cardFlipped = false; cardHinted = false;
      renderCard(true);
    };
    row.appendChild(againBtn); row.appendChild(gotBtn);
  }

  const nextBtn = document.createElement("button"); nextBtn.className = "cite"; nextBtn.type = "button"; nextBtn.textContent = "Skip / Next";
  nextBtn.onclick = () => doStep(1);
  const shufBtn = document.createElement("button"); shufBtn.className = "linkbtn"; shufBtn.type = "button"; shufBtn.textContent = "Shuffle";
  shufBtn.onclick = () => {
    for (let i = cardsDeck.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [cardsDeck[i], cardsDeck[j]] = [cardsDeck[j], cardsDeck[i]];
    }
    cardIdx = 0; cardFlipped = false; cardHinted = false;
    renderCard(true);
  };
  row.appendChild(nextBtn); row.appendChild(shufBtn);

  if (c.start != null) {
    const pb = document.createElement("button"); pb.className = "cite"; pb.type = "button";
    const prefix = c.file && c.file !== current.file ? shortName(c.file) + ", " : "";
    pb.textContent = "Play the source (" + prefix + fmt(c.start) + ")";
    pb.onclick = () => playSource(c.file, c.start);
    row.appendChild(pb);
  }
  area.appendChild(box); area.appendChild(row);
  if (focusCard) box.focus();
}

function recordFlashcardSM2(card, quality) {
  if (!current || !card || !card.answer) return;
  api("/revision/review", {
    method: "POST",
    headers: JSONH,
    body: JSON.stringify({
      course: current.course,
      concept: card.answer,
      quality,
      prompt: card.card || "",
      answer: card.answer || "",
      file: card.file || "",
      start: card.start ?? null,
      end: card.end ?? null,
    }),
  }).catch(() => {});
}

async function loadRevisionView() {
  const dueBox = $("revDueBox");
  const mBox = $("revMasteryBox");
  dueBox.innerHTML = ""; mBox.innerHTML = "";
  const loading = document.createElement("p"); loading.className = "empty"; loading.textContent = "Loading revision schedule...";
  dueBox.appendChild(loading);
  try {
    const r = await api("/revision");
    const d = await r.json();
    if (!r.ok) throw new Error(errText(d, "Could not load revision."));
    dueBox.innerHTML = "";
    if (!d.due_items.length) {
      const p = document.createElement("p"); p.className = "empty"; p.textContent = "Nothing due today. Good job!";
      dueBox.appendChild(p);
    } else {
      const it = d.due_items[0];
      const meta = document.createElement("div"); meta.className = "note";
      meta.textContent = it.course + " · Mastery: " + Math.round(it.mastery * 100) + "% · " + d.due_items.length + " due";
      const card = document.createElement("div"); card.className = "fcard";
      card.textContent = it.prompt || ("Concept: " + it.concept);
      const ans = document.createElement("div"); ans.className = "qfb"; ans.hidden = true;
      ans.textContent = it.answer ? ("Answer: " + it.answer) : ("Concept: " + it.concept);
      const row = document.createElement("div"); row.className = "qrow";
      const show = document.createElement("button"); show.className = "btn-ghost"; show.type = "button"; show.textContent = "Show answer";
      show.onclick = () => { ans.hidden = false; show.disabled = true; };
      const again = document.createElement("button"); again.className = "btn-ghost"; again.type = "button"; again.textContent = "Review again";
      again.onclick = async () => {
        await api("/revision/review", { method: "POST", headers: JSONH,
          body: JSON.stringify({ course: it.course, concept: it.concept, quality: 2 }) });
        loadRevisionView();
      };
      const got = document.createElement("button"); got.className = "btn"; got.type = "button"; got.textContent = "Got it";
      got.onclick = async () => {
        await api("/revision/review", { method: "POST", headers: JSONH,
          body: JSON.stringify({ course: it.course, concept: it.concept, quality: 4 }) });
        loadRevisionView();
      };
      row.appendChild(show); row.appendChild(again); row.appendChild(got);
      if (it.file && it.start != null) {
        const pb = document.createElement("button"); pb.className = "cite"; pb.type = "button";
        pb.textContent = "Play source (" + fmt(it.start) + ")";
        pb.onclick = () => openLecture(it.file, it.start);
        row.appendChild(pb);
      }
      dueBox.appendChild(meta); dueBox.appendChild(card); dueBox.appendChild(ans); dueBox.appendChild(row);
    }

    if (!d.mastery.length) {
      const p = document.createElement("p"); p.className = "empty";
      p.textContent = "Answer a quiz question or flip flashcards to start tracking mastery.";
      mBox.appendChild(p);
    } else {
      const wrap = document.createElement("div"); wrap.className = "table-wrap";
      const tbl = document.createElement("table"); tbl.className = "ftable";
      const thead = document.createElement("thead"); const hr = document.createElement("tr");
      ["Concept", "Course", "Mastery", "Attempts", "Next review"].forEach(col => {
        const th = document.createElement("th"); th.textContent = col; hr.appendChild(th);
      });
      thead.appendChild(hr); tbl.appendChild(thead);
      const tbody = document.createElement("tbody");
      d.mastery.forEach(m => {
        const tr = document.createElement("tr");
        [m.concept, m.course, Math.round(m.mastery * 100) + "%", m.correct_count + "/" + m.attempts, m.due_at].forEach(val => {
          const td = document.createElement("td"); td.textContent = String(val); tr.appendChild(td);
        });
        tbody.appendChild(tr);
      });
      tbl.appendChild(tbody); wrap.appendChild(tbl); mBox.appendChild(wrap);
    }
  } catch (e) {
    dueBox.innerHTML = "";
    const err = document.createElement("div"); err.className = "errbox"; err.textContent = "Could not load revision: " + e.message;
    dueBox.appendChild(err);
  }
}

/* ---------- Notes (localStorage per user & lecture) ---------- */
function notesKey() {
  return (me && current) ? "ep_notes_" + me.username + "_" + current.file : "";
}

function loadNotes() {
  const k = notesKey();
  if (!k) return [];
  try {
    const raw = localStorage.getItem(k);
    return raw ? JSON.parse(raw) : [];
  } catch (_) { return []; }
}

function saveNotesList(list) {
  const k = notesKey();
  if (k) localStorage.setItem(k, JSON.stringify(list));
}

function saveNote(item) {
  const list = loadNotes();
  const exists = list.some(n => n.text === item.text && n.time === item.time);
  if (!exists) {
    list.push({ id: Date.now() + Math.random(), text: item.text, time: item.time ?? null, kind: item.kind || "note" });
    saveNotesList(list);
  }
  if (!$("notesPane").hidden) renderNotes();
}

function deleteNote(id) {
  saveNotesList(loadNotes().filter(n => n.id !== id));
  renderNotes();
}

function renderNotes() {
  const area = $("notesArea");
  area.innerHTML = "";
  $("notesStatus").textContent = "";
  if (!current) { const p = document.createElement("p"); p.className = "empty"; p.textContent = "Choose a lecture first."; area.appendChild(p); return; }
  const list = loadNotes();
  if (!list.length) {
    const p = document.createElement("p"); p.className = "empty";
    p.textContent = "No saved notes for " + shortName(current.file) + " yet. Save any transcript block or answer.";
    area.appendChild(p); return;
  }
  list.forEach(n => {
    const card = document.createElement("div"); card.className = "note-card";
    const meta = document.createElement("div"); meta.className = "note-meta";
    const kind = document.createElement("span"); kind.textContent = n.kind === "answer" ? "Saved answer" : "From transcript";
    meta.appendChild(kind);
    if (n.time != null) {
      const tb = document.createElement("button"); tb.className = "linkbtn"; tb.type = "button";
      tb.textContent = "Jump to " + fmt(n.time);
      tb.onclick = () => seek(n.time);
      meta.appendChild(tb);
    }
    const del = document.createElement("button"); del.className = "linkbtn note-del"; del.type = "button";
    del.textContent = "Remove";
    del.onclick = () => deleteNote(n.id);
    meta.appendChild(del);

    const txt = document.createElement("p"); txt.textContent = n.text;
    card.appendChild(meta); card.appendChild(txt);
    area.appendChild(card);
  });
}

$("copyNotesBtn").onclick = async () => {
  const list = loadNotes();
  if (!list.length) { $("notesStatus").textContent = "No notes to copy yet."; return; }
  const plain = list.map(n => (n.time != null ? "[" + fmt(n.time) + "] " : "") + n.text).join("\n\n");
  try {
    await navigator.clipboard.writeText(plain);
    $("notesStatus").textContent = "Copied " + list.length + " note(s) to clipboard.";
  } catch (_) {
    $("notesStatus").textContent = "Copy blocked by browser. Use Export study sheet to print or save.";
  }
};

$("printNotesBtn").onclick = () => {
  if (!loadNotes().length) { $("notesStatus").textContent = "Save at least one note before exporting."; return; }
  window.print();
};

$("lectureSel").addEventListener("change", async () => { await chooseLecture(); resetStudyViews(); });
$("quizScope").addEventListener("change", resetStudyViews);
function setQuizScope(val) {
  $("quizScope").value = val;
  if ($("scopeLecture")) {
    $("scopeLecture").classList.toggle("active", val === "lecture");
    $("scopeLecture").setAttribute("aria-pressed", val === "lecture" ? "true" : "false");
  }
  if ($("scopeCourse")) {
    $("scopeCourse").classList.toggle("active", val === "course");
    $("scopeCourse").setAttribute("aria-pressed", val === "course" ? "true" : "false");
  }
  resetStudyViews();
}
if ($("scopeLecture")) $("scopeLecture").onclick = () => setQuizScope("lecture");
if ($("scopeCourse")) $("scopeCourse").onclick = () => setQuizScope("course");
$("subQuiz").onclick = () => {
  $("subQuiz").classList.add("active"); $("subCards").classList.remove("active");
  $("quizArea").hidden = false; $("cardArea").hidden = true;
  loadNextQuiz();
};
$("subCards").onclick = () => {
  $("subCards").classList.add("active"); $("subQuiz").classList.remove("active");
  $("cardArea").hidden = false; $("quizArea").hidden = true;
  loadFlashcards();
};

/* ---------- Faculty menu & workspace ---------- */
function renderFacultyLectures() {
  const box = $("facLectures");
  if (!box) return;
  box.innerHTML = "";
  const rows = [];
  uploadJobs.forEach(j => {
    rows.push({ course: j.course, file: j.file, kind: "upload", status: j.status, failed: j.status.startsWith("failed"), openable: false });
  });
  lectures.forEach(l => {
    rows.push({ course: l.course, file: shortName(l.file), rawFile: l.file, kind: l.kind || "lecture", status: "Ready", failed: false, openable: true });
  });
  if (!rows.length) {
    const p = document.createElement("p"); p.className = "empty"; p.textContent = "No lectures uploaded yet.";
    box.appendChild(p); return;
  }
  const wrap = document.createElement("div"); wrap.className = "table-wrap";
  const tbl = document.createElement("table"); tbl.className = "ftable";
  const thead = document.createElement("thead");
  const hr = document.createElement("tr");
  ["Course", "Material", "Type", "Status", "Actions"].forEach(lbl => {
    const th = document.createElement("th"); th.textContent = lbl; hr.appendChild(th);
  });
  thead.appendChild(hr); tbl.appendChild(thead);
  const tbody = document.createElement("tbody");
  rows.forEach(rw => {
    const tr = document.createElement("tr");
    const c1 = document.createElement("td"); c1.textContent = rw.course;
    const c2 = document.createElement("td"); c2.textContent = rw.file;
    const c3 = document.createElement("td"); c3.textContent = rw.kind;
    const c4 = document.createElement("td");
    const bg = document.createElement("span"); bg.className = "badge" + (rw.failed ? " warn" : ""); bg.textContent = rw.status;
    c4.appendChild(bg);
    const c5 = document.createElement("td");
    if (rw.openable) {
      const ob = document.createElement("button"); ob.className = "linkbtn"; ob.type = "button"; ob.textContent = "Open";
      ob.onclick = () => openLecture(rw.rawFile);
      const db = document.createElement("button"); db.className = "linkbtn"; db.type = "button"; db.textContent = "Delete";
      db.style.color = "var(--warn)";
      db.onclick = async () => {
        if (!window.confirm("Remove " + rw.file + " from " + rw.course + "?")) return;
        const dr = await api("/lectures/" + encodeURIComponent(rw.rawFile), { method: "DELETE" });
        if (dr.ok) {
          if (current && current.file === rw.rawFile) current = null;
          await loadLectures();
          await loadPending();
        }
      };
      c5.appendChild(ob); c5.appendChild(document.createTextNode(" ")); c5.appendChild(db);
    } else {
      c5.textContent = "—";
    }
    tr.appendChild(c1); tr.appendChild(c2); tr.appendChild(c3); tr.appendChild(c4); tr.appendChild(c5);
    tbody.appendChild(tr);
  });
  tbl.appendChild(tbody); wrap.appendChild(tbl); box.appendChild(wrap);
}

async function startUpload(fileInput, courseInput, statusEl) {
  const f = fileInput.files[0], course = courseInput.value.trim();
  if (!f || !course) { statusEl.textContent = "Choose a file and enter a course name."; return; }
  const fd = new FormData(); fd.append("file", f); fd.append("course", course);
  statusEl.textContent = "Uploading...";
  try {
    const r = await api("/upload", { method: "POST", body: fd });
    const d = await r.json();
    if (!r.ok) { statusEl.textContent = errText(d, "Upload failed."); return; }
    const jobEntry = { id: d.job_id, course, file: f.name, status: "queued" };
    uploadJobs.unshift(jobEntry);
    renderFacultyLectures();
    const timer = setInterval(async () => {
      const jr = await api("/jobs/" + d.job_id);
      const jd = await jr.json();
      jobEntry.status = jd.status;
      statusEl.textContent = jd.status;
      renderFacultyLectures();
      if (jd.status.startsWith("done") || jd.status.startsWith("failed")) {
        clearInterval(timer);
        if (jd.status.startsWith("done")) uploadJobs = uploadJobs.filter(x => x.id !== d.job_id);
        loadLectures(current ? current.file : undefined);
      }
    }, 3000);
  } catch (e) { statusEl.textContent = "Upload failed: " + e.message; }
}

$("upbtn").addEventListener("click", () => startUpload($("upfile"), $("upcourse"), $("upstatus")));
$("facUpBtn").addEventListener("click", () => startUpload($("facUpFile"), $("facUpCourse"), $("facUpStatus")));

async function doEnroll(userInput, courseInput, statusEl) {
  const username = userInput.value.trim(), course = courseInput.value.trim();
  if (!username || !course) { statusEl.textContent = "Enter a student username and a course."; return; }
  const r = await api("/enroll", { method: "POST", headers: JSONH, body: JSON.stringify({ username, course }) });
  statusEl.textContent = r.ok ? "Enrolled " + username + " in " + course + "." : errText(await r.json(), "Could not enrol.");
}

$("enbtn").addEventListener("click", () => doEnroll($("enuser"), $("encourse"), $("enstatus")));
$("facEnBtn").addEventListener("click", () => doEnroll($("facEnUser"), $("facEnCourse"), $("facEnStatus")));

async function loadPending() {
  const boxes = [$("qpending"), $("facPending")].filter(Boolean);
  boxes.forEach(b => { b.innerHTML = ""; b.textContent = "Loading pending questions..."; });
  try {
    const r = await api("/quiz/pending");
    if (!r.ok) { boxes.forEach(b => b.textContent = "Could not load pending questions."); return; }
    const items = await r.json();
    boxes.forEach(box => {
      box.innerHTML = "";
      if (!items.length) {
        const emp = document.createElement("p"); emp.className = "empty";
        emp.textContent = "No pending questions to review.";
        box.appendChild(emp);
        return;
      }
      items.forEach(it => {
        const d = document.createElement("div"); d.className = "pitem";
        const meta = document.createElement("div"); meta.className = "note";
        meta.textContent = it.course + " · " + shortName(it.file);
        const qt = document.createElement("strong"); qt.textContent = it.question;
        const ans = document.createElement("div"); ans.textContent = "Answer: " + it.options[it.correct_index];
        const row = document.createElement("div"); row.className = "qrow";
        const ap = document.createElement("button"); ap.className = "btn"; ap.type = "button"; ap.textContent = "Approve";
        const rj = document.createElement("button"); rj.className = "cite"; rj.type = "button"; rj.textContent = "Reject";
        ap.onclick = async () => { await api("/quiz/" + it.id + "/approve", { method: "POST" }); loadPending(); };
        rj.onclick = async () => { await api("/quiz/" + it.id + "/reject", { method: "POST" }); loadPending(); };
        row.appendChild(ap); row.appendChild(rj);
        d.appendChild(meta); d.appendChild(qt); d.appendChild(ans); d.appendChild(row);
        box.appendChild(d);
      });
    });
  } catch (e) { boxes.forEach(b => b.textContent = "Error loading queue: " + e.message); }
}

$("qrefbtn").onclick = loadPending;
$("facRefreshBtn").onclick = loadPending;

async function startGenerate(selEl, nInput, statusEl) {
  const opt = selEl.options[selEl.selectedIndex];
  if (!opt || !opt.dataset.course) { statusEl.textContent = "Upload or choose a lecture first."; return; }
  const n = Math.max(1, Math.min(5, parseInt(nInput.value || "3", 10)));
  statusEl.textContent = "Generating...";
  try {
    const r = await api("/quiz/generate", { method: "POST", headers: JSONH,
      body: JSON.stringify({ course: opt.dataset.course, file: opt.value, n }) });
    const d = await r.json();
    if (!r.ok) { statusEl.textContent = errText(d, "Could not generate questions."); return; }
    statusEl.textContent = d.pending + " pending review, " + d.rejected + " rejected by checks.";
    await loadPending();
  } catch (e) { statusEl.textContent = "Failed: " + e.message; }
}

$("qgenbtn").onclick = () => startGenerate($("qfile"), $("qn"), $("qgenstatus"));
$("facGenBtn").onclick = () => startGenerate($("facGenFile"), $("facGenN"), $("facGenStatus"));
$("openFacFromMenu").onclick = () => { $("addBox").open = false; showFacultyView(); };
$("facInsightsRefresh").onclick = loadFacultyInsights;

async function loadFacultyInsights() {
  const box = $("facInsights");
  if (!box) return;
  box.innerHTML = "";
  const loading = document.createElement("p"); loading.className = "empty"; loading.textContent = "Loading insights...";
  box.appendChild(loading);
  try {
    const r = await api("/faculty/insights");
    const d = await r.json();
    if (!r.ok) throw new Error(errText(d, "Could not load insights."));
    box.innerHTML = "";
    if (!d.total_questions) {
      const p = document.createElement("p"); p.className = "empty"; p.textContent = "No student questions logged yet.";
      box.appendChild(p); return;
    }
    const summary = document.createElement("p"); summary.className = "note";
    summary.textContent = "Total questions asked: " + d.total_questions + " · Unanswered: " + d.unanswered_count;
    box.appendChild(summary);

    const makeTable = (title, cols, rows) => {
      const wrap = document.createElement("div"); wrap.className = "table-wrap"; wrap.style.marginTop = "10px";
      const h = document.createElement("strong"); h.textContent = title;
      const tbl = document.createElement("table"); tbl.className = "ftable";
      const thead = document.createElement("thead"); const hr = document.createElement("tr");
      cols.forEach(c => { const th = document.createElement("th"); th.textContent = c; hr.appendChild(th); });
      thead.appendChild(hr); tbl.appendChild(thead);
      const tbody = document.createElement("tbody");
      rows.forEach(rw => {
        const tr = document.createElement("tr");
        rw.forEach(val => { const td = document.createElement("td"); td.textContent = String(val); tr.appendChild(td); });
        tbody.appendChild(tr);
      });
      tbl.appendChild(tbody); wrap.appendChild(h); wrap.appendChild(tbl);
      return wrap;
    };

    if (d.top_questions.length) {
      box.appendChild(makeTable(
        "Most frequent questions",
        ["Question", "Asked", "Unanswered"],
        d.top_questions.map(x => [x.q, x.count, x.unanswered])
      ));
    }
    if (d.unanswered_questions.length) {
      box.appendChild(makeTable(
        "Unanswered questions",
        ["Question", "Count"],
        d.unanswered_questions.map(x => [x.q, x.count])
      ));
    }
    if (d.per_day.length) {
      box.appendChild(makeTable(
        "Questions per day",
        ["Date", "Total", "Unanswered"],
        d.per_day.map(x => [x.date, x.total, x.unanswered])
      ));
    }
  } catch (e) {
    box.innerHTML = "";
    const err = document.createElement("div"); err.className = "errbox"; err.textContent = "Could not load insights: " + e.message;
    box.appendChild(err);
  }
}
const _pickers = [];

function closeLecturePicker(exceptWrap = null) {
  _pickers.forEach(p => {
    if (exceptWrap && p.wrap === exceptWrap) return;
    p.menu.hidden = true;
    p.btn.setAttribute("aria-expanded", "false");
  });
}

function syncPicker(p) {
  const opt = p.sel.options[p.sel.selectedIndex];
  if (!opt || !opt.dataset.course) {
    p.courseEl.textContent = "";
    p.nameEl.textContent = "No lectures yet";
  } else {
    p.courseEl.textContent = opt.dataset.course;
    p.nameEl.textContent = shortName(opt.value);
  }
  p.menu.querySelectorAll(".pick-opt").forEach(item => {
    const selected = item.dataset.file === p.sel.value;
    item.setAttribute("aria-selected", selected ? "true" : "false");
    const ck = item.querySelector(".pick-check");
    if (ck) ck.textContent = selected ? "✓" : "";
  });
}

function syncLecturePicker() {
  _pickers.forEach(syncPicker);
}

function renderPickerMenu(p) {
  p.menu.innerHTML = "";
  if (!lectures.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.style.padding = "8px 10px";
    empty.textContent = "No lectures yet";
    p.menu.appendChild(empty);
    syncPicker(p);
    return;
  }
  const byCourse = new Map();
  lectures.forEach(l => {
    if (!byCourse.has(l.course)) byCourse.set(l.course, []);
    byCourse.get(l.course).push(l);
  });
  byCourse.forEach((items, course) => {
    const grp = document.createElement("div");
    grp.className = "pick-group";
    grp.textContent = course;
    p.menu.appendChild(grp);
    items.forEach(l => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "pick-opt";
      btn.setAttribute("role", "option");
      btn.dataset.file = l.file;

      const ck = document.createElement("span");
      ck.className = "pick-check";
      const title = document.createElement("span");
      title.className = "pick-opt-title";
      title.textContent = shortName(l.file);
      const kind = document.createElement("span");
      kind.className = "pick-opt-kind";
      kind.textContent = l.kind === "pdf" ? "PDF" : (l.kind === "slides" ? "Slides" : "Video");

      btn.appendChild(ck);
      btn.appendChild(title);
      btn.appendChild(kind);
      btn.onclick = () => {
        const changed = p.sel.value !== l.file;
        p.sel.value = l.file;
        closeLecturePicker();
        syncPicker(p);
        if (changed) p.sel.dispatchEvent(new Event("change"));
      };
      p.menu.appendChild(btn);
    });
  });
  syncPicker(p);
}

function renderAllPickers() {
  _pickers.forEach(renderPickerMenu);
}

function bindPickerEvents(p) {
  _pickers.push(p);
  p.btn.onclick = () => {
    const open = p.menu.hidden;
    closeLecturePicker(p.wrap);
    p.menu.hidden = !open;
    p.btn.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) {
      const selOpt = p.menu.querySelector('.pick-opt[aria-selected="true"]') || p.menu.querySelector(".pick-opt");
      if (selOpt) selOpt.focus();
    }
  };
  p.menu.addEventListener("keydown", e => {
    const opts = [...p.menu.querySelectorAll(".pick-opt")];
    if (!opts.length) return;
    const idx = opts.indexOf(document.activeElement);
    if (e.key === "ArrowDown") {
      e.preventDefault();
      opts[(idx + 1) % opts.length].focus();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      opts[(idx - 1 + opts.length) % opts.length].focus();
    } else if (e.key === "Escape") {
      e.preventDefault();
      closeLecturePicker();
      p.btn.focus();
    }
  });
}

function mountSelectPicker(sel, variantClass) {
  if (!sel || sel.dataset.pickerMounted) return;
  sel.dataset.pickerMounted = "1";
  const wrap = document.createElement("div");
  wrap.className = "lecture-picker " + variantClass;
  sel.parentNode.insertBefore(wrap, sel);
  sel.hidden = true;
  sel.setAttribute("aria-hidden", "true");
  sel.tabIndex = -1;
  wrap.appendChild(sel);

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "pick-btn";
  btn.setAttribute("aria-haspopup", "listbox");
  btn.setAttribute("aria-expanded", "false");
  btn.setAttribute("aria-label", sel.getAttribute("aria-label") || "Choose an item");
  const courseEl = document.createElement("span");
  courseEl.className = "pick-course";
  const nameEl = document.createElement("span");
  nameEl.className = "pick-name";
  nameEl.textContent = "No lectures yet";
  const chev = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  chev.setAttribute("class", "pick-chev");
  chev.setAttribute("width", "14");
  chev.setAttribute("height", "14");
  chev.setAttribute("viewBox", "0 0 16 16");
  chev.setAttribute("fill", "none");
  chev.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", "M4 6l4 4 4-4");
  path.setAttribute("stroke", "currentColor");
  path.setAttribute("stroke-width", "1.75");
  path.setAttribute("stroke-linecap", "round");
  path.setAttribute("stroke-linejoin", "round");
  chev.appendChild(path);
  btn.appendChild(courseEl); btn.appendChild(nameEl); btn.appendChild(chev);

  const menu = document.createElement("div");
  menu.className = "pick-menu";
  menu.setAttribute("role", "listbox");
  menu.hidden = true;
  wrap.appendChild(btn);
  wrap.appendChild(menu);

  bindPickerEvents({ wrap, sel, btn, courseEl, nameEl, menu });
}

if ($("lecturePicker") && $("lecturePickBtn")) {
  bindPickerEvents({
    wrap: $("lecturePicker"),
    sel: $("lectureSel"),
    btn: $("lecturePickBtn"),
    courseEl: $("lecturePickCourse"),
    nameEl: $("lecturePickName"),
    menu: $("lectureMenu"),
  });
}
mountSelectPicker($("qfile"), "full");
mountSelectPicker($("facGenFile"), "inline");

let docIdx = 0;
function showDocPage(i) {
  if (!segs.length) return;
  docIdx = Math.max(0, Math.min(segs.length - 1, i));
  const s = segs[docIdx];
  const unit = s.slide ? "Slide" : "Page";
  const num = s.slide || s.page || (docIdx + 1);
  $("docCounter").textContent = unit + " " + num + " (" + (docIdx + 1) + " of " + segs.length + ")";
  $("docBody").textContent = s.text || "";
  $("docPrev").disabled = docIdx <= 0;
  $("docNext").disabled = docIdx >= segs.length - 1;
  if (activeIdx >= 0) {
    $("seg" + activeIdx)?.classList.remove("active");
    $("tl" + activeIdx)?.classList.remove("active");
  }
  activeIdx = docIdx;
  const el = $("seg" + docIdx);
  if (el) { el.classList.add("active"); el.scrollIntoView({ block: "nearest", behavior: "smooth" }); }
  const mk = $("tl" + docIdx);
  if (mk) { mk.classList.add("active"); mk.scrollIntoView({ inline: "nearest", block: "nearest" }); }
}
if ($("docPrev")) $("docPrev").onclick = () => showDocPage(docIdx - 1);
if ($("docNext")) $("docNext").onclick = () => showDocPage(docIdx + 1);

document.addEventListener("click", e => {
  const box = $("addBox");
  if (box && box.open && !box.contains(e.target)) box.open = false;
  if (!_pickers.some(p => p.wrap.contains(e.target))) closeLecturePicker();
});
document.addEventListener("keydown", e => {
  if (e.key === "Escape") {
    const openPicker = _pickers.find(p => !p.menu.hidden);
    if (openPicker) {
      closeLecturePicker();
      openPicker.btn.focus();
    }
  }
});

/* ---------- Auth & boot ---------- */
$("ltoggle").onclick = () => {
  registering = !registering;
  $("loginTitle").textContent = registering ? "Create a student account" : "Log in to EduPilot";
  $("lgo").textContent = registering ? "Create account" : "Log in";
  $("ltoggle").textContent = registering ? "Have an account? Log in" : "New student? Create an account";
  $("lerr").textContent = "";
};

$("loginForm").addEventListener("submit", async e => {
  e.preventDefault();
  const body = JSON.stringify({ username: $("lu").value.trim(), password: $("lp").value });
  try {
    if (registering) {
      const r = await fetch("/auth/register", { method: "POST", headers: JSONH, body });
      if (!r.ok) { $("lerr").textContent = errText(await r.json(), "Check the username (letters and digits) and use a password of 8 or more characters."); return; }
    }
    const r = await fetch("/auth/login", { method: "POST", headers: JSONH, body });
    const d = await r.json();
    if (!r.ok) { $("lerr").textContent = errText(d, "Could not log in."); return; }
    token = d.access_token; localStorage.setItem("ep_token", token);
    $("lp").value = ""; $("lerr").textContent = "";
    await boot();
  } catch (err) { $("lerr").textContent = "Could not reach the server. Is it running?"; }
});

async function boot() {
  if (!token) { $("login").hidden = false; return; }
  const r = await fetch("/me", { headers: { Authorization: "Bearer " + token } });
  if (!r.ok) { localStorage.removeItem("ep_token"); token = null; $("login").hidden = false; return; }
  me = await r.json();
  $("login").hidden = true;
  $("homeBtn").hidden = false;
  $("revisionBtn").hidden = false;
  $("facultyBtn").hidden = me.role === "student";
  $("userChip").hidden = false;
  $("who").textContent = me.username;
  $("whoRole").textContent = me.role;
  $("addBox").hidden = me.role === "student";
  await api("/auth/media-cookie", { method: "POST" }).catch(() => {});
  await loadLectures();
  if (me.role !== "student") await loadPending();
}

function updateHero(byCourse, match, saved) {
  const title = $("heroTitle");
  const meta = $("heroMeta");
  const cta = $("heroCta");
  if (!title || !meta || !cta) return;

  title.textContent = me ? "Welcome back, " + me.username : "EduPilot Study Room";
  let info = byCourse.size + " course(s) · " + lectures.length + " lecture(s)";
  if (match && saved && saved.time > 0) info += " · Last watched " + shortName(match.file) + " at " + fmt(saved.time);
  meta.textContent = info;

  const target = match || lectures[0] || null;
  if (match && saved && saved.time > 0) {
    cta.textContent = "Resume " + shortName(match.file) + " · " + fmt(saved.time);
    cta.onclick = () => openLecture(match.file, saved.time);
  } else if (target) {
    cta.textContent = "Open " + shortName(target.file);
    cta.onclick = () => openLecture(target.file);
  } else if (me && me.role !== "student") {
    cta.textContent = "Open Faculty workspace";
    cta.onclick = showFacultyView;
  } else {
    cta.textContent = "Refresh courses";
    cta.onclick = () => loadLectures();
  }

  const jump = tabId => () => {
    if (target) openLecture(target.file, (match && target.file === match.file && saved) ? saved.time : 0, tabId);
    else if (tabId === "tabQuiz") showRevisionView();
  };
  if ($("featAsk")) $("featAsk").onclick = jump("tabAsk");
  if ($("featQuiz")) $("featQuiz").onclick = jump("tabQuiz");
  if ($("featNotes")) $("featNotes").onclick = jump("tabNotes");
}

function initGlassTilt() {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  if (window.matchMedia("(pointer: coarse)").matches) return;
  const maxDeg = 4;
  document.querySelectorAll(".glass-tilt").forEach(card => {
    card.addEventListener("pointermove", e => {
      const r = card.getBoundingClientRect();
      if (!r.width || !r.height) return;
      const nx = ((e.clientX - r.left) / r.width - 0.5) * 2;
      const ny = ((e.clientY - r.top) / r.height - 0.5) * 2;
      const rx = Math.max(-maxDeg, Math.min(maxDeg, -ny * maxDeg));
      const ry = Math.max(-maxDeg, Math.min(maxDeg, nx * maxDeg));
      card.style.transform = `perspective(900px) rotateX(${rx.toFixed(2)}deg) rotateY(${ry.toFixed(2)}deg)`;
    });
    card.addEventListener("pointerleave", () => {
      card.style.transform = "perspective(900px) rotateX(0deg) rotateY(0deg)";
    });
  });
}

initGlassTilt();
boot();
