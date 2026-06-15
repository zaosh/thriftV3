# qstar — Thrift Store Inventory System

Fast camera intake, barcode/label printing, POS checkout, returns & exchanges, and
analytics for a single physical store. Everything runs on one PC via Docker.

---

## Windows (Docker Desktop)

### 1. Install prerequisites
- **Docker Desktop for Windows** — https://www.docker.com/products/docker-desktop/
  Let the installer enable **WSL2** (it does this automatically). After installing,
  start Docker Desktop and wait until the whale icon shows **running**.
- **Git for Windows** (to clone) — https://git-scm.com/download/win

### 2. Get the code
```powershell
git clone https://github.com/zaosh/thriftV3
cd thriftV3
```
> Use `git clone` (not the ZIP download) so the Windows launchers get the correct
> line endings.

### 3. Install — run once (~10 min)
Double-click **`install.bat`**. It builds everything, generates secure secrets, sets up
the database, creates the login accounts, adds a **qstar** desktop shortcut, and opens
the app. During install you can optionally paste an **OpenAI API key** (CV auto-fill)
and your **label printer's IP**.

### 4. Daily use
Double-click the **qstar** desktop shortcut (or **`run.bat`**). The app opens at
**http://localhost**.

### Reboot survival
In Docker Desktop → **Settings → General**, keep **"Start Docker Desktop when you sign in"**
enabled (on by default). The app then comes back automatically after a restart.

---

## Linux

```bash
bash install.sh   # once (~10 min)
bash run.sh        # daily — or double-click the qstar launcher
```
To survive reboots: `sudo systemctl enable docker` (skip on Docker Desktop).

---

## First login

| User | Password | Role |
|------|----------|------|
| `admin` | `admin1234` | full access |
| `staff1` | `staff1234` | intake + checkout |

**Change these before real use:**
```
docker compose exec backend python manage.py change_password --username admin --password "YourNewPassword"
```

## Label printer
Point `PRINTER_HOST` in `.env` at your network (ZPL/Zebra-compatible) label printer, then
restart (`run.bat` / `run.sh`). Labels — including the barcode — print automatically at
intake. *(Network printers only; USB printers are not supported yet.)*

## Sample data (evaluation only)
The store starts **empty**. To load demo inventory for a trial:

- Windows (PowerShell):
  ```powershell
  docker compose run --rm --no-deps -v "${PWD}\scripts:/scripts" backend python /scripts/seed_db.py --with-demo
  ```
- Linux:
  ```bash
  docker compose run --rm --no-deps -v "$PWD/scripts:/scripts:z" backend python /scripts/seed_db.py --with-demo
  ```

## Stop / logs
```
docker compose stop      # pause (auto-restarts when Docker starts)
docker compose logs -f   # view logs
```
