'use strict';

const $ = (id) => document.getElementById(id);
const api = () => window.pywebview.api;

const state = {
  month: null,
  supplier: null,
  txnId: null,      // null = 그 업체의 그 달 전체
  txns: [],
  items: [],
  itemId: null,
  picked: new Set(), // 선택한 품목 id
};

// 배지 안에서 이모지 대신 쓰는 작은 선 굵기 아이콘 (다른 SVG 아이콘과 같은 스타일)
const ICON_WARN = '<svg class="tag-icon" viewBox="0 0 24 24" aria-hidden="true">' +
  '<path d="M12 4 2.5 20h19Z"/><path d="M12 10v4M12 17.2v.1"/></svg>';

const won = (n) => Number(n || 0).toLocaleString('ko-KR');
const num = (v) => {
  const n = parseInt(String(v ?? '').replace(/[^\d-]/g, ''), 10);
  return Number.isFinite(n) ? n : 0;
};
const monthLabel = (m) => { const [y, mm] = m.split('-'); return `${y}년 ${Number(mm)}월`; };
const dateLabel = (d) => (d || '').replace(/-/g, '.');

/* ── 공통 UI ─────────────────────────────────────── */

function toast(msg, isError) {
  const el = document.createElement('div');
  el.className = 'toast' + (isError ? ' err' : '');
  el.textContent = msg;
  $('toast-area').appendChild(el);
  setTimeout(() => {
    el.classList.add('out');
    el.addEventListener('animationend', () => el.remove());
  }, isError ? 4600 : 2400);
}

let busyDepth = 0;
let busyTimer = null;
let busyShownAt = 0;
async function busy(fn) {
  if (++busyDepth === 1) {
    $('loading').setAttribute('aria-busy', 'true');
    busyTimer = setTimeout(() => {
      busyTimer = null;
      busyShownAt = Date.now();
      $('loading').classList.add('open');
    }, 180);
  }
  // finally 안에서 return을 쓰면 try의 반환값이 조용히 undefined로
  // 덮인다(자바스크립트의 잘 알려진 함정) — 그래서 여기선 finally 안에
  // return을 절대 쓰지 않고 if/else로만 흐름을 나눈다. 실제로 이 버그
  //때문에 아주 빨리 끝나는 호출(180ms 안에 끝남)의 결과값이 undefined가
  // 되어 그 뒤 res.ok 참조가 죽는 걸 테스트 중에 발견했다.
  try {
    return await fn();
  } finally {
    if (--busyDepth === 0) {
      $('loading').setAttribute('aria-busy', 'false');
      if (busyTimer) {
        clearTimeout(busyTimer);
        busyTimer = null;
      } else {
        const remaining = Math.max(0, 240 - (Date.now() - busyShownAt));
        setTimeout(() => $('loading').classList.remove('open'), remaining);
      }
    }
  }
}

function stagger(nodes, step = 24, max = 12) {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  nodes.forEach((n, i) => { n.style.animationDelay = `${Math.min(i, max) * step}ms`; });
}

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

/* 빈 화면에는 다음에 할 일을 바로 누를 수 있는 버튼을 둔다.
   goId는 같은 일을 하는 기존 버튼의 id — 그 버튼을 대신 눌러 준다. */
function emptyHtml(kind, title, sub, action, goId) {
  const icons = {
    record: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z"/><path d="M14 2v6h6M8 15h8M8 18h5"/></svg>',
    box: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m21 8-9-5-9 5 9 5 9-5Z"/><path d="M3 8v8l9 5 9-5V8M12 13v8"/></svg>',
  };
  return `<div class="empty">
    <div class="empty-icon">${icons[kind] || icons.record}</div>
    <div class="empty-title">${esc(title)}</div>
    <div class="empty-sub">${esc(sub)}</div>
    ${action ? `<button class="btn" type="button" data-go="${goId}">${esc(action)}</button>` : ''}</div>`;
}

/* div로 만든 목록 줄도 Tab으로 옮겨 다니고 Enter/Space로 고를 수 있게 한다 */
function makeActivatable(el, fn) {
  el.tabIndex = 0;
  el.setAttribute('role', 'button');
  el.addEventListener('click', fn);
  el.addEventListener('keydown', (e) => {
    if (e.target !== el || (e.key !== 'Enter' && e.key !== ' ')) return;
    e.preventDefault();
    fn();
  });
}

/* 숫자가 바뀔 때 살짝 튕기는 모션 */
function setNum(el, value) {
  const next = won(value);
  if (el.textContent === next) return;
  el.textContent = next;
  el.classList.remove('bump');
  void el.offsetWidth;
  el.classList.add('bump');
}

/* 합계처럼 눈에 띄어야 할 숫자는 자리마다 굴러가다 멈추게 한다.
   작은 숫자(품목별 단가 등)까지 전부 이러면 산만해지므로 사이드바
   합계 몇 곳에만 쓴다.

   쉼표·"원" 글자도 숫자와 똑같이 한 칸짜리(안 도는) 릴로 감싼다 —
   도는 자리만 inline-block, 나머지는 원래 글자 흐름 그대로 두면
   서로 정렬 기준이 달라 자리마다 높이가 들쭉날쭉해 보였다(실제로
   그렇게 보인다는 지적을 받았다). */
function rollNumber(el, value, opts = {}) {
  const text = won(value) + (opts.won ? '원' : '');
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    el.textContent = text;
    return;
  }
  const frag = document.createDocumentFragment();
  let digitIndex = 0;
  for (const ch of text) {
    const isDigit = /[0-9]/.test(ch);
    const reel = document.createElement('span');
    reel.className = isDigit ? 'reel digit' : 'reel';
    const strip = document.createElement('span');
    strip.className = 'reel-strip';

    let seq = [ch];
    if (isDigit) {
      const spins = 9 + Math.floor(Math.random() * 4);
      seq = Array.from({ length: spins }, () => Math.floor(Math.random() * 10));
      seq.push(Number(ch));
    }
    for (const d of seq) {
      const cell = document.createElement('span');
      cell.className = 'reel-cell';
      cell.textContent = d;
      strip.appendChild(cell);
    }
    reel.appendChild(strip);
    frag.appendChild(reel);

    if (isDigit) {
      const delay = digitIndex * 45;
      digitIndex++;
      requestAnimationFrame(() => requestAnimationFrame(() => {
        strip.style.transitionDelay = `${delay}ms`;
        strip.style.transform = `translateY(-${seq.length - 1}em)`;
      }));
    }
  }
  el.textContent = '';
  el.appendChild(frag);
}

/* ── 월 / 업체 ───────────────────────────────────── */

let budgetDashboard = null;
let budgetCloseTimer = null;

/* 막대 위 눈금이 딱 떨어지는 값(1/2/5 × 10ⁿ)이 되도록 최댓값을 살짝
   올림한다 — 그래야 "최고 사용액 근처"가 아니라 실제로 읽을 수 있는
   눈금(예: 5,000,000원)이 나온다. */
function niceAxisMax(value) {
  if (!(value > 0)) return 1;
  const magnitude = Math.pow(10, Math.floor(Math.log10(value)));
  const normalized = value / magnitude;
  const step = normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 5 ? 5 : 10;
  return step * magnitude;
}

function animateBudgetMoney(el, value) {
  const target = Number(value || 0);
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    el.textContent = `${won(target)}원`;
    return;
  }
  const started = performance.now();
  const duration = 620;
  el.setAttribute('aria-live', 'off');
  const draw = (now) => {
    // 첫 프레임의 시각(now)이 started보다 앞설 수 있다 — 그대로 두면 진행률이
    // 음수가 되어 잔액이 잠깐 마이너스로 보인다. 0~1 사이로 묶는다.
    const progress = Math.min(1, Math.max(0, (now - started) / duration));
    const eased = 1 - Math.pow(1 - progress, 4);
    el.textContent = `${won(Math.round(target * eased))}원`;
    if (progress < 1) requestAnimationFrame(draw);
    else el.setAttribute('aria-live', 'polite');
  };
  requestAnimationFrame(draw);
}

function renderBudgetDashboard(data) {
  budgetDashboard = data;
  const budget = Number(data.budget || 0); // 4개년 합계 — 아래쪽 "예산 기준 관리" 입력값
  const spent = Number(data.spent || 0);   // 누적(전체 기간) 사용액
  const months = Array.isArray(data.monthly) ? data.monthly : [];
  const latest = months.at(-1);
  const average = months.length ? Math.round(spent / months.length) : 0;

  // 연차별 계획은 배열로 따로 관리된다. "해당년도"는 오늘 날짜가 몇 번째
  // 연차인지를 계산해 그 값을 가져온 것 — 연구원 입장에서는 4개년 합계보다
  // "올해 얼마 남았는지"가 훨씬 실감 나는 숫자라 메인 지표로 올렸다.
  const annual = Array.isArray(data.annual_budget) ? data.annual_budget : [];
  const startYear = 2026;
  const nowDate = new Date();
  const yearIndex = annual.length
    ? Math.min(Math.max(nowDate.getFullYear() - startYear, 0), annual.length - 1)
    : -1;
  const yearBudget = yearIndex >= 0 ? Number(annual[yearIndex] || 0) : 0;
  const yearLabel = yearIndex >= 0 ? `${startYear + yearIndex}년` : '해당년도';
  const yearSpent = months
    .filter((m) => String(m.month).slice(0, 4) === String(startYear + yearIndex))
    .reduce((sum, m) => sum + Number(m.spent || 0), 0);
  const yearBalance = yearBudget - yearSpent;
  const yearRate = yearBudget > 0 ? (yearSpent / yearBudget) * 100 : 0;

  $('budget-spent').textContent = `${won(spent)}원`;
  $('budget-average').textContent = `${won(average)}원`;
  $('budget-latest').textContent = latest
    ? `최근 ${monthLabel(latest.month)} · ${Number(latest.item_count || 0)}개 품목`
    : '아직 등록된 월이 없습니다';

  $('budget-hero-label-text').textContent = `${yearLabel} 남은 잔액`;
  $('budget-year-total-label').textContent = `${yearLabel} 재료비 총액`;
  $('budget-year-total').textContent = yearBudget ? `${won(yearBudget)}원` : '—';
  $('budget-year-total-note').textContent = yearBudget
    ? `${yearLabel} 계획 배정 금액` : '연차별 계획 금액이 없습니다';

  const balanceEl = $('budget-balance');
  if (yearBudget) animateBudgetMoney(balanceEl, yearBalance);
  else balanceEl.textContent = '예산을 입력하세요';
  balanceEl.classList.toggle('over', yearBudget > 0 && yearBalance < 0);
  $('budget-balance-note').textContent = yearBudget > 0 && yearBalance < 0
    ? `${yearLabel} 배정액보다 ${won(Math.abs(yearBalance))}원 더 집행된 참고값입니다.`
    : yearBudget ? `${yearLabel} 배정액에서 같은 해 발주 총액을 뺀 금액입니다.` : '연차별 계획 금액을 등록하면 잔액을 계산합니다.';

  const status = $('budget-status-chip');
  status.classList.toggle('over', yearBudget > 0 && yearBalance < 0);
  status.classList.toggle('unset', !yearBudget);
  status.classList.toggle('warn', yearBudget > 0 && yearBalance >= 0 && yearRate >= 80);
  status.textContent = !yearBudget ? '예산 미설정' : yearBalance < 0 ? '예산 초과' : yearRate >= 80 ? '집행률 주의' : '집행 여유';
  $('budget-rate').textContent = yearBudget ? `${yearRate.toFixed(1)}%` : '예산 미설정';
  // width가 아니라 transform(scaleX)으로 채운다 — 폭을 직접 바꾸면 매 프레임
  // 레이아웃을 다시 계산해야 해서(레이아웃 스래싱) 버벅일 수 있다.
  $('budget-progress-fill').style.transform = `scaleX(${Math.min(100, Math.max(0, yearRate)) / 100})`;
  $('budget-progress-fill').classList.toggle('warn', yearBudget > 0 && yearRate >= 80 && yearRate <= 100);
  $('budget-progress-fill').classList.toggle('over', yearBudget > 0 && yearRate > 100);
  $('budget-progress-fill').parentElement.setAttribute('aria-valuenow', String(Math.round(Math.min(100, Math.max(0, yearRate)))));

  // 지금 페이스가 이어지면 언제쯤 바닥나는지 — 잔액 숫자 하나만 보여주는 것보다
  // 실제 판단(더 사도 되나?)에 도움이 되는 문장이라 새로 추가했다.
  const projection = $('budget-projection');
  if (!yearBudget || !average) {
    projection.textContent = '';
  } else if (yearBalance <= 0) {
    projection.textContent = `이미 ${yearLabel} 배정액을 초과해서 집행했습니다.`;
  } else {
    const monthsLeft = yearBalance / average;
    projection.textContent = monthsLeft >= 12
      ? '지금 페이스라면 올해 예산은 여유가 있습니다.'
      : (() => {
          const proj = new Date(nowDate.getFullYear(), nowDate.getMonth() + Math.round(monthsLeft), 1);
          return `지금 페이스가 이어지면 ${proj.getFullYear()}년 ${proj.getMonth() + 1}월경 소진될 것으로 보입니다.`;
        })();
  }

  $('budget-input').value = budget ? won(budget) : '';
  // 여러 명이 볼 수 있는 공용 값이라, 마지막으로 언제 바뀌었는지 보여
  // 줘야 "누가 바꿨나" 걱정 없이 안심하고 참고할 수 있다.
  $('budget-updated').textContent = data.updated_at
    ? `최근 수정 ${String(data.updated_at).slice(0, 16).replace('T', ' ')}` : '';

  const years = $('budget-years');
  years.innerHTML = '';
  const annualTotal = annual.reduce((sum, value) => sum + Number(value || 0), 0);
  const annualMax = Math.max(...annual.map((value) => Number(value || 0)), 1);
  annual.forEach((value, index) => {
    const amount = Number(value || 0);
    const share = annualTotal ? amount / annualTotal * 100 : 0;
    const row = document.createElement('div');
    row.className = 'budget-year-row' + (index === yearIndex ? ' current' : '');
    row.innerHTML = `<b>${startYear + index}년</b><span class="budget-year-bar"><i style="width:${amount / annualMax * 100}%;--bar-delay:${index * 55}ms"></i></span><strong>${won(amount)}원</strong><em>${share.toFixed(1)}%</em>`;
    years.appendChild(row);
  });
  if (!annual.length) years.innerHTML = '<div class="budget-empty">연차별 계획 금액이 없습니다.</div>';

  $('budget-month-summary').textContent = months.length ? `${months.length}개월 · 누적 ${won(spent)}원` : '등록된 사용 내역 없음';
  const wrap = $('budget-months');
  const axis = $('budget-chart-axis');
  wrap.innerHTML = '';
  if (!months.length) {
    axis.innerHTML = '';
    wrap.innerHTML = '<div class="budget-empty">발주 목록을 가져오면 월별 사용액이 여기에 표시됩니다.</div>';
    return;
  }
  const rawMax = Math.max(...months.map((m) => Number(m.spent || 0)), 1);
  const axisMax = niceAxisMax(rawMax);

  // 눈금은 딱 떨어지는 값(0/25/50/75/100%)으로 위에서 아래로 그린다 —
  // 막대만 보고 대략적인 금액도 가늠할 수 있어야 "가독성 좋은" 그래프다.
  axis.innerHTML = [4, 3, 2, 1, 0].map((step) =>
    `<span>${won(Math.round(axisMax * step / 4))}</span>`).join('');

  months.forEach((row, index) => {
    const spentValue = Number(row.spent || 0);
    const el = document.createElement('div');
    el.className = 'budget-month' + (row === latest ? ' current' : '');
    el.tabIndex = 0;
    el.setAttribute('aria-label', `${monthLabel(row.month)}, ${won(spentValue)}원, ${Number(row.item_count || 0)}개 품목`);
    el.innerHTML = `<div class="budget-month-label"><b>${esc(monthLabel(row.month))}</b><span>${won(spentValue)}원</span></div>
      <div class="budget-month-track"><i style="height:${spentValue ? Math.max(2, spentValue / axisMax * 100) : 0}%;--bar-delay:${Math.min(index, 12) * 38}ms"></i></div>
      <small class="budget-month-count">${Number(row.item_count || 0)}개 품목</small>`;
    wrap.appendChild(el);
  });

  requestAnimationFrame(() => {
    const scroller = $('budget-chart-scroll');
    scroller.scrollLeft = scroller.scrollWidth;
  });
}

async function openBudget() {
  if (budgetCloseTimer) clearTimeout(budgetCloseTimer);
  $('budget-wrap').hidden = false;
  $('budget-wrap').classList.remove('page-leave');
  $('budget-wrap').classList.add('page-enter');
  $('btn-budget').setAttribute('aria-pressed', 'true');   // 지금 보고 있는 화면 표시
  document.querySelector('.body').hidden = true;
  const data = await busy(() => api().get_budget_dashboard());
  renderBudgetDashboard(data);
  $('budget-close').focus();
}

async function saveBudget() {
  const raw = $('budget-input').value;
  // 빈 칸으로 두고 저장을 누르면(실수로 다 지웠을 때 포함) 모두가 보는
  // 공용 예산이 조용히 0원으로 바뀌어 버린다 — 숫자를 넣었을 때만 저장한다.
  if (!raw.trim()) return toast('예산 금액을 입력하세요', true);
  const amount = num(raw);
  if (!amount) return toast('예산 금액을 숫자로 입력하세요', true);
  const res = await busy(() => api().set_research_material_budget(amount));
  if (!res.ok) return toast(res.error || '예산을 저장하지 못했어요', true);
  const data = await api().get_budget_dashboard();
  renderBudgetDashboard(data);
  toast('재료비 예산을 저장했어요');
}

function closeBudget() {
  const page = $('budget-wrap');
  if (page.hidden) return;
  page.classList.remove('page-enter');
  page.classList.add('page-leave');
  $('btn-budget').setAttribute('aria-pressed', 'false');
  const finish = () => {
    page.hidden = true;
    page.classList.remove('page-leave');
    document.querySelector('.body').hidden = false;
    $('btn-budget').focus();
    budgetCloseTimer = null;
  };
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) finish();
  else budgetCloseTimer = setTimeout(finish, 150);
}

async function loadMonths() {
  const months = await api().get_months();
  const sel = $('month');
  sel.innerHTML = '';

  if (!months.length) {
    state.month = state.supplier = null;
    sel.innerHTML = '<option>기록 없음</option>';
    sel.disabled = true;
    $('supplier').innerHTML = '<option>—</option>';
    $('supplier').disabled = true;
    renderTxns([]); renderItems([]); updateSums([]);
    return;
  }

  sel.disabled = false;
  for (const m of months) {
    const o = document.createElement('option');
    o.value = m; o.textContent = monthLabel(m);
    sel.appendChild(o);
  }
  if (!months.includes(state.month)) state.month = months[0];
  sel.value = state.month;
  await loadSuppliers();
}

async function loadSuppliers() {
  const list = await api().get_suppliers(state.month);
  const sel = $('supplier');
  sel.innerHTML = '';
  sel.disabled = !list.length;

  for (const s of list) {
    const o = document.createElement('option');
    o.value = s.supplier;
    o.textContent = s.supplier || '(업체 미지정)';
    sel.appendChild(o);
  }
  const names = list.map((s) => s.supplier);
  if (!names.includes(state.supplier)) state.supplier = names[0] ?? null;
  if (state.supplier !== null) sel.value = state.supplier;

  await loadTxns();
}

async function loadTxns() {
  if (!state.month || state.supplier === null) {
    state.txns = []; renderTxns([]); renderItems([]); updateSums([]);
    return;
  }
  state.txns = await api().get_transactions(state.month, state.supplier);
  renderTxns(state.txns);
  if (!state.txns.some((t) => t.id === state.txnId)) state.txnId = null;
  await loadItems();
}

/* ── 입고 건 목록 ────────────────────────────────── */

function renderTxns(txns) {
  const list = $('txn-list');
  const allWrap = $('txn-all-wrap');
  list.innerHTML = '';
  allWrap.innerHTML = '';
  $('txn-count').textContent = txns.length ? `입고 ${txns.length}건` : '입고 건';
  $('txn-list-label').hidden = !txns.length;

  if (txns.length) {
    // 대부분 날짜별로 하나씩 들여다보기보다 전체 합계를 본다 — 맨 위에 고정해 돋보이게 한다
    const totalAmount = txns.reduce((sum, t) => sum + (t.total_amount || 0), 0);
    const all = document.createElement('div');
    all.className = 'txn-card txn-card-all' + (state.txnId === null ? ' active' : '');
    all.innerHTML = `<div class="txn-all-label">${esc(monthLabel(state.month))} 전체</div>
      <div class="txn-all-total"></div>
      <div class="txn-all-count">${txns.length}건 합산</div>`;
    all.setAttribute('aria-pressed', String(state.txnId === null));
    makeActivatable(all, () => selectTxn(null));
    allWrap.appendChild(all);
    rollNumber(all.querySelector('.txn-all-total'), totalAmount, { won: true });
  }

  // 업체는 위쪽 선택칸에서 이미 골랐으므로 줄마다 다시 적지 않는다 — 날짜와 금액만.
  for (const t of txns) {
    const card = document.createElement('div');
    card.className = 'txn-card' + (t.id === state.txnId ? ' active' : '');
    card.dataset.id = t.id;
    card.innerHTML = `<div class="txn-date">${dateLabel(t.date)}</div>
      <div class="txn-total">${won(t.total_amount)}원</div>`;
    card.setAttribute('aria-pressed', String(t.id === state.txnId));
    makeActivatable(card, () => selectTxn(t.id));
    list.appendChild(card);
  }
  stagger([...list.children]);
}

async function selectTxn(txnId) {
  state.txnId = txnId;
  closeDrawer();
  renderTxns(state.txns);
  await loadItems();
}

/* ── 품목 ────────────────────────────────────────── */

async function loadItems() {
  // 거래마다 따로 부르지 않고 한 번에 받는다 (공유 폴더에서 훨씬 빠르다)
  const items = await api().get_items_for(state.month, state.supplier, state.txnId);
  state.items = items;

  // 사라진 품목은 선택 목록에서 뺀다
  const alive = new Set(items.map((i) => i.id));
  for (const id of [...state.picked]) if (!alive.has(id)) state.picked.delete(id);

  $('main-head').hidden = !state.txns.length;
  if (state.txns.length) {
    const scope = state.txnId
      ? dateLabel(state.txns.find((t) => t.id === state.txnId)?.date)
      : monthLabel(state.month);
    $('main-title').textContent = state.supplier || '(업체 미지정)';
    $('main-sub').textContent = `${scope} · 품목 ${items.length}개`;
  }

  renderItems(items);
  updateSums(items);
  updatePhotoProgress();
  showAppInfo();
}

/* 제목 아래: 사진이 몇 개 품목까지 붙었는지 (남은 일을 한눈에) */
function updatePhotoProgress() {
  const box = $('main-progress');
  const total = state.items.length;
  if (!total) { box.innerHTML = ''; box.classList.remove('done'); return; }
  const done = state.items.filter((i) => i.photo_count).length;
  const left = total - done;
  box.classList.toggle('done', left === 0);
  box.innerHTML = `<span>사진 <b>${done}/${total}</b> 첨부</span>`
    + `<span class="pp-bar"><i style="width:${Math.round((done / total) * 100)}%"></i></span>`
    + (left ? `<span class="pp-todo">${left}개 남음</span>` : '<span>모두 완료</span>');
}

function renderItems(items) {
  const scroll = $('item-scroll');
  scroll.innerHTML = '';

  if (!state.month || !state.txns.length || !items.length) {
    scroll.innerHTML = !state.month || !state.txns.length
      ? emptyHtml('record', '입고 기록이 없습니다',
          '관리팀 엑셀 표를 붙여넣거나 거래명세서 PDF를 가져오세요', '자료 가져오기', 'btn-import-data')
      : emptyHtml('box', '품목이 없습니다', '이 입고 건에 품목을 추가하세요', '품목 추가', 'btn-add-item');
    scroll.querySelector('[data-go]').addEventListener('click', (e) => $(e.target.dataset.go).click());
    updateSelBar();
    return;
  }

  const head = document.createElement('div');
  head.className = 'item-head';
  head.innerHTML = `
    <div class="col-check"><input type="checkbox" id="check-all" title="전체 선택" aria-label="전체 선택"></div>
    <div>입고일자</div><div>품목 · 구매자</div><div class="col-pack-h">Packing</div><div class="t-right">수량</div>
    <div class="t-right">단가</div><div class="t-right col-supply">공급가액</div>
    <div class="t-right">총액</div><div class="t-right">사진</div>`;
  scroll.appendChild(head);

  const table = document.createElement('div');
  table.className = 'item-table';

  for (const it of items) {
    const row = document.createElement('div');
    const photoClass = it.photo_count ? ' has-photo' : ' needs-photo';
    row.className = 'item-row' + photoClass + (state.picked.has(it.id) ? ' picked' : '');
    row.dataset.id = it.id;
    row.innerHTML = `
      <div class="col-check">
        <input type="checkbox" aria-label="${esc(it.name)} 선택" ${state.picked.has(it.id) ? 'checked' : ''}>
      </div>
      <div class="col-date">${dateLabel(it.date)}</div>
      <div class="col-name" title="${esc(it.name)}">
        <div class="item-name">${esc(it.name)}</div>
        <div class="item-purchaser${it.purchaser ? '' : ' missing'}">
          ${it.purchaser ? `구매자 ${esc(it.purchaser)}` : '구매자 미지정'}
        </div>
      </div>
      <div class="col-pack">${esc(it.packing || '—')}</div>
      <div class="col-qty">${it.quantity}</div>
      <div class="col-num">${won(it.unit_price)}</div>
      <div class="col-num col-supply">${won(it.supply_amount)}</div>
      <div class="col-sum">${won(it.total_amount)}</div>
      <button class="photo-chip${it.photo_count ? ' has' : ''}" title="사진 붙이기">
        ${it.photo_count ? `첨부 ${it.photo_count}` : '사진 필요'}</button>`;

    const box = row.querySelector('input');
    box.addEventListener('click', (e) => e.stopPropagation());
    box.addEventListener('change', () => togglePick(it.id, box.checked));

    // 행을 누르면 수정, 사진 칸을 누르면 사진.
    // 예전에는 행 클릭이 사진 창을 열어 그 위의 막이 두 번째 클릭을 가로챘고,
    // 그래서 더블클릭 수정이 아예 동작하지 않았다.
    row.querySelector('.photo-chip').addEventListener('click', (e) => {
      e.stopPropagation();
      openDrawer(it);
    });
    row.addEventListener('click', () => openEdit(it));
    // 안에 체크박스·사진 버튼이 있어 role=button은 주지 않고, 줄 자체에만 Enter를 받는다
    row.tabIndex = 0;
    row.addEventListener('keydown', (e) => {
      if (e.target === row && e.key === 'Enter') openEdit(it);
    });
    table.appendChild(row);
  }
  scroll.appendChild(table);
  stagger([...table.children], 20, 14);

  $('check-all').addEventListener('change', (e) => {
    state.picked = e.target.checked ? new Set(items.map((i) => i.id)) : new Set();
    for (const row of table.children) {
      const on = state.picked.has(Number(row.dataset.id));
      row.querySelector('input').checked = on;
      row.classList.toggle('picked', on);
    }
    updateSelBar();
  });
  updateSelBar();
}

/* 새로고침 중에는 화면을 막지 않고, 지금 보이는 표만 잠깐 스켈레톤으로
   바꿔 둔다. renderItems()가 실제 자료로 다시 그리면 자연히 사라진다.
   .item-row를 그대로 써서 화면 배율에 따른 열 구성(반응형)이 항상
   실제 표와 맞는다 — 별도 grid를 새로 정의하지 않는다. */
function skeletonRow() {
  const row = document.createElement('div');
  row.className = 'item-row';
  row.innerHTML = `
    <span class="sk" style="width:16px;height:16px;border-radius:5px"></span>
    <span class="sk" style="width:44px"></span>
    <span><span class="sk" style="width:70%;margin-bottom:6px"></span><span class="sk" style="width:38%;height:9px"></span></span>
    <span class="sk col-pack" style="width:28px"></span>
    <span class="sk" style="width:18px"></span>
    <span class="sk" style="width:50px;justify-self:end"></span>
    <span class="sk col-supply" style="width:56px;justify-self:end"></span>
    <span class="sk" style="width:56px;justify-self:end"></span>
    <span class="sk sk-chip"></span>`;
  return row;
}

function showRefreshSkeleton() {
  const existing = document.querySelector('.item-table');
  if (!existing) return;
  const table = document.createElement('div');
  table.className = 'item-table';
  for (let i = 0; i < 4; i++) table.appendChild(skeletonRow());
  existing.replaceWith(table);
}

function togglePick(id, on) {
  on ? state.picked.add(id) : state.picked.delete(id);
  const row = document.querySelector(`.item-row[data-id="${id}"]`);
  if (row) row.classList.toggle('picked', on);
  updateSelBar();
}

function updateSelBar() {
  const n = state.picked.size;
  $('sel-bar').hidden = n === 0;
  $('head-actions').hidden = n > 0;

  if (n) {
    $('sel-count').textContent = `${n}개 선택`;
    // 날짜 칸이 비어 있으면 첫 선택 품목의 날짜를 채워 둔다
    if (!$('sel-date').value) {
      const first = state.items.find((i) => state.picked.has(i.id));
      if (first?.date) $('sel-date').value = first.date;
    }
  }

  const all = $('check-all');
  if (all) all.checked = n > 0 && n === state.items.length;
}

function clearPicked() {
  state.picked.clear();
  for (const row of document.querySelectorAll('.item-row')) {
    row.classList.remove('picked');
    const box = row.querySelector('input');
    if (box) box.checked = false;
  }
  updateSelBar();
}

async function applyPickedDate() {
  const ids = [...state.picked];
  if (!ids.length) return;

  const date = $('sel-date').value.trim();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date))
    return toast('입고일자는 2026-08-11 형식으로 입력하세요', true);

  const res = await busy(() => api().set_items_date(ids, date));
  if (!res.ok) return toast(res.error, true);

  state.picked.clear();
  await loadTxns();
  toast(`품목 ${res.updated}개의 입고일자를 ${dateLabel(date)}로 바꿨어요`);
}

async function deletePicked() {
  const ids = [...state.picked];
  if (!ids.length) return;
  if (!confirm(`선택한 품목 ${ids.length}개를 삭제할까요?\n첨부한 사진도 함께 지워집니다.`)) return;

  await busy(() => api().delete_items(ids));
  state.picked.clear();
  closeDrawer();
  await loadTxns();
  toast(`품목 ${ids.length}개를 삭제했어요`);
}

function updateSums(items) {
  const supply = items.reduce((s, i) => s + (i.supply_amount || 0), 0);
  const vat = items.reduce((s, i) => s + (i.vat || 0), 0);
  rollNumber($('sum-supply'), supply);
  rollNumber($('sum-vat'), vat);
  rollNumber($('sum-total'), supply + vat);
}

/* ── 사진 드로어 ─────────────────────────────────── */

async function openDrawer(item) {
  state.itemId = item.id;
  for (const r of document.querySelectorAll('.item-row'))
    r.classList.toggle('active', Number(r.dataset.id) === item.id);

  $('drawer-title').textContent = item.name || '(품명 없음)';
  $('drawer-sub').textContent =
    `${dateLabel(item.date)} · 구매자 ${item.purchaser || '미지정'} · ` +
    `${item.quantity}${item.packing || ''} · ${won(item.total_amount)}원`;
  $('drawer').classList.add('open');
  $('scrim').classList.add('open');
  await refreshPhotos();
}

function closeDrawer() {
  $('drawer').classList.remove('open');
  $('scrim').classList.remove('open');
  state.itemId = null;
  for (const r of document.querySelectorAll('.item-row')) r.classList.remove('active');
}

async function refreshPhotos() {
  if (!state.itemId) return;
  const itemId = state.itemId;
  const photos = await api().get_photos(itemId);
  const grid = $('photo-grid');
  grid.innerHTML = '';

  for (const p of photos) {
    const cell = document.createElement('div');
    cell.className = 'photo-cell';
    cell.innerHTML = `<img src="${p.thumb || ''}" alt="">
      <button class="photo-del" aria-label="사진 삭제" title="사진 삭제">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>
      </button>`;
    cell.querySelector('.photo-del').addEventListener('click', async (e) => {
      e.stopPropagation();
      await api().remove_photo(p.id);
      await refreshPhotos();
      toast('사진을 삭제했어요');
    });
    grid.appendChild(cell);
  }
  setChip(itemId, photos.length);
  stagger([...grid.children], 32, 8);
}

/* 지금 열려 있는 품목의 사진 배지만 고친다 (전체를 다시 읽지 않는다) */
function setChip(itemId, count) {
  const item = state.items.find((i) => i.id === itemId);
  if (item) item.photo_count = count;

  const row = document.querySelector(`.item-row[data-id="${itemId}"]`);
  if (!row) return;
  const chip = row.querySelector('.photo-chip');
  chip.classList.toggle('has', !!count);
  chip.textContent = count ? `첨부 ${count}` : '사진 필요';
  row.classList.toggle('has-photo', !!count);
  row.classList.toggle('needs-photo', !count);
  updatePhotoProgress();
}

/* ── 드래그앤드롭 ────────────────────────────────── */

/* 큰 사진을 그대로 넘기면 느리므로 브라우저에서 먼저 축소한다 */
function shrink(file, maxSide = 1600) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = reject;
    reader.onload = () => {
      const img = new Image();
      img.onerror = reject;
      img.onload = () => {
        const scale = Math.min(1, maxSide / Math.max(img.width, img.height));
        if (scale === 1 && reader.result.length < 1_500_000) return resolve(reader.result);
        const cv = document.createElement('canvas');
        cv.width = Math.round(img.width * scale);
        cv.height = Math.round(img.height * scale);
        cv.getContext('2d').drawImage(img, 0, 0, cv.width, cv.height);
        resolve(cv.toDataURL('image/jpeg', 0.88));
      };
      img.src = reader.result;
    };
    reader.readAsDataURL(file);
  });
}

async function handleFiles(files) {
  if (!state.itemId) return toast('먼저 품목을 선택하세요', true);
  const images = files.filter((f) => f.type.startsWith('image/'));
  if (!images.length) return toast('이미지 파일만 첨부할 수 있어요', true);

  let added = 0;
  const errors = [];
  await busy(async () => {
    for (const f of images) {
      try {
        const dataUrl = await shrink(f);
        const res = await api().add_photo_from_data(state.itemId, f.name, dataUrl);
        res.ok ? added++ : errors.push(`${f.name}: ${res.error}`);
      } catch (e) {
        errors.push(`${f.name}: ${e}`);
      }
    }
  });

  await refreshPhotos();      // 사진 배지도 여기서 함께 갱신된다
  if (added) toast(`사진 ${added}장을 추가했어요`);
  if (errors.length) toast(errors.join('\n'), true);
}

function readDataUrl(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = reject;
    r.readAsDataURL(file);
  });
}

/* 창이나 통합 가져오기 창에 놓은 거래명세서 PDF 가져오기 */
async function handlePdfs(files, closeDialog = false) {
  const pdfs = files.filter((f) => f.name.toLowerCase().endsWith('.pdf'));
  if (!pdfs.length) {
    if (closeDialog) toast('PDF 파일만 놓을 수 있어요', true);
    return null;
  }

  const payload = await busy(async () => {
    const out = [];
    for (const f of pdfs) out.push({ name: f.name, data: await readDataUrl(f) });
    return out;
  });

  const res = await busy(() => api().import_pdf_data(payload));
  if (closeDialog && (res.imported || res.duplicate_token)) closeImport();
  await afterImport(res);
  return res;
}

/* 캡처하거나 복사한 사진을 Ctrl+V 로 바로 붙인다 */
function bindPastePhoto() {
  document.addEventListener('paste', (e) => {
    if (!state.itemId || !$('drawer').classList.contains('open')) return;

    const files = [];
    for (const item of e.clipboardData?.items || []) {
      if (item.kind === 'file' && item.type.startsWith('image/')) {
        const f = item.getAsFile();
        if (f) files.push(f);
      }
    }
    if (!files.length) return;

    e.preventDefault();
    handleFiles(files);
  });
}

/* 캡처하거나 복사한 서명 그림을 Ctrl+V로 바로 등록한다 (내보내기 창이 열려 있을 때) */
function bindPasteSignature() {
  document.addEventListener('paste', async (e) => {
    if (!$('export-wrap').classList.contains('open')) return;

    const item = [...(e.clipboardData?.items || [])]
      .find((i) => i.kind === 'file' && i.type.startsWith('image/'));
    if (!item) return;

    e.preventDefault();
    const file = item.getAsFile();
    if (!file) return;

    const dataUrl = await readDataUrl(file);
    const res = await busy(() => api().set_signature_from_data(dataUrl));
    if (!res.ok) return toast(res.error, true);
    $('i-name').value = res.name || '';
    $('i-sig').innerHTML = res.preview ? `<img src="${res.preview}" alt="서명">` : '없음';
    toast('서명을 등록했어요');
  });
}

function bindDropzone() {
  const dz = $('dropzone');
  const drawer = $('drawer');
  const pdfOverlay = $('pdf-drop');
  const importPdfZone = $('import-pdf-zone');
  let depth = 0;

  const isPdfDrag = (e) =>
    [...(e.dataTransfer?.items || [])].some(
      (i) => i.kind === 'file' && i.type === 'application/pdf');

  // 사진: 드로어가 열려 있을 때 그 안에 놓는다
  drawer.addEventListener('dragover', (e) => e.preventDefault());
  drawer.addEventListener('drop', (e) => {
    e.preventDefault();
    e.stopPropagation();
    dz.classList.remove('over');
    handleFiles([...(e.dataTransfer?.files || [])]);
  });
  drawer.addEventListener('dragenter', (e) => { e.preventDefault(); dz.classList.add('over'); });
  drawer.addEventListener('dragleave', (e) => {
    if (!drawer.contains(e.relatedTarget)) dz.classList.remove('over');
  });

  // 통합 가져오기 창의 PDF 놓는 자리. 창 전체 드롭과 겹치지 않게 전파를 막는다.
  for (const name of ['dragenter', 'dragover']) {
    importPdfZone.addEventListener(name, (e) => {
      e.preventDefault();
      e.stopPropagation();
      importPdfZone.classList.add('over');
    });
  }
  importPdfZone.addEventListener('dragleave', (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (!importPdfZone.contains(e.relatedTarget)) importPdfZone.classList.remove('over');
  });
  importPdfZone.addEventListener('drop', (e) => {
    e.preventDefault();
    e.stopPropagation();
    importPdfZone.classList.remove('over');
    handlePdfs([...(e.dataTransfer?.files || [])], true);
  });

  // 명세서: 창 아무 곳에나 놓는다
  window.addEventListener('dragenter', (e) => {
    e.preventDefault();
    depth++;
    if (isPdfDrag(e) && !drawer.contains(e.target)) pdfOverlay.classList.add('open');
  });
  window.addEventListener('dragover', (e) => e.preventDefault());
  window.addEventListener('dragleave', (e) => {
    e.preventDefault();
    if (--depth <= 0) { depth = 0; pdfOverlay.classList.remove('open'); }
  });
  window.addEventListener('drop', (e) => {
    e.preventDefault();
    depth = 0;
    const wasPdfDrop = pdfOverlay.classList.contains('open');
    pdfOverlay.classList.remove('open');
    if (wasPdfDrop) handlePdfs([...(e.dataTransfer?.files || [])]);
  });
}

/* ── 품목 추가 / 수정 모달 ───────────────────────── */

let editingId = null;     // null이면 새 품목
let editingItem = null;   // 사진 창으로 넘어갈 때 쓴다

function recalc() {
  const supply = num($('f-quantity').value) * num($('f-unit_price').value);
  const vat = Math.round(supply * 0.1);
  setNum($('c-supply'), supply);
  setNum($('c-vat'), vat);
  setNum($('c-total'), supply + vat);
}

function openEdit(item, defaultDate) {
  editingId = item ? item.id : null;
  $('modal-title').textContent = item ? '품목 수정' : '품목 추가';
  $('modal-delete').hidden = !item;
  $('modal-photo').hidden = !item;
  editingItem = item || null;
  $('f-date').value = item?.date ?? defaultDate ?? '';
  $('f-name').value = item?.name ?? '';
  $('f-purchaser').value = item?.purchaser ?? '';
  $('f-packing').value = item?.packing ?? 'EA';
  $('f-quantity').value = item?.quantity ?? 1;
  $('f-unit_price').value = item ? won(item.unit_price) : '0';
  recalc();
  $('modal-wrap').classList.add('open');
  setTimeout(() => $('f-name').focus(), 60);
}

function closeEdit() { $('modal-wrap').classList.remove('open'); editingId = null; }

async function saveEdit() {
  const fields = {
    date: $('f-date').value.trim(),
    name: $('f-name').value,
    purchaser: $('f-purchaser').value,
    packing: $('f-packing').value,
    quantity: $('f-quantity').value,
    unit_price: $('f-unit_price').value,
  };
  if (!fields.name.trim()) return toast('품목명을 입력하세요', true);
  if (fields.date && !/^\d{4}-\d{2}-\d{2}$/.test(fields.date))
    return toast('입고일자는 2026-08-11 형식으로 입력하세요', true);

  const editing = editingId;      // closeEdit이 비우기 전에 붙잡아 둔다
  const res = await busy(() => editing
    ? api().update_item(editing, fields)
    : api().add_item(state.txnId ?? state.txns[0]?.id, fields));

  if (!res.ok) return toast(res.error, true);
  closeEdit();
  await loadTxns();
  toast(editing ? '품목을 수정했어요' : '품목을 추가했어요');
}

async function deleteItem() {
  if (!editingId) return;
  if (!confirm('이 품목을 삭제할까요?\n첨부한 사진도 함께 지워집니다.')) return;
  await busy(() => api().delete_item(editingId));
  closeEdit();
  await loadTxns();
  toast('품목을 삭제했어요');
}

/* ── 입고 정보 모달 ──────────────────────────────── */

let editingTxn = null;  // null이면 새 입고 건

async function fillSupplierChoices(current) {
  const names = await api().known_suppliers();

  const list = $('supplier-list');
  list.innerHTML = '';
  for (const n of names) {
    const o = document.createElement('option');
    o.value = n;
    list.appendChild(o);
  }

  const chips = $('supplier-chips');
  chips.innerHTML = '';
  for (const n of names.slice(0, 6)) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'chip' + (n === current ? ' on' : '');
    b.textContent = n;
    b.addEventListener('click', () => {
      $('t-supplier').value = n;
      for (const c of chips.children) c.classList.toggle('on', c === b);
    });
    chips.appendChild(b);
  }
}

async function openTxn(txn) {
  editingTxn = txn ? txn.id : null;
  $('txn-title').textContent = txn ? '입고 정보 수정' : '입고 건 추가';
  $('t-date').value = txn?.date ?? await api().today();
  $('t-supplier').value = txn?.supplier ?? (state.supplier || '');
  await fillSupplierChoices($('t-supplier').value);
  $('txn-wrap').classList.add('open');
  setTimeout(() => $('t-supplier').focus(), 60);
}

function closeTxn() { $('txn-wrap').classList.remove('open'); editingTxn = null; }

async function saveTxn() {
  const date = $('t-date').value.trim();
  const supplier = $('t-supplier').value.trim();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date))
    return toast('입고일자는 2026-08-11 형식으로 입력하세요', true);

  const res = await busy(() => editingTxn
    ? api().update_transaction(editingTxn, date, supplier)
    : api().create_transaction(date, supplier));

  if (!res.ok) return toast(res.error, true);
  const isNew = !editingTxn;
  closeTxn();
  state.month = date.slice(0, 7);
  state.supplier = supplier;
  if (isNew) state.txnId = res.id;
  await loadMonths();
  toast(isNew ? '입고 건을 추가했어요' : '입고 정보를 수정했어요');
}

/* ── 발주 리스트 / 거래명세서 통합 가져오기 ────── */

let orderListTimer = null;
let lastOrderList = null;   // 미리보기 결과를 중복 확인에 쓴다

/* 붙여넣은 표가 없으면 업로드 버튼을 잠가 둔다 — 눌러 봐야 오류만 뜬다 */
function syncImportSaveState() {
  $('import-save').disabled = orderListSaving || !$('import-text').value.trim();
}

function openImport() {
  $('import-text').value = '';
  $('import-preview').innerHTML = '';
  lastOrderList = null;
  syncImportSaveState();
  $('import-wrap').classList.add('open');
  setTimeout(() => $('import-text').focus(), 60);
}

function closeImport() {
  $('import-wrap').classList.remove('open');
  $('import-pdf-zone').classList.remove('over');
}

async function previewOrderList() {
  const text = $('import-text').value;
  const box = $('import-preview');
  if (!text.trim()) { box.innerHTML = ''; lastOrderList = null; return; }

  const res = await api().preview_order_list(text);
  if (res.error) {
    lastOrderList = null;
    box.innerHTML = `<div class="x-err">${esc(res.error)}</div>`;
    return;
  }

  lastOrderList = res;
  // 새로 들어가는 건 당연한 결과라 표시하지 않는다. 이미 등록된 것과
  // 겹치는(고침이든 그대로든) 것만 '중복'이라고 한 번에 알려준다.
  const tag = (g) => {
    const dup = (g.update || 0) + (g.same || 0);
    return dup ? `<span class="tag dup">${ICON_WARN}중복 ${dup}</span>` : '';
  };
  const groups = res.groups.map((g) => {
    const buyers = [...new Set(g.items.map((it) => it.purchaser).filter(Boolean))];
    return `
      <div class="x-row rec">
        <div class="n">
          <div>${esc(g.supplier)} ${tag(g)}</div>
          <small>${buyers.length ? `구매자 ${esc(buyers.join(', '))}` : '구매자 미지정'}</small>
        </div>
        <div class="d new">${dateLabel(g.date)}</div>
        <div class="q">${g.count}개</div>
      </div>`;
  }).join('');

  const duplicates = (res.update || 0) + (res.same || 0);
  const note = duplicates
    ? `<div class="x-note">중복 ${duplicates}개는 발주 리스트 값으로 정리됩니다</div>` : '';

  box.innerHTML = `
    <div class="x-head">품목 ${res.items.length}개 · 입고 ${res.groups.length}건</div>
    <div class="x-rows">${groups}</div>
    ${note}`;
}

let orderListSaving = false;    // 업로드 버튼 연타/중복 실행 방지

async function saveOrderList() {
  if (orderListSaving) return;
  orderListSaving = true;
  $('import-save').disabled = true;

  try {
    const text = $('import-text').value;
    if (!text.trim()) return toast('발주 리스트를 붙여넣으세요', true);

    if (!lastOrderList) {
      await previewOrderList();
      if (!lastOrderList) return;
    }

    let keepDuplicates = false;
    const duplicates = lastOrderList.duplicates || 0;
    if (duplicates) {
      const parts = [];
      if (lastOrderList.add) parts.push(`새로 넣을 것 ${lastOrderList.add}개`);
      if (lastOrderList.update) parts.push(`리스트 값으로 고칠 것 ${lastOrderList.update}개`);
      if (lastOrderList.same) parts.push(`이미 같은 것 ${lastOrderList.same}개`);

      keepDuplicates = confirm(
        `현재 보고월에 같은 품목이 ${duplicates}개 있습니다.\n${parts.join('\n')}\n\n` +
        `[확인] 기존 품목도 새 줄로 한 번 더 넣습니다\n` +
        `[취소] 기존 품목은 고치고, 새 품목만 넣습니다 (권장)`);
    }

    const res = await busy(() => api().import_order_list(text, keepDuplicates));
    if (!res.ok) return toast(res.error, true);

    closeImport();
    state.month = res.month;
    state.supplier = res.supplier;
    state.txnId = null;
    await loadMonths();

    const done = [];
    if (res.count) done.push(`${res.count}개를 넣었어요`);
    if (res.updated) done.push(`${res.updated}개를 리스트 값으로 고쳤어요`);
    if (res.same) done.push(`${res.same}개는 이미 같아 그대로 뒀어요`);
    toast(`${done.join(' · ')}\n붉은 품목부터 사진을 붙여 주세요`);
  } finally {
    orderListSaving = false;
    syncImportSaveState();
  }
}

/* ── 검수자 ──────────────────────────────────────── */

async function loadInspector() {
  const info = await api().get_inspector();
  $('i-name').value = info.name || '';
  $('i-sig').innerHTML = info.preview
    ? `<img src="${info.preview}" alt="서명">`
    : '없음';

  const opts = await api().get_export_options();
  $('o-nophoto').checked = opts.exclude_no_photo;
}

/* ── 액션 ────────────────────────────────────────── */

async function afterImport(res) {
  if (res.error) toast(res.error, true);

  // 같은 내용이 이미 있으면 막지 않고 물어본다
  if (res.duplicate_token) {
    const list = res.duplicates.join('\n');
    const ok = confirm(
      `아래 명세서와 같은 내용(날짜·업체·금액)이 이미 있습니다.\n\n${list}\n\n그래도 추가할까요?`);
    const extra = ok
      ? await busy(() => api().import_confirm(res.duplicate_token))
      : await api().import_cancel(res.duplicate_token);
    if (ok) {
      res = { ...extra, imported: (res.imported || 0) + (extra.imported || 0),
              month: res.month || extra.month,
              needs_name: [...(res.needs_name || []), ...(extra.needs_name || [])] };
    }
  }

  if (!res.imported) { if (!res.error) toast('가져온 파일이 없어요'); return; }

  if (res.month) state.month = res.month;
  state.txnId = null;
  state.supplier = null;
  await loadMonths();
  toast(`명세서 ${res.imported}건을 불러왔어요`);

  if (res.needs_name?.length) {
    const txn = state.txns.find((t) => res.needs_name.includes(t.id)) ?? state.txns[0];
    if (txn) { toast('업체명이 명세서에 없어요. 직접 입력해 주세요', true); openTxn(txn); }
  }
}

async function importPdf(closeDialog = false) {
  const res = await busy(() => api().import_pdf(null));
  // 파일 선택을 취소한 경우에는 통합 창을 그대로 두고 조용히 돌아간다.
  if (!res.imported && !res.duplicate_token && !res.error) return;
  if (closeDialog && (res.imported || res.duplicate_token)) closeImport();
  await afterImport(res);
}

async function deleteTxn() {
  if (!state.txnId) return toast('삭제할 입고 건을 왼쪽에서 선택하세요', true);
  const t = state.txns.find((x) => x.id === state.txnId);
  if (!confirm(`${dateLabel(t.date)} ${t.supplier} 입고 건을 삭제할까요?\n품목과 사진도 함께 지워집니다.`)) return;

  await busy(() => api().delete_transaction(state.txnId));
  state.txnId = null;
  closeDrawer();
  await loadMonths();
  toast('입고 건을 삭제했어요');
}

let pendingExportItemIds = null;

function openExportConfirm(itemIds) {
  pendingExportItemIds = itemIds;
  loadInspector();
  $('export-wrap').classList.add('open');
}

function closeExportConfirm() { $('export-wrap').classList.remove('open'); }

async function exportWord(itemIds = null) {
  if (!state.month || state.supplier === null) return toast('내보낼 업체를 선택하세요', true);
  const res = await busy(() => api().export_word(state.month, state.supplier, itemIds));
  if (res.cancelled) return;
  if (!res.ok) return toast(res.error, true);
  playGenFlourish(res);
}

/* ── 보고서 생성 완료 안내(문서가 조립되는 듯한 짧은 연출) ─────────
   저장 위치를 고르는 대화상자까지 포함해 실제 작업이 얼마나 걸릴지
   알 수 없으므로, 그 구간은 위 busy()의 은은한 로딩 표시로 처리하고
   여기서는 "이미 끝난 결과"를 짧게 재생해 보여줄 뿐이다 — 진행률을
   거짓으로 보여주지 않기 위해서다. */
let genTimer = null;
const GEN_PHASES = ['p1', 'p2', 'p3', 'p4'];

function playGenFlourish(res) {
  const overlay = $('gen-wrap');
  const doc = $('gen-doc');
  const fill = $('gen-bar-fill');
  const statusSpans = [...$('gen-status').children];

  $('gen-success').classList.remove('show');
  $('gen-status').hidden = false;
  $('gen-bar-fill').parentElement.hidden = false;
  doc.className = 'gen-doc';
  fill.style.transform = 'scaleX(0)';
  statusSpans.forEach((s) => s.classList.remove('show'));
  overlay.classList.add('open');

  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  clearInterval(genTimer);
  let i = 0;
  const step = () => {
    doc.className = `gen-doc ${GEN_PHASES[i]}`;
    fill.style.transform = `scaleX(${(i + 1) / GEN_PHASES.length})`;
    statusSpans.forEach((s, idx) => s.classList.toggle('show', idx === i));
    i++;
    if (i >= GEN_PHASES.length) {
      clearInterval(genTimer);
      setTimeout(() => showGenSuccess(res), reduce ? 40 : 260);
    }
  };
  step();
  genTimer = setInterval(step, reduce ? 60 : 480);
}

function showGenSuccess(res) {
  $('gen-doc').classList.add('done');
  $('gen-status').hidden = true;
  $('gen-bar-fill').parentElement.hidden = true;
  $('gen-success-title').textContent = res.skipped
    ? `검수보고서가 완성되었습니다 (사진 없는 ${res.skipped}개는 뺐어요)`
    : '검수보고서가 완성되었습니다';
  $('gen-success-sub').textContent = `${res.count}개 품목 · ${res.path}`;
  $('gen-success').classList.add('show');
  $('gen-open-file').onclick = () => api().open_export_file(res.path);
  $('gen-open-folder').onclick = () => api().open_export_folder(res.path);
}

function closeGenModal() {
  $('gen-wrap').classList.remove('open');
  clearInterval(genTimer);
}

/* ── 초기화 ──────────────────────────────────────── */

/* ── 커스텀 드롭다운 (월/업체 선택) ──────────────────────
   실제 값·change 이벤트는 화면에 안 보이는 <select>가 그대로 맡는다.
   여기서는 그 select의 옵션을 읽어 예쁘게 보여주고, 클릭하면 select의
   값을 바꾼 뒤 change를 흉내 내 기존 로직(loadSuppliers 등)이 그대로
   돌게 한다 — 그 로직은 하나도 안 건드려도 된다. */
const closeCustomSelects = [];

function setupCustomSelect(selectId, wrapId, triggerId, valueId, menuId) {
  const select = $(selectId);
  const wrap = $(wrapId);
  const trigger = $(triggerId);
  const valueEl = $(valueId);
  const menu = $(menuId);
  let highlighted = -1;

  const items = () => [...menu.querySelectorAll('.select-item')];

  function highlight(i) {
    const list = items();
    if (!list.length) return;
    highlighted = (i + list.length) % list.length;
    list.forEach((el, idx) => el.classList.toggle('highlighted', idx === highlighted));
  }

  function sync() {
    const opts = [...select.options];
    const current = select.options[select.selectedIndex];
    valueEl.textContent = current ? current.textContent : '';
    trigger.disabled = select.disabled;
    menu.innerHTML = opts.map((o) => `
      <div class="select-item${o.value === select.value ? ' selected' : ''}" role="option"
           aria-selected="${o.value === select.value}"
           data-value="${esc(o.value)}">${esc(o.textContent)}</div>`).join('');
  }

  function selectItem(el) {
    if (!el) return;
    select.value = el.dataset.value;
    // select.value를 스크립트로 바꾸는 건 <select>의 자식·속성 변화가
    // 아니라서 아래 MutationObserver가 못 잡는다 — 그래서 트리거에 보이는
    // 글자(valueEl)가 옛 값에 머물러 있다가, 드롭다운을 한 번 더 열어야
    // (open()이 sync()를 부르니까) 바뀌어 보이는 문제가 있었다.
    // 여기서 바로 한 번 더 sync()를 불러 눈에 보이는 값도 같이 맞춘다.
    sync();
    select.dispatchEvent(new Event('change', { bubbles: true }));
    close();
  }

  function close() {
    wrap.classList.remove('open');
    trigger.setAttribute('aria-expanded', 'false');
    if (document.activeElement === menu) trigger.focus();
  }
  function open() {
    if (trigger.disabled) return;
    closeCustomSelects.forEach((fn) => fn !== close && fn());
    sync();
    wrap.classList.add('open');
    trigger.setAttribute('aria-expanded', 'true');
    const list = items();
    const sel = list.findIndex((el) => el.classList.contains('selected'));
    highlight(sel >= 0 ? sel : 0);
    menu.focus();
  }

  trigger.addEventListener('click', (e) => {
    e.stopPropagation();
    wrap.classList.contains('open') ? close() : open();
  });
  menu.addEventListener('click', (e) => {
    const item = e.target.closest('.select-item');
    if (item) selectItem(item);
  });
  menu.addEventListener('mousemove', (e) => {
    const item = e.target.closest('.select-item');
    if (!item) return;
    const idx = items().indexOf(item);
    if (idx >= 0 && idx !== highlighted) highlight(idx);
  });
  menu.addEventListener('keydown', (e) => {
    const list = items();
    if (e.key === 'ArrowDown') { e.preventDefault(); highlight(highlighted + 1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); highlight(highlighted - 1); }
    else if (e.key === 'Home') { e.preventDefault(); highlight(0); }
    else if (e.key === 'End') { e.preventDefault(); highlight(list.length - 1); }
    else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); selectItem(list[highlighted]); }
    else if (e.key === 'Escape') { e.preventDefault(); close(); }
    else if (e.key === 'Tab') { close(); }
  });

  // 월/업체 목록이 새로 채워지거나 disabled가 바뀔 때마다 자동으로 다시 그린다
  new MutationObserver(sync).observe(select, { childList: true, attributes: true });
  sync();
  closeCustomSelects.push(close);
}

function bind() {
  setupCustomSelect('month', 'month-wrap', 'month-trigger', 'month-value', 'month-menu');
  setupCustomSelect('supplier', 'supplier-wrap', 'supplier-trigger', 'supplier-value', 'supplier-menu');
  document.addEventListener('click', () => closeCustomSelects.forEach((fn) => fn()));

  $('month').addEventListener('change', async (e) => {
    state.month = e.target.value; state.txnId = null; closeDrawer();
    await loadSuppliers();
  });
  $('supplier').addEventListener('change', async (e) => {
    state.supplier = e.target.value; state.txnId = null; closeDrawer();
    await loadTxns();
  });

  $('btn-refresh').addEventListener('click', async () => {
    const icon = $('btn-refresh').querySelector('svg');
    icon.classList.add('spin');
    $('refresh-pill').classList.add('show');
    showRefreshSkeleton();
    const startedAt = Date.now();
    await loadMonths();
    await showAppInfo();
    // 너무 빨리 끝나면 눈 깜짝할 새 반짝이고 사라져 오히려 어수선해 보인다
    await new Promise((r) => setTimeout(r, Math.max(0, 260 - (Date.now() - startedAt))));
    icon.classList.remove('spin');
    $('refresh-pill').classList.remove('show');
    toast('최신 내용을 불러왔어요');
  });

  $('btn-export').addEventListener('click', () => openExportConfirm(null));
  $('btn-budget').addEventListener('click', openBudget);
  $('budget-close').addEventListener('click', closeBudget);
  $('budget-save').addEventListener('click', saveBudget);
  $('budget-chart-prev').addEventListener('click', () => {
    $('budget-chart-scroll').scrollBy({ left: -360, behavior: 'smooth' });
  });
  $('budget-chart-next').addEventListener('click', () => {
    $('budget-chart-scroll').scrollBy({ left: 360, behavior: 'smooth' });
  });
  $('budget-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') saveBudget();
  });
  $('btn-sel-export').addEventListener('click', () => {
    if (!state.picked.size) return;
    openExportConfirm([...state.picked]);
  });
  $('export-cancel').addEventListener('click', closeExportConfirm);
  $('export-confirm').addEventListener('click', async () => {
    closeExportConfirm();
    await exportWord(pendingExportItemIds);
  });
  $('export-wrap').addEventListener('click', (e) => {
    if (e.target === $('export-wrap')) closeExportConfirm();
  });
  $('gen-close').addEventListener('click', closeGenModal);
  $('gen-wrap').addEventListener('click', (e) => {
    if (e.target === $('gen-wrap')) closeGenModal();
  });
  $('btn-manual').addEventListener('click', () => openTxn(null));
  $('btn-import-data').addEventListener('click', openImport);
  $('import-cancel').addEventListener('click', closeImport);
  $('import-save').addEventListener('click', saveOrderList);
  $('import-pdf-select').addEventListener('click', (e) => {
    e.stopPropagation();
    importPdf(true);
  });
  $('import-pdf-zone').addEventListener('click', () => importPdf(true));
  $('import-pdf-zone').addEventListener('keydown', (e) => {
    if (e.target !== $('import-pdf-zone')) return;
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      importPdf(true);
    }
  });
  $('import-text').addEventListener('input', () => {
    syncImportSaveState();
    clearTimeout(orderListTimer);
    orderListTimer = setTimeout(previewOrderList, 220);   // 붙여넣자마자 미리보기
  });
  $('import-wrap').addEventListener('click', (e) => {
    if (e.target === $('import-wrap')) closeImport();
  });
  $('btn-delete').addEventListener('click', deleteTxn);
  $('btn-edit-txn').addEventListener('click', () => {
    const t = state.txns.find((x) => x.id === state.txnId);
    if (!t) return toast('수정할 입고 건을 왼쪽에서 선택하세요', true);
    openTxn(t);
  });
  $('btn-add-item').addEventListener('click', () => {
    if (!state.txns.length) return toast('먼저 입고 건을 추가하세요', true);
    if (!state.txnId && state.txns.length > 1)
      return toast('품목을 넣을 입고 건을 왼쪽에서 선택하세요', true);
    const txn = state.txns.find((t) => t.id === state.txnId) ?? state.txns[0];
    openEdit(null, txn?.date);
  });

  $('btn-sel-clear').addEventListener('click', clearPicked);
  $('btn-sel-delete').addEventListener('click', deletePicked);
  $('btn-sel-date').addEventListener('click', applyPickedDate);
  $('sel-date').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') applyPickedDate();
  });
  $('i-name').addEventListener('change', () => api().set_inspector_name($('i-name').value));
  $('o-nophoto').addEventListener('change', (e) =>
    api().set_exclude_no_photo(e.target.checked));
  $('i-pick').addEventListener('click', async () => {
    const res = await busy(() => api().pick_signature());
    if (res.cancelled) return;
    if (!res.ok) return toast(res.error, true);
    await loadInspector();
    toast('서명을 등록했어요');
  });
  $('i-clear').addEventListener('click', async () => {
    await api().clear_signature();
    await loadInspector();
    toast('서명을 지웠어요');
  });

  $('update-later').addEventListener('click', () => { $('update-bar').hidden = true; });
  $('update-now').addEventListener('click', async () => {
    const res = await api().run_update();
    if (!res.ok) return toast(res.error, true);
    toast('설치 프로그램을 열었어요. 안내에 따라 진행하세요');
  });

  $('btn-help').addEventListener('click', async () => {
    const res = await api().open_help();
    if (!res.ok) toast(res.error, true);
  });

  $('btn-settings').addEventListener('click', openStore);
  $('store-close').addEventListener('click', closeStore);
  $('store-open').addEventListener('click', () => api().open_data_dir());
  $('store-browse').addEventListener('click', browseStore);
  $('store-apply').addEventListener('click', () => applyStore());
  $('store-default').addEventListener('click', async () => {
    $('store-input').value = await api().default_shared_dir();
    $('store-input').focus();
  });
  $('store-local').addEventListener('click', useLocalStore);
  $('store-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') applyStore();
  });
  $('store-wrap').addEventListener('click', (e) => {
    if (e.target === $('store-wrap')) closeStore();
  });

  $('drawer-close').addEventListener('click', closeDrawer);
  $('scrim').addEventListener('click', closeDrawer);
  $('btn-add-photo').addEventListener('click', async () => {
    if (!state.itemId) return;
    const res = await busy(() => api().add_photos_dialog(state.itemId));
    if (res.added) {
      await refreshPhotos();
      toast(`사진 ${res.added}장을 추가했어요`);
    }
  });

  for (const id of ['f-quantity', 'f-unit_price']) $(id).addEventListener('input', recalc);
  $('modal-photo').addEventListener('click', () => {
    const item = editingItem;
    closeEdit();
    if (item) openDrawer(item);
  });
  $('modal-cancel').addEventListener('click', closeEdit);
  $('modal-save').addEventListener('click', saveEdit);
  $('modal-delete').addEventListener('click', deleteItem);
  $('txn-cancel').addEventListener('click', closeTxn);
  $('txn-save').addEventListener('click', saveTxn);

  for (const id of ['modal-wrap', 'txn-wrap']) {
    $(id).addEventListener('click', (e) => {
      if (e.target === $(id)) (id === 'modal-wrap' ? closeEdit : closeTxn)();
    });
  }
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && $('txn-wrap').classList.contains('open')) return saveTxn();
    if (e.key !== 'Escape') return;
    if (document.querySelector('.month-select.open')) closeCustomSelects.forEach((fn) => fn());
    else if ($('modal-wrap').classList.contains('open')) closeEdit();
    else if ($('txn-wrap').classList.contains('open')) closeTxn();
    else if ($('import-wrap').classList.contains('open')) closeImport();
    else if ($('store-wrap').classList.contains('open')) closeStore();
    else if (!$('budget-wrap').hidden) closeBudget();
    else if ($('export-wrap').classList.contains('open')) closeExportConfirm();
    else if ($('gen-wrap').classList.contains('open')) closeGenModal();
    else if ($('drawer').classList.contains('open')) closeDrawer();
  });

  bindDropzone();
  bindPastePhoto();
  bindPasteSignature();
}

/* 버전과 저장 위치를 상태바에 노출 — 저장이 안 된다고 느낄 때 확인용 */
let lastInfo = null;

async function showAppInfo() {
  try {
    const info = await api().app_info();
    lastInfo = info;
    const size = info.db_size > 1024
      ? `${Math.round(info.db_size / 1024).toLocaleString('ko-KR')} KB`
      : `${info.db_size} B`;
    const where = info.is_shared ? '공유' : '이 PC';
    const saved = info.saved_at ? `마지막 저장 ${info.saved_at.slice(5)}` : '저장 기록 없음';
    const btn = $('btn-storage');
    btn.textContent = `${info.version} · ${where} · ${saved}`;
    btn.title = `저장 위치\n${info.data_dir}\n크기 ${size}`;

    if (info.fallback_reason) toast(info.fallback_reason, true);
  } catch (_) { /* 표시용이라 실패해도 무시 */ }
}

/* ── 저장 위치 설정 ──────────────────────────────── */

async function openStore() {
  const info = lastInfo || await api().app_info();
  $('store-badge').textContent = info.is_shared ? '공유 폴더' : '이 PC';
  $('store-badge').classList.toggle('shared', info.is_shared);
  $('store-path').textContent = info.data_dir;
  $('store-input').value = info.is_shared ? info.data_dir : '';

  const mirror = $('store-mirror');
  mirror.classList.toggle('ready', Boolean(info.mirror_exists));
  $('store-mirror-state').textContent = info.mirror_exists
    ? `${info.mirror_updated_at ? `최근 동기화 ${info.mirror_updated_at.slice(5, 16).replace('T', ' ')}` : '로컬 복사본 있음'} · 연결이 끊기면 조회에 사용`
    : info.is_shared ? '공유 데이터를 로컬에 준비하고 있습니다' : '현재 이 PC의 원본 데이터를 사용 중입니다';

  const warn = $('store-warn');
  warn.hidden = !info.fallback_reason;
  if (info.fallback_reason) warn.textContent = info.fallback_reason;

  $('store-wrap').classList.add('open');
}

function closeStore() { $('store-wrap').classList.remove('open'); }

async function applyStore(path) {
  const target = (path ?? $('store-input').value).trim();
  if (!target) return toast('공유 폴더 경로를 입력하세요', true);

  const res = await busy(() => api().set_data_dir(target));
  if (!res.ok) return toast(res.error, true);

  closeStore();
  state.month = state.supplier = null;
  state.txnId = null;
  await loadMonths();
  await showAppInfo();
  toast(res.photos_copied
    ? `공유 폴더로 바꿨어요 (사진 ${res.photos_copied}장 옮김)`
    : '공유 폴더로 바꿨어요');
}

async function browseStore() {
  const res = await busy(() => api().pick_data_dir());
  if (res.cancelled) return;
  if (!res.ok) return toast(res.error, true);

  closeStore();
  state.month = state.supplier = null;
  state.txnId = null;
  await loadMonths();
  await showAppInfo();
  toast('저장 위치를 바꿨어요');
}

async function useLocalStore() {
  if (!confirm('이 PC에 저장하도록 되돌릴까요?\n공유 폴더의 자료는 그대로 남고, 이 PC 자료만 보이게 됩니다.')) return;
  const res = await busy(() => api().use_local_dir());
  if (!res.ok) return toast(res.error, true);

  closeStore();
  state.month = state.supplier = null;
  state.txnId = null;
  await loadMonths();
  await showAppInfo();
  toast('이 PC 저장으로 되돌렸어요');
}

/* 공유 폴더에 새 설치 파일이 올라와 있으면 알린다 */
async function checkUpdate() {
  try {
    const u = await api().check_update();
    if (!u.available) return;
    $('update-text').textContent =
      `새 버전 ${u.version}이 나왔습니다 (지금 쓰는 버전 ${u.current})`;
    $('update-bar').hidden = false;
  } catch (_) { /* 알림용이라 실패해도 무시 */ }
}

let booted = false;

async function boot() {
  if (booted) return;
  booted = true;

  try { api().mark_ready(); } catch (_) { /* 시간 기록용 */ }
  bind();
  document.body.classList.add('app-ready');    // 뼈대가 갖춰졌으니 부드럽게 드러낸다
  await loadMonths();
  await showAppInfo();
  checkUpdate();               // 화면이 뜬 뒤에 확인 (시작을 늦추지 않는다)
}

/* 준비 신호를 기다리되, 신호를 놓쳤을 때를 대비해 직접도 확인한다.
   객체만 생겼다고 바로 부르면 호출이 조용히 실패하므로,
   실제로 응답이 오는지 한 번 물어본 뒤에 시작한다. */
window.addEventListener('pywebviewready', boot);

(async () => {
  for (let i = 0; i < 300 && !booted; i++) {
    try {
      if (window.pywebview?.api?.today) {
        await window.pywebview.api.today();   // 실제로 응답하는지 확인
        return boot();
      }
    } catch (_) { /* 아직 준비 전 */ }
    await new Promise((r) => setTimeout(r, 100));
  }
  if (!booted) {
    document.getElementById('hint').textContent =
      '프로그램을 준비하지 못했습니다. 창을 닫고 다시 열어 주세요.';
    document.body.classList.add('app-ready');   // 안내문이라도 보이게 한다
  }
})();
