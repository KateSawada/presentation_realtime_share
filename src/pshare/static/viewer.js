"use strict";
const $ = (id) => document.getElementById(id);
const session = document.body.dataset.session;
const stage = $("stage"), frame = $("frame"), slide = $("slide"), thumbs = $("thumbs");
const prev = $("prev"), next = $("next"), latest = $("latest"), notice = $("notice"), toggle = $("toggle"), auto = $("auto");

let revealed = 0;   // 公開済みの最終ページ
let wanted = 0;     // 表示したいページ
let shown = 0;      // 実際に表示できているページ
let meta = null;    // 表示中ページの寸法とリンク
let ended = false;

// 発表ごとにURLを変え、前回の発表のキャッシュを表示しないようにする
const url = (n, kind) => `/pages/${n}${kind}?s=${session}`;

// ---- ページの読み込み ----
const cache = new Map();
function load(n) {
  if (!cache.has(n)) {
    const image = new Image();
    const job = Promise.all([
      fetch(url(n, "/links")).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }),
      new Promise((ok, ng) => { image.onload = ok; image.onerror = ng; image.src = url(n, ".webp"); }),
    ]).then(([m]) => m);
    job.catch(() => cache.delete(n));
    cache.set(n, job);
  }
  return cache.get(n);
}

async function show(n) {
  if (ended) return;
  wanted = n;
  updateControls();
  let m;
  try {
    m = await load(n);
  } catch {
    if (wanted === n && !ended) {
      say("スライドを読み込めません。再試行しています…");
      setTimeout(() => { if (wanted === n && shown !== n) show(n); }, 2000);
    }
    return;
  }
  if (wanted !== n || ended) return;   // 読み込み中に別のページへ移動した
  meta = m;
  shown = n;
  slide.src = url(n, ".webp");
  slide.alt = `スライド ${n}`;
  frame.hidden = false;
  say("");
  fit();
  drawLinks();
  history.replaceState(null, "", `#${n}`);
  for (const k of [n + 1, n - 1]) if (k >= 1 && k <= revealed) load(k).catch(() => {});
}

function fit() {
  if (!meta) return;
  const scale = Math.min(stage.clientWidth / meta.width, stage.clientHeight / meta.height);
  frame.style.width = `${Math.floor(meta.width * scale)}px`;
  frame.style.height = `${Math.floor(meta.height * scale)}px`;
}
new ResizeObserver(fit).observe(stage);

function drawLinks() {
  const items = [];
  for (const link of meta.links) {
    let el;
    if (link.url) {
      el = document.createElement("a");
      el.href = link.url;
      el.target = "_blank";
      el.rel = "noopener noreferrer";
      el.title = link.url;
      el.setAttribute("aria-label", link.url);
    } else {
      if (link.page > revealed) continue;   // 未公開ページへのリンクは公開されるまで出さない
      el = document.createElement("button");
      el.type = "button";
      el.setAttribute("aria-label", `${link.page}ページ目へ`);
      el.onclick = () => go(link.page);
    }
    const [x, y, w, h] = link.rect;
    Object.assign(el.style, { left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${h * 100}%` });
    items.push(el);
  }
  $("links").replaceChildren(...items);
}

// ---- 自動ページ送り ----
// 発表ごとに覚えておき、再読み込みしても選択を保つ
const AUTO_OFF = `off:${session}`;
auto.checked = sessionStorage.getItem("auto") !== AUTO_OFF;
function setAuto(on) {
  auto.checked = on;
  sessionStorage.setItem("auto", on ? "on" : AUTO_OFF);
  if (on && revealed && wanted !== revealed) show(revealed);
}
auto.onchange = () => setAuto(auto.checked);

// ---- 移動 ----
// 聴衆の操作による移動。実際にページが変わるときは、自動ページ送りを外す
function go(n) {
  if (n < 1 || n > revealed || n === wanted) return;
  setAuto(false);
  show(n);
}

function updateControls() {
  // disabled にすると、フォーカスが残ったボタンが矢印キーの入力を飲み込むため aria-disabled を使う
  prev.setAttribute("aria-disabled", String(wanted <= 1));
  next.setAttribute("aria-disabled", String(wanted >= revealed));
  $("number").textContent = wanted ? `${wanted}ページ目` : "";
  if (wanted >= revealed) latest.hidden = true;
  for (const b of thumbs.children) {
    const current = Number(b.dataset.page) === wanted;
    if (current && b.getAttribute("aria-current") !== "true") b.scrollIntoView({ block: "nearest" });
    b.setAttribute("aria-current", String(current));
  }
}

prev.onclick = () => go(wanted - 1);
next.onclick = () => go(wanted + 1);
latest.onclick = () => setAuto(true);   // 最新へ移動し、自動ページ送りも再開する

document.addEventListener("keydown", (e) => {
  if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || e.isComposing) return;
  if (e.key === "ArrowLeft") { e.preventDefault(); go(wanted - 1); }
  else if (e.key === "ArrowRight") { e.preventDefault(); go(wanted + 1); }
  else if (e.key === "Escape") openThumbs(false);
});

// スワイプ。拡大中と2本指の操作ではページを移動しない
let start = null;
const zoomed = () => window.visualViewport && window.visualViewport.scale > 1.01;
stage.addEventListener("touchstart", (e) => {
  start = e.touches.length === 1 && !zoomed() ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null;
}, { passive: true });
stage.addEventListener("touchcancel", () => { start = null; });
stage.addEventListener("touchend", (e) => {
  if (!start || zoomed()) return;
  const dx = e.changedTouches[0].clientX - start.x, dy = e.changedTouches[0].clientY - start.y;
  start = null;
  if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.5) go(wanted + (dx < 0 ? 1 : -1));
});

// ---- サムネイル一覧 ----
function openThumbs(open) {
  thumbs.classList.toggle("open", open);
  toggle.setAttribute("aria-expanded", String(open));
  toggle.textContent = open ? "閉じる" : "一覧";
}
toggle.onclick = () => openThumbs(!thumbs.classList.contains("open"));

function addThumbs() {
  for (let n = thumbs.children.length + 1; n <= revealed; n++) {
    const b = document.createElement("button");
    b.type = "button";
    b.dataset.page = n;
    const img = new Image();
    img.loading = "lazy";
    img.alt = "";
    img.src = url(n, "/thumb.webp");
    b.append(img, `${n}ページ目`);
    b.onclick = () => { go(n); openThumbs(false); };
    thumbs.append(b);
  }
}

// ---- 同期 ----
function say(text) { notice.textContent = text; notice.hidden = !text; }

function onState(state) {
  if (!state.revealed) return;
  const first = revealed === 0, grew = state.revealed > revealed;
  revealed = state.revealed;
  addThumbs();
  if (first) {
    const saved = Number(location.hash.slice(1));
    show(!auto.checked && Number.isInteger(saved) && saved >= 1 && saved <= revealed ? saved : revealed);
  } else if (auto.checked && wanted !== revealed) {
    show(revealed);
  } else {
    if (grew) latest.hidden = false;
    if (meta) drawLinks();
    if (shown !== wanted) show(wanted);
  }
  updateControls();
}

function finish() {
  ended = true;
  clearTimeout(timer);
  if (source) source.close();
  frame.hidden = true;
  thumbs.replaceChildren();
  for (const el of [latest, prev, next, $("info")]) el.hidden = true;
  say("スライドの公開は終了しました。");
}

let source = null, timer = 0;
function connect() {
  if (ended) return;
  if (source) source.close();
  source = new EventSource("/events");
  alive();
  source.addEventListener("state", (e) => {
    alive();
    if (shown === wanted) say("");
    onState(JSON.parse(e.data));
  });
  source.addEventListener("ping", alive);
  source.addEventListener("ended", finish);
  source.onerror = () => {
    say("接続が切れました。再接続しています…");
    clearTimeout(timer);
    timer = setTimeout(recover, 2000);
  };
}

// サーバーからは15秒ごとに通知が届く。途絶えたら切断とみなす
function alive() { clearTimeout(timer); timer = setTimeout(recover, 40000); }

async function recover() {
  try {
    // 認証が切れている（別の発表に切り替わった、終了した）場合は終了画面にする
    const r = await fetch("/pages/1/links", { cache: "no-store" });
    if (r.status === 401) return finish();
  } catch { /* 圏外など。下で再接続を試みる */ }
  connect();
}

document.addEventListener("visibilitychange", () => { if (!document.hidden) recover(); });
window.addEventListener("pageshow", (e) => { if (e.persisted) recover(); });
connect();
