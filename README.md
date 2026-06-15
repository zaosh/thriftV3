# qstar — Thrift Store Inventory System

Fast camera intake, barcode/label printing, POS checkout, returns & exchanges, and
analytics for a single physical store. Everything runs on one PC via Docker.

## Requirements

- A PC (Linux recommended) with **Docker Engine + Docker Compose v2** installed and running.
  Install Docker: https://docs.docker.com/get-docker/

## Install (run once, ~10 min)

```bash
bash install.sh
```

This builds the app, generates secure database/app secrets, sets up the database,
creates the login accounts, and adds a desktop launcher.

During install you can optionally:
- paste an **OpenAI API key** to enable CV auto-fill at intake, and
- enter your **label printer's IP** so labels print automatically.

## Run (daily)

```bash
bash run.sh
```

…or double-click the **qstar** desktop launcher. Then open **http://localhost**

## First login

| User | Password | Role |
|------|----------|------|
| `admin` | `admin1234` | full access |
| `staff1` | `staff1234` | intake + checkout |

**Change these before real use:**

```bash
docker compose exec backend python manage.py change_password --username admin --password 'YourNewPassword'
```

## Label printer

Point `PRINTER_HOST` in `.env` at your network (ZPL/Zebra-compatible) label printer
and run `bash run.sh`. Labels — including the barcode — then print automatically at intake.

## Sample data (evaluation only)

The store starts **empty**. To load demo inventory for a trial:

```bash
docker compose run --rm --no-deps -v "$PWD/scripts:/scripts:z" backend python /scripts/seed_db.py --with-demo
```

## Stop / logs

```bash
docker compose stop      # pause (auto-restarts on reboot)
docker compose logs -f   # view logs
```

To survive a reboot, make sure Docker starts on boot:
`sudo systemctl enable docker` (skip on Docker Desktop — it manages its own autostart).
