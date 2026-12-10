// Vanilla JS for Lost & Found Detective
const lostList = document.getElementById('lost-list');
const foundList = document.getElementById('found-list');
const traceList = document.getElementById('trace-list');
const matchesList = document.getElementById('matches-list');
const toast = document.getElementById('toast');
const tabs = document.querySelectorAll('nav button[role="tab"]');
const tabPanels = document.querySelectorAll('.view-column > section[role="tabpanel"]');
const reportForm = document.getElementById('report-form');
const modal = document.getElementById('verification-modal');
const verifyForm = document.getElementById('verify-form');
const verifyQuestions = document.getElementById('verify-questions');
const verifyCancel = document.getElementById('verify-cancel');
const reportType = document.getElementById('type');
const privateFields = document.getElementById('found-private-fields');
const hiddenDetailInput = document.getElementById('hidden-detail');
const recoveryControls = document.getElementById('recovery-controls');
const recoveryCodeInput = document.getElementById('recovery-code');
const completeRecoveryButton = document.getElementById('complete-recovery');
const recoveryNotice = document.getElementById('recovery-notice');
const activityDetails = document.getElementById('activity-details');
const statLost = document.getElementById('stat-lost');
const statFound = document.getElementById('stat-found');
const statMatches = document.getElementById('stat-matches');
const statRecovered = document.getElementById('stat-recovered');
const aiMode = document.getElementById('ai-mode');
const imageInput = document.getElementById('image');
const imagePreview = document.getElementById('image-preview');
const imagePreviewImage = document.getElementById('image-preview-image');
const clearImageButton = document.getElementById('clear-image');
let previousFocus = null;
let imagePreviewUrl = null;
let dashboardRequestInFlight = false;

modal.hidden = true;
activityDetails.open = window.matchMedia('(min-width: 721px)').matches;
window.matchMedia('(min-width: 721px)').addEventListener('change', event => {
  activityDetails.open = event.matches;
});

function showToast(msg) {
  toast.textContent = msg;
  toast.hidden = false;
  setTimeout(() => { toast.hidden = true; }, 3500);
}

function switchTab(idx) {
  tabs.forEach((tab, i) => {
    tab.setAttribute('aria-selected', i === idx ? 'true' : 'false');
    tabPanels[i].hidden = i !== idx;
  });
  tabs[idx].focus();
}

function updatePrivateFields() {
  const isFound = reportType.value === 'found';
  privateFields.hidden = !isFound;
  hiddenDetailInput.required = isFound;
}

tabs.forEach((tab, i) => {
  tab.addEventListener('click', () => switchTab(i));
  tab.addEventListener('keydown', e => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      switchTab(i);
      return;
    }
    if (e.key === 'ArrowRight') switchTab((i+1)%tabs.length);
    if (e.key === 'ArrowLeft') switchTab((i-1+tabs.length)%tabs.length);
  });
});

function renderItems(items, type) {
  const grid = type === 'lost' ? lostList : foundList;
  grid.innerHTML = '';
  items.filter(item => item.type === type).forEach(item => {
    const card = document.createElement('div');
    card.className = 'item-card';
    const img = document.createElement('img');
    img.src = item.image || '/static/images/item-placeholder.svg';
    img.alt = `${item.title} image`;
    card.appendChild(img);
    const content = document.createElement('div');
    content.className = 'item-card-content';
    const h3 = document.createElement('h3');
    h3.textContent = item.title;
    content.appendChild(h3);
    const desc = document.createElement('p');
    desc.textContent = item.description;
    content.appendChild(desc);
    const loc = document.createElement('p');
    loc.textContent = `Location: ${item.location}`;
    content.appendChild(loc);
    const status = document.createElement('span');
    status.className = `status-badge ${statusClass(item.status)}`;
    status.textContent = item.status || 'OPEN';
    content.appendChild(status);
    card.appendChild(content);
    grid.appendChild(card);
  });
}

function statusClass(status) {
  if (status === 'MATCH_FOUND') return 'status-match';
  if (status === 'UNDER_VERIFICATION' || status === 'VERIFIED_FOR_PICKUP') return 'status-verify';
  if (status === 'RECOVERED') return 'status-recovered';
  return 'status-open';
}

function updateStats(items) {
  statLost.textContent = items.filter(item => item.type === 'lost').length;
  statFound.textContent = items.filter(item => item.type === 'found').length;
  statRecovered.textContent = items.filter(item => item.status === 'RECOVERED').length;
}

function applyStats(stats) {
  if (!stats) return;
  statLost.textContent = stats.total_lost;
  statFound.textContent = stats.total_found;
  statMatches.textContent = stats.active_matches;
  statRecovered.textContent = stats.recovered;
  aiMode.textContent = stats.ai_mode === 'Gemini AI' ? 'Gemini Vision AI' : stats.ai_mode;
}

function renderTrace(trace) {
  traceList.replaceChildren();
    const actionLabels = {
      seed_index: 'Catalog Indexed',
      seed_candidate: 'Potential Match Detected',
      intake: 'Item Reported',
      candidate_match: 'Potential Match Detected',
      match: 'Potential Match Detected',
      questions_generated: 'Ownership Questions Generated',
      verify: 'Ownership Verification Reviewed',
      handover: 'Recovery Code Issued',
      recovered: 'Item Marked Recovered'
    };
    const agentClasses = {
      IntakeAgent: 'trace-intake',
      MatcherAgent: 'trace-matcher',
      VerifierAgent: 'trace-verifier',
      RecoveryAgent: 'trace-recovery'
    };
    trace.slice(0, 20).forEach(ev => {
      const li = document.createElement('li');
      li.className = 'trace-event';
      const heading = document.createElement('div');
      heading.className = 'trace-event-heading';
      const agent = document.createElement('span');
      agent.className = `agent-badge ${agentClasses[ev.agent] || ''}`;
      agent.textContent = ev.agent;
      const time = document.createElement('time');
      time.dateTime = ev.timestamp;
      const eventDate = new Date(ev.timestamp);
      time.textContent = Number.isNaN(eventDate.getTime()) ? ev.timestamp
        : new Intl.DateTimeFormat(undefined, {
          month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'
        }).format(eventDate);
      heading.append(agent, time);
      const action = document.createElement('strong');
      action.className = 'trace-action';
      action.textContent = actionLabels[ev.action]
        || ev.action.replaceAll('_', ' ').replace(/\b\w/g, char => char.toUpperCase());
      const reasoning = document.createElement('p');
      reasoning.className = 'trace-reasoning';
      reasoning.textContent = ev.reasoning;
      li.append(heading, action, reasoning);
      traceList.append(li);
    });
    traceList.scrollTop = traceList.scrollHeight;
}

function fetchTrace() {
  return fetch('/api/activity').then(r => r.json()).then(renderTrace).catch(() => {});
}

function renderMatches(matches) {
  if (!modal.hidden) return;
  statMatches.textContent = matches.length;
  matchesList.replaceChildren();
    matches.slice(0, 10).forEach(match => {
      const item = document.createElement('article');
      item.className = 'match-card';
      const visuals = document.createElement('div');
      visuals.className = 'match-visuals';
      [[match.lost_image, match.lost_title], [match.found_image, match.found_title]].forEach(([src, title]) => {
        const image = document.createElement('img');
        image.src = src || '/static/images/item-placeholder.svg';
        image.alt = `${title} reference image`;
        visuals.appendChild(image);
      });
      const content = document.createElement('div');
      content.className = 'match-content';
      const topline = document.createElement('div');
      topline.className = 'match-topline';
      const eyebrow = document.createElement('span');
      eyebrow.className = 'eyebrow';
      eyebrow.textContent = 'CANDIDATE PAIR';
      const confidence = document.createElement('span');
      const confidenceClass = match.score >= 75 ? 'confidence-high'
        : match.score >= 55 ? 'confidence-medium' : 'confidence-low';
      confidence.className = `confidence-badge ${confidenceClass}`;
      confidence.textContent = `${match.score}% Match`;
      topline.append(eyebrow, confidence);
      const pair = document.createElement('div');
      pair.className = 'match-pair';
      const lostTitle = document.createElement('span');
      lostTitle.className = 'match-item';
      lostTitle.textContent = match.lost_title;
      const arrow = document.createElement('span');
      arrow.className = 'match-arrow';
      arrow.setAttribute('aria-hidden', 'true');
      arrow.textContent = '↔';
      const foundTitle = document.createElement('span');
      foundTitle.className = 'match-item';
      foundTitle.textContent = match.found_title;
      pair.append(lostTitle, arrow, foundTitle);
      const signalGrid = document.createElement('div');
      signalGrid.className = 'signal-grid';
      const signalDefinitions = [
        ['description', 'Description', 'description'],
        ['image', 'Visual / Image', 'visual'],
        ['location', 'Location', 'location'],
        ['timestamp', 'Timestamp', 'timestamp']
      ];
      signalDefinitions.forEach(([key, label, style]) => {
        const signal = document.createElement('div');
        const signalLabel = document.createElement('div');
        signalLabel.className = 'signal-label';
        const name = document.createElement('span');
        name.textContent = `${label} (${match.weights?.[key] ?? 0}%)`;
        const value = Number(match.signals?.[key] ?? 0);
        const amount = document.createElement('span');
        amount.className = 'signal-value';
        amount.textContent = `${value}%`;
        signalLabel.append(name, amount);
        const track = document.createElement('div');
        track.className = 'signal-track';
        track.setAttribute('role', 'progressbar');
        track.setAttribute('aria-label', `${label} signal`);
        track.setAttribute('aria-valuemin', '0');
        track.setAttribute('aria-valuemax', '100');
        track.setAttribute('aria-valuenow', String(value));
        const fill = document.createElement('span');
        fill.className = `signal-fill ${style}`;
        fill.style.width = `${Math.max(0, Math.min(100, value))}%`;
        track.appendChild(fill);
        signal.append(signalLabel, track);
        signalGrid.appendChild(signal);
      });
      const reasoning = document.createElement('p');
      reasoning.className = 'reasoning';
      reasoning.textContent = `Detective reasoning: ${match.reasoning}`;
      const footer = document.createElement('div');
      footer.className = 'match-footer';
      const button = document.createElement('button');
      button.className = 'button button-primary';
      button.type = 'button';
      button.textContent = 'Verify Ownership';
      button.addEventListener('click', () => startVerification(match.lost_id, match.found_id));
      footer.appendChild(button);
      content.append(topline, pair, signalGrid, reasoning, footer);
      item.append(visuals, content);
      matchesList.appendChild(item);
    });
    if (!matches.length) {
      const empty = document.createElement('p');
      empty.className = 'empty-state';
      empty.textContent = 'No likely matches yet. New candidate pairs will appear as reports arrive.';
      matchesList.appendChild(empty);
    }
}

function refreshDashboard(options = {}) {
  const { force = false } = options;
  if (dashboardRequestInFlight && !force) return Promise.resolve();
  dashboardRequestInFlight = true;
  return fetch('/api/dashboard')
    .then(r => r.json())
    .then(data => {
      if (Array.isArray(data.items)) {
        updateStats(data.items);
        renderItems(data.items, 'lost');
        renderItems(data.items, 'found');
      }
      if (Array.isArray(data.matches)) renderMatches(data.matches);
      if (Array.isArray(data.trace)) renderTrace(data.trace);
      if (data.stats) applyStats(data.stats);
    })
    .catch(() => {})
    .finally(() => { dashboardRequestInFlight = false; });
}

function fetchMatches() {
  if (!modal.hidden) return Promise.resolve();
  return fetch('/api/matches').then(r => r.json()).then(renderMatches).catch(() => {});
}

function clearImagePreview() {
  if (imagePreviewUrl) URL.revokeObjectURL(imagePreviewUrl);
  imagePreviewUrl = null;
  imagePreviewImage.removeAttribute('src');
  imagePreview.hidden = true;
}

imageInput.addEventListener('change', () => {
  const file = imageInput.files?.[0];
  if (!file) {
    clearImagePreview();
    return;
  }
  if (file.size > 2 * 1024 * 1024 || !/^image\/(png|jpeg|webp)$/.test(file.type)) {
    showToast('Choose a PNG, JPG, or WEBP image under 2 MB.');
    imageInput.value = '';
    clearImagePreview();
    return;
  }
  clearImagePreview();
  imagePreviewUrl = URL.createObjectURL(file);
  imagePreviewImage.src = imagePreviewUrl;
  imagePreview.hidden = false;
});

clearImageButton.addEventListener('click', () => {
  imageInput.value = '';
  clearImagePreview();
  imageInput.focus();
});

reportForm.onsubmit = function(e) {
  e.preventDefault();
  const formData = new FormData(reportForm);
  fetch('/api/intake', {
    method: 'POST',
    body: formData
  }).then(async r => {
    const res = await r.json();
    if (!r.ok) throw new Error(res.error || 'Submission failed.');
    showToast(res.matches?.length ? `Report saved; ${res.matches.length} potential match(es) found.` : 'Item submitted.');
    refreshDashboard({ force: true });
    switchTab(formData.get('type') === 'lost' ? 1 : 2);
    reportForm.reset();
    updatePrivateFields();
    clearImagePreview();
  }).catch(error => showToast(error.message));
};

function startVerification(lostId, foundId) {
  previousFocus = document.activeElement;
  fetch('/api/verify/questions', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({lost_id: lostId, found_id: foundId})
  }).then(async r => {
    const result = await r.json();
    if (!r.ok) throw new Error(result.error || 'Could not load verification questions.');
    return result;
  }).then(result => {
    verifyQuestions.replaceChildren();
    result.questions.forEach((question, index) => {
      const label = document.createElement('label');
      const input = document.createElement('input');
      input.id = `answer-${index}`;
      input.name = `answer-${index}`;
      input.required = true;
      label.htmlFor = input.id;
      label.textContent = question;
      verifyQuestions.append(label, input);
    });
    modal.hidden = false;
    fetchTrace();
    verifyQuestions.querySelector('input')?.focus();
    verifyForm.onsubmit = function(ev) {
      ev.preventDefault();
      const answers = [...verifyQuestions.querySelectorAll('input')].map(input => input.value);
      fetch('/api/verify', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({lost_id: lostId, found_id: foundId, answers})
      }).then(async r => ({...await r.json(), httpStatus: r.status})).then(res => {
        fetchTrace();
        if (res.httpStatus === 429) {
          showToast(res.error || 'Verification attempts are locked.');
          closeVerification();
          return;
        }
        if (res.httpStatus >= 400) throw new Error(res.error || 'Verification failed.');
        if (res.status === 'VERIFIED') {
          showToast('Ownership verified! Proceeding to recovery...');
          fetch('/api/recover', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({lost_id: lostId, found_id: foundId})
          }).then(async r => {
            const rec = await r.json();
            if (!r.ok) throw new Error(rec.error || 'Recovery setup failed.');
            return rec;
          }).then(rec => {
            showToast(`Handover code: ${rec.handover_code} at ${rec.location}`);
            recoveryNotice.textContent = rec.notifications.lost_owner.message;
            recoveryCodeInput.value = rec.handover_code;
            recoveryControls.hidden = false;
            closeVerification();
            switchTab(4);
            refreshDashboard({ force: true });
          });
        } else if (res.status === 'NEEDS_MORE_INFO') {
          showToast('Some details matched. Add precise details and try again.');
        } else {
          showToast('Verification failed. Try again.');
        }
      }).catch(() => showToast('Verification request failed.'));
    };
  }).catch(error => showToast(error.message || 'Could not load verification questions.'));
}

reportType.addEventListener('change', updatePrivateFields);
function closeVerification() {
  modal.hidden = true;
  previousFocus?.focus();
  fetchMatches();
}

verifyCancel.onclick = closeVerification;
completeRecoveryButton.addEventListener('click', () => {
  fetch('/api/recovery/complete', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({handover_code: recoveryCodeInput.value.trim()})
  }).then(r => r.json().then(body => ({ok: r.ok, body}))).then(({ok, body}) => {
    if (!ok) throw new Error(body.error || 'Pickup confirmation failed.');
    showToast('Pickup confirmed. Item marked recovered.');
    recoveryNotice.textContent = 'Pickup confirmed. The item pair is marked recovered.';
    recoveryControls.hidden = true;
    recoveryCodeInput.value = '';
    refreshDashboard({ force: true });
  }).catch(error => showToast(error.message));
});
window.onclick = e => { if (e.target === modal) closeVerification(); };
document.addEventListener('keydown', event => {
  if (modal.hidden) return;
  if (event.key === 'Escape') {
    closeVerification();
    return;
  }
  if (event.key !== 'Tab') return;
  const focusable = [...modal.querySelectorAll('button:not([disabled]), input:not([disabled])')];
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
});

updatePrivateFields();
refreshDashboard();
window.setInterval(() => {
  if (!document.hidden && modal.hidden) {
    refreshDashboard();
  }
}, 8000);
