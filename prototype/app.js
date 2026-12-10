const navLabels = {
  overview: ["Overview", "A good day to care, Amina.", "Here’s what’s happening at your clinic today."],
  patients: ["Patients", "Patient register", "Find a record or welcome someone new."],
  appointments: ["Appointments", "Today’s schedule", "A clear view of every visit on the calendar."],
  billing: ["Billing & payments", "Clinic finances", "Track payments and keep your books in view."],
  pharmacy: ["Pharmacy & stock", "Stockroom overview", "Keep essential medicines ready for care."],
  reports: ["Reports", "Clinic reports", "A current picture of service delivery and performance."],
  team: ["Team & access", "Your care team", "Manage clinic roles and access in one place."],
  settings: ["Settings", "Clinic settings", "Keep your clinic workspace up to date."]
};

const toast = document.getElementById("toast");
let toastTimer;
function showToast(message) {
  toast.textContent = message;
  toast.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("show"), 2600);
}

document.querySelectorAll("[data-view]").forEach((button) => {
  button.addEventListener("click", () => {
    const view = button.dataset.view;
    document.querySelectorAll(".nav-item").forEach((item) => item.classList.toggle("active", item.dataset.view === view));
    const [crumb, title, subtitle] = navLabels[view] || navLabels.overview;
    document.getElementById("crumbCurrent").textContent = crumb;
    document.getElementById("pageTitle").textContent = title;
    document.getElementById("pageSubtitle").textContent = subtitle;
    document.getElementById("sidebar").classList.remove("open");
    if (view !== "overview") showToast(`${crumb} workspace selected`);
  });
});

document.querySelectorAll(".queue-tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll(".queue-tab").forEach((item) => item.classList.toggle("active", item === tab));
    const filter = tab.dataset.filter;
    let visible = 0;
    document.querySelectorAll("#queueBody tr").forEach((row) => {
      const show = filter === "all" || row.dataset.status === filter;
      row.hidden = !show;
      if (show) visible++;
    });
    document.getElementById("showingCount").textContent = visible;
  });
});

const search = document.getElementById("globalSearch");
search.addEventListener("input", () => {
  const query = search.value.trim().toLowerCase();
  let visible = 0;
  document.querySelectorAll("#queueBody tr").forEach((row) => {
    const matches = row.textContent.toLowerCase().includes(query);
    row.hidden = !matches;
    if (matches) visible++;
  });
  document.getElementById("showingCount").textContent = visible;
});
document.addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    search.focus();
  }
  if (event.key === "Escape") closeModal();
});

const backdrop = document.getElementById("modalBackdrop");
function openModal() {
  backdrop.classList.add("open");
  backdrop.setAttribute("aria-hidden", "false");
  window.setTimeout(() => backdrop.querySelector("input")?.focus(), 20);
}
function closeModal() {
  backdrop.classList.remove("open");
  backdrop.setAttribute("aria-hidden", "true");
}
document.getElementById("addPatientButton").addEventListener("click", openModal);
document.getElementById("closeModal").addEventListener("click", closeModal);
document.getElementById("cancelModal").addEventListener("click", closeModal);
backdrop.addEventListener("click", (event) => { if (event.target === backdrop) closeModal(); });

document.getElementById("patientForm").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const name = String(form.get("name")).trim();
  const reason = String(form.get("reason")).trim();
  const age = String(form.get("age") || "—");
  if (!name || !reason) return;
  const initials = name.split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase();
  const patientId = `CF-${2049 + document.querySelectorAll("#queueBody tr").length - 5}`;
  const row = document.createElement("tr");
  row.dataset.status = "waiting";
  row.innerHTML = `<td><div class="patient-cell"><span class="patient-avatar pa-green"></span><span><strong></strong><small></small></span></div></td><td></td><td>Just now</td><td><span class="table-status waiting"><i></i> Waiting · 0 min</span></td><td><button class="row-more" aria-label="More options">···</button></td>`;
  row.querySelector(".patient-avatar").textContent = initials;
  row.querySelector(".patient-cell strong").textContent = name;
  row.querySelector(".patient-cell small").textContent = `${patientId} · ${age} yrs`;
  row.children[1].textContent = reason;
  document.getElementById("queueBody").prepend(row);
  const total = document.querySelectorAll("#queueBody tr").length;
  document.getElementById("showingCount").textContent = total;
  document.querySelector(".panel-footer span").innerHTML = `Showing <strong id="showingCount">${total}</strong> of ${total} patients`;
  event.currentTarget.reset();
  closeModal();
  showToast(`${name} added to the patient queue`);
});

document.getElementById("mobileMenu").addEventListener("click", () => document.getElementById("sidebar").classList.toggle("open"));
document.getElementById("notificationsButton").addEventListener("click", () => showToast("You’re all caught up on clinic alerts."));
document.getElementById("helpButton").addEventListener("click", () => showToast("Help centre · Chat with the Careflow support team."));
document.getElementById("todayButton").addEventListener("click", () => showToast("Showing Tuesday, 9 December 2026."));
document.getElementById("revenueRange").addEventListener("click", () => showToast("Revenue shown for 8–14 December 2026."));
document.querySelectorAll(".row-more").forEach((button) => button.addEventListener("click", () => showToast("Patient actions · Open record or update visit status.")));
