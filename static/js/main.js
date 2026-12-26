document.addEventListener("DOMContentLoaded", () => {
  // Mobile sidebar drawer toggle
  const sidebar = document.getElementById("app-sidebar");
  const backdrop = document.getElementById("sidebar-backdrop");
  const openBtn = document.getElementById("mobile-sidebar-open");
  const closeBtn = document.getElementById("mobile-sidebar-close");

  function setSidebarOpen(isOpen) {
    if (!sidebar || !backdrop) return;
    sidebar.classList.toggle("-translate-x-full", !isOpen);
    backdrop.classList.toggle("hidden", !isOpen);
    if (openBtn) {
      openBtn.setAttribute("aria-expanded", String(isOpen));
    }
  }

  if (openBtn) {
    openBtn.addEventListener("click", () => setSidebarOpen(true));
  }
  if (closeBtn) {
    closeBtn.addEventListener("click", () => setSidebarOpen(false));
  }
  if (backdrop) {
    backdrop.addEventListener("click", () => setSidebarOpen(false));
  }
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      setSidebarOpen(false);
    }
  });

  // Dismissible flash alerts
  document.querySelectorAll("[data-dismiss-alert]").forEach((button) => {
    button.addEventListener("click", () => {
      const alertEl = button.closest("[role='alert']");
      if (alertEl) {
        alertEl.remove();
      }
    });
  });
});
