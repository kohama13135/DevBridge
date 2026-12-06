/**
 * DevBridge GAS Poller (Google Drive outbox/ -> GitHub repository_dispatch)
 * Script Properties: GITHUB_PAT, DEVBRIDGE_ROOT_FOLDER_ID, REPO_MAP_JSON,
 *                    MAX_PATCH_BYTES (optional), ALERT_EMAIL (optional; "off" to disable)
 */
const DEFAULT_MAX_PATCH_BYTES = 5 * 1024 * 1024;
const EVENT_TYPE = 'drive-patch';

function ghHeaders_(pat) {
  return { Authorization: 'Bearer ' + pat, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28' };
}

function pollOutboxes() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) return Logger.log('Another pollOutboxes execution is in progress; skipping.');
  try { pollOutboxesLocked_(); } finally { lock.releaseLock(); }
}

function pollOutboxesLocked_() {
  const props = PropertiesService.getScriptProperties();
  const pat = props.getProperty('GITHUB_PAT');
  const rootId = props.getProperty('DEVBRIDGE_ROOT_FOLDER_ID');
  const repoMapRaw = props.getProperty('REPO_MAP_JSON');
  const maxBytes = Number(props.getProperty('MAX_PATCH_BYTES')) || DEFAULT_MAX_PATCH_BYTES;
  const alertEmail = props.getProperty('ALERT_EMAIL') || Session.getEffectiveUser().getEmail();
  if (!pat || !rootId || !repoMapRaw) throw new Error('Missing Script Properties: GITHUB_PAT, DEVBRIDGE_ROOT_FOLDER_ID, REPO_MAP_JSON');

  const repoMap = JSON.parse(repoMapRaw);
  const rootFolder = DriveApp.getFolderById(rootId);
  Object.keys(repoMap).forEach(function (repoFolderName) {
    try {
      const repoFolder = getOrCreateSubfolder_(rootFolder, repoFolderName);
      const outbox = getOrCreateSubfolder_(repoFolder, 'outbox');
      const processed = getOrCreateSubfolder_(repoFolder, 'processed');
      const failed = getOrCreateSubfolder_(repoFolder, 'failed');
      const files = outbox.getFiles();
      while (files.hasNext()) {
        const file = files.next();
        const lower = file.getName().toLowerCase();
        if (lower.endsWith('.patch')) {
          processPatchFile_(file, repoMap[repoFolderName], pat, processed, failed, maxBytes, alertEmail);
        } else if (file.getMimeType() === MimeType.GOOGLE_DOCS || lower.endsWith('.md') || lower.endsWith('.txt')) {
          processDocOrTextOutbox_(file, outbox, repoMap[repoFolderName], pat, processed, failed, maxBytes, alertEmail);
        }
      }
    } catch (err) {
      Logger.log('Error polling %s: %s', repoFolderName, err && err.stack ? err.stack : err);
    }
  });
}

function processPatchFile_(file, githubRepo, pat, processedFolder, failedFolder, maxBytes, alertEmail) {
  const name = file.getName();
  const size = file.getSize();
  if (size === 0 || size > maxBytes) {
    const reason = size === 0 ? 'Patch file is empty (0 bytes).' : 'Patch file exceeds limit: ' + size + ' > ' + maxBytes + ' bytes.';
    return moveToFailed_(file, failedFolder, githubRepo, reason, alertEmail);
  }

  const sha256 = toHex_(Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, file.getBlob().getBytes()));
  const resp = UrlFetchApp.fetch('https://api.github.com/repos/' + githubRepo + '/dispatches', {
    method: 'post',
    contentType: 'application/json',
    headers: ghHeaders_(pat),
    payload: JSON.stringify({
      event_type: EVENT_TYPE,
      client_payload: { file_id: file.getId(), file_name: name, sha256: sha256, failed_folder_id: failedFolder.getId() },
    }),
    muteHttpExceptions: true,
  });

  const code = resp.getResponseCode();
  if (code === 204) {
    file.moveTo(processedFolder);
    Logger.log('Dispatched %s (%s) -> %s', name, file.getId(), githubRepo);
  } else if (code === 429 || code >= 500) {
    Logger.log('Transient HTTP %s for %s -> %s; leaving in outbox.', code, name, githubRepo);
  } else {
    moveToFailed_(file, failedFolder, githubRepo, 'GitHub repository_dispatch failed (HTTP ' + code + '):\n' + resp.getContentText(), alertEmail);
  }
}

function extractPatchText_(raw) {
  const fenced = raw.match(/```(?:diff|patch)\s*\r?\n([\s\S]*?)```/i);
  if (fenced) return fenced[1].trim() + '\n';
  const idx = raw.search(/^(?:diff --git |From [0-9a-f]{40} |--- )/m);
  return idx >= 0 ? raw.slice(idx).trim() + '\n' : '';
}

function processDocOrTextOutbox_(file, outbox, githubRepo, pat, processedFolder, failedFolder, maxBytes, alertEmail) {
  try {
    const raw = file.getMimeType() === MimeType.GOOGLE_DOCS
      ? DocumentApp.openById(file.getId()).getBody().getText()
      : file.getBlob().getDataAsString('UTF-8');
    const patchText = extractPatchText_(raw);
    if (!patchText) {
      return moveToFailed_(file, failedFolder, githubRepo, 'No unified diff/patch block found in ' + file.getName(), alertEmail);
    }
    const base = file.getName().replace(/\.(md|txt)$/i, '');
    const patchFile = outbox.createFile(base + '.patch', patchText, MimeType.PLAIN_TEXT);
    file.moveTo(processedFolder);
    processPatchFile_(patchFile, githubRepo, pat, processedFolder, failedFolder, maxBytes, alertEmail);
  } catch (err) {
    moveToFailed_(file, failedFolder, githubRepo, 'Failed to extract patch: ' + err, alertEmail);
  }
}

function syncDashboardDoc() {
  const props = PropertiesService.getScriptProperties();
  const rootId = props.getProperty('DEVBRIDGE_ROOT_FOLDER_ID');
  const repoMapRaw = props.getProperty('REPO_MAP_JSON');
  if (!rootId || !repoMapRaw) throw new Error('Missing DEVBRIDGE_ROOT_FOLDER_ID or REPO_MAP_JSON');

  const root = DriveApp.getFolderById(rootId);
  const lines = ['DevBridge Dashboard (auto-updated ' + new Date().toISOString() + ')', ''];
  const envIt = root.getFoldersByName('_env');
  if (envIt.hasNext()) {
    const wsIt = envIt.next().getFilesByName('workspace-index.md');
    if (wsIt.hasNext()) lines.push(wsIt.next().getBlob().getDataAsString('UTF-8').trim(), '');
  }
  lines.push('## Repository Snapshots', '');
  const repoMap = JSON.parse(repoMapRaw);
  Object.keys(repoMap).forEach(function (name) {
    const snap = getOrCreateSubfolder_(getOrCreateSubfolder_(root, name), 'snapshot');
    const mIt = snap.getFilesByName('manifest.json');
    if (mIt.hasNext()) {
      const m = JSON.parse(mIt.next().getBlob().getDataAsString('UTF-8'));
      lines.push('- ' + name + ' (' + m.branch + '@' + m.short_sha + ', ' + m.committed_at + '): ' + m.commit_subject);
    } else {
      lines.push('- ' + name + ': (no snapshot yet)');
    }
  });

  const docName = 'DevBridge_Dashboard';
  const existing = root.getFilesByName(docName);
  const doc = existing.hasNext() ? DocumentApp.openById(existing.next().getId()) : DocumentApp.create(docName);
  if (!existing.hasNext()) DriveApp.getFileById(doc.getId()).moveTo(root);
  doc.getBody().setText(lines.join('\n') + '\n');
  doc.saveAndClose();
  Logger.log('Updated %s (%s)', docName, doc.getId());
}

function moveToFailed_(file, failedFolder, githubRepo, reason, alertEmail) {
  file.moveTo(failedFolder);
  failedFolder.createFile(file.getName() + '.error.txt', reason + '\n', MimeType.PLAIN_TEXT);
  Logger.log('Failed %s: %s', file.getName(), reason);
  if (alertEmail && alertEmail.toLowerCase() !== 'off') {
    try {
      MailApp.sendEmail(alertEmail, '[DevBridge] Patch failed: ' + githubRepo + ' / ' + file.getName(), reason + '\n\nFolder: ' + failedFolder.getUrl());
    } catch (err) {
      Logger.log('Alert email failed: %s', err);
    }
  }
}

function getOrCreateSubfolder_(parent, name) {
  const cache = CacheService.getScriptCache();
  const key = 'folder:' + parent.getId() + ':' + name;
  const cachedId = cache.get(key);
  if (cachedId) {
    try { return DriveApp.getFolderById(cachedId); } catch (_) { cache.remove(key); }
  }
  const it = parent.getFoldersByName(name);
  const folder = it.hasNext() ? it.next() : parent.createFolder(name);
  cache.put(key, folder.getId(), 21600);
  return folder;
}

function toHex_(digestBytes) {
  return digestBytes.map(function (b) { return ('0' + (b < 0 ? b + 256 : b).toString(16)).slice(-2); }).join('');
}

function setupTrigger() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'pollOutboxes') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('pollOutboxes').timeBased().everyMinutes(5).create();
  Logger.log('Installed 5-minute trigger for pollOutboxes');
}

function testConfig() {
  const props = PropertiesService.getScriptProperties();
  const pat = props.getProperty('GITHUB_PAT');
  const rootId = props.getProperty('DEVBRIDGE_ROOT_FOLDER_ID');
  const repoMapRaw = props.getProperty('REPO_MAP_JSON');
  if (!pat || !rootId || !repoMapRaw) throw new Error('Missing required Script Properties.');

  const root = DriveApp.getFolderById(rootId);
  Logger.log('Drive root OK: %s (%s)', root.getName(), root.getId());
  const repoMap = JSON.parse(repoMapRaw);
  Object.keys(repoMap).forEach(function (folderName) {
    const repo = repoMap[folderName];
    const resp = UrlFetchApp.fetch('https://api.github.com/repos/' + repo, { headers: ghHeaders_(pat), muteHttpExceptions: true });
    Logger.log('GitHub repo %s -> HTTP %s', repo, resp.getResponseCode());
    if (resp.getResponseCode() !== 200) throw new Error('GitHub check failed for ' + repo + ': HTTP ' + resp.getResponseCode());
  });
  Logger.log('All DevBridge checks passed.');
}
