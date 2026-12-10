// Vanilla JS for Lost & Found Detective
const lostList = document.getElementById('lost-list');
const foundList = document.getElementById('found-list');
const traceList = document.getElementById('trace-list');
const matchesList = document.getElementById('matches-list');
const toast = document.getElementById('toast');
const tabs = document.querySelectorAll('nav button[role="tab"]');
const tabPanels = document.querySelectorAll('main > section[role="tabpanel"]');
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
let previousFocus = null;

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
    img.src = item.image || '/static/uploads/placeholder.svg';
    img.alt = `${item.title} image`;
    card.appendChild(img);
    const h3 = document.createElement('h3');
    h3.textContent = item.title;
    card.appendChild(h3);
    const desc = document.createElement('p');
    desc.textContent = item.description;
    card.appendChild(desc);
    const loc = document.createElement('p');
    loc.textContent = `Location: ${item.location}`;
    card.appendChild(loc);
    const status = document.createElement('span');
    status.className = `status-badge ${statusClass(item.status)}`;
    status.textContent = item.status || 'OPEN';
    card.appendChild(status);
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

function fetchItems() {
  fetch('/api/items').then(r => r.json()).then(items => {
    updateStats(items);
    renderItems(items, 'lost');
    renderItems(items, 'found');
  });
}

function fetchTrace() {
  fetch('/api/activity').then(r => r.json()).then(trace => {
    traceList.innerHTML = '';
    trace.slice(0, 12).forEach(ev => {
      const li = document.createElement('li');
      li.textContent = `[${ev.timestamp}] ${ev.agent}: ${ev.action} - ${ev.reasoning}`;
      traceList.appendChild(li);
    });
  }).catch(() => {});
}

function fetchMatches() {
  if (!modal.hidden) return;
  fetch('/api/matches').then(r => r.json()).then(matches => {
    statMatches.textContent = matches.length;
    matchesList.replaceChildren();
    matches.slice(0, 10).forEach(match => {
      const item = document.createElement('article');
      item.className = 'match-card';
      const topline = document.createElement('div');
      topline.className = 'match-topline';
      const eyebrow = document.createElement('span');
      eyebrow.className = 'eyebrow';
      eyebrow.textContent = 'CANDIDATE PAIR';
      const confidence = document.createElement('span');
      confidence.className = 'confidence-badge';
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
      item.append(topline, pair, signalGrid, reasoning, footer);
      matchesList.appendChild(item);
    });
    if (!matches.length) {
      const empty = document.createElement('p');
      empty.className = 'empty-state';
      empty.textContent = 'No likely matches yet. New candidate pairs will appear as reports arrive.';
      matchesList.appendChild(empty);
    }
  }).catch(() => {});
}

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
    fetchItems();
    fetchMatches();
    fetchTrace();
    switchTab(formData.get('type') === 'lost' ? 1 : 2);
    reportForm.reset();
    updatePrivateFields();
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
    verifyQuestions.querySelector('input')?.focus();
    verifyForm.onsubmit = function(ev) {
      ev.preventDefault();
      const answers = [...verifyQuestions.querySelectorAll('input')].map(input => input.value);
      fetch('/api/verify', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({lost_id: lostId, found_id: foundId, answers})
      }).then(r => r.json()).then(res => {
        if (res.status === 'VERIFIED') {
          showToast('Ownership verified! Proceeding to recovery...');
          fetch('/api/recover', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({lost_id: lostId, found_id: foundId})
          }).then(r => r.json()).then(rec => {
            showToast(`Handover code: ${rec.handover_code} at ${rec.location}`);
            recoveryNotice.textContent = rec.notifications.lost_owner.message;
            recoveryCodeInput.value = rec.handover_code;
            recoveryControls.hidden = false;
            closeVerification();
            switchTab(4);
            fetchItems();
            fetchMatches();
            fetchTrace();
          });
        } else if (res.status === 'LOCKED') {
          showToast('Verification locked. Too many attempts.');
          closeVerification();
        } else if (res.status === 'NEEDS_MORE_INFO') {
          showToast('Some details matched. Add precise details and try again.');
        } else {
          showToast('Verification failed. Try again.');
        }
      }).catch(() => showToast('Verification request failed.'));
    };
  }).catch(() => showToast('Could not load verification questions.'));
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
    fetchItems();
    fetchMatches();
    fetchTrace();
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

fetchItems();
updatePrivateFields();
fetchMatches();
fetchTrace();
window.setInterval(() => { fetchMatches(); fetchTrace(); }, 5000);
