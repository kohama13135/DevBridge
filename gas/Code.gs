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

// --- Thin Web App API (scoped strictly to DEVBRIDGE_ROOT_FOLDER_ID) ---

function jsonOut_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

function safeEq_(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

function checkApiToken_(token) {
  const expected = PropertiesService.getScriptProperties().getProperty('API_TOKEN');
  if (!expected) return 'API_TOKEN is not configured in Script Properties.';
  if (!token || !safeEq_(String(token), expected)) return 'Unauthorized.';
  return null;
}

function splitRelPath_(rawPath) {
  const clean = String(rawPath || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
  if (!clean) return [];
  const parts = clean.split('/');
  for (let i = 0; i < parts.length; i++) {
    if (!parts[i] || parts[i] === '.' || parts[i] === '..') throw new Error('Invalid path segment: ' + rawPath);
  }
  return parts;
}

function findFolderByPath_(root, parts) {
  let cur = root;
  for (let i = 0; i < parts.length; i++) {
    const it = cur.getFoldersByName(parts[i]);
    if (!it.hasNext()) return null;
    cur = it.next();
  }
  return cur;
}

function doGet(e) {
  try {
    const params = (e && e.parameter) || {};
    const authErr = checkApiToken_(params.token);
    if (authErr) return jsonOut_({ ok: false, error: authErr });

    const rootId = PropertiesService.getScriptProperties().getProperty('DEVBRIDGE_ROOT_FOLDER_ID');
    if (!rootId) return jsonOut_({ ok: false, error: 'DEVBRIDGE_ROOT_FOLDER_ID not set.' });
    const root = DriveApp.getFolderById(rootId);
    const action = params.action || 'list';
    const parts = splitRelPath_(params.path || '');

    if (action === 'list') {
      const folder = findFolderByPath_(root, parts);
      if (!folder) return jsonOut_({ ok: false, error: 'Folder not found: ' + (params.path || '/') });
      const folders = [];
      const fIt = folder.getFolders();
      while (fIt.hasNext()) folders.push(fIt.next().getName());
      const files = [];
      const fileIt = folder.getFiles();
      while (fileIt.hasNext()) {
        const f = fileIt.next();
        files.push({ name: f.getName(), size: f.getSize(), mimeType: f.getMimeType(), updated: f.getLastUpdated().toISOString() });
      }
      folders.sort();
      files.sort(function (a, b) { return a.name < b.name ? -1 : a.name > b.name ? 1 : 0; });
      return jsonOut_({ ok: true, path: parts.join('/'), folders: folders, files: files });
    }

    if (action === 'get') {
      if (parts.length === 0) return jsonOut_({ ok: false, error: 'Missing file path.' });
      const fileName = parts[parts.length - 1];
      const folder = findFolderByPath_(root, parts.slice(0, -1));
      if (!folder) return jsonOut_({ ok: false, error: 'Folder not found.' });
      const it = folder.getFilesByName(fileName);
      if (!it.hasNext()) return jsonOut_({ ok: false, error: 'File not found: ' + parts.join('/') });
      const file = it.next();
      const maxGetBytes = 15 * 1024 * 1024;
      if (file.getSize() > maxGetBytes) return jsonOut_({ ok: false, error: 'File too large for Web App API (>15MB).' });
      const b64 = Utilities.base64Encode(file.getBlob().getBytes());
      return jsonOut_({ ok: true, path: parts.join('/'), name: file.getName(), size: file.getSize(), mimeType: file.getMimeType(), encoding: 'base64', content: b64 });
    }

    if (action === 'gh_token') {
      return jsonOut_(issueGitHubToken_(params.project || ''));
    }

    return jsonOut_({ ok: false, error: 'Unknown action: ' + action });
  } catch (err) {
    return jsonOut_({ ok: false, error: String(err && err.message ? err.message : err) });
  }
}

function doPost(e) {
  try {
    const body = e && e.postData && e.postData.contents ? JSON.parse(e.postData.contents) : {};
    const token = body.token || (e && e.parameter && e.parameter.token);
    const authErr = checkApiToken_(token);
    if (authErr) return jsonOut_({ ok: false, error: authErr });

    const props = PropertiesService.getScriptProperties();
    const rootId = props.getProperty('DEVBRIDGE_ROOT_FOLDER_ID');
    const repoMapRaw = props.getProperty('REPO_MAP_JSON');
    const maxBytes = Number(props.getProperty('MAX_PATCH_BYTES')) || DEFAULT_MAX_PATCH_BYTES;
    if (!rootId || !repoMapRaw) return jsonOut_({ ok: false, error: 'Missing DEVBRIDGE_ROOT_FOLDER_ID or REPO_MAP_JSON.' });

    const action = body.action || 'push_patch';
    if (action !== 'push_patch') return jsonOut_({ ok: false, error: 'Unsupported action: ' + action });

    const project = String(body.project || '');
    const repoMap = JSON.parse(repoMapRaw);
    if (!Object.prototype.hasOwnProperty.call(repoMap, project)) {
      return jsonOut_({ ok: false, error: 'Unknown project: ' + project });
    }
    const name = String(body.name || '');
    if (!/^[A-Za-z0-9._-]+\.(patch|md|txt)$/i.test(name)) {
      return jsonOut_({ ok: false, error: 'Invalid filename (must be safe .patch/.md/.txt): ' + name });
    }
    const rawContent = body.encoding === 'base64'
      ? Utilities.newBlob(Utilities.base64Decode(String(body.content || ''))).getDataAsString('UTF-8')
      : String(body.content || '');
    const byteLen = Utilities.newBlob(rawContent).getBytes().length;
    if (byteLen === 0 || byteLen > maxBytes) {
      return jsonOut_({ ok: false, error: 'Invalid patch size: ' + byteLen + ' bytes (limit ' + maxBytes + ').' });
    }

    const root = DriveApp.getFolderById(rootId);
    const outbox = getOrCreateSubfolder_(getOrCreateSubfolder_(root, project), 'outbox');
    const created = outbox.createFile(name, rawContent, MimeType.PLAIN_TEXT);
    const dispatched = body.dispatch === true;
    if (dispatched) pollOutboxes();
    return jsonOut_({ ok: true, project: project, name: created.getName(), id: created.getId(), size: byteLen, dispatched: dispatched });
  } catch (err) {
    return jsonOut_({ ok: false, error: String(err && err.message ? err.message : err) });
  }
}

function base64Url_(bytesOrStr) {
  return Utilities.base64EncodeWebSafe(bytesOrStr).replace(/=+$/, '');
}

function createGitHubAppJwt_(appId, rawKey) {
  const pem = String(rawKey).replace(/\\n/g, '\n').trim();
  const now = Math.floor(Date.now() / 1000);
  const header = base64Url_(JSON.stringify({ alg: 'RS256', typ: 'JWT' }));
  const payload = base64Url_(JSON.stringify({ iat: now - 60, exp: now + 540, iss: String(appId) }));
  const signingInput = header + '.' + payload;
  const sig = Utilities.computeRsaSha256Signature(signingInput, pem);
  return signingInput + '.' + base64Url_(sig);
}

function issueGitHubToken_(project) {
  const props = PropertiesService.getScriptProperties();
  const appId = props.getProperty('GH_APP_ID');
  const installId = props.getProperty('GH_APP_INSTALLATION_ID');
  const privateKey = props.getProperty('GH_APP_PRIVATE_KEY');
  const repoMapRaw = props.getProperty('REPO_MAP_JSON');
  if (!appId || !installId || !privateKey) {
    return { ok: false, error: 'GitHub App properties not configured (GH_APP_ID, GH_APP_INSTALLATION_ID, GH_APP_PRIVATE_KEY).' };
  }
  if (!repoMapRaw) return { ok: false, error: 'REPO_MAP_JSON not configured.' };
  const repoMap = JSON.parse(repoMapRaw);
  if (!Object.prototype.hasOwnProperty.call(repoMap, project)) {
    return { ok: false, error: 'Unknown project: ' + project };
  }
  const fullRepo = String(repoMap[project]);
  const repoName = fullRepo.split('/').pop();
  const jwt = createGitHubAppJwt_(appId, privateKey);
  const resp = UrlFetchApp.fetch('https://api.github.com/app/installations/' + installId + '/access_tokens', {
    method: 'post',
    contentType: 'application/json',
    headers: ghHeaders_(jwt),
    payload: JSON.stringify({
      repositories: [repoName],
      permissions: { contents: 'write', pull_requests: 'write' },
    }),
    muteHttpExceptions: true,
  });
  const code = resp.getResponseCode();
  if (code !== 201) {
    return { ok: false, error: 'GitHub token exchange failed (HTTP ' + code + '): ' + resp.getContentText() };
  }
  const data = JSON.parse(resp.getContentText());
  return { ok: true, project: project, repo: fullRepo, token: data.token, expires_at: data.expires_at, permissions: data.permissions };
}
