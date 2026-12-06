/**
 * DevBridge GitHub App Token Broker (GAS Web App)
 *
 * Issues short-lived (1h), single-repo-scoped GitHub App installation tokens
 * for ephemeral cloud Linux sandboxes. Zero Google Drive / Gmail / Docs scopes.
 *
 * Script Properties:
 *   API_TOKEN              - Shared bearer secret for callers
 *   GH_APP_ID              - GitHub App ID
 *   GH_APP_INSTALLATION_ID - GitHub App Installation ID
 *   GH_APP_PRIVATE_KEY     - PKCS#8 PEM private key (newlines escaped as \n)
 *   REPO_MAP_JSON          - Allowlist JSON: { "DevBridge": "owner/DevBridge", ... }
 *   RATE_LIMIT_MAX         - Optional max requests per 10 min (default: 30)
 */

const DEFAULT_RATE_LIMIT_MAX = 30;
const RATE_LIMIT_WINDOW_SEC = 600;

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

function checkRateLimit_() {
  const props = PropertiesService.getScriptProperties();
  const limit = Number(props.getProperty('RATE_LIMIT_MAX')) || DEFAULT_RATE_LIMIT_MAX;
  const cache = CacheService.getScriptCache();
  const bucket = 'rl:' + Math.floor(Date.now() / (RATE_LIMIT_WINDOW_SEC * 1000));
  const count = Number(cache.get(bucket) || '0') + 1;
  cache.put(bucket, String(count), RATE_LIMIT_WINDOW_SEC + 60);
  return count <= limit;
}

function ghHeaders_(bearer) {
  return {
    Authorization: 'Bearer ' + bearer,
    Accept: 'application/vnd.github+json',
    'X-GitHub-Api-Version': '2022-11-28',
  };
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

function loadRepoMap_() {
  const raw = PropertiesService.getScriptProperties().getProperty('REPO_MAP_JSON');
  if (!raw) throw new Error('REPO_MAP_JSON is not configured.');
  return JSON.parse(raw);
}

function inferDefaultOwner_(repoMap) {
  const keys = Object.keys(repoMap || {});
  for (let i = 0; i < keys.length; i++) {
    const val = String(repoMap[keys[i]] || '');
    const idx = val.indexOf('/');
    if (idx > 0) return val.slice(0, idx);
  }
  return '';
}

function issueGitHubToken_(project, scope) {
  const props = PropertiesService.getScriptProperties();
  const appId = props.getProperty('GH_APP_ID');
  const installId = props.getProperty('GH_APP_INSTALLATION_ID');
  const privateKey = props.getProperty('GH_APP_PRIVATE_KEY');
  if (!appId || !installId || !privateKey) {
    return { ok: false, error: 'GitHub App properties not configured.' };
  }

  const repoMap = loadRepoMap_();
  const defaultOwner = props.getProperty('DEFAULT_GH_OWNER') || inferDefaultOwner_(repoMap);
  const normScope = scope === 'read' ? 'read' : 'write';
  const permissions = normScope === 'read'
    ? { contents: 'read' }
    : { contents: 'write', pull_requests: 'write' };

  const payloadObj = { permissions: permissions };
  let fullRepo = '*';
  const rawProject = String(project || '').trim();

  if (rawProject && rawProject !== '*') {
    if (Object.prototype.hasOwnProperty.call(repoMap, rawProject)) {
      fullRepo = String(repoMap[rawProject] || '');
    } else if (/^[A-Za-z0-9._-]+$/.test(rawProject) && defaultOwner) {
      fullRepo = defaultOwner + '/' + rawProject;
    } else if (/^[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+$/.test(rawProject) && (!defaultOwner || rawProject.split('/')[0] === defaultOwner)) {
      fullRepo = rawProject;
    } else {
      Logger.log('DENY unknown project=%s', rawProject);
      return { ok: false, error: 'Unknown or disallowed project: ' + rawProject };
    }
    if (!/^[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+$/.test(fullRepo)) {
      return { ok: false, error: 'Invalid repo mapping for project: ' + rawProject };
    }
    payloadObj.repositories = [fullRepo.split('/')[1]];
  }

  const jwt = createGitHubAppJwt_(appId, privateKey);
  const resp = UrlFetchApp.fetch('https://api.github.com/app/installations/' + installId + '/access_tokens', {
    method: 'post',
    contentType: 'application/json',
    headers: ghHeaders_(jwt),
    payload: JSON.stringify(payloadObj),
    muteHttpExceptions: true,
  });

  const code = resp.getResponseCode();
  if (code !== 201) {
    Logger.log('FAIL project=%s scope=%s http=%s', rawProject || '*', normScope, code);
    return { ok: false, error: 'GitHub token exchange failed (HTTP ' + code + ').' };
  }

  const data = JSON.parse(resp.getContentText());
  Logger.log('ISSUE project=%s repo=%s scope=%s expires=%s', rawProject || '*', fullRepo, normScope, data.expires_at);
  return {
    ok: true,
    project: rawProject || '*',
    owner: defaultOwner,
    repo: fullRepo,
    scope: normScope,
    token: data.token,
    expires_at: data.expires_at,
    permissions: data.permissions,
  };
}

function doGet() {
  return jsonOut_({ ok: false, error: 'Use POST with JSON body so API_TOKEN is never sent in URLs.' });
}

function doPost(e) {
  try {
    let body = {};
    if (e && e.postData && e.postData.contents) {
      try { body = JSON.parse(e.postData.contents); } catch (_) { return jsonOut_({ ok: false, error: 'Invalid JSON body.' }); }
    }
    const authErr = checkApiToken_(body.token);
    if (authErr) {
      Logger.log('AUTH_FAIL action=%s', body.action || 'none');
      return jsonOut_({ ok: false, error: authErr });
    }
    if (!checkRateLimit_()) {
      Logger.log('RATE_LIMIT action=%s', body.action || 'none');
      return jsonOut_({ ok: false, error: 'Rate limit exceeded. Try again later.' });
    }

    const action = String(body.action || 'gh_token');
    if (action === 'gh_token') {
      const scope = body.scope === 'read' ? 'read' : 'write';
      return jsonOut_(issueGitHubToken_(String(body.project || ''), scope));
    }
    if (action === 'repos') {
      return jsonOut_({ ok: true, repos: loadRepoMap_() });
    }
    return jsonOut_({ ok: false, error: 'Unknown action: ' + action });
  } catch (err) {
    return jsonOut_({ ok: false, error: String(err && err.message ? err.message : err) });
  }
}

/** One-time cleanup: remove legacy pollOutboxes triggers from earlier versions. */
function removeLegacyTriggers() {
  const triggers = ScriptApp.getProjectTriggers();
  triggers.forEach(function (t) { ScriptApp.deleteTrigger(t); });
  Logger.log('Removed %s legacy trigger(s).', triggers.length);
}
