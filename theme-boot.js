/* Tema akun & perangkat: diterapkan sebelum halaman tampil.
   File terpisah karena CSP melarang script inline. */
(function () {
  var root = document.documentElement;
  function get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function clamp(v, lo, hi, d) { v = +v; return isNaN(v) ? d : Math.min(hi, Math.max(lo, v)); }
  window.novaSetAnim = function (a) {
    a = a || {};
    var name = ["fade", "pop", "slide", "float"].indexOf(a.anim) >= 0 ? a.anim : "none";
    var speed = clamp(a.speed, 50, 200, 100);
    if (name === "none") root.removeAttribute("data-anim"); else root.setAttribute("data-anim", name);
    root.style.setProperty("--anim-speed", String(speed / 100));
    try { localStorage.setItem("nova_th_anim", JSON.stringify({ anim: name, speed: speed })); } catch (e) {}
  };
  window.novaSetBg = function (b) {
    b = b || {};
    var type = b.type === "image" || b.type === "video" ? b.type : "none";
    var url = typeof b.url === "string" && b.url.indexOf("https://res.cloudinary.com/") === 0 ? b.url : "";
    if (!url) type = "none";
    var op = clamp(b.opacity, 10, 100, 100), bl = clamp(b.blur, 0, 20, 0);
    var el = document.getElementById("novaBg");
    if (el) {
      el.textContent = "";
      if (type !== "none") {
        var m = document.createElement(type === "video" ? "video" : "img");
        m.src = url;
        if (type === "video") { m.autoplay = true; m.loop = true; m.muted = true; m.setAttribute("playsinline", ""); m.preload = "auto"; }
        else { m.alt = ""; }
        el.appendChild(m);
      }
      el.style.setProperty("--bg-op", String(op / 100));
      el.style.setProperty("--bg-blur", bl + "px");
    }
    try { localStorage.setItem("nova_th_bg", JSON.stringify({ type: type, url: url, public_id: b.public_id || "", opacity: op, blur: bl })); } catch (e) {}
  };
  try {
    var t = get("nova_theme");
    if (t === null) t = "neon";
    if (t) root.setAttribute("data-theme", t);
    var a1 = get("nova_theme_acc"), a2 = get("nova_theme_acc2"), ik = get("nova_theme_ink"), ft = get("nova_theme_font"), ns = get("nova_navstyle");
    if (a1) root.style.setProperty("--c-acc", a1);
    if (a2) root.style.setProperty("--c-acc2", a2);
    if (ik) root.style.setProperty("--c-ink", ik);
    if (ft) root.style.setProperty("--c-font", ft);
    if (ns) root.setAttribute("data-nav", ns);
    window.novaSetAnim(JSON.parse(get("nova_th_anim") || "null") || {});
  } catch (e) {}
  document.addEventListener("DOMContentLoaded", function () {
    try { window.novaSetBg(JSON.parse(get("nova_th_bg") || "null") || {}); } catch (e) {}
  });
})();
