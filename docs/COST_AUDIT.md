# Laporan Audit Biaya FinOps & API Cost Gatekeeper (`dev-cost-guard`) — Lectryx

**Status Gatekeeper:** `HOLD_FOR_APPROVAL`

## Temuan Utama
- 🔴 **Railway** — Berbayar (tidak ada free tier permanen; trial \$5 lalu wajib kartu kredit & \$5/bln). Alternatif: **Docker + Gunicorn lokal**.
- 🟡 **Cloudflare R2** — Wajib kartu kredit/PayPal untuk aktivasi. Alternatif: **Local Disk Storage (`instance/uploads/`) / MinIO Docker**.
- 🟡 **Render Postgres / Supabase / Neon** — Free tier terbatas/expire 30 hari atau auto-pause 7 hari. Alternatif: **SQLite lokal (`instance/lectryx.db`) / PostgreSQL Docker lokal**.
- 🟡 **Resend** — Kuota 3.000 email/bln & butuh domain kustom. Alternatif: **In-App Notification Log**.
- 🟡 **Render** — Sleep 15 menit idle & ephemeral disk. Alternatif: **Docker + Gunicorn lokal**.
- 🟡 **Google Cloud OAuth & Classroom API** — Gratis tanpa billing, namun butuh setup OAuth Consent Screen. Alternatif: **Auth Email/Password lokal + impor CSV/ICS**.
- 🟢 **Inti Stack** (Python Flask, SQLAlchemy, Pydantic, APScheduler, Jinja2, Tailwind CSS, Alpine.js, HTMX, PWA) — 100% Gratis & Open-Source.
