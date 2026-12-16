/* Christmas flight overlay. Zero dependencies, drop-in:
   <script src="christmas-flight.js" defer></script>
   optional asset path: <script src="christmas-flight.js" data-image="/assets/santa.png" defer></script>

   - Santa's sleigh crosses the screen once every CYCLE seconds, then the sky is empty.
   - Slow, swaying snowfall over the whole viewport (canvas, pointer-events: none).
   - API: window.christmasFlight.pause() / play() / isPaused() / setTone('dark'|'light') / destroy()
*/
(() => {
  'use strict';
  if (document.getElementById('wolf-christmas-flight')) return;

  const script = document.currentScript;
  const asset = script?.dataset.image || new URL('santa.png', script?.src || location.href).href;

  const CYCLE = 10;   // seconds between sleigh passes
  const CROSS = 6.5;  // seconds the sleigh spends crossing; the rest of the cycle is empty sky
  const CROSS_PCT = ((CROSS / CYCLE) * 100).toFixed(2) + '%';
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  const host = document.createElement('div');
  host.id = 'wolf-christmas-flight';
  host.setAttribute('aria-hidden', 'true');
  host.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:9999;overflow:hidden;background:transparent;';
  const root = host.attachShadow({ mode: 'open' });

  root.innerHTML = `<style>
    *{box-sizing:border-box}
    canvas{position:fixed;inset:0;width:100%;height:100%;pointer-events:none}
    .track{position:absolute;left:0;top:clamp(64px,17vh,180px);width:clamp(300px,50vw,840px);
      animation:cross ${CYCLE}s linear infinite;will-change:transform}
    .flight{animation:soar 3.2s ease-in-out infinite;will-change:transform}
    .sleigh{position:relative;transform-origin:50% 90%;animation:gallop .56s ease-in-out infinite;will-change:transform}
    img{display:block;width:100%;height:auto;user-select:none;-webkit-user-drag:none}
    .puff{position:absolute;left:12%;top:62%;width:var(--s);height:var(--s);border-radius:50%;
      background:#eafcff;box-shadow:0 0 8px #b4edff;opacity:0;animation:puff 1.1s ease-out infinite;animation-delay:var(--d)}
    @keyframes cross{0%{transform:translateX(-115%)}${CROSS_PCT}{transform:translateX(calc(100vw + 15%))}100%{transform:translateX(calc(100vw + 15%))}}
    @keyframes soar{0%,100%{transform:translateY(0) rotate(-2deg)}30%{transform:translateY(-20px) rotate(1.2deg)}60%{transform:translateY(7px) rotate(-1deg)}80%{transform:translateY(-10px) rotate(.6deg)}}
    @keyframes gallop{0%,100%{transform:translateY(0) scaleY(1)}50%{transform:translateY(-7px) scaleY(1.012) rotate(.5deg)}}
    @keyframes puff{0%{opacity:0;transform:translate(0,0) scale(.4)}20%{opacity:.9}100%{opacity:0;transform:translate(-150px,var(--dy)) scale(.1)}}
    :host([paused]) *{animation-play-state:paused!important}
    @media (prefers-reduced-motion:reduce){.track{display:none}}
  </style>
  <div class="track"><div class="flight"><div class="sleigh"><img alt="" draggable="false"></div></div></div>`;

  root.querySelector('img').src = asset;
  const sleigh = root.querySelector('.sleigh');
  for (let i = 0; i < 14; i++) {
    const p = document.createElement('i');
    p.className = 'puff';
    p.style.cssText = `--s:${2 + (i % 3)}px;--d:${(-i * 0.23).toFixed(2)}s;--dy:${((i % 5) - 2) * 9}px`;
    sleigh.append(p);
  }

  /* ── Snowfall ─────────────────────────────────────────── */
  const canvas = document.createElement('canvas');
  root.prepend(canvas);
  const ctx = canvas.getContext('2d');
  const TONE = { dark: '240,250,255', light: '60,100,130' };
  let tone = 'dark', W = 0, H = 0, dpr = 1, flakes = [], running = false, last = 0;
  let userPaused = false;

  const isPaused = () => userPaused || document.hidden;

  function makeFlake(initial) {
    return {
      x: Math.random() * W,
      y: initial ? Math.random() * H : -12,
      r: 1 + Math.random() * 2.4,            // radius px
      vy: 12 + Math.random() * 20,           // fall speed px/s (slow)
      sway: 6 + Math.random() * 16,          // side-to-side px/s
      ph: Math.random() * Math.PI * 2,
      sp: 0.25 + Math.random() * 0.35,
      a: 0.5 + Math.random() * 0.45,
    };
  }

  function resize() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    W = window.innerWidth;
    H = window.innerHeight;
    canvas.width = W * dpr;
    canvas.height = H * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const n = Math.max(40, Math.min(120, Math.round((W * H) / 13000)));
    flakes = Array.from({ length: n }, () => makeFlake(true));
  }

  function frame(now) {
    if (isPaused()) { running = false; return; }
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;
    ctx.clearRect(0, 0, W, H);
    const rgb = TONE[tone];
    for (const f of flakes) {
      f.ph += f.sp * dt;
      f.y += f.vy * dt;
      f.x += Math.sin(f.ph) * f.sway * dt;
      if (f.y > H + 12 || f.x < -20 || f.x > W + 20) Object.assign(f, makeFlake(false));
      ctx.beginPath();
      ctx.arc(f.x, f.y, f.r, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(${rgb},${f.a})`;
      ctx.fill();
    }
    requestAnimationFrame(frame);
  }

  function start() {
    if (running || reduceMotion) return;
    running = true;
    last = performance.now();
    requestAnimationFrame(frame);
  }

  function apply() {
    const p = isPaused();
    host.toggleAttribute('paused', p);
    if (!p) start();
  }

  resize();
  window.addEventListener('resize', resize);
  document.addEventListener('visibilitychange', apply);
  document.body.append(host);
  apply();

  window.christmasFlight = {
    pause() { userPaused = true; apply(); },
    play() { userPaused = false; apply(); },
    isPaused() { return userPaused; },
    setTone(t) { tone = t === 'light' ? 'light' : 'dark'; },
    destroy() {
      document.removeEventListener('visibilitychange', apply);
      window.removeEventListener('resize', resize);
      running = false;
      host.remove();
      delete window.christmasFlight;
    },
  };
})();
