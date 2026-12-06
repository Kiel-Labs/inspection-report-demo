/* macOS 느낌의 움직임 — theme-mac.css와 짝. app.js는 건드리지 않는다.
   이 파일과 theme-mac.css 두 줄을 index.html에서 빼면 기본 동작으로 돌아간다.

   - 스프링 물리(질량 1, a = −k·(x−목표) − c·v)로 움직인다. 중간에 끊겨도
     지금 위치와 속도에서 그대로 이어진다.
   - 마우스 휠: 부드러운 관성 스크롤. 끝에 닿으면 고무줄처럼 늘어났다 돌아온다.
     (터치패드는 Windows가 이미 부드럽게 굴리므로 그대로 두고 끝의 늘어남만 더한다)
   - 겹쳐 그리는 얇은 스크롤 막대: 스크롤할 때만 보이고 1초 뒤 사라진다.
   - 사이드바 선택 표시가 항목 사이를 미끄러져 옮겨 간다.
   - 대화상자는 방금 누른 자리에서 자라난다.
   - 마우스를 올리면 뜨는 설명(title)을 유리 말풍선으로 그린다. */
(() => {
  'use strict';

  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  /* ── 스프링 ─────────────────────────────────────────── */
  function spring(onUpdate, { k = 350, c = 28, rest = 0.3 } = {}) {
    let x = 0, v = 0, target = 0, raf = 0, last = 0;
    const tick = (now) => {
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      const steps = Math.max(1, Math.ceil(dt / 0.004));
      const h = dt / steps;
      for (let i = 0; i < steps; i++) {
        v += (-k * (x - target) - c * v) * h;
        x += v * h;
      }
      if (Math.abs(x - target) < rest && Math.abs(v) < rest * 10) {
        x = target; v = 0; raf = 0;
        onUpdate(x, true);
        return;
      }
      onUpdate(x, false);
      raf = requestAnimationFrame(tick);
    };
    const run = () => {
      if (raf) return;
      last = performance.now();
      raf = requestAnimationFrame(tick);
    };
    return {
      get x() { return x; },
      get target() { return target; },
      get moving() { return raf !== 0; },
      jump(val) {
        if (raf) cancelAnimationFrame(raf);
        raf = 0; x = target = val; v = 0;
        onUpdate(x, true);
      },
      to(val) {
        target = val;
        if (reduceMotion.matches) { this.jump(val); return; }
        run();
      },
      push(dx) { x += dx; run(); },
    };
  }

  /* ── 스크롤: 관성 + 고무줄 + 겹쳐 그리는 막대 ──────────── */
  const SCROLLERS = '.item-scroll, .txn-list, .budget-page, .drawer-body, .modal, .x-rows';
  const STRETCHY = '.item-scroll, .txn-list, .budget-page, .drawer-body';
  const states = new WeakMap();

  function stateOf(el) {
    let s = states.get(el);
    if (s) return s;
    const thumb = document.createElement('div');
    thumb.className = 'mac-thumb';
    thumb.setAttribute('aria-hidden', 'true');
    document.body.appendChild(thumb);
    s = { el, thumb, timer: 0, dragging: false };
    // 스크롤 위치: 임계 감쇠(넘치지 않음), 약 0.3초에 멈춘다
    s.pos = spring((y) => { el.scrollTop = y; }, { k: 520, c: 46, rest: 0.5 });
    // 끝에서 늘어남: 내용물만 옮긴다(스크롤 상자 안에서 잘리므로 다른 영역을 덮지 않는다)
    s.band = spring((b) => {
      const t = Math.abs(b) < 0.2 ? '' : `0 ${b.toFixed(2)}px`;
      for (const ch of el.children) ch.style.translate = t;
    }, { k: 400, c: 26, rest: 0.2 });
    thumb.addEventListener('pointerdown', (e) => dragThumb(s, e));
    states.set(el, s);
    return s;
  }

  function placeThumb(s) {
    const { el, thumb } = s;
    const max = el.scrollHeight - el.clientHeight;
    const r = el.getBoundingClientRect();
    if (max <= 1 || r.height < 40 || !el.isConnected) return false;
    const track = r.height - 6;
    const h = Math.max(28, track * (el.clientHeight / el.scrollHeight));
    thumb.style.height = `${h}px`;
    thumb.style.left = `${r.right - 9}px`;
    thumb.style.top = `${r.top + 3 + (track - h) * (el.scrollTop / max)}px`;
    return true;
  }

  function showThumb(s) {
    if (!placeThumb(s)) { s.thumb.classList.remove('show'); return; }
    s.thumb.classList.add('show');
    clearTimeout(s.timer);
    const later = () => {
      if (s.dragging || s.thumb.matches(':hover')) { s.timer = setTimeout(later, 400); return; }
      s.thumb.classList.remove('show');
    };
    s.timer = setTimeout(later, 1000);
  }

  function dragThumb(s, e) {
    e.preventDefault();
    const { el, thumb } = s;
    s.pos.jump(el.scrollTop);
    s.dragging = true;
    thumb.classList.add('drag');
    thumb.setPointerCapture(e.pointerId);
    const startY = e.clientY;
    const start = el.scrollTop;
    const ratio = (el.scrollHeight - el.clientHeight)
      / Math.max(1, el.getBoundingClientRect().height - 6 - thumb.offsetHeight);
    const move = (ev) => { el.scrollTop = start + (ev.clientY - startY) * ratio; };
    const up = () => {
      s.dragging = false;
      thumb.classList.remove('drag');
      thumb.removeEventListener('pointermove', move);
      showThumb(s);
    };
    thumb.addEventListener('pointermove', move);
    thumb.addEventListener('pointerup', up, { once: true });
    thumb.addEventListener('pointercancel', up, { once: true });
  }

  document.addEventListener('wheel', (e) => {
    if (e.ctrlKey || e.defaultPrevented || e.shiftKey) return;
    if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
    const el = e.target.closest && e.target.closest(SCROLLERS);
    if (!el) return;
    // 안쪽에 따로 스크롤되는 칸(입력창 등)이 있으면 그쪽에 맡긴다
    for (let n = e.target; n && n !== el; n = n.parentElement) {
      if (n.tagName === 'TEXTAREA') return;
      if (n.scrollHeight > n.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(n).overflowY)) return;
    }
    const max = el.scrollHeight - el.clientHeight;
    if (max <= 1) return;

    const s = stateOf(el);
    const unit = e.deltaMode === 1 ? 40 : e.deltaMode === 2 ? el.clientHeight : 1;
    const dy = e.deltaY * unit;
    const atEdge = (dy < 0 && el.scrollTop <= 0.5) || (dy > 0 && el.scrollTop >= max - 0.5);

    // 끝에서 더 밀면: 늘어날수록 뻑뻑해지다가 스프링으로 돌아온다
    if (atEdge && el.matches(STRETCHY) && !reduceMotion.matches) {
      e.preventDefault();
      const room = 1 - Math.min(1, Math.abs(s.band.x) / 64);
      s.band.push(-dy * 0.2 * room);
      s.band.to(0);
      showThumb(s);
      return;
    }

    // 마우스 휠(한 칸씩 크게 오는 값)만 관성으로 바꾼다. 터치패드는 그대로.
    if (e.deltaMode !== 0 || Math.abs(dy) >= 50) {
      e.preventDefault();
      const base = s.pos.moving ? s.pos.target : el.scrollTop;
      if (!s.pos.moving) s.pos.jump(el.scrollTop);
      s.pos.to(clamp(base + dy, 0, max));
    }
    showThumb(s);
  }, { passive: false });

  // 키보드·막대 끌기 등 다른 방법으로 움직이면 진행 중인 관성을 멈춘다
  const stopInertia = (e) => {
    const el = e.target.closest && e.target.closest(SCROLLERS);
    const s = el && states.get(el);
    if (s && s.pos.moving) s.pos.jump(el.scrollTop);
  };
  document.addEventListener('keydown', stopInertia, true);
  document.addEventListener('pointerdown', stopInertia, true);

  // 어떤 방법으로든 스크롤되면 막대를 보인다
  document.addEventListener('scroll', (e) => {
    const el = e.target;
    if (el instanceof Element && el.matches(SCROLLERS)) showThumb(stateOf(el));
  }, true);

  // 오른쪽 끝 가까이에 마우스를 대면 막대를 보여 줘서 끌 수 있게 한다
  let edgeRaf = 0;
  document.addEventListener('pointermove', (e) => {
    if (edgeRaf || e.buttons) return;
    edgeRaf = requestAnimationFrame(() => {
      edgeRaf = 0;
      const el = e.target.closest && e.target.closest(SCROLLERS);
      if (!el) return;
      const r = el.getBoundingClientRect();
      if (e.clientX >= r.right - 16) showThumb(stateOf(el));
    });
  }, { passive: true });

  window.addEventListener('resize', () => {
    for (const el of document.querySelectorAll(SCROLLERS)) {
      const s = states.get(el);
      if (s && s.thumb.classList.contains('show')) placeThumb(s);
    }
  });

  /* ── 사이드바: 미끄러지는 선택 표시 ──────────────────── */
  const list = document.getElementById('txn-list');
  if (list) {
    list.classList.add('has-sel');
    let sel = null;
    let shown = false;
    let hideAtRest = false;
    const ySpring = spring((y, done) => {
      if (sel) sel.style.transform = `translateY(${y.toFixed(2)}px)`;
      if (done && hideAtRest && sel) { sel.classList.remove('on'); hideAtRest = false; shown = false; }
    }, { k: 350, c: 28, rest: 0.2 });

    const allCardTop = () => {
      const all = document.querySelector('.txn-card-all');
      if (!all) return null;
      return all.getBoundingClientRect().top - list.getBoundingClientRect().top + list.scrollTop;
    };

    const sync = () => {
      if (!sel || !sel.isConnected) {
        sel = document.createElement('div');
        // 새로 만든 요소는 처음 모습에서 전환이 일어나지 않으므로 'on'을 미리 붙여 깜빡임을 없앤다
        sel.className = shown ? 'mac-sel on' : 'mac-sel';
        sel.setAttribute('aria-hidden', 'true');
        sel.style.transform = `translateY(${ySpring.x.toFixed(2)}px)`;
        list.prepend(sel);
      }
      const card = list.querySelector('.txn-card.active');
      if (!card) {
        // 전체 보기로 가면 위쪽 전체 카드 쪽으로 미끄러져 사라진다
        const top = allCardTop();
        if (shown && top !== null && !reduceMotion.matches) { hideAtRest = true; ySpring.to(top); }
        else { sel.classList.remove('on'); shown = false; }
        return;
      }
      hideAtRest = false;
      sel.style.height = `${card.offsetHeight}px`;
      if (!shown) {
        // 전체 보기에서 오면 전체 카드 자리에서 출발한다
        const top = allCardTop();
        ySpring.jump(top !== null && !reduceMotion.matches ? top : card.offsetTop);
        sel.classList.add('on');
        shown = true;
      }
      ySpring.to(card.offsetTop);
    };

    new MutationObserver((muts) => {
      if (muts.some((m) => [...m.addedNodes].some((n) => n !== sel))) sync();
    }).observe(list, { childList: true });
    sync();
  }

  /* ── 대화상자: 누른 자리에서 자라난다 ───────────────── */
  let lastPress = { x: 0, y: 0, t: -1e9 };
  document.addEventListener('pointerdown', (e) => {
    lastPress = { x: e.clientX, y: e.clientY, t: performance.now() };
  }, true);

  for (const wrap of document.querySelectorAll('.modal-wrap')) {
    let open = wrap.classList.contains('open');
    new MutationObserver(() => {
      const now = wrap.classList.contains('open');
      if (now && !open) {
        const m = wrap.querySelector('.modal');
        if (m) {
          const recent = performance.now() - lastPress.t < 1500;
          const left = (wrap.clientWidth - m.offsetWidth) / 2;
          const top = (wrap.clientHeight - m.offsetHeight) / 2;
          m.style.transformOrigin = recent
            ? `${clamp(lastPress.x - left, 0, m.offsetWidth)}px ${clamp(lastPress.y - top, 0, m.offsetHeight)}px`
            : '';
        }
      }
      open = now;
    }).observe(wrap, { attributes: true, attributeFilter: ['class'] });
  }

  /* ── 유리 말풍선 (title 대신) ───────────────────────── */
  const tip = document.createElement('div');
  tip.className = 'mac-tip';
  tip.setAttribute('role', 'tooltip');
  document.body.appendChild(tip);
  let tipTimer = 0;
  let tipFor = null;

  const hideTip = () => {
    clearTimeout(tipTimer);
    tipFor = null;
    tip.classList.remove('show');
  };

  document.addEventListener('pointerover', (e) => {
    const el = e.target.closest && e.target.closest('[title], [data-tip]');
    if (!el || el === tipFor) return;
    // 기본 Windows 말풍선이 함께 뜨지 않도록 title을 옮겨 둔다(app.js가 다시 넣어도 여기서 또 옮긴다)
    if (el.hasAttribute('title')) {
      const t = el.getAttribute('title');
      el.removeAttribute('title');
      if (t) {
        el.dataset.tip = t;
        if (!el.hasAttribute('aria-label') && !el.textContent.trim()) el.setAttribute('aria-label', t.split('\n')[0]);
      }
    }
    if (!el.dataset.tip) return;
    hideTip();
    tipFor = el;
    tipTimer = setTimeout(() => {
      if (tipFor !== el || !el.isConnected) return;
      tip.textContent = el.dataset.tip;
      const r = el.getBoundingClientRect();
      const w = tip.offsetWidth;
      const h = tip.offsetHeight;
      const x = clamp(r.left + r.width / 2 - w / 2, 8, window.innerWidth - w - 8);
      let y = r.bottom + 8;
      if (y + h > window.innerHeight - 8) y = r.top - h - 8;
      tip.style.left = `${x}px`;
      tip.style.top = `${y}px`;
      tip.style.transformOrigin = `${r.left + r.width / 2 - x}px ${y > r.top ? 0 : h}px`;
      tip.classList.add('show');
    }, 550);
  });
  document.addEventListener('pointerout', (e) => {
    if (tipFor && !tipFor.contains(e.relatedTarget)) hideTip();
  });
  for (const type of ['pointerdown', 'keydown', 'wheel']) document.addEventListener(type, hideTip, true);
})();
