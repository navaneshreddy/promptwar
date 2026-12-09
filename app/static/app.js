"use strict";

const LIFECYCLE_STAGES = ["open", "matched", "verifying", "verified", "recovered"];

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function setBanner(message, type = "info") {
  const banner = document.getElementById("status-banner");
  banner.textContent = message;
  banner.className = `status-banner ${type}`;
}

function formatDateTimeLocal(date) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function statusPillClass(status) {
  switch (status) {
    case "verified":
    case "recovered":
      return "pill pill-success";
    case "verifying":
      return "pill pill-warn";
    case "matched":
      return "pill pill-info";
    default:
      return "pill pill-neutral";
  }
}

async function apiJson(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Request failed (${res.status})`);
  }
  return data;
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    if (!file) {
      resolve(null);
      return;
    }
    if (file.size > 2 * 1024 * 1024) {
      reject(new Error("Image must be 2 MB or smaller."));
      return;
    }
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error("Could not read selected image file."));
    reader.readAsDataURL(file);
  });
}

function setupTabs() {
  const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
  const panels = Array.from(document.querySelectorAll('[role="tabpanel"]'));

  function activateTab(tab) {
    tabs.forEach((t) => {
      const active = t === tab;
      t.setAttribute("aria-selected", String(active));
      t.classList.toggle("active", active);
      t.tabIndex = active ? 0 : -1;
    });
    panels.forEach((p) => {
      p.classList.toggle("hidden", p.id !== tab.getAttribute("aria-controls"));
    });
  }

  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => activateTab(tab));
    tab.addEventListener("keydown", (e) => {
      if (e.key === "ArrowRight") {
        e.preventDefault();
        const next = tabs[(index + 1) % tabs.length];
        next.focus();
        activateTab(next);
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        const prev = tabs[(index - 1 + tabs.length) % tabs.length];
        prev.focus();
        activateTab(prev);
      }
    });
  });
}

function renderLifecycle(currentStatus) {
  const track = el("ol", "lifecycle-track");
  track.setAttribute("aria-label", `Recovery status: ${currentStatus}`);
  const currentIdx = LIFECYCLE_STAGES.indexOf(currentStatus);

  LIFECYCLE_STAGES.forEach((stage, idx) => {
    let cls = "lifecycle-step";
    if (idx < currentIdx || (currentStatus === "recovered" && idx === currentIdx)) {
      cls += " done";
    } else if (idx === currentIdx) {
      cls += " current";
    }
    track.appendChild(el("li", cls, stage));
  });
  return track;
}

function renderMatches(matches) {
  const container = document.getElementById("matches-list");
  container.replaceChildren();

  if (!matches.length) {
    container.appendChild(
      el("p", "empty-state", 'No matches yet. Report a lost & found pair or click "Load Demo Data".')
    );
    return;
  }

  matches.forEach((match) => {
    const card = el("article", "match-card");

    const head = el("div", "match-header");
    const titleWrap = el("div");
    titleWrap.appendChild(el("h3", null, `${match.lost_item_title} ↔ ${match.found_item_title}`));
    const distPart = match.distance_km !== null && match.distance_km !== undefined ? ` • ${match.distance_km} km apart` : "";
    titleWrap.appendChild(
      el("p", "hint-text", `${match.lost_location_text} ↔ ${match.found_location_text}${distPart}`)
    );

    const badges = el("div", "badge-row");
    badges.appendChild(el("span", "pill pill-info", `Score ${match.score}/100 (${match.score_source})`));
    badges.appendChild(el("span", statusPillClass(match.status), match.status.toUpperCase()));

    head.appendChild(titleWrap);
    head.appendChild(badges);
    card.appendChild(head);
    card.appendChild(renderLifecycle(match.status));

    if (match.reasons && match.reasons.length) {
      const ul = el("ul", "detail-list");
      match.reasons.forEach((r) => ul.appendChild(el("li", null, r)));
      card.appendChild(ul);
    }

    if (match.matching_attributes && match.matching_attributes.length) {
      card.appendChild(el("p", "hint-text", `Matching attributes: ${match.matching_attributes.join(", ")}`));
    }
    if (match.mismatches && match.mismatches.length) {
      card.appendChild(el("p", "hint-text", `Differences noted: ${match.mismatches.join("; ")}`));
    }

    if (match.status === "matched") {
      const verifyBtn = el("button", "btn btn-primary btn-sm", "Start Verification (Verifier Agent)");
      verifyBtn.type = "button";
      verifyBtn.addEventListener("click", async () => {
        verifyBtn.disabled = true;
        try {
          await apiJson(`/api/matches/${encodeURIComponent(match.id)}/verify`, { method: "POST" });
          setBanner("Verifier agent generated 3 private-clue ownership questions.", "info");
          await refreshAll();
        } catch (err) {
          setBanner(err.message, "error");
          verifyBtn.disabled = false;
        }
      });
      card.appendChild(verifyBtn);
    }

    if (match.questions && match.questions.length && match.status === "verifying") {
      const box = el("form", "verify-box");
      box.appendChild(el("strong", null, "Ownership Verification (Answer without hints)"));

      const nameField = el("div", "form-field");
      const nameId = `claimant-${match.id}`;
      const nameLabel = el("label", null, "Claimant Name");
      nameLabel.setAttribute("for", nameId);
      const nameInput = el("input");
      nameInput.id = nameId;
      nameInput.type = "text";
      nameInput.required = true;
      nameInput.value = "Maya Nair";
      nameField.appendChild(nameLabel);
      nameField.appendChild(nameInput);
      box.appendChild(nameField);

      const answerInputs = [];
      match.questions.forEach((q, idx) => {
        const qField = el("div", "form-field");
        const inputId = `ans-${match.id}-${idx}`;
        const label = el("label", null, `Q${idx + 1}. ${q.prompt}`);
        label.setAttribute("for", inputId);
        const input = el("input");
        input.id = inputId;
        input.type = "text";
        input.required = true;
        input.placeholder = "Enter specific owner-only details...";
        qField.appendChild(label);
        qField.appendChild(input);
        box.appendChild(qField);
        answerInputs.push(input);
      });

      const submitBtn = el("button", "btn btn-secondary btn-sm", "Submit Answers (Judge Agent)");
      submitBtn.type = "submit";
      box.appendChild(submitBtn);

      box.addEventListener("submit", async (e) => {
        e.preventDefault();
        const answers = answerInputs.map((inp) => inp.value.trim());
        if (answers.some((a) => !a)) {
          setBanner("Please answer all 3 verification questions.", "error");
          return;
        }
        submitBtn.disabled = true;
        try {
          const updated = await apiJson(`/api/matches/${encodeURIComponent(match.id)}/judge`, {
            method: "POST",
            body: JSON.stringify({
              claimant_name: nameInput.value.trim() || "Claimant",
              answers,
            }),
          });
          const decision = updated.judge_evaluation?.decision || "evaluated";
          setBanner(`Judge verdict: ${decision.toUpperCase()}`, decision === "verified" ? "success" : "info");
          await refreshAll();
        } catch (err) {
          setBanner(err.message, "error");
          submitBtn.disabled = false;
        }
      });

      card.appendChild(box);
    }

    if (match.judge_evaluation) {
      const ev = match.judge_evaluation;
      const verdictPillClass =
        ev.decision === "verified"
          ? "pill pill-success"
          : ev.decision === "needs_more_info"
          ? "pill pill-warn"
          : "pill pill-danger";
      const verdictWrap = el("div", "badge-row");
      verdictWrap.appendChild(
        el("span", verdictPillClass, `Judge: ${ev.decision.toUpperCase()} (${ev.confidence}/100)`)
      );
      verdictWrap.appendChild(el("span", "hint-text", ev.rationale));
      card.appendChild(verdictWrap);
    }

    if (match.pickup_instructions) {
      card.appendChild(el("div", "pickup-box", `Pickup Coordination: ${match.pickup_instructions}`));
    }

    if (match.status === "verified") {
      const recoverBtn = el("button", "btn btn-primary btn-sm", "Mark as Recovered");
      recoverBtn.type = "button";
      recoverBtn.addEventListener("click", async () => {
        recoverBtn.disabled = true;
        try {
          await apiJson(`/api/matches/${encodeURIComponent(match.id)}/recover`, { method: "POST" });
          setBanner("Item marked as RECOVERED. Case closed!", "success");
          await refreshAll();
        } catch (err) {
          setBanner(err.message, "error");
          recoverBtn.disabled = false;
        }
      });
      card.appendChild(recoverBtn);
    }

    container.appendChild(card);
  });
}

function renderNotifications(notifications) {
  const container = document.getElementById("notifications-list");
  container.replaceChildren();
  if (!notifications.length) {
    container.appendChild(el("p", "empty-state", "No notifications yet. Verified matches notify both parties."));
    return;
  }

  notifications.forEach((n) => {
    const card = el("article", "notif-card");
    const head = el("div", "match-header");
    head.appendChild(el("strong", null, n.title));
    head.appendChild(el("span", "pill pill-info", n.recipient_role.toUpperCase()));
    card.appendChild(head);
    card.appendChild(el("p", "hint-text", `${n.recipient_name} (${n.recipient_contact}): ${n.message}`));

    const details = el("details");
    details.appendChild(el("summary", null, "View simulated email dispatch"));
    details.appendChild(el("pre", "email-preview", n.email_preview));
    card.appendChild(details);
    container.appendChild(card);
  });
}

function renderTimeline(events) {
  const list = document.getElementById("timeline-list");
  list.replaceChildren();
  if (!events.length) {
    list.appendChild(el("li", "empty-state", "Waiting for agent activity..."));
    return;
  }

  events.forEach((ev) => {
    const li = el("li", "timeline-item");
    li.appendChild(el("div", "timeline-meta", `${ev.agent} • ${ev.action}`));
    li.appendChild(el("div", null, ev.summary));
    list.appendChild(li);
  });
}

function renderItems(items) {
  const container = document.getElementById("items-list");
  container.replaceChildren();
  if (!items.length) {
    container.appendChild(el("p", "empty-state", "No items reported yet."));
    return;
  }

  items.forEach((item) => {
    const card = el("article", "item-card");
    if (item.image_data_url) {
      const img = el("img", "item-thumb");
      img.src = item.image_data_url;
      img.alt = `Photo of ${item.title}`;
      card.appendChild(img);
    }
    const badges = el("div", "badge-row");
    badges.appendChild(
      el("span", item.item_type === "lost" ? "pill pill-warn" : "pill pill-info", item.item_type.toUpperCase())
    );
    badges.appendChild(el("span", statusPillClass(item.status), item.status.toUpperCase()));
    card.appendChild(badges);

    card.appendChild(el("h3", null, item.title));
    card.appendChild(el("p", "hint-text", item.description));
    card.appendChild(el("p", "hint-text", `${item.location_text} • ${item.category.replace("_", " ")}`));
    container.appendChild(card);
  });
}

async function refreshAll() {
  const [health, items, matches, notifications, timeline] = await Promise.all([
    apiJson("/healthz"),
    apiJson("/api/items"),
    apiJson("/api/matches"),
    apiJson("/api/notifications"),
    apiJson("/api/timeline"),
  ]);

  const modePill = document.getElementById("system-mode-pill");
  modePill.textContent = `AI: ${health.gemini_mode} • Store: ${health.storage}`;

  document.getElementById("stat-items").textContent = String(items.length);
  document.getElementById("stat-matches").textContent = String(matches.length);
  document.getElementById("stat-notifications").textContent = String(notifications.length);
  document.getElementById("stat-recovered").textContent = String(
    matches.filter((m) => m.status === "recovered").length
  );

  renderMatches(matches);
  renderNotifications(notifications);
  renderTimeline(timeline);
  renderItems(items);
}

async function submitReportForm(formId, itemType) {
  const form = document.getElementById(formId);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = form.querySelector('button[type="submit"]');
    btn.disabled = true;

    try {
      const fd = new FormData(form);
      const photoFile = form.querySelector('input[type="file"]').files[0];
      const image_base64 = await fileToBase64(photoFile);

      const latRaw = String(fd.get("latitude") || "").trim();
      const lngRaw = String(fd.get("longitude") || "").trim();
      const occurredRaw = String(fd.get("occurred_at") || "").trim();

      const payload = {
        item_type: itemType,
        title: String(fd.get("title") || ""),
        category: String(fd.get("category") || "other"),
        description: String(fd.get("description") || ""),
        private_details: fd.get("private_details") ? String(fd.get("private_details")) : null,
        occurred_at: occurredRaw ? new Date(occurredRaw).toISOString() : new Date().toISOString(),
        location_text: String(fd.get("location_text") || ""),
        latitude: latRaw ? Number(latRaw) : null,
        longitude: lngRaw ? Number(lngRaw) : null,
        reporter_name: String(fd.get("reporter_name") || "Anonymous"),
        reporter_contact: String(fd.get("reporter_contact") || "user@example.com"),
        image_base64,
      };

      const res = await apiJson("/api/items", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      form.reset();
      const dtInput = form.querySelector('input[type="datetime-local"]');
      if (dtInput) dtInput.value = formatDateTimeLocal(new Date());

      setBanner(
        `Reported ${itemType} item "${res.item.title}". Matcher found ${res.matches_created} candidate match(es).`,
        "success"
      );
      document.getElementById("tab-dashboard").click();
      await refreshAll();
    } catch (err) {
      setBanner(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  });
}

document.addEventListener("DOMContentLoaded", () => {
  setupTabs();

  const nowStr = formatDateTimeLocal(new Date());
  document.getElementById("lost-occurred").value = nowStr;
  document.getElementById("found-occurred").value = nowStr;

  submitReportForm("lost-form", "lost");
  submitReportForm("found-form", "found");

  document.getElementById("refresh-btn").addEventListener("click", () => {
    refreshAll().catch((err) => setBanner(err.message, "error"));
  });

  document.getElementById("seed-demo-btn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const data = await apiJson("/api/demo/seed", { method: "POST" });
      setBanner(
        `Demo loaded: ${data.seeded_items} items & ${data.matches_created} matches ready for verification.`,
        "success"
      );
      document.getElementById("tab-dashboard").click();
      await refreshAll();
    } catch (err) {
      setBanner(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  });

  refreshAll().catch((err) => setBanner(err.message, "error"));
});
