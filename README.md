# Careflow Clinic OS

Careflow is an original clinic operations website and clinic management application built with a React frontend and Django backend. Its public home page introduces the clinic workspace, and staff sign in to role-based clinic workflows backed by a persistent SQLite database.

## Included workflows

- Patient registration, search, and editable patient records
- Appointment booking and status updates
- Check-in queue with visit stages and triage/consultation fields
- Invoice creation and payment recording
- Inventory management with received and dispensed stock movements
- Clinic dashboard, collections chart, low-stock summary, and daily service report
- Clinic profile settings and Django user administration
- Named staff accounts with server-enforced reception, clinician/doctor, nurse, cashier, laboratory, radiographer and pharmacy roles
- SMS message outbox with recipient validation, segment pricing and airtime ledger charges
- Mobile Money payer directory, airtime top-up ledger, subscription plan records and daily per-staff wallet charges

The sample data is fictional. Patient information is stored in the local SQLite database. Careflow records SMS messages in its outbox and confirmed Mobile Money payments in its ledger. It does not yet deliver SMS or initiate Mobile Money transactions because no provider credentials or payment gateway are connected. It also does not include a live Ministry of Health or DHIS2 connection or clinical decision support.

The public landing page includes FAQs, a demo access request form, and a clinic registration request form. Demo requests appear in the software owner portal. The owner provisions each request into a separate demo clinic. If SMTP is configured, Careflow emails the credentials to the requester; otherwise, the owner gets a one-time credential card to share manually. Every demo starts with the same fictional sample records, but all create, update, and delete actions remain inside that demo clinic. The owner portal is at `/owner` and accepts a Django superuser account. It can create clinic workspaces with a first clinic administrator, view and manage clinic users across the platform, review registration requests, and issue demo accounts. Clinic logins are separated at `/clinic/<clinic-slug>/login`; a clinic administrator can then create and manage accounts within that clinic. The owner is not included in clinic staff lists.

Clinic data is assigned to a clinic workspace and tenant-scoped on requests. Each demo account gets a separately seeded tenant with fictional records, so demo users can try the workflows without changing another demo workspace.

For local delivery, copy `backend/.env.example` to `backend/.env` and set your Brevo API key and verified sender address. Restart Django after changing it.

### Email delivery on Render

Use Brevo's HTTPS transactional email API. Add these variables to the **Django web service** under Render Dashboard → Environment. Keep the API key in Render's secret environment variable field; do not commit `backend/.env`.

```text
CAREFLOW_EMAIL_PROVIDER=brevo
CAREFLOW_BREVO_API_KEY=your Brevo API key
CAREFLOW_DEFAULT_FROM_EMAIL=your verified Brevo sender address
CAREFLOW_PUBLIC_URL=https://your-frontend.onrender.com
```

Verify the sender address in Brevo before provisioning demos. After saving the variables, redeploy or restart the Django service. The API call uses HTTPS, so it works on Render Free without SMTP ports.

## Run on a local machine

Use two terminals. Python 3.12+ and Node 20.19+ are required. Current Django 6 supports Python 3.12–3.14; Vite 8 requires Node 20.19+ or 22.12+.

### 1. Install and start Django

```sh
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo
python manage.py seed_clinic_setup
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8000
```

Choose a username and password for the clinic administrator when prompted. Open **Team & access** in Careflow to create staff accounts and assign roles. Staff sign in with their own username and password. The server limits each role to its clinic work areas. Django Admin remains available to the administrator for full account and system administration.

### 2. Install and start React

```sh
cd frontend
pnpm install
pnpm dev
```

Open `http://localhost:5173` and sign in with the administrator account you created in step 1. Vite proxies `/api` requests to Django.

## Deploy on Render

Careflow's `render.yaml` deploys one Docker web service that serves the built React app and Django API on the same origin, and uses PostgreSQL when `DATABASE_URL` is set. This keeps clinic login cookies and `/api` requests on one domain.

1. Push the repository to GitHub, then create a Render Postgres database. Choose the same region for the database and web service. Render Free Postgres is suitable for a temporary trial only: it expires after 30 days and is deleted after the grace period. Choose a paid database for data you need to keep.
2. In Render, choose **New → Blueprint**, connect the GitHub repository, and apply its `render.yaml`.
3. When prompted for environment variables, enter the Postgres **internal** connection URL as `DATABASE_URL`; the Brevo API key as `CAREFLOW_BREVO_API_KEY`; your verified sender as `CAREFLOW_DEFAULT_FROM_EMAIL`; and owner username, email, and password as `CAREFLOW_OWNER_USERNAME`, `CAREFLOW_OWNER_EMAIL`, and `CAREFLOW_OWNER_PASSWORD`. Keep the API key and owner password secret.
4. Render builds the React frontend into the Django image, runs migrations, creates the owner account once, and starts Gunicorn. Open the service's `onrender.com` URL, then sign in to `/owner` with the configured owner account.

The Blueprint uses a Free web service by default. Render free web services can sleep when idle; Free Postgres is temporary. Upgrade the database before relying on the service to retain clinic records.

To post the flexible wallet's daily charge automatically, schedule this command once per day in the clinic host's local timezone:

```sh
cd backend
./.venv/bin/python manage.py bill_daily_wallet
```

The command is safe to retry on the same date. An administrator can also post today's charge from **SMS & airtime**.

## Local database

By default Django creates `backend/careflow.sqlite3`. Set `CARE_FLOW_DB` to move it. `seed_demo` adds only fictional patient and visit data and exits without changes if patient records already exist. `seed_clinic_setup` safely adds example clinic catalogues, wards, and beds when missing. The **SMS & airtime** screen supports ClinicPro-style wallet plans, the 5,000 UGX minimum top-up, registered MTN/Airtel payers, daily per-staff wallet charges, and a priced local SMS outbox. Payments must first be completed with the provider; Careflow records the confirmation reference.

## Before a real clinic deployment

This is a runnable local MVP, not a production clinical records service. Before storing real patient records, configure HTTPS, a production secret key, a production database with backups, access roles and clinic-level isolation, audit logging, retention and recovery rules, and a privacy/security review for the clinic’s jurisdiction. `DEBUG` is enabled for local development by default; do not expose the development server to the public internet.
=======
# careflow

