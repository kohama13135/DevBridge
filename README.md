# DevBridge

GitHub を唯一の正（SSOT）に保ったまま、Google ドライブを Gemini アプリ / Google AI Studio / Antigravity 間の受け渡しバスとして連携させる汎用双方向ブリッジです。

## ディレクトリ構成

```text
DevBridge/
├── templates/workflows/
│   ├── sync-drive-snapshot.yml   # GitHub -> Drive 自動スナップショット同期
│   └── apply-drive-patch.yml     # Drive .patch -> GitHub PR 自動作成
├── scripts/
│   ├── devbridge.py              # 統合 CLI エントリポイント（各サブコマンドを統一実行）
│   ├── drive_api.py              # 標準ライブラリのみの Google Drive API v3 ヘルパー
│   ├── install_to_repo.py        # 任意のリポジトリへ導入/差分確認/アンインストール
│   ├── onboard_repo.py           # Drive フォルダ自動作成 & REPO_MAP_JSON 生成支援
│   ├── doctor.py                 # 導入状態・CLI・Secrets・ワークフロー健全性チェック
│   ├── refresh_token.py          # OAuth Refresh Token 再発行 & GitHub Secrets 一括更新
│   └── apply_local_patch.py      # コンフリクト時のローカル適用フォールバック
├── gas/
│   └── Code.gs                   # 複数リポジトリ対応 GAS ポーラー（5分おき監視）
├── docs/
│   ├── setup.md                  # 初回セットアップ & 新規リポジトリ追加手順
│   └── gemini-prompts.md         # Gemini / AI Studio 向け .patch 生成プロンプト集
└── tests/
    └── test_devbridge.py         # ユニット & ローカル E2E テスト
```

## クイックスタート

1. **初回セットアップ**: [docs/setup.md](docs/setup.md) に沿って Google Cloud OAuth Refresh Token・Drive フォルダ・GAS を設定します。
2. **対象リポジトリへの導入・更新・確認（1 コマンド）**:
   ```bash
   python scripts/devbridge.py install C:\path\to\your-repo          # 導入/更新
   python scripts/devbridge.py check C:\path\to\your-repo            # 差分・バージョン確認
   python scripts/devbridge.py uninstall C:\path\to\your-repo        # アンインストール
   ```
3. **新規リポジトリのオンボーディング補助**:
   ```bash
   python scripts/devbridge.py onboard --repo owner/your-repo --root-folder-id <DEVBRIDGE_ROOT_ID> --apply-snapshot-secret
   ```
   Drive フォルダ（`snapshot`/`outbox`/`processed`/`failed`）を自動作成し、GAS 用の `REPO_MAP_JSON` を出力します。
4. **ヘルスチェック & トークン更新**:
   ```bash
   python scripts/devbridge.py doctor --repo owner/your-repo
   python scripts/devbridge.py refresh-token --repos owner/your-repo
   ```
5. **Gemini / AI Studio での運用**: [docs/gemini-prompts.md](docs/gemini-prompts.md) のプロンプトで `.patch` を生成し、`outbox/` へアップロードします。

## テスト実行

```bash
python -B -m unittest discover -s tests -v
```
