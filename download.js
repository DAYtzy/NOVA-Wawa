(() => {
  if (document.body.dataset.page !== "landing") return;
  const btn = document.getElementById("dlbtn"), sheet = document.getElementById("dlsheet");
  if (!btn || !sheet) return;
  let deferred = null;
  window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); deferred = e; });
  const open = () => { sheet.hidden = false; requestAnimationFrame(() => sheet.classList.add("on")); };
  const close = () => { sheet.classList.remove("on"); setTimeout(() => { sheet.hidden = true; }, 250); };
  btn.addEventListener("click", open);
  document.getElementById("dlclose").addEventListener("click", close);
  sheet.addEventListener("click", (e) => { if (e.target === sheet) close(); });
  document.getElementById("dlinstall").addEventListener("click", async () => {
    if (deferred) { deferred.prompt(); await deferred.userChoice; deferred = null; close(); }
    else { document.getElementById("dlhint").textContent = "Buka menu browser (titik tiga), lalu pilih Tambahkan ke layar utama atau Install app."; }
  });
})();
