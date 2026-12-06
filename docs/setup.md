# DevBridge セットアップ手順書

## 1. Google ドライブのフォルダ構造

マイドライブ直下に `DevBridge/` を作成し、連携するリポジトリごとにサブフォルダを用意します。

```text
DevBridge/                     ← DEVBRIDGE_ROOT_FOLDER_ID
└── <repo-name>/
    ├── snapshot/              ← GDRIVE_SNAPSHOT_FOLDER_ID（リポジトリ別）
    ├── outbox/                （GAS が自動作成も可）
    ├── processed/             （GAS が自動作成も可）
    └── failed/                （GAS が自動作成も可）
```

各フォルダ URL 末尾（`/folders/<FOLDER_ID>`）の ID を控えてください。

---

## 2. Google Cloud OAuth Refresh Token 取得（初回のみ・全リポジトリ共通）

1. [Google Cloud Console](https://console.cloud.google.com/) でプロジェクトを作成し、**Google Drive API** を有効化。
2. **OAuth 同意画面**:
   - User Type: **外部**、スコープに `https://www.googleapis.com/auth/drive` を追加。
   - 公開ステータスを **「アプリを公開」**（本番）へ移行すると Refresh Token の 7 日失効を防げます（自分専用なら審査不要）。
3. **認証情報 → OAuth クライアント ID（ウェブ アプリケーション）** を作成:
   - 承認済みのリダイレクト URI: `https://developers.google.com/oauthplayground`
   - `GDRIVE_CLIENT_ID` / `GDRIVE_CLIENT_SECRET` を控える。
4. [OAuth 2.0 Playground](https://developers.google.com/oauthplayground/) の歯車メニューで **Use your own OAuth credentials** を有効化し、`https://www.googleapis.com/auth/drive` を許可 → **Refresh token**（`GDRIVE_REFRESH_TOKEN`）を取得。

---

## 3. GitHub Fine-grained PAT 作成

[Fine-grained tokens](https://github.com/settings/tokens?type=beta) で対象リポジトリに対し以下を付与します：
- `Contents`: **Read and write**
- `Pull requests`: **Read and write**

---

## 4. GAS（Google Apps Script）設定（初回のみ・全リポジトリ共通）

1. [script.google.com](https://script.google.com/) で新規プロジェクトを作成し、`gas/Code.gs` を貼り付けて保存。
2. **プロジェクトの設定 → スクリプト プロパティ** に登録:

| プロパティ名 | 値の例 |
| :--- | :--- |
| `GITHUB_PAT` | 手順 3 の Fine-grained PAT |
| `DEVBRIDGE_ROOT_FOLDER_ID` | `DevBridge/` のフォルダ ID |
| `REPO_MAP_JSON` | `{"repo-a": "owner/repo-a", "repo-b": "owner/repo-b"}` |
| `MAX_PATCH_BYTES` | 任意（既定: `5242880` = 5MB） |

3. `testConfig` を実行して Drive / GitHub PAT の疎通を確認。
4. `setupTrigger` を 1 回実行して 5 分おきの自動監視を有効化。

---

## 5. 対象リポジトリへの導入（リポジトリごと）

1. DevBridge リポジトリからインストーラを実行:
   ```bash
   python scripts/install_to_repo.py C:\path\to\target-repo
   ```
   （`.github/workflows/sync-drive-snapshot.yml`・`apply-drive-patch.yml`・`tools/drive-bridge/drive_api.py` が配置されます）
2. 対象リポジトリの **Settings → Secrets and variables → Actions** に登録:
   - `GDRIVE_CLIENT_ID`
   - `GDRIVE_CLIENT_SECRET`
   - `GDRIVE_REFRESH_TOKEN`
   - `GDRIVE_SNAPSHOT_FOLDER_ID`（`DevBridge/<repo>/snapshot/` の ID）
   - `DRIVE_BRIDGE_GITHUB_TOKEN`（手順 3 の PAT。PR 作成時に既存 CI を自動起動するため）
3. GAS の `REPO_MAP_JSON` に `"<repo>": "<owner>/<repo>"` を追加。

---

## 6. ローカルフォールバック（コンフリクト時）

```bash
python scripts/apply_local_patch.py C:\path\to\fix.patch --repo C:\path\to\target-repo
```
