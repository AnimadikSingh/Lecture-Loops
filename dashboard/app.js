const STORAGE_KEY = "lectureloop_progress_v1";

const state = {
  catalog: [],
  material: null,
  courseId: null,
  activeCategory: "ALL",
  view: "notes",
  cardIndex: 0,
  query: "",
  topicFilter: null,
  weakCardsOnly: false,
  retryMissedOnly: false,
  shuffledCards: null,
  progress: loadProgress(),
};

const categoryPillsEl = document.querySelector("#category-pills");
const moduleGridEl = document.querySelector("#module-grid");
const searchInput = document.querySelector("#search-input");
const content = document.querySelector("#content");
const statusEl = document.querySelector("#status");
const heroCourseCount = document.querySelector("#hero-course-count");
const heroMasteryPct = document.querySelector("#hero-mastery-pct");
const heroMiniBars = document.querySelector("#hero-mini-bars");
const clockEl = document.querySelector("#live-clock");

function updateClock() {
  if (!clockEl) return;
  const now = new Date();
  const hh = String(now.getHours()).padStart(2, "0");
  const mm = String(now.getMinutes()).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  const mon = now.toLocaleString("en-US", { month: "short" }).toUpperCase();
  clockEl.textContent = `${hh}:${mm} — ${day} ${mon} ${now.getFullYear()}`;
}
updateClock();
setInterval(updateClock, 30000);

function loadProgress() {
  try { return JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}") || {}; } catch { return {}; }
}
function saveProgress() {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(state.progress));
  updateHeroTelemetry();
}
function getCourseProgress(courseId = state.courseId) {
  if (!state.progress[courseId]) state.progress[courseId] = { reviewedTopics: {}, weakCards: {}, quizResults: {} };
  return state.progress[courseId];
}
function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, ch => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" })[ch]);
}
function inferCategory(item) {
  if (item.category) return item.category;
  const hay = `${item.id} ${item.title}`.toLowerCase();
  if (hay.includes("java")) return "Java";
  if (hay.includes("python")) return "Python";
  if (hay.includes("dbms") || hay.includes("database") || hay.includes("normal") || hay.includes("sql")) return "DBMS";
  if (hay.includes("os") || hay.includes("operating")) return "Operating Systems";
  return "General";
}
function showEmpty() {
  content.replaceChildren(document.querySelector("#empty-template").content.cloneNode(true));
  statusEl.textContent = "WAITING FOR GENERATED COURSE";
}
function matchesQuery(...fields) {
  if (!state.query) return true;
  const q = state.query.toLowerCase();
  return fields.some(f => String(f || "").toLowerCase().includes(q));
}

function subjectSvgIcon(cat) {
  const c = cat.toLowerCase();
  if (c.includes("java")) {
    return `<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#c8ff00" stroke-width="2"><path d="M17 8h1a4 4 0 1 1 0 8h-1"/><path d="M3 8h14v9a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4Z"/><line x1="6" y1="2" x2="6" y2="4"/><line x1="10" y1="2" x2="10" y2="4"/><line x1="14" y1="2" x2="14" y2="4"/></svg>`;
  }
  if (c.includes("dbms") || c.includes("database")) {
    return `<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#c8ff00" stroke-width="2"><ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/><path d="M3 12c0 1.66 4 3 9 3s9-1.34 9-3"/></svg>`;
  }
  if (c.includes("python")) {
    return `<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#c8ff00" stroke-width="2"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>`;
  }
  if (c.includes("os") || c.includes("operating")) {
    return `<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#c8ff00" stroke-width="2"><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/></svg>`;
  }
  return `<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#c8ff00" stroke-width="2"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/></svg>`;
}

function renderSubjectBrowser() {
  const stats = {};
  state.catalog.forEach(item => {
    const cat = inferCategory(item);
    if (!stats[cat]) stats[cat] = { count: 0, topics: 0, cards: 0 };
    stats[cat].count += 1;
    stats[cat].topics += Number(item.topic_count || 0);
    stats[cat].cards += Number(item.flashcard_count || 0);
  });

  const totalTopics = state.catalog.reduce((s, i) => s + Number(i.topic_count || 0), 0);
  const cards = [`
    <button class="subject-card ${state.activeCategory === "ALL" ? "is-active" : ""}" data-cat="ALL" type="button">
      <div class="subject-card-left">
        <div class="subject-icon">${subjectSvgIcon("all")}</div>
        <div>
          <div class="subject-name">ALL SUBJECTS</div>
          <div class="subject-stats">${state.catalog.length} MODULES · ${totalTopics} TOPICS</div>
        </div>
      </div>
      <span class="subject-arrow">↗</span>
    </button>`];

  Object.keys(stats).sort().forEach(cat => {
    const st = stats[cat];
    cards.push(`
      <button class="subject-card ${state.activeCategory === cat ? "is-active" : ""}" data-cat="${escapeHtml(cat)}" type="button">
        <div class="subject-card-left">
          <div class="subject-icon">${subjectSvgIcon(cat)}</div>
          <div>
            <div class="subject-name">${escapeHtml(cat)}</div>
            <div class="subject-stats">${st.count} MODULE${st.count > 1 ? "S" : ""} · ${st.topics} TOPICS · ${st.cards} CARDS</div>
          </div>
        </div>
        <span class="subject-arrow">↗</span>
      </button>`);
  });

  categoryPillsEl.innerHTML = cards.join("");
  categoryPillsEl.querySelectorAll(".subject-card").forEach(btn => {
    btn.addEventListener("click", () => {
      state.activeCategory = btn.dataset.cat;
      const visible = state.catalog.filter(item => state.activeCategory === "ALL" || inferCategory(item) === state.activeCategory);
      if (visible.length && !visible.some(v => v.id === state.courseId)) {
        selectCourse(visible[0].id);
      } else {
        renderSubjectBrowser();
      }
    });
  });

  const visible = state.catalog.filter(item => state.activeCategory === "ALL" || inferCategory(item) === state.activeCategory);
  moduleGridEl.innerHTML = visible.map(item => {
    const cat = inferCategory(item);
    const selected = item.id === state.courseId ? "is-selected" : "";
    return `
      <button class="module-card ${selected}" data-course="${escapeHtml(item.id)}" type="button">
        <span class="module-cat">${escapeHtml(cat)} · ${escapeHtml(item.id)}</span>
        <span class="module-title">${escapeHtml(item.title)}</span>
        <span class="module-meta">${item.topic_count} TOPICS · ${item.flashcard_count} CARDS · ${item.quiz_count} QUIZ</span>
      </button>`;
  }).join("");

  moduleGridEl.querySelectorAll(".module-card").forEach(btn => {
    btn.addEventListener("click", () => selectCourse(btn.dataset.course));
  });
}

function updateHeroTelemetry() {
  if (!state.material) return;
  const prog = getCourseProgress();
  const topics = state.material.topics || [];
  const questions = state.material.quiz || [];
  const answered = Object.keys(prog.quizResults).length;
  const correct = Object.values(prog.quizResults).filter(Boolean).length;
  const reviewed = topics.filter(t => prog.reviewedTopics[t.id]).length;
  const pct = answered ? Math.round((correct / answered) * 100) : (topics.length ? Math.round((reviewed / topics.length) * 100) : 0);

  if (heroMasteryPct) heroMasteryPct.textContent = `${pct}%`;
  if (heroMiniBars) {
    heroMiniBars.innerHTML = topics.slice(0, 3).map(t => {
      const tQ = questions.map((q, idx) => ({ q, idx })).filter(x => x.q.topic_id === t.id);
      const tAns = tQ.filter(x => prog.quizResults[x.idx] !== undefined);
      const tCor = tAns.filter(x => prog.quizResults[x.idx] === true).length;
      const tPct = tAns.length ? Math.round((tCor / tAns.length) * 100) : (prog.reviewedTopics[t.id] ? 60 : 12);
      return `
        <div class="mini-bar-row">
          <span>${escapeHtml(t.title.slice(0, 26))}</span>
          <span style="text-align:right">${tPct}%</span>
          <div class="mini-bar-track"><div class="mini-bar-fill" style="width:${tPct}%"></div></div>
        </div>`;
    }).join("");
  }
}

async function selectCourse(courseId) {
  state.courseId = courseId;
  state.cardIndex = 0;
  state.shuffledCards = null;
  state.topicFilter = null;
  renderSubjectBrowser();
  const item = state.catalog.find(course => course.id === courseId);
  try {
    const response = await fetch(`materials/${encodeURIComponent(item.file)}`);
    if (!response.ok) throw new Error("Course material could not be loaded.");
    state.material = await response.json();
    statusEl.textContent = `${item.topic_count} TOPICS · ${item.flashcard_count} CARDS · ${item.quiz_count} QUIZ`;
    updateHeroTelemetry();
    render();
  } catch (error) {
    statusEl.textContent = error.message;
    showEmpty();
  }
}

function deriveStepsFromTopic(topic) {
  if (topic.visual_steps && topic.visual_steps.length >= 2) return topic.visual_steps.slice(0, 4);
  if (topic.key_takeaways && topic.key_takeaways.length >= 2) {
    return [topic.title, ...topic.key_takeaways.slice(0, 3)].map(s => String(s).replace(/\.$/, "").slice(0, 24));
  }
  const words = String(topic.notes || "").split(/[,.;:\n]+/).map(s => s.trim()).filter(s => s.length > 4);
  const picked = [topic.title, ...words.slice(0, 3)].map(s => s.slice(0, 24));
  while (picked.length < 3) picked.push(`Step ${picked.length + 1}`);
  return picked.slice(0, 4);
}

function buildConceptSvg(topic, index = 0) {
  const steps = deriveStepsFromTopic(topic);
  const mode = index % 3;
  if (mode === 1 && steps.length >= 3) {
    // Hub-and-Spoke Concept Map SVG
    const center = escapeHtml(steps[0].slice(0, 22));
    const spokes = steps.slice(1, 4).map((s, i) => {
      const y = 14 + i * 32;
      return `<line x1="210" y1="54" x2="310" y2="${y + 12}" stroke="#c8ff00" stroke-width="1.8" stroke-dasharray="4 3"/>
              <rect x="310" y="${y}" width="240" height="24" rx="3" fill="#17171d" stroke="rgba(255,255,255,0.28)" stroke-width="1.2"/>
              <text x="430" y="${y + 16}" fill="#f4f4f6" font-family="JetBrains Mono, monospace" font-size="11" text-anchor="middle">${escapeHtml(s.slice(0, 28))}</text>`;
    }).join("");
    return `
      <div class="diagram-box">
        <span class="diagram-label">// CONCEPT MAP</span>
        <svg class="diagram-svg" viewBox="0 0 570 108" xmlns="http://www.w3.org/2000/svg">
          <rect x="10" y="34" width="200" height="40" rx="4" fill="#17171d" stroke="#c8ff00" stroke-width="2"/>
          <text x="110" y="58" fill="#c8ff00" font-family="JetBrains Mono, monospace" font-size="11.5" font-weight="700" text-anchor="middle">${center}</text>
          ${spokes}
        </svg>
      </div>`;
  }

  const boxW = 165;
  const gap = 30;
  const totalW = steps.length * boxW + (steps.length - 1) * gap;
  const nodes = steps.map((label, i) => {
    const x = i * (boxW + gap);
    const isLast = i === steps.length - 1;
    const stroke = isLast ? "#c8ff00" : "rgba(255,255,255,0.28)";
    const textCol = isLast ? "#c8ff00" : "#f4f4f6";
    const arrow = i < steps.length - 1
      ? `<line x1="${x + boxW}" y1="32" x2="${x + boxW + gap - 4}" y2="32" stroke="#c8ff00" stroke-width="2"/><polygon points="${x + boxW + gap - 4},27 ${x + boxW + gap + 3},32 ${x + boxW + gap - 4},37" fill="#c8ff00"/>`
      : "";
    return `<rect x="${x}" y="6" width="${boxW}" height="52" rx="4" fill="#17171d" stroke="${stroke}" stroke-width="1.5"/>
            <text x="${x + boxW / 2}" y="36" fill="${textCol}" font-family="JetBrains Mono, monospace" font-size="11" font-weight="700" text-anchor="middle">${escapeHtml(String(label).slice(0, 24))}</text>${arrow}`;
  }).join("");
  return `
    <div class="diagram-box">
      <span class="diagram-label">// VISUAL CONCEPT FLOW</span>
      <svg class="diagram-svg" viewBox="0 0 ${totalW} 64" xmlns="http://www.w3.org/2000/svg">${nodes}</svg>
    </div>`;
}

function renderNotes() {
  const prog = getCourseProgress();
  const topics = (state.material.topics || []).filter(t => matchesQuery(t.title, t.notes, t.example, ...(t.key_takeaways || [])));
  const cardsHtml = topics.map((topic, idx) => {
    const diff = topic.difficulty || "medium";
    const reviewed = Boolean(prog.reviewedTopics[topic.id]);
    const paragraphs = String(topic.notes || "").split(/\n+/).filter(Boolean).map(p => `<p class="topic-para">${escapeHtml(p)}</p>`).join("");
    const takeaways = (topic.key_takeaways || []).length
      ? `<div class="takeaways-box"><strong>// Key Takeaways</strong><ul class="takeaways">${topic.key_takeaways.map(k => `<li>${escapeHtml(k)}</li>`).join("")}</ul></div>`
      : "";
    const example = topic.example
      ? `<div class="example-box"><strong>// CONCRETE EXAMPLE</strong>${escapeHtml(topic.example)}</div>`
      : "";
    return `
      <article class="topic">
        <div class="topic-header">
          <h3>${escapeHtml(topic.title)}</h3>
          <div class="toolbar-group">
            <span class="badge badge-${escapeHtml(diff)}">${escapeHtml(diff)}</span>
            <button class="ghost-button ${reviewed ? "is-active" : ""}" data-review-topic="${escapeHtml(topic.id)}" type="button">
              ${reviewed ? "✓ REVIEWED" : "MARK REVIEWED"}
            </button>
          </div>
        </div>
        <div class="topic-body">
          ${paragraphs}
          ${buildConceptSvg(topic, idx)}
          ${takeaways}
          ${example}
        </div>
        <div class="topic-footer">
          <button class="ghost-button jump-cards" data-topic="${escapeHtml(topic.id)}" type="button">🃏 Practice Flashcards →</button>
          <button class="ghost-button jump-quiz" data-topic="${escapeHtml(topic.id)}" type="button">⚡ Quiz This Topic →</button>
        </div>
      </article>`;
  }).join("");

  content.innerHTML = `
    <section class="summary">
      <h2>${escapeHtml(state.material.title)}</h2>
      <p>${escapeHtml(state.material.summary)}</p>
    </section>
    <section class="topic-list">${cardsHtml || '<p class="empty-state">No topics match your filter.</p>'}</section>`;

  content.querySelectorAll("[data-review-topic]").forEach(btn => {
    btn.addEventListener("click", () => {
      prog.reviewedTopics[btn.dataset.reviewTopic] = !prog.reviewedTopics[btn.dataset.reviewTopic];
      saveProgress();
      renderNotes();
    });
  });
  content.querySelectorAll(".jump-cards").forEach(btn => {
    btn.addEventListener("click", () => {
      state.topicFilter = btn.dataset.topic;
      switchTab("cards");
    });
  });
  content.querySelectorAll(".jump-quiz").forEach(btn => {
    btn.addEventListener("click", () => {
      state.topicFilter = btn.dataset.topic;
      switchTab("quiz");
    });
  });
}

function getActiveCards() {
  const prog = getCourseProgress();
  let cards = (state.shuffledCards || state.material.flashcards || []).map(c => ({ ...c, _id: `${c.topic_id}:${c.front}` }));
  if (state.topicFilter) cards = cards.filter(c => c.topic_id === state.topicFilter);
  if (state.weakCardsOnly) cards = cards.filter(c => prog.weakCards[c._id]);
  if (state.query) cards = cards.filter(c => matchesQuery(c.front, c.back, c.topic_id));
  return cards;
}

function renderCards() {
  const prog = getCourseProgress();
  const cards = getActiveCards();
  const weakCount = Object.values(prog.weakCards).filter(Boolean).length;
  const topicPill = state.topicFilter ? `<button class="ghost-button is-active" id="clear-topic-filter" type="button">Topic: ${escapeHtml(state.topicFilter)} ✕</button>` : "";
  const toolbar = `
    <div class="toolbar">
      <div class="toolbar-group">
        ${topicPill}
        <button class="ghost-button" id="shuffle-cards" type="button">SHUFFLE</button>
        <button class="ghost-button ${state.weakCardsOnly ? "is-active" : ""}" id="toggle-weak-cards" type="button">NEEDS REVIEW (${weakCount})</button>
      </div>
      <span class="mono-tag">SPACE = FLIP · ← / → = NAVIGATE</span>
    </div>`;

  if (!cards.length) {
    content.innerHTML = `${toolbar}<section class="empty-state"><h3>NO MATCHING FLASHCARDS</h3><p>Clear filters to view all flashcards in this course.</p></section>`;
    bindCardToolbar();
    return;
  }

  state.cardIndex = Math.min(state.cardIndex, cards.length - 1);
  const card = cards[state.cardIndex];
  const isWeak = Boolean(prog.weakCards[card._id]);

  content.innerHTML = `
    ${toolbar}
    <div class="card-layout">
      <button class="round-button" id="previous-card" type="button" aria-label="Previous flashcard">‹</button>
      <article class="flashcard" id="flashcard">
        <span class="card-label">CARD ${state.cardIndex + 1} / ${cards.length} · ${escapeHtml(card.topic_id)}</span>
        <h2>${escapeHtml(card.front)}</h2>
        <div class="card-actions"><button class="button" id="reveal-card" type="button">REVEAL ANSWER</button></div>
        <div class="answer">
          <p><strong>ANSWER:</strong> ${escapeHtml(card.back)}</p>
          <div class="card-actions">
            <button class="button button-amber" id="mark-weak" type="button">${isWeak ? "STILL NEEDS REVIEW" : "NEEDS REVIEW"}</button>
            <button class="button" id="mark-known" type="button">GOT IT ✓</button>
          </div>
        </div>
      </article>
      <button class="round-button" id="next-card" type="button" aria-label="Next flashcard">›</button>
    </div>`;

  bindCardToolbar();
  document.querySelector("#reveal-card").addEventListener("click", e => { document.querySelector("#flashcard").classList.add("is-revealed"); e.currentTarget.remove(); });
  document.querySelector("#previous-card").addEventListener("click", () => { state.cardIndex = (state.cardIndex - 1 + cards.length) % cards.length; renderCards(); });
  document.querySelector("#next-card").addEventListener("click", () => { state.cardIndex = (state.cardIndex + 1) % cards.length; renderCards(); });
  document.querySelector("#mark-weak").addEventListener("click", () => { prog.weakCards[card._id] = true; saveProgress(); state.cardIndex = (state.cardIndex + 1) % cards.length; renderCards(); });
  document.querySelector("#mark-known").addEventListener("click", () => { delete prog.weakCards[card._id]; saveProgress(); state.cardIndex = (state.cardIndex + 1) % Math.max(1, getActiveCards().length); renderCards(); });
}

function bindCardToolbar() {
  document.querySelector("#clear-topic-filter")?.addEventListener("click", () => { state.topicFilter = null; state.cardIndex = 0; renderCards(); });
  document.querySelector("#shuffle-cards")?.addEventListener("click", () => {
    const copy = [...(state.material.flashcards || [])];
    for (let i = copy.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [copy[i], copy[j]] = [copy[j], copy[i]]; }
    state.shuffledCards = copy; state.cardIndex = 0; renderCards();
  });
  document.querySelector("#toggle-weak-cards")?.addEventListener("click", () => { state.weakCardsOnly = !state.weakCardsOnly; state.cardIndex = 0; renderCards(); });
}

function scoreResponse(userText, expectedText) {
  const clean = s => s.toLowerCase().replace(/[^a-z0-9\s]/g, " ").split(/\s+/).filter(w => w.length > 3);
  const expectedWords = new Set(clean(expectedText));
  if (!expectedWords.size) return 1;
  const userWords = new Set(clean(userText));
  let hits = 0;
  expectedWords.forEach(w => { if (userWords.has(w)) hits++; });
  return hits / expectedWords.size;
}

function renderQuiz() {
  const prog = getCourseProgress();
  let questions = (state.material.quiz || []).map((q, idx) => ({ ...q, _idx: idx }));
  if (state.topicFilter) questions = questions.filter(q => q.topic_id === state.topicFilter);
  if (state.retryMissedOnly) questions = questions.filter(q => prog.quizResults[q._idx] === false);
  if (state.query) questions = questions.filter(q => matchesQuery(q.question, q.answer, q.topic_id));

  const totalAnswered = Object.keys(prog.quizResults).length;
  const totalCorrect = Object.values(prog.quizResults).filter(Boolean).length;
  const missedCount = Object.values(prog.quizResults).filter(v => v === false).length;
  const topicPill = state.topicFilter ? `<button class="ghost-button is-active" id="clear-quiz-topic" type="button">Topic: ${escapeHtml(state.topicFilter)} ✕</button>` : "";

  const toolbar = `
    <div class="toolbar">
      <div class="toolbar-group">
        ${topicPill}
        <span class="mono-tag">SCORE: <strong class="accent-lime">${totalCorrect}/${totalAnswered}</strong></span>
        <button class="ghost-button ${state.retryMissedOnly ? "is-active" : ""}" id="toggle-missed" type="button">RETRY MISSED (${missedCount})</button>
      </div>
      <button class="ghost-button" id="clear-quiz" type="button">RESET QUIZ</button>
    </div>`;

  const listHtml = questions.map(item => {
    const prev = prog.quizResults[item._idx];
    const badge = prev === true ? '<span class="badge badge-low">CORRECT</span>' : prev === false ? '<span class="badge badge-high">NEEDS REVIEW</span>' : "";
    const hintBtn = item.hint ? `<button class="ghost-button show-hint" type="button" data-hint="${escapeHtml(item.hint)}">HINT</button>` : "";
    return `
      <article class="question" id="question-${item._idx}">
        <div class="topic-header"><h3>Q${item._idx + 1} // ${escapeHtml(item.topic_id)}</h3>${badge}</div>
        <p>${escapeHtml(item.question)}</p>
        <textarea class="quiz-input" placeholder="TYPE YOUR ANSWER TO SELF-CHECK…"></textarea>
        <div class="quiz-actions">
          <button class="button check-answer" type="button" data-idx="${item._idx}">CHECK ANSWER</button>
          ${hintBtn}
          <button class="ghost-button mark-result" type="button" data-idx="${item._idx}" data-ok="true">✓ GOT IT</button>
          <button class="ghost-button mark-result" type="button" data-idx="${item._idx}" data-ok="false">✗ MISSED</button>
        </div>
        <div class="hint-slot"></div>
        <div class="quiz-answer"><strong>REFERENCE ANSWER:</strong><br>${escapeHtml(item.answer)}<div class="quiz-feedback"></div></div>
      </article>`;
  }).join("");

  content.innerHTML = `${toolbar}<section class="question-list">${listHtml || '<p class="empty-state">No matching quiz questions.</p>'}</section>`;

  document.querySelector("#clear-quiz-topic")?.addEventListener("click", () => { state.topicFilter = null; renderQuiz(); });
  document.querySelector("#toggle-missed")?.addEventListener("click", () => { state.retryMissedOnly = !state.retryMissedOnly; renderQuiz(); });
  document.querySelector("#clear-quiz")?.addEventListener("click", () => { prog.quizResults = {}; saveProgress(); renderQuiz(); });
  content.querySelectorAll(".show-hint").forEach(btn => btn.addEventListener("click", () => {
    btn.closest(".question").querySelector(".hint-slot").innerHTML = `<p class="hint-text">// HINT: ${escapeHtml(btn.dataset.hint)}</p>`;
    btn.remove();
  }));
  content.querySelectorAll(".check-answer").forEach(btn => btn.addEventListener("click", () => {
    const card = btn.closest(".question");
    const idx = Number(btn.dataset.idx);
    const item = state.material.quiz[idx];
    const userAnswer = card.querySelector(".quiz-input").value.trim();
    card.classList.add("is-revealed");
    const fb = card.querySelector(".quiz-feedback");
    if (userAnswer) {
      const sim = scoreResponse(userAnswer, item.answer);
      const passed = sim >= 0.45;
      prog.quizResults[idx] = passed;
      saveProgress();
      fb.className = `quiz-feedback ${passed ? "is-good" : "is-warn"}`;
      fb.textContent = passed
        ? `STRONG MATCH (${Math.round(sim * 100)}% KEY CONCEPT OVERLAP). MARKED CORRECT.`
        : `PARTIAL MATCH (${Math.round(sim * 100)}% OVERLAP). SCHEDULED FOR 1-DAY REVIEW.`;
    }
  }));
  content.querySelectorAll(".mark-result").forEach(btn => btn.addEventListener("click", () => {
    prog.quizResults[Number(btn.dataset.idx)] = btn.dataset.ok === "true";
    saveProgress();
    renderQuiz();
  }));
}

function renderMastery() {
  const prog = getCourseProgress();
  const topics = state.material.topics || [];
  const questions = state.material.quiz || [];
  const reviewedCount = topics.filter(t => prog.reviewedTopics[t.id]).length;
  const answered = Object.keys(prog.quizResults).length;
  const correct = Object.values(prog.quizResults).filter(Boolean).length;
  const accuracy = answered ? Math.round((correct / answered) * 100) : 0;

  const topicRows = topics.map(t => {
    const tQ = questions.map((q, idx) => ({ q, idx })).filter(x => x.q.topic_id === t.id);
    const tAns = tQ.filter(x => prog.quizResults[x.idx] !== undefined);
    const tCor = tAns.filter(x => prog.quizResults[x.idx] === true).length;
    const pct = tAns.length ? Math.round((tCor / tAns.length) * 100) : (prog.reviewedTopics[t.id] ? 60 : 0);
    const color = pct < 60 ? "var(--red)" : pct < 85 ? "var(--blue)" : "var(--lime)";
    const priority = pct < 60 ? "HIGH PRIORITY — REVISES IN 1 DAY" : pct < 85 ? "MEDIUM — REVISES IN 3 DAYS" : "MASTERED — REVISES IN 7+ DAYS";
    return `
      <article class="mastery-card">
        <div class="topic-header"><h3>${escapeHtml(t.title)}</h3><span class="mono-tag">${pct}% · ${priority}</span></div>
        <div class="progress-track"><div class="progress-fill" style="width:${pct}%; background:${color};"></div></div>
      </article>`;
  }).join("");

  content.innerHTML = `
    <div class="stats-grid">
      <div class="stat-box"><div class="stat-val">${reviewedCount}/${topics.length}</div><div class="stat-lbl">TOPICS REVIEWED</div></div>
      <div class="stat-box"><div class="stat-val">${accuracy}%</div><div class="stat-lbl">QUIZ ACCURACY (${correct}/${answered})</div></div>
      <div class="stat-box"><div class="stat-val">${Object.values(prog.weakCards).filter(Boolean).length}</div><div class="stat-lbl">WEAK CARDS FLAGGED</div></div>
    </div>
    <section class="mastery-list">${topicRows}</section>`;
}

function switchTab(view) {
  document.querySelector(".tab.is-active")?.classList.remove("is-active");
  document.querySelector(`.tab[data-view="${view}"]`)?.classList.add("is-active");
  state.view = view;
  render();
}

function render() {
  if (!state.material) return showEmpty();
  if (state.view === "cards") return renderCards();
  if (state.view === "quiz") return renderQuiz();
  if (state.view === "mastery") return renderMastery();
  renderNotes();
}

document.querySelectorAll(".tab").forEach(tab => tab.addEventListener("click", () => {
  state.topicFilter = null;
  switchTab(tab.dataset.view);
}));
searchInput.addEventListener("input", () => { state.query = searchInput.value.trim(); state.cardIndex = 0; render(); });

document.addEventListener("keydown", event => {
  if (state.view !== "cards" || ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
  if (event.code === "Space") { const btn = document.querySelector("#reveal-card"); if (btn) { event.preventDefault(); btn.click(); } }
  else if (event.code === "ArrowRight") { document.querySelector("#next-card")?.click(); }
  else if (event.code === "ArrowLeft") { document.querySelector("#previous-card")?.click(); }
});

async function start() {
  try {
    const response = await fetch("materials/index.json");
    if (!response.ok) throw new Error("Course catalog unavailable.");
    const catalog = await response.json();
    state.catalog = Array.isArray(catalog.courses) ? catalog.courses : [];
    if (heroCourseCount) heroCourseCount.textContent = `${String(state.catalog.length).padStart(2, "0")} COURSES`;
    if (!state.catalog.length) return showEmpty();
    renderSubjectBrowser();
    await selectCourse(state.catalog[0].id);
  } catch (error) {
    statusEl.textContent = error.message;
    showEmpty();
  }
}
start();
