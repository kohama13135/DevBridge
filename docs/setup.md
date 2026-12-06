# DevBridge Setup Guide

## 1. Create a GitHub App

1. GitHub **Settings -> Developer settings -> GitHub Apps -> New GitHub App**:
   - **GitHub App name**: e.g. `kohama-devbridge-broker`
   - **Webhook**: Uncheck Active
   - **Repository permissions**: `Contents: Read and write`, `Pull requests: Read and write` (`Metadata: Read-only` is added automatically)
   - **Where can this GitHub App be installed?**: `Only on this account`
2. Note the **App ID**.
3. Generate a private key (`.pem`), then convert PKCS#1 to `\n`-escaped PKCS#8 (required by GAS `Utilities.computeRsaSha256Signature`):
   ```bash
   uv run --with cryptography python -c '
   from cryptography.hazmat.primitives import serialization
   key = serialization.load_pem_private_key(open("app.private-key.pem", "rb").read(), password=None)
   pkcs8 = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
   print(pkcs8.strip().replace("\n", "\\n"))
   '
   ```
4. **Install App** on your account and select **Only select repositories** (allowlist). Note the **Installation ID** from the URL (`/settings/installations/<ID>`).

## 2. Configure GAS Script Properties

In Google Apps Script **Project Settings -> Script Properties**, set:

| Key | Value |
| --- | --- |
| `API_TOKEN` | Random 32+ byte secret shared with cloud Linux sessions |
| `GH_APP_ID` | GitHub App ID |
| `GH_APP_INSTALLATION_ID` | GitHub App Installation ID |
| `GH_APP_PRIVATE_KEY` | `\n`-escaped PKCS#8 PEM from step 1 |
| `REPO_MAP_JSON` | `{"DevBridge":"owner/DevBridge","MyApp":"owner/MyApp"}` |
| `RATE_LIMIT_MAX` | Optional (default `30` requests / 10 min) |

## 3. Push & Deploy GAS Web App

```bash
cd gas
clasp push --force
clasp deploy -i <DEPLOYMENT_ID> -d "DevBridge token broker"
```

If upgrading from the legacy Drive poller, run `removeLegacyTriggers()` once in the GAS editor to remove the old 5-minute `pollOutboxes` trigger.
