const taskState = {
  listsRequest: 0, detailRequest: 0, threadRequest: 0,
  listId: null, offset: 0, detail: null, taskId: null, commentOffset: 0,
};
const taskPageSize = 20;
const taskApi = "/api/task-lists";
const taskSelect = document.querySelector("#task-list-select");
const taskScope = document.querySelector("#task-scope");
const taskThread = document.querySelector("#task-thread");
const taskCommentForm = document.querySelector("#task-comment-form");
const taskWorkspace = document.querySelector('[data-page="tasks"]');
const taskRoles = { owner: "Owner", editor: "Editor", viewer: "Viewer", reviewer: "Admin reviewer" };

function resetTaskWorkspace() {
  taskState.listsRequest += 1;
  taskState.detailRequest += 1;
  taskState.threadRequest += 1;
  Object.assign(taskState, { listId: null, offset: 0, detail: null, taskId: null, commentOffset: 0 });
  taskThread.close();
  taskSelect.replaceChildren();
  document.querySelector("#task-members").replaceChildren();
  document.querySelector("#task-items").replaceChildren();
  document.querySelector("#task-comments").replaceChildren();
  taskWorkspace.querySelectorAll("form").forEach(form => form.reset());
  taskScope.value = "all";
  setText("#task-workspace-status", "");
  setText("#task-thread-status", "");
  renderTaskDetail(null);
}

async function loadTaskLists(preferred = taskState.listId) {
  const current = ++taskState.listsRequest;
  try {
    const lists = await request(taskApi);
    if (current !== taskState.listsRequest) return;
    taskSelect.replaceChildren(new Option("Select a list", ""));
    lists.forEach(list => taskSelect.add(new Option(`${list.name} · ${taskRoles[list.role]}`, list.id)));
    taskSelect.value = lists.some(list => list.id === preferred) ? String(preferred) : "";
    if (!lists.length) setText("#task-workspace-status", "Create a list or ask a list owner to invite you.");
    selectTaskList();
  } catch (error) {
    if (current === taskState.listsRequest) setText("#task-workspace-status", error.message);
  }
}

function selectTaskList() {
  taskState.listId = Number(taskSelect.value) || null;
  taskState.offset = 0;
  taskScope.value = "all";
  taskThread.close();
  if (taskState.listId) setText("#task-workspace-status", "");
  loadTaskDetail(true);
}

async function loadTaskDetail(clear = false) {
  const current = ++taskState.detailRequest;
  const { listId, offset } = taskState;
  if (clear) renderTaskDetail(null);
  if (!listId) return;
  try {
    const detail = await request(`${taskApi}/${listId}?scope=${taskScope.value}&offset=${offset}&limit=${taskPageSize}`);
    if (current !== taskState.detailRequest) return;
    if (!detail.tasks.length && offset) {
      taskState.offset = Math.max(0, offset - taskPageSize);
      return loadTaskDetail();
    }
    renderTaskDetail(detail);
  } catch (error) {
    if (current !== taskState.detailRequest) return;
    renderTaskDetail(null);
    setText("#task-workspace-status", error.message);
  }
}

function assigneeOptions(members, selected = null) {
  return '<option value="">Unassigned</option>' + members.filter(member => member.active || member.id === selected)
    .map(member => `<option value="${member.id}" ${member.id === selected ? "selected" : ""}>${escapeHtml(member.username)}${member.active ? "" : " (inactive)"}</option>`).join("");
}

function renderTaskDetail(detail) {
  taskState.detail = detail;
  document.querySelector("#task-list-detail").classList.toggle("is-hidden", !detail);
  document.querySelector("#task-members-panel").classList.toggle("is-hidden", !detail);
  if (!detail) {
    document.querySelector("#task-members").replaceChildren();
    document.querySelector("#task-items").replaceChildren();
    document.querySelector("#task-create").elements.assignee_id.replaceChildren();
    setText("#task-list-title", "");
    return;
  }
  const owner = detail.role === "owner";
  const canEdit = owner || detail.role === "editor";
  const roleHelp = { owner: "Manage members and tasks.", editor: "Manage tasks and post comments.",
    viewer: "View tasks and comments.", reviewer: "Review tasks and add feedback." };
  setText("#task-list-title", detail.name);
  setText("#task-list-role", `${taskRoles[detail.role]} · ${roleHelp[detail.role]}`);
  document.querySelector("#task-invite").classList.toggle("is-hidden", !owner);
  const create = document.querySelector("#task-create");
  create.classList.toggle("is-hidden", !canEdit);
  create.elements.assignee_id.innerHTML = assigneeOptions(detail.members);
  document.querySelector("#task-members").innerHTML = detail.members.map(member => `
    <li><span>${escapeHtml(member.username)} · ${taskRoles[member.role]}${member.active ? "" : " (inactive)"}</span>
    ${owner && member.role !== "owner" ? `<button class="button button-outline button-small" type="button" data-remove-member="${member.id}">Remove</button>` : ""}</li>`).join("");
  document.querySelector("#task-items").innerHTML = detail.tasks.map(task => `
    <article class="task-item">
      <h3>${escapeHtml(task.title)}</h3>
      <p>${task.completed ? "Completed" : "Open"} · Created by ${escapeHtml(task.creator)} · ${task.assignee ? `Assigned to ${escapeHtml(task.assignee)}` : "Unassigned"}</p>
      <div class="task-item-actions">
        <button class="button button-outline button-small" type="button" data-task-thread="${task.id}">Comments</button>
        ${canEdit ? `<button class="button button-outline button-small" type="button" data-delete-task="${task.id}">Delete task</button>` : ""}
      </div>
      ${canEdit ? `<details><summary>Edit task</summary>
        <form class="task-edit" data-edit-task="${task.id}">
          <label>Title<input class="task-title-input" name="title" maxlength="160" required value="${escapeHtml(task.title)}"></label>
          <label>Assignee<select name="assignee_id">${assigneeOptions(detail.members, task.assignee_id)}</select></label>
          <label class="task-completed"><input name="completed" type="checkbox" ${task.completed ? "checked" : ""}> Completed</label>
          <button class="button button-dark button-small" type="submit">Save task</button>
        </form></details>` : ""}
    </article>`).join("") || '<p class="table-empty">No tasks match this view.</p>';
  setText("#task-page", `Page ${taskState.offset / taskPageSize + 1}`);
  document.querySelector("#task-prev").disabled = taskState.offset === 0;
  document.querySelector("#task-next").disabled = !detail.has_more;
}

async function taskAction(control, operation, status = "#task-workspace-status") {
  const token = state.token;
  const listId = taskState.listId;
  const stillHere = () => token === state.token && listId === taskState.listId;
  control.disabled = true;
  setText(status, "");
  try {
    const result = await operation();
    return stillHere() ? { result } : null;
  } catch (error) {
    if (stillHere()) setText(status, error.message);
    return null;
  } finally {
    control.disabled = false;
  }
}

function taskBody(form) {
  return { title: form.elements.title.value, assignee_id: Number(form.elements.assignee_id.value) || null,
    completed: form.elements.completed?.checked || false };
}

async function loadTaskComments(append = false) {
  const current = ++taskState.threadRequest;
  const { listId, taskId, commentOffset } = taskState;
  try {
    const page = await request(`${taskApi}/${listId}/tasks/${taskId}/comments?offset=${commentOffset}&limit=${taskPageSize}`);
    if (current !== taskState.threadRequest || !taskThread.open) return;
    const markup = page.comments.map(comment => {
      const body = escapeHtml(comment.body).replace(/(^|[^\w@-])(@[\w-]{3,64})(?![\w-])/g,
        '$1<strong class="task-mention">$2</strong>');
      return `<li><strong>${escapeHtml(comment.author)}</strong> · <time>${new Date(comment.created_at).toLocaleString()}</time><p>${body}</p></li>`;
    }).join("");
    const comments = document.querySelector("#task-comments");
    if (append) comments.insertAdjacentHTML("beforeend", markup);
    else comments.innerHTML = markup || "<li>No comments yet.</li>";
    document.querySelector("#task-older").classList.toggle("is-hidden", !page.has_more);
    taskState.commentOffset = commentOffset + page.comments.length;
  } catch (error) {
    if (current === taskState.threadRequest && taskThread.open) setText("#task-thread-status", error.message);
  }
}

taskSelect.addEventListener("change", selectTaskList);
taskScope.addEventListener("change", () => { taskState.offset = 0; loadTaskDetail(); });
for (const [button, step] of [["#task-prev", -taskPageSize], ["#task-next", taskPageSize]]) {
  document.querySelector(button).addEventListener("click", () => { taskState.offset += step; loadTaskDetail(); });
}

taskWorkspace.addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.target;
  const button = form.querySelector('button[type="submit"]');
  const listUrl = `${taskApi}/${taskState.listId}`;
  if (form.id === "task-list-create") {
    const response = await taskAction(button, () => request(taskApi, {
      method: "POST", body: JSON.stringify({ name: form.elements.name.value }),
    }));
    if (response) {
      form.reset();
      await loadTaskLists(response.result.id);
    }
  } else if (form.id === "task-invite") {
    if (await taskAction(button, () => request(`${listUrl}/members`, {
      method: "PUT", body: JSON.stringify(Object.fromEntries(new FormData(form))),
    }))) {
      form.reset();
      await loadTaskDetail();
    }
  } else if (form.id === "task-create" || form.dataset.editTask) {
    const taskId = form.dataset.editTask;
    const taskUrl = taskId ? `${listUrl}/tasks/${taskId}` : `${listUrl}/tasks`;
    if (await taskAction(button, () => request(taskUrl, {
      method: taskId ? "PUT" : "POST", body: JSON.stringify(taskBody(form)),
    }))) {
      form.reset();
      await loadTaskDetail();
    }
  } else if (form === taskCommentForm) {
    const taskId = taskState.taskId;
    const response = await taskAction(button, () => request(`${listUrl}/tasks/${taskId}/comments`, {
      method: "POST", body: JSON.stringify({ body: form.elements.body.value }),
    }), "#task-thread-status");
    if (response && taskThread.open && taskId === taskState.taskId) {
      form.reset();
      taskState.commentOffset = 0;
      await loadTaskComments();
    }
  }
});

taskWorkspace.addEventListener("click", async event => {
  const control = event.target.closest("button");
  if (!control) return;
  const { removeMember, deleteTask, taskThread: threadId } = control.dataset;
  const listUrl = `${taskApi}/${taskState.listId}`;
  if (removeMember || deleteTask) {
    if (deleteTask && !window.confirm("Delete this task and its comments?")) return;
    const path = removeMember ? `${listUrl}/members/${removeMember}` : `${listUrl}/tasks/${deleteTask}`;
    if (await taskAction(control, () => request(path, { method: "DELETE" }))) await loadTaskDetail();
  }
  if (threadId) {
    const task = taskState.detail.tasks.find(item => item.id === Number(threadId));
    taskState.taskId = task.id;
    taskState.commentOffset = 0;
    setText("#task-thread-title", task.title);
    setText("#task-thread-status", "");
    taskCommentForm.reset();
    taskCommentForm.classList.toggle("is-hidden", taskState.detail.role === "viewer");
    document.querySelector("#task-comments").replaceChildren();
    document.querySelector("#task-older").classList.add("is-hidden");
    taskThread.showModal();
    await loadTaskComments();
  }
});

document.querySelector("#task-thread-close").addEventListener("click", () => taskThread.close());
document.querySelector("#task-older").addEventListener("click", async event => {
  const button = event.currentTarget;
  button.disabled = true;
  await loadTaskComments(true);
  button.disabled = false;
});
