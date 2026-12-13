const state = {
  token: localStorage.getItem("basketly_token"),
  user: null,
  records: [],
  recordRequestId: 0,
  recommendationRequest: 0,
  recordPage: 0,
  recordPageSize: 50,
  items: [],
  accountOffset: 0,
  accountSearch: "",
  accountRequest: 0,
  auditRequest: 0,
  privateRequest: 0,
  toastTimer: null,
};

const pageNames = {
  overview: "Overview",
  explore: "Explore data",
  relationships: "Item relationships",
  private: "My dataset",
  tasks: "Team tasks",
  manage: "Manage baskets",
  settings: "Settings",
  admin: "Admin accounts",
  guide: "User guide",
};

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character]);
}

async function request(path, options = {}) {
  const headers = new Headers(options.headers || {});
  const requestToken = state.token;
  if (requestToken) headers.set("Authorization", `Bearer ${requestToken}`);
  if (typeof options.body === "string") headers.set("Content-Type", "application/json");
  let response;
  try {
    response = await fetch(path, { ...options, headers });
  } catch {
    throw new Error("Cannot reach the Basketly service. Check that the server is running.");
  }
  if (response.status === 204) return null;
  if (response.ok && response.headers.get("content-type")?.startsWith("text/csv")) return response.blob();
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && state.user && state.token === requestToken) {
      endSession("Your session is no longer available. Sign in again to continue.");
    }
    const detail = payload.detail;
    throw new Error(Array.isArray(detail) ? detail.map((item) => item.msg).join("; ") : detail || `Request failed (${response.status}).`);
  }
  return payload;
}

function showToast(message, isError = false) {
  const toast = document.querySelector("#toast");
  toast.textContent = message;
  toast.classList.toggle("is-error", isError);
  toast.classList.add("is-visible");
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => toast.classList.remove("is-visible"), 3300);
}

function setAuthMessage(message, isError = true) {
  const node = document.querySelector("#auth-message");
  node.textContent = message;
  node.style.color = isError ? "#b94a36" : "#47745d";
}

function showAuth() {
  document.querySelector("#app-screen").classList.add("is-hidden");
  document.querySelector("#auth-screen").classList.remove("is-hidden");
}

function endSession(message = "") {
  state.token = null;
  state.user = null;
  state.accountRequest += 1;
  state.auditRequest += 1;
  state.privateRequest += 1;
  localStorage.removeItem("basketly_token");
  document.querySelector("#account-action-dialog").close();
  document.querySelector("#account-results").replaceChildren();
  document.querySelector("#account-audit").replaceChildren();
  document.querySelector("#password-form").reset();
  document.querySelector("#login-form").reset();
  document.querySelector("#private-upload").reset();
  renderPrivateDataset(null);
  setText("#private-status", "");
  resetTaskWorkspace();
  showAuth();
  switchAuth("login");
  setAuthMessage(message, false);
}

function showApp() {
  document.querySelector("#auth-screen").classList.add("is-hidden");
  document.querySelector("#app-screen").classList.remove("is-hidden");
  document.querySelector("#user-name").textContent = state.user.username;
  document.querySelector("#user-avatar").textContent = state.user.username.slice(0, 1).toUpperCase();
  const role = state.user.role === "admin" ? "Administrator" : "Basket analyst";
  document.querySelectorAll("[data-admin-only]").forEach(node => node.classList.toggle("is-hidden", state.user.role !== "admin"));
  setText("#user-role", role);
  setText("#empty-data-help", state.user.role === "admin"
    ? "Load the supplied supermarket dataset to start exploring basket behaviour."
    : "Ask a workspace administrator to load the supermarket dataset.");
  setText("#profile-username", state.user.username);
  setText("#profile-email", state.user.email);
  setText("#profile-role", role);
  setText("#password-message", "");
  state.accountOffset = 0;
  state.accountSearch = "";
  document.querySelector("#account-search").reset();
  document.querySelector("#audit-filters").reset();
  document.querySelector("#item-order").value = "true";
  setView("overview");
  const weekday = new Intl.DateTimeFormat(undefined, { weekday: "long" }).format(new Date()).toUpperCase();
  setText("#overview-greeting", `${weekday}, YOUR DATA AT A GLANCE`);
}

function switchAuth(mode) {
  const register = mode === "register";
  document.querySelector("#login-form").classList.toggle("is-hidden", register);
  document.querySelector("#register-form").classList.toggle("is-hidden", !register);
  document.querySelector("#auth-title").textContent = register ? "A fresh start." : "Good to see you.";
  document.querySelector("#auth-subtitle").textContent = register ? "Create an account to explore your basket data." : "Sign in to pick up where you left off.";
  document.querySelectorAll(".auth-tab").forEach((tab) => {
    const active = tab.dataset.auth === mode;
    tab.classList.toggle("is-active", active);
    tab.setAttribute("aria-selected", String(active));
  });
  setAuthMessage("", false);
}

function setView(view) {
  if (!pageNames[view]) return;
  if (["admin", "manage"].includes(view) && state.user?.role !== "admin") return;
  document.querySelectorAll(".page-view").forEach((page) => page.classList.toggle("is-hidden", page.dataset.page !== view));
  document.querySelectorAll(".nav-link[data-view]").forEach((link) => link.classList.toggle("is-active", link.dataset.view === view));
  document.querySelector("#page-crumb").textContent = pageNames[view];
  window.scrollTo(0, 0);
  if (view === "explore") loadRecords();
  if (view === "relationships") loadRelationships();
  if (view === "private") loadPrivateDataset();
  if (view === "tasks") loadTaskLists();
  if (view === "manage") loadManageRecords();
  if (view === "admin") {
    loadAccounts();
    loadAudit();
  }
}

function number(value) {
  return Number(value || 0).toLocaleString();
}

function setText(selector, value) {
  document.querySelector(selector).textContent = value;
}

async function loadOverview() {
  const [summary, topItems, monthly, sizes, active] = await Promise.all([
    request("/api/summary"),
    request("/api/analytics/top-items?limit=7"),
    request("/api/analytics/monthly-activity"),
    request("/api/analytics/basket-sizes"),
    request("/api/analytics/active-members?limit=5"),
  ]);
  setText("#metric-records", number(summary.records));
  setText("#metric-members", number(summary.members));
  setText("#metric-items", number(summary.items));
  setText("#metric-baskets", number(summary.baskets));
  document.querySelector("#empty-state").classList.toggle("is-hidden", summary.baskets > 0);
  document.querySelector("#dashboard-data").classList.toggle("is-hidden", summary.baskets === 0);
  if (!summary.baskets) return;

  if (document.querySelector("#item-order").value === "true") renderItemRanking(topItems);
  else await loadItemRanking();
  renderMonthly(monthly);
  renderSizes(sizes);
  document.querySelector("#active-members").innerHTML = active.map((row, index) => `
    <div class="member-row"><span class="member-rank">${index + 1}</span><span>Member ${number(row.member_number)}</span><strong>${number(row.purchases)} items · ${number(row.baskets)} baskets</strong></div>`).join("");
  const range = monthly.length ? `${monthly[0].month.slice(0, 4)} — ${monthly.at(-1).month.slice(0, 4)}` : "All dates";
  setText("#dataset-period", range);
  if (topItems.length) {
    setText("#insight-title", `${topItems[0].item_name} is a favourite.`);
    setText("#insight-copy", `It appears ${number(topItems[0].purchases)} times across the dataset. See which items shoppers pair with it.`);
  }
}

function renderItemRanking(items) {
  const maxPurchases = Math.max(...items.map(row => row.purchases), 1);
  document.querySelector("#top-items-chart").innerHTML = items.map(row => `
    <div class="bar-row"><span class="bar-name" title="${escapeHtml(row.item_name)}">${escapeHtml(row.item_name)}</span>
    <div class="bar-track"><div class="bar-fill" style="width:${Math.max(3, row.purchases / maxPurchases * 100)}%"></div></div>
    <span class="bar-value">${number(row.purchases)}</span></div>`).join("");
}

async function loadItemRanking() {
  const select = document.querySelector("#item-order");
  const order = select.value;
  const token = state.token;
  try {
    const items = await request(`/api/analytics/top-items?limit=7&descending=${order}`);
    if (select.value === order && state.token === token) renderItemRanking(items);
  } catch (error) {
    showToast(error.message, true);
  }
}

async function loadAccounts() {
  const pageSize = 25;
  const requestId = ++state.accountRequest;
  const params = queryString({ search: state.accountSearch, limit: pageSize + 1, offset: state.accountOffset });
  try {
    const [accounts, overview] = await Promise.all([
      request(`/auth/admin/users?${params}`), request("/auth/admin/overview"),
    ]);
    if (requestId !== state.accountRequest) return;
    setText("#active-analysts", number(overview.active_analysts));
    setText("#blocked-analysts", number(overview.blocked_analysts));
    setText("#recent-moderation-actions", number(overview.moderation_actions_last_7_days));
    document.querySelector("#account-results").innerHTML = accounts.length ? `
      <table><thead><tr><th scope="col">Account</th><th scope="col">Created</th><th scope="col">Role</th><th scope="col">Status</th><th scope="col">Actions</th></tr></thead>
      <tbody>${accounts.slice(0, pageSize).map(account => `
        <tr><td><strong>${escapeHtml(account.username)}</strong> <small>#${account.id}</small><br>${escapeHtml(account.email)}</td>
        <td>${escapeHtml(new Date(account.created_at).toLocaleDateString())}</td>
        <td>${account.role === "admin" ? "Administrator" : "Analyst"}</td>
        <td>${account.is_active ? "Active" : "Blocked"}</td><td class="account-actions">
        ${account.role === "user" ? `
          ${account.is_active ? `<button class="button button-outline button-small" data-account-id="${account.id}" data-account-action="grant_admin" type="button">Grant admin</button>` : ""}
          <button class="button button-outline button-small" data-account-id="${account.id}" data-account-action="${account.is_active ? "block" : "unblock"}" type="button">${account.is_active ? "Block" : "Unblock"}</button>
          ${account.is_active ? `<button class="button button-outline button-small" data-account-id="${account.id}" data-account-action="revoke_sessions" type="button">Revoke sessions</button>` : ""}` : account.id === state.user.id ? "—" : `<button class="button button-outline button-small" data-account-id="${account.id}" data-account-action="revoke_admin" type="button">Remove admin</button>`}
        </td></tr>`).join("")}</tbody></table>` : '<p class="table-empty">No accounts found.</p>';
    document.querySelector("#account-prev").disabled = state.accountOffset === 0;
    document.querySelector("#account-next").disabled = accounts.length <= pageSize;
    setText("#account-page", `Page ${Math.floor(state.accountOffset / pageSize) + 1}`);
  } catch (error) {
    showToast(error.message, true);
  }
}

async function loadAudit() {
  const requestId = ++state.auditRequest;
  const params = queryString(Object.fromEntries(new FormData(document.querySelector("#audit-filters"))));
  try {
    const events = await request(`/auth/admin/audit?${params}`);
    if (requestId !== state.auditRequest) return;
    document.querySelector("#account-audit").innerHTML = events.length ? `
      <table><thead><tr><th scope="col">When</th><th scope="col">Action</th><th scope="col">Actor</th><th scope="col">Account ID</th><th scope="col">Reason</th></tr></thead>
      <tbody>${events.map(event => `<tr><td>${escapeHtml(new Date(event.created_at).toLocaleString())}</td>
        <td>${escapeHtml(event.action.replaceAll("_", " "))}</td><td>${event.actor_id ?? "Operator"}</td>
        <td>${event.target_id ?? "—"}</td><td>${escapeHtml(event.reason)}</td></tr>`).join("")}</tbody></table>` : '<p class="table-empty">No matching account activity.</p>';
  } catch (error) {
    showToast(error.message, true);
  }
}

function renderMonthly(rows) {
  const node = document.querySelector("#monthly-chart");
  if (!rows.length) {
    node.innerHTML = '<div class="table-empty">Monthly activity will appear here.</div>';
    return;
  }
  const width = 520, height = 145, left = 35, right = 24, top = 10, bottom = 22;
  const max = Math.max(...rows.map((item) => item.baskets), 1);
  const points = rows.map((item, index) => ({
    x: left + index * (width - left - right) / Math.max(1, rows.length - 1),
    y: top + (1 - item.baskets / max) * (height - top - bottom),
    month: item.month,
    baskets: item.baskets,
  }));
  const path = points.map((point, index) => `${index ? "L" : "M"}${point.x},${point.y}`).join(" ");
  const area = `${path} L${points.at(-1).x},${height - bottom} L${points[0].x},${height - bottom} Z`;
  const intervals = Math.min(5, points.length - 1);
  const labels = Array.from({ length: intervals + 1 }, (_, i) =>
    points[Math.round(i * (points.length - 1) / Math.max(1, intervals))]);
  node.innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Monthly basket activity">
    <defs><linearGradient id="monthlyFill" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#df956d" stop-opacity=".2"/><stop offset="1" stop-color="#df956d" stop-opacity="0"/></linearGradient></defs>
    ${[0, Math.floor(max / 2), max].filter((value, i, ticks) => ticks.indexOf(value) === i).map(value => {
      const y = top + (1 - value / max) * (height - top - bottom);
      return `<line class="line-grid" x1="${left}" y1="${y}" x2="${width - right}" y2="${y}"/>
        <text class="line-label" x="${left - 7}" y="${y + 3}" text-anchor="end">${number(value)}</text>`;
    }).join("")}
    <path class="line-area" d="${area}"/><path class="line-path" d="${path}"/>
    ${points.map((point) => `<circle class="line-point" cx="${point.x}" cy="${point.y}" r="2.6"><title>${escapeHtml(point.month)}: ${number(point.baskets)} baskets</title></circle>`).join("")}
    ${labels.map((point) => `<text class="line-label" x="${point.x}" y="${height - 3}" text-anchor="middle">${escapeHtml(point.month)}</text>`).join("")}
  </svg>`;
}

function renderSizes(rows) {
  const data = rows.slice(0, 12);
  const max = Math.max(...data.map((item) => item.basket_count), 1);
  document.querySelector("#basket-size-chart").innerHTML = data.map((item) => `
    <div class="size-column" title="${number(item.basket_count)} baskets"><i style="height:${Math.max(4, item.basket_count / max * 95)}%"></i><span>${number(item.basket_size)}</span></div>`).join("");
}

function queryString(params) {
  const query = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== "" && value !== null && value !== undefined) query.set(key, value);
  });
  return query.toString();
}

async function loadRecords(event) {
  if (event) event.preventDefault();
  const form = document.querySelector("#filter-form");
  const values = Object.fromEntries(new FormData(form).entries());
  const query = queryString({ ...values, limit: 50000 });
  const requestId = ++state.recordRequestId;
  try {
    const rows = await request(`/api/records?${query}`);
    if (requestId !== state.recordRequestId) return;
    state.records = rows;
    state.recordPage = 0;
    renderRecords(rows);
  } catch (error) {
    showToast(error.message, true);
  }
}

function renderRecords(rows) {
  setText("#record-count", number(rows.length));
  const start = state.recordPage * state.recordPageSize;
  const pageRows = rows.slice(start, start + state.recordPageSize);
  const tbody = document.querySelector("#records-body");
  tbody.innerHTML = pageRows.map((row) => `
    <tr><td>${number(row.member_number)}</td><td>${escapeHtml(row.purchase_date)}</td>
    <td>${escapeHtml(row.item_name)}</td><td><span class="quantity-pill">${number(row.quantity)}</span></td>
    <td>#${number(row.transaction_id)}</td></tr>`).join("");
  document.querySelector("#records-empty").classList.toggle("is-hidden", rows.length > 0);
  document.querySelector("#export-button").disabled = rows.length === 0;
  const pagination = document.querySelector("#records-pagination");
  const pageCount = Math.ceil(rows.length / state.recordPageSize);
  pagination.classList.toggle("is-hidden", pageCount < 2);
  if (rows.length) {
    setText("#pagination-label", `Showing ${number(start + 1)}–${number(Math.min(start + state.recordPageSize, rows.length))} of ${number(rows.length)} records`);
  }
  document.querySelector("#previous-page").disabled = state.recordPage === 0;
  document.querySelector("#next-page").disabled = state.recordPage >= pageCount - 1;
}

function changeRecordPage(direction) {
  const pageCount = Math.ceil(state.records.length / state.recordPageSize);
  state.recordPage = Math.max(0, Math.min(pageCount - 1, state.recordPage + direction));
  renderRecords(state.records);
}

function exportRecords() {
  if (!state.records.length) return;
  const columns = ["transaction_id", "member_number", "purchase_date", "item_id", "item_name", "quantity"];
  const csv = [columns.join(","), ...state.records.map((row) => columns.map((key) => `"${String(row[key] ?? "").replaceAll('"', '""')}"`).join(","))].join("\n");
  downloadCsv(new Blob([csv], { type: "text/csv;charset=utf-8" }), "filtered_basket_records.csv");
}

function downloadCsv(blob, filename) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  link.click();
  URL.revokeObjectURL(link.href);
}

function renderPrivateDataset(data) {
  document.querySelector("#private-data").classList.toggle("is-hidden", !data);
  const items = document.querySelector("#private-top-items");
  const preview = document.querySelector("#private-preview");
  if (!data) {
    items.replaceChildren();
    preview.replaceChildren();
    return;
  }
  setText("#private-occurrences", number(data.item_occurrences));
  setText("#private-baskets", number(data.baskets));
  setText("#private-members", number(data.members));
  setText("#private-cleaning", `Showing ${number(data.preview.length)} of ${number(data.cleaned_rows)} cleaned rows. ${number(data.rejected_rows)} rows rejected and ${number(data.repeated_rows)} repeats combined.`);
  items.innerHTML = data.top_items.map(row => `<li>${escapeHtml(row.item_name)} (${number(row.purchases)})</li>`).join("");
  preview.innerHTML = data.preview.map(row => `<tr><td>${number(row.member_number)}</td><td>${escapeHtml(row.purchase_date)}</td>
    <td>${escapeHtml(row.item_name)}</td><td>${number(row.quantity)}</td></tr>`).join("");
}

async function loadPrivateDataset() {
  const id = ++state.privateRequest;
  try {
    const dataset = await request("/api/private-dataset");
    if (id !== state.privateRequest) return;
    renderPrivateDataset(dataset);
    setText("#private-status", dataset ? "Private dataset loaded." : "You have no private dataset.");
  } catch (error) {
    if (id === state.privateRequest) setText("#private-status", error.message);
  }
}

async function loadRelationships() {
  try {
    const [pairs, items] = await Promise.all([
      request("/api/analytics/common-pairs?limit=12"),
      request("/api/items"),
    ]);
    state.items = items;
    document.querySelector("#pair-list").innerHTML = pairs.length ? pairs.map((row, index) => `
      <div class="pair-row"><span class="pair-rank">${String(index + 1).padStart(2, "0")}</span>
      <div class="pair-items"><span class="item-chip">${escapeHtml(row.item_a)}</span><span class="pair-amp">&amp;</span><span class="item-chip">${escapeHtml(row.item_b)}</span></div>
      <div class="pair-count"><strong>${number(row.baskets_together)}</strong><small>baskets</small></div></div>`).join("") : '<p class="table-empty">No pairings available yet.</p>';
    const select = document.querySelector("#recommend-item");
    const previous = select.value;
    select.innerHTML = items.map((item) => `<option value="${escapeHtml(item)}">${escapeHtml(item)}</option>`).join("");
    if (items.includes(previous)) select.value = previous;
    await loadRecommendations();
  } catch (error) {
    showToast(error.message, true);
  }
}

async function loadRecommendations() {
  const requestId = ++state.recommendationRequest;
  const itemName = document.querySelector("#recommend-item").value;
  const suggestions = document.querySelector("#recommendations");
  suggestions.replaceChildren();
  if (!itemName) return;
  try {
    const rows = await request(`/api/analytics/recommendations?${queryString({ item_name: itemName, limit: 5 })}`);
    if (requestId !== state.recommendationRequest) return;
    suggestions.innerHTML = rows.length ? rows.map((row) => `
      <div class="recommendation-item"><span>${escapeHtml(row.item_name)}</span><span>${number(row.baskets_together)} together</span></div>`).join("") : '<div class="recommendation-item"><span>No pairings found for this item.</span></div>';
  } catch (error) {
    if (requestId === state.recommendationRequest) showToast(error.message, true);
  }
}

async function loadManageRecords() {
  const params = {
    member_number: document.querySelector("#manage-member").value,
    item_name: document.querySelector("#manage-item").value.trim(),
    limit: 100,
  };
  try {
    const rows = await request(`/api/records?${queryString(params)}`);
    document.querySelector("#manage-records").innerHTML = rows.length ? rows.map((row) => `
      <div class="manage-record" data-transaction="${row.transaction_id}" data-item="${row.item_id}">
        <div><strong>${escapeHtml(row.item_name)}</strong><small>Member ${number(row.member_number)} · ${escapeHtml(row.purchase_date)} · basket #${number(row.transaction_id)}</small></div>
        <div class="manage-controls"><input aria-label="Quantity" type="number" min="1" value="${row.quantity}"><button class="mini-action" data-action="update">Save</button><button class="mini-action delete" data-action="delete">×</button></div>
      </div>`).join("") : '<div class="table-empty">No basket lines match. Try another member or item.</div>';
  } catch (error) {
    showToast(error.message, true);
  }
}

async function refreshDashboard(showMessage = false) {
  const button = document.querySelector("#refresh-button");
  button.disabled = true;
  button.classList.add("is-loading");
  try {
    await loadOverview();
    const visible = document.querySelector(".page-view:not(.is-hidden)")?.dataset.page;
    if (visible === "explore") await loadRecords();
    if (visible === "relationships") await loadRelationships();
    if (visible === "manage") await loadManageRecords();
    if (showMessage) showToast("Dashboard data refreshed.");
  } catch (error) {
    showToast(error.message, true);
  } finally {
    button.disabled = false;
    button.classList.remove("is-loading");
  }
}

async function importDataset() {
  const button = document.querySelector("#refresh-button");
  button.disabled = true;
  try {
    const result = await request("/api/import", { method: "POST" });
    await refreshDashboard();
    showToast(`Loaded ${number(result.imported_rows)} item records. ${number(result.rejected_rows)} invalid rows skipped.`);
  } catch (error) {
    showToast(error.message, true);
  } finally {
    button.disabled = false;
  }
}

async function submitPurchase(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const submit = form.querySelector('button[type="submit"]');
  const values = Object.fromEntries(new FormData(form).entries());
  values.member_number = Number(values.member_number);
  values.quantity = Number(values.quantity);
  submit.disabled = true;
  try {
    await request("/api/purchases", { method: "POST", body: JSON.stringify(values) });
    form.reset();
    showToast("Basket item added.");
    await refreshDashboard();
  } catch (error) {
    showToast(error.message, true);
  } finally {
    submit.disabled = false;
  }
}

async function runQuery() {
  const name = document.querySelector("#query-select").value;
  try {
    const result = await request(`/api/queries/${encodeURIComponent(name)}`);
    document.querySelector("#query-output").textContent = `${result.sql}\n\n${JSON.stringify(result.rows, null, 2)}`;
  } catch (error) {
    showToast(error.message, true);
  }
}

document.querySelectorAll(".auth-tab").forEach((tab) => tab.addEventListener("click", () => switchAuth(tab.dataset.auth)));
document.querySelector("#login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = Object.fromEntries(new FormData(event.currentTarget).entries());
  try {
    const token = await request("/auth/login", {
      method: "POST",
      body: new URLSearchParams({ username: values.identifier, password: values.password }),
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
    });
    state.token = token.access_token;
    localStorage.setItem("basketly_token", state.token);
    state.user = await request("/auth/me");
    showApp();
    await refreshDashboard();
  } catch (error) {
    setAuthMessage(error.message);
  }
});
document.querySelector("#register-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = Object.fromEntries(new FormData(event.currentTarget).entries());
  try {
    await request("/auth/register", { method: "POST", body: JSON.stringify(values) });
    const token = await request("/auth/login", {
      method: "POST",
      body: new URLSearchParams({ username: values.username, password: values.password }),
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
    });
    state.token = token.access_token;
    localStorage.setItem("basketly_token", state.token);
    state.user = await request("/auth/me");
    showApp();
    await refreshDashboard();
  } catch (error) {
    setAuthMessage(error.message);
  }
});
document.querySelectorAll(".nav-link[data-view]").forEach((link) => link.addEventListener("click", () => setView(link.dataset.view)));
document.querySelectorAll("[data-view-link]").forEach((link) => link.addEventListener("click", (event) => {
  event.preventDefault();
  setView(link.dataset.viewLink);
}));
document.querySelector("#signout-button").addEventListener("click", () => endSession());
document.querySelector("#item-order").addEventListener("change", loadItemRanking);
document.querySelector("#password-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const { current_password, new_password, confirm_password } = Object.fromEntries(new FormData(form));
  setText("#password-message", "");
  if (new_password !== confirm_password) {
    setText("#password-message", "The new passwords do not match.");
    return;
  }
  const submit = form.querySelector('button[type="submit"]');
  submit.disabled = true;
  try {
    await request("/auth/me/password", { method: "PUT", body: JSON.stringify({ current_password, new_password }) });
    endSession("Password changed. Sign in with your new password.");
  } catch (error) {
    setText("#password-message", error.message);
  } finally {
    submit.disabled = false;
  }
});
document.querySelector("#account-search").addEventListener("submit", event => {
  event.preventDefault();
  state.accountSearch = document.querySelector("#account-search-input").value.trim();
  state.accountOffset = 0;
  loadAccounts();
});
document.querySelector("#account-prev").addEventListener("click", () => {
  state.accountOffset = Math.max(0, state.accountOffset - 25);
  loadAccounts();
});
document.querySelector("#account-next").addEventListener("click", () => {
  state.accountOffset += 25;
  loadAccounts();
});
document.querySelector("#audit-filters").addEventListener("submit", event => {
  event.preventDefault();
  loadAudit();
});
document.querySelector("#clear-audit-filters").addEventListener("click", () => {
  document.querySelector("#audit-filters").reset();
  loadAudit();
});
const accountDialog = document.querySelector("#account-action-dialog");
const accountForm = document.querySelector("#account-action-form");
document.querySelector("#account-results").addEventListener("click", event => {
  const button = event.target.closest("button[data-account-action]");
  if (!button) return;
  accountForm.reset();
  accountForm.dataset.accountId = button.dataset.accountId;
  accountForm.dataset.action = button.dataset.accountAction;
  setText("#account-action-title", `${button.textContent} for account ${button.dataset.accountId}`);
  setText("#account-action-message", "");
  accountDialog.showModal();
});
document.querySelector("#account-action-cancel").addEventListener("click", () => accountDialog.close());
accountForm.addEventListener("submit", async event => {
  event.preventDefault();
  const submit = accountForm.querySelector('button[type="submit"]');
  submit.disabled = true;
  try {
    const reason = new FormData(accountForm).get("reason");
    await request(`/auth/admin/users/${accountForm.dataset.accountId}/actions`, {
      method: "POST", body: JSON.stringify({ action: accountForm.dataset.action, reason }),
    });
    accountDialog.close();
    showToast("Account action recorded.");
    await Promise.all([loadAccounts(), loadAudit()]);
  } catch (error) {
    setText("#account-action-message", error.message);
  } finally {
    submit.disabled = false;
  }
});
document.querySelector("#refresh-button").addEventListener("click", importDataset);
document.querySelectorAll("[data-import]").forEach((button) => button.addEventListener("click", importDataset));
document.querySelector("#filter-form").addEventListener("submit", loadRecords);
document.querySelector("#clear-filters").addEventListener("click", () => {
  document.querySelector("#filter-form").reset();
  loadRecords();
});
document.querySelector("#export-button").addEventListener("click", exportRecords);
document.querySelector("#previous-page").addEventListener("click", () => changeRecordPage(-1));
document.querySelector("#next-page").addEventListener("click", () => changeRecordPage(1));
document.querySelector("#recommend-item").addEventListener("change", loadRecommendations);
document.querySelector("#manage-search").addEventListener("click", loadManageRecords);
document.querySelector("#manage-item").addEventListener("keydown", (event) => {
  if (event.key === "Enter") loadManageRecords();
});
document.querySelector("#manage-records").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  const row = button.closest(".manage-record");
  const transactionId = row.dataset.transaction;
  const itemId = row.dataset.item;
  try {
    if (button.dataset.action === "update") {
      const quantity = Number(row.querySelector("input").value);
      await request(`/api/purchases/${transactionId}/${itemId}`, { method: "PATCH", body: JSON.stringify({ quantity }) });
      showToast("Quantity updated.");
    } else {
      if (!confirm("Delete this basket item?")) return;
      await request(`/api/purchases/${transactionId}/${itemId}`, { method: "DELETE" });
      showToast("Basket item removed.");
    }
    await refreshDashboard();
  } catch (error) {
    showToast(error.message, true);
  }
});
document.querySelector("#add-form").addEventListener("submit", submitPurchase);
document.querySelector("#query-button").addEventListener("click", runQuery);

document.querySelector("#private-upload").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const file = document.querySelector("#private-file").files[0];
  if (!file) return;
  const submit = form.querySelector('button[type="submit"]');
  submit.disabled = true;
  const id = ++state.privateRequest;
  try {
    const dataset = await request("/api/private-dataset", {
      method: "PUT", headers: { "Content-Type": "text/csv" }, body: file,
    });
    if (id !== state.privateRequest) return;
    form.reset();
    renderPrivateDataset(dataset);
    setText("#private-status", "Private dataset loaded.");
  } catch (error) {
    if (id === state.privateRequest) setText("#private-status", error.message);
  } finally {
    submit.disabled = false;
  }
});

document.querySelector("#private-export").addEventListener("click", async () => {
  try {
    downloadCsv(await request("/api/private-dataset/export"), "private_basket_dataset.csv");
  } catch (error) {
    showToast(error.message, true);
  }
});

document.querySelector("#private-delete").addEventListener("click", async () => {
  if (!confirm("Remove your private dataset?")) return;
  const id = ++state.privateRequest;
  try {
    await request("/api/private-dataset", { method: "DELETE" });
    if (id !== state.privateRequest) return;
    renderPrivateDataset(null);
    setText("#private-status", "Your private dataset was removed.");
  } catch (error) {
    if (id === state.privateRequest) setText("#private-status", error.message);
  }
});

async function loadRegistrationOptions() {
  try {
    const options = await request("/auth/options");
    if (!options.allow_registration) {
      document.querySelector('[data-auth="register"]').classList.add("is-hidden");
      if (document.querySelector('[data-auth="register"]').classList.contains("is-active")) switchAuth("login");
    }
  } catch (error) {
    console.warn("Could not load registration settings.", error.message);
  }
}

async function start() {
  if (!state.token) {
    showAuth();
    return;
  }
  try {
    state.user = await request("/auth/me");
    showApp();
    await refreshDashboard();
  } catch {
    endSession("Your session could not be restored. Sign in again to continue.");
  }
}

document.querySelectorAll(".auth-form button[type=submit]").forEach(button => { button.disabled = false; });
loadRegistrationOptions();
start();
