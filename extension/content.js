(() => {
  const ENDPOINT = "http://127.0.0.1:18435/video_rect";
  let lastSent = 0, lastHb = 0, inFlight = false, timer = null;

  function isWatchPage() {
    if (location.hostname.includes("youtube.com")) {
      const p = location.pathname;
      return p.startsWith("/watch") || p.startsWith("/live") || p.startsWith("/shorts");
    }
    return true;
  }

  function findBestVideo() {
    if (!isWatchPage()) return null;
    let best = null, bestScore = -1;
    const vw = window.innerWidth, vh = window.innerHeight;
    for (const v of document.querySelectorAll("video")) {
      const r = v.getBoundingClientRect();
      if (r.width < 240 || r.height < 140) continue;
      if (r.bottom <= 0 || r.right <= 0 || r.top >= vh || r.left >= vw) continue;
      const score = (!v.paused ? 1e12 : 0) + r.width * r.height;
      if (score > bestScore) { bestScore = score; best = r; }
    }
    return best;
  }

  function post(payload) {
    if (inFlight) return;
    inFlight = true;
    fetch(ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).catch(() => {}).finally(() => { inFlight = false; });
  }

  function tick(force) {
    if (document.visibilityState !== "visible") return;
    const now = Date.now(), rect = findBestVideo();
    if (!rect) {
      if (force || now - lastHb >= 1500) {
        lastHb = lastSent = now;
        post({ has_video: false, title: document.title, url: location.href });
      }
      return;
    }
    if (!force && now - lastSent < 200) return;
    lastSent = lastHb = now;
    const isFs = !!document.fullscreenElement;
    const isMax = !isFs && (window.screenX <= -4 || window.outerWidth >= screen.availWidth);
    const frame = isFs ? 0 : (isMax ? 8 : 8);
    const innerW = Math.max(1, window.innerWidth);
    const innerH = Math.max(1, window.innerHeight);
    const scale = (window.outerWidth - frame * 2) / innerW;
    const vpLeft = window.screenX + frame;
    const vpBottom = window.screenY + window.outerHeight - frame;
    const sLeft = Math.round(vpLeft + rect.left * scale);
    const sWidth = Math.round(rect.width * scale);
    const sHeight = Math.round(rect.height * scale);
    const sBottom = Math.round(vpBottom - (innerH - rect.bottom) * scale);
    const sTop = sBottom - sHeight;
    post({
      has_video: true,
      left: sLeft,
      top: sTop,
      width: sWidth,
      height: sHeight,
      dpr: window.devicePixelRatio || 1,
      is_fullscreen: isFs,
      title: document.title,
      url: location.href,
    });
  }

  function schedule() {
    if (timer || document.visibilityState !== "visible") return;
    timer = setTimeout(() => { timer = null; tick(true); }, 80);
  }

  window.addEventListener("scroll", schedule, { passive: true });
  window.addEventListener("resize", schedule, { passive: true });
  document.addEventListener("fullscreenchange", () => tick(true));
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") tick(true); });
  window.addEventListener("yt-navigate-finish", () => tick(true));
  setInterval(() => tick(false), 250);
  tick(true);
})();
