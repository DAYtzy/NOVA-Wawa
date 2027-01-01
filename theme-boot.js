/* Tema akun & perangkat: diterapkan sebelum halaman tampil.
   File terpisah karena CSP melarang script inline. */
(function () {
  var root = document.documentElement;
  function get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function clamp(v, lo, hi, d) { v = +v; return isNaN(v) ? d : Math.min(hi, Math.max(lo, v)); }
  try { var ag = get("nova_age"); if (ag) root.setAttribute("data-age", ag); } catch (e) {}
  try { var fpx = get("nova_fs_px"); if (fpx) root.style.fontSize = clamp(fpx, 15, 20, 17) + "px"; var ez = get("nova_ease"); if (ez) root.style.setProperty("--anim-ease", ez); } catch (e) {}
  window.novaSetAnim = function (a) {
    a = a || {};
    var name = ["fade", "pop", "slide", "float"].indexOf(a.anim) >= 0 ? a.anim : "none";
    var speed = clamp(a.speed, 50, 200, 100);
    if (name === "none") root.removeAttribute("data-anim"); else root.setAttribute("data-anim", name);
    root.style.setProperty("--anim-speed", String(speed / 100));
    try { localStorage.setItem("nova_th_anim", JSON.stringify({ anim: name, speed: speed })); } catch (e) {}
  };
  window.novaSetItem = function (it) {
    it = it || {};
    var hex = function (v) { return typeof v === "string" && /^#[0-9a-fA-F]{6}$/.test(v) ? v : ""; };
    var num = function (v, lo, hi) { return v === null || v === undefined || v === "" ? null : clamp(v, lo, hi, null); };
    var item = { bg: hex(it.bg), r: num(it.r, 0, 28), bw: num(it.bw, 0, 3), bdc: hex(it.bdc), sh: num(it.sh, 0, 100) };
    var set = function (name, val) { if (val === "") root.style.removeProperty(name); else root.style.setProperty(name, val); };
    set("--item-bg", item.bg);
    set("--item-r", item.r === null ? "" : item.r + "px");
    set("--item-bw", item.bw === null ? "" : item.bw + "px");
    set("--item-bdc", item.bdc);
    set("--item-sh", item.sh === null ? "" : "0 6px 18px rgba(0,0,0," + (item.sh / 250).toFixed(2) + ")");
    try { localStorage.setItem("nova_th_item", JSON.stringify(item)); } catch (e) {}
  };
  window.novaSetBg = function (b) {
    b = b || {};
    var type = b.type === "image" || b.type === "video" ? b.type : "none";
    var url = typeof b.url === "string" && b.url.indexOf("https://res.cloudinary.com/") === 0 ? b.url : "";
    if (!url) type = "none";
    root.classList.toggle("has-bg", type !== "none");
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
    if (t === null) t = "standar";
    t = ["standar", "kartun", "ios"].includes(t) ? t : (t === "cartoon" ? "kartun" : "standar");
    root.setAttribute("data-theme", t);
    var a1 = get("nova_theme_acc"), a2 = get("nova_theme_acc2"), ik = get("nova_theme_ink"), ft = get("nova_theme_font"), ns = get("nova_navstyle");
    if (a1) root.style.setProperty("--c-acc", a1);
    if (a2) root.style.setProperty("--c-acc2", a2);
    if (ik) root.style.setProperty("--c-ink", ik);
    if (ft) root.style.setProperty("--c-font", ft);
    root.setAttribute("data-nav", ns || "glass");  // Liquid Glass jadi gaya default
    window.novaSetAnim(JSON.parse(get("nova_th_anim") || "null") || {});
    window.novaSetItem(JSON.parse(get("nova_th_item") || "null") || {});
  } catch (e) {}
  document.addEventListener("DOMContentLoaded", function () {
    try { window.novaSetBg(JSON.parse(get("nova_th_bg") || "null") || {}); } catch (e) {}
  });
})();
