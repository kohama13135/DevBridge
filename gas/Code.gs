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
        if (file.getName().toLowerCase().endsWith('.patch')) {
          processPatchFile_(file, repoMap[repoFolderName], pat, processed, failed, maxBytes, alertEmail);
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
  const it = parent.getFoldersByName(name);
  return it.hasNext() ? it.next() : parent.createFolder(name);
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
