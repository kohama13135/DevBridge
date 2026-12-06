# DevBridge

GitHub を唯一の正（SSOT）に保ったまま、Google ドライブを Gemini アプリ / Google AI Studio / Antigravity 間の受け渡しバスとして連携させる汎用双方向ブリッジです。

## ディレクトリ構成

```text
DevBridge/
├── templates/workflows/
│   ├── sync-drive-snapshot.yml   # GitHub -> Drive 自動スナップショット同期
│   └── apply-drive-patch.yml     # Drive .patch -> GitHub PR 自動作成
├── scripts/
│   ├── drive_api.py              # 標準ライブラリのみの Google Drive API v3 ヘルパー
│   ├── install_to_repo.py        # 任意のリポジトリへ 1 コマンドで導入/更新
│   └── apply_local_patch.py      # コンフリクト時のローカル適用フォールバック
├── gas/
│   └── Code.gs                   # 複数リポジトリ対応 GAS ポーラー（5分おき監視）
├── docs/
│   └── setup.md                  # 初回セットアップ & 新規リポジトリ追加手順
└── tests/
    └── test_devbridge.py         # ユニット & ローカル E2E テスト
```

## クイックスタート

1. **初回セットアップ**: [docs/setup.md](docs/setup.md) に沿って Google Cloud OAuth Refresh Token・Drive フォルダ・GAS を設定します。
2. **対象リポジトリへの導入（1 コマンド）**:
   ```bash
   python scripts/install_to_repo.py C:\path\to\your-repo
   ```
3. 対象リポジトリに GitHub Secrets を登録し、GAS の `REPO_MAP_JSON` に 1 行追加すれば連携開始です。

## テスト実行

```bash
python -B -m unittest discover -s tests -v
```
