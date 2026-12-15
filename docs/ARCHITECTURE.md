# Dokumen Arsitektur Sistem — Lectryx (Lecture + Matrix)

> **Disusun oleh:** Architect Agent (`dev-architect`)  
> **Dasar Referensi:** `docs/PRD.md` & Makalah Perancangan *Lectryx (Lecture + Matrix)* (Bab 2.3)

## 1. Tech Stack & Fallback Gratis
- **Backend:** Python 3.12+ + Flask (Application Factory + Blueprints), Pydantic v2, Flask-Login + Authlib (Google OAuth 2.0 read-only + local email/password fallback), Flask-WTF (CSRF), APScheduler, `csv` + `icalendar`, `google-api-python-client` (opsional via `.env`), Gunicorn.
- **Database:** PostgreSQL (produksi via `DATABASE_URL`) / SQLite (`instance/lectryx.db` fallback otomatis gratis) via Flask-SQLAlchemy & Flask-Migrate.
- **Storage:** Supabase Storage / Cloudflare R2 via `boto3` (opsional via `.env`) / Local Disk Storage (`instance/uploads/` fallback otomatis gratis).
- **Frontend:** Jinja2 + Tailwind CSS + Alpine.js + HTMX + PWA (`manifest.json`, `sw.js`).
- **Notifikasi:** In-App Notification Log (gratis) + Resend / SMTP (opsional via `.env`).
- **Deployment:** Docker + Gunicorn + Render/Railway + GitHub Actions CI/CD.

## 2. Skema Database (11 Tabel SQLAlchemy)
1. `users` (`id`, `name`, `email`, `nim`, `program_study`, `password_hash`, `google_id`, `avatar_url`, `onboarding_completed`, `created_at`)
2. `semesters` (`id`, `user_id`, `name`, `is_archived`, `created_at`)
3. `courses` (`id`, `semester_id`, `code`, `name`, `credits`, `room`, `lecturer`, `day_of_week`, `start_time`, `end_time`, `color_token`)
4. `attendances` (`id`, `course_id`, `meeting_no`, `status`, `checked_at`, unique `(course_id, meeting_no)`)
5. `schedule_change_logs` (`id`, `course_id`, `old_schedule`, `new_schedule`, `old_room`, `new_room`, `note`, `changed_at`)
6. `tasks` (`id`, `course_id`, `user_id`, `title`, `source`, `status`, `due_date`, `revision_log`, `subtask_id`, `external_id`, `created_at`)
7. `vault_items` (`id`, `course_id`, `meeting_no`, `title`, `item_type`, `file_path`, `file_name`, `external_url`, `markdown_content`, `tags`, `created_at`, `updated_at`)
8. `study_teams` (`id`, `semester_id`, `course_id`, `name`, `description`, `invite_token`, `docs_url`, `github_url`, `created_by`, `created_at`)
9. `study_team_members` (`id`, `team_id`, `user_id`, `role`, `joined_at`, unique `(team_id, user_id)`)
10. `team_subtasks` (`id`, `team_id`, `title`, `pic_user_id`, `due_date`, `weight`, `is_done`, `created_at`)
11. `notifications` (`id`, `user_id`, `category`, `title`, `message`, `is_read`, `created_at`)

## 3. Keputusan Cost Guard (`USE_FREE` — 100% Gratis & Open-Source)
- **Database:** SQLite lokal (`instance/lectryx.db`) sebagai default 100% gratis (kompatibel PostgreSQL Docker via `DATABASE_URL`).
- **File Storage:** Local Disk Storage (`instance/uploads/`) — tanpa Cloudflare R2 / Supabase Storage.
- **Notifikasi:** In-App Notification Log (`notifications` table) + APScheduler — tanpa Resend.
- **Autentikasi & Sync:** Flask-Login (Email/Password lokal) + Impor KRS `.csv`/`.ics` + Sync Google Classroom mode simulasi lokal (label `GCLASSROOM`) — tanpa kartu kredit / layanan cloud berbayar.
- **Deployment:** Docker + Gunicorn lokal + GitHub Actions CI (`pytest`).
