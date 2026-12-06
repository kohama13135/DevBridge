# Gemini タスク / Google AI Studio 運用プロンプト集

## 0. Linux サンドボックス（Gemini タスク機能 / AI Studio / Antigravity Cloud）向け：ZIP 添付不要・最短起動

Linux サンドボックスが使える環境では、`latest-main.zip` を手動添付する必要はありません。`curl | bash` はサンドボックスのポリシーで制限される場合があるため、**`git clone` ＋同梱スクリプト実行**が最もスムーズです。

**Gemini タスクへの指示テンプレート:**
```text
https://github.com/kohama13135/DevBridge を /tmp/devbridge-work に浅く git clone して、
中の scripts/cloud-bootstrap.sh で core ツール導入と digest 出力をしてから作業を始めて。
```

**コマンド直接実行（初回・2回目以降どちらもエラーなし・並列高速起動）:**
```bash
if [ -d /tmp/devbridge-work/.git ]; then git -C /tmp/devbridge-work pull --ff-only -q; else git clone --depth 1 --single-branch -q https://github.com/kohama13135/DevBridge.git /tmp/devbridge-work; fi \
  && bash /tmp/devbridge-work/scripts/cloud-bootstrap.sh ready /tmp/devbridge-work --tools core
```

- 他リポジトリ例: `https://github.com/kohama13135/Android-agy`
- プライベートリポジトリ: `GITHUB_TOKEN=<PAT>` を付けて実行、または `latest-main.zip` を指定
- 編集後のパッチ出力: `bash /tmp/devbridge-work/scripts/cloud-bootstrap.sh pack /tmp/devbridge-work out.patch`

### 0.5 GAS Web アプリ API 連携（OAuth 不要で Drive 読み書き & 1時間限定 GitHub アクセス）

`DEVBRIDGE_API_URL` と `DEVBRIDGE_API_TOKEN` を環境変数にセットすると、Google ログインや GitHub PAT を持たないクラウド Linux からでも Drive 操作・一時 GitHub 認証ができます。

```bash
export DEVBRIDGE_API_URL="https://script.google.com/macros/s/<DEPLOYMENT_ID>/exec"
export DEVBRIDGE_API_TOKEN="<API_TOKEN>"

# Drive の DevBridge/ 配下を一覧・取得
bash /tmp/devbridge-work/scripts/cloud-bootstrap.sh drive ls
bash /tmp/devbridge-work/scripts/cloud-bootstrap.sh drive get _env/workspace-index.md

# パッチを outbox/ へ直接アップロード（--dispatch で即座に GitHub Actions 起動）
bash /tmp/devbridge-work/scripts/cloud-bootstrap.sh drive push DevBridge out.patch --dispatch

# 1時間限定・対象リポ限定の GitHub App トークンをメモリ上にセット（git push / gh pr create 可）
eval "$(bash /tmp/devbridge-work/scripts/cloud-bootstrap.sh gh-token DevBridge)"
```

---

`DevBridge/<repo>/snapshot/latest-main.zip`（および `manifest.json`）を添付して、`outbox/` へ投入できる `.patch` を生成させるための定番プロンプトです。

## 1. コード修正パッチ生成（基本テンプレート）

以下をコピーして `[依頼内容]` を埋めて使います。

```text
添付の `latest-main.zip` は Git リポジトリの最新 `main` ブランチのスナップショットです。
以下の依頼内容を実現する変更を作成し、**Git でそのまま適用可能な unified diff（`.patch` 形式）のみ**を出力してください。

### 依頼内容
[ここに実装・修正したい内容を記載]

### 出力ルール（厳守）
1. `diff --git a/<path> b/<path>` で始まる標準的な unified diff のみを 1 つのコードブロックで出力すること（前後の説明文は最小限）。
2. 新規ファイルは `--- /dev/null` / `+++ b/<path>` 形式で記述すること。
3. 既存のインデント・改行コード（LF）を維持し、変更箇所以外を書き換えないこと。
4. ファイル末尾の改行欠落や不正確なコンテキスト行を避け、`git apply --check` が通る正確なハンクヘッダを出力すること。
5. パッチ保存用の推奨ファイル名（例: `20261206-fix-login.patch`）を最後に 1 行で提案すること。
```

## 2. 運用フロー（3 ステップ）

1. **読み込み**: Google ドライブの `DevBridge/<repo>/snapshot/latest-main.zip` を Gemini / AI Studio に添付して上記プロンプトを実行。
2. **投入**: 出力された diff を `<name>.patch`（UTF-8 / LF）として保存し、`DevBridge/<repo>/outbox/` へアップロード。
3. **自動 PR 化**: 最大 5 分以内に GAS ポーラーが検知し、GitHub 上で自動 PR 作成＋CI 実行が行われます。
   - 失敗時は `DevBridge/<repo>/failed/<name>.patch.error.txt` に原因が出力されます。
   - コンフリクト時はローカルで `python scripts/apply_local_patch.py <name>.patch --repo <path>` を使って手動適用できます。

## 3. Antigravity 環境パックの同時読み込み（推奨）

`DevBridge/_env/antigravity-env-core.md`（必要なら `antigravity-env-skills.md` も）を `latest-main.zip` と**一緒に添付**すると、Antigravity 上のルール・思考圧縮・リファクタリング方針・導入済み効率化 CLI 群をそのまま再現できます。

- **更新コマンド（ローカル実行）**:
  ```powershell
  python scripts/devbridge.py env-pack --upload-root-id <DEVBRIDGE_ROOT_FOLDER_ID>
  ```
- **追加プロンプト例**:
  ```text
  あわせて添付した `antigravity-env-core.md` は私の Antigravity 環境ルールおよび導入済み CLI ツール一覧です。
  このルール（最小 LOC・重複排除・トークン効率重視）に従って設計・パッチ作成・コマンド提案を行ってください。
  ```

