(() => {
  let preferred = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  try {
    const saved = localStorage.getItem("theme");
    if (saved === "light" || saved === "dark") preferred = saved;
  } catch {
    // System preference still works when browser storage is unavailable.
  }
  document.documentElement.dataset.theme = preferred;
})();
