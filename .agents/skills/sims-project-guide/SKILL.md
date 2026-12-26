---
name: sims-project-guide
description: >-
  Project handbook and architectural guide for the Student Information Management System (SIMS).
  Use when implementing, reviewing, or modifying Flask routes, MongoDB collections, auth rules,
  Jinja2 templates, or Tailwind CSS styling in this workspace.
---

# SIMS Project Guide

## 1. Project Overview & Roles
SIMS is an academic web application for centralizing student information, subjects, enrollments, and grades.
- **Student role:** Register account, manage permitted personal info (`contact_number`, `address`), browse available subjects, submit enrollment requests, track enrollment statuses (`Pending`, `Approved`, `Rejected`), and view own grades (read-only).
- **Admin role:** Manage student records and accounts (activate/deactivate, initiate password resets; never view actual passwords), manage subjects, approve/reject/manage enrollments, assign/update grades, and generate reports.

## 2. Technology Stack & Environment Constraints
- **Backend:** Python (global Windows interpreter, no virtual environment) + Flask (Blueprints).
- **Database:** MongoDB + `Flask-PyMongo`.
- **Auth & Security:** `Flask-Login` + `Werkzeug` (`generate_password_hash`, `check_password_hash`).
- **Frontend:** Server-rendered Jinja2 templates, HTML, vanilla JS (`static/js/main.js`), and Tailwind CSS v4 via `@tailwindcss/cli` (`npm` used only for CSS compilation).
- **Package installs:** Always use `python -m pip install <package>` for Python dependencies. Do not introduce React, Vue, Next.js, or Node.js backend frameworks.

## 3. Folder Structure
- `app.py` — Application factory (`create_app()`) and entry point.
- `config.py` — `Config` class reading `.env` via `python-dotenv`.
- `extensions.py` — Shared Flask extension instances (added in Phases 2–3).
- `decorators.py` — Backend role guards (`@admin_required`, `@student_required`).
- `models/` — Flask-Login user wrapper and data helpers.
- `routes/` — Flask Blueprints (`main.py`, `auth.py`, `student.py`, `admin.py`).
- `utils/` — Database index setup and admin seeding scripts.
- `templates/` — `base.html`, `layouts/` (`auth.html`, `_app_shell.html`, `student.html`, `admin.html`), `components/`, and module templates.
- `static/` — `src/input.css`, compiled `css/output.css`, and `js/main.js`.

## 4. Database Conventions (MongoDB)
Five core collections with `ObjectId` references (plus `counters` for sequential school IDs):
1. `users`: `_id`, `email` (unique), `password_hash`, `role` (`"student"` | `"admin"`), `is_active`, `must_reset_password`, `created_at`, `updated_at`.
2. `students`: `_id`, `user_id` (unique ref -> `users._id`), `student_id` (unique auto-generated school ID `<YY>-UR-<NNNN>`, e.g., `26-UR-0001`), `first_name`, `last_name`, `middle_name`, `contact_number`, `address`, `course`, `year_level`, `enrollment_status`, `created_at`, `updated_at`.
3. `subjects`: `_id`, `subject_code` (unique), `subject_name`, `description`, `units`, `is_available`, `created_at`, `updated_at`.
4. `enrollments`: `_id`, `student_id` (ref -> `students._id`), `subject_id` (ref -> `subjects._id`), `enrollment_status` (`"Pending"` | `"Approved"` | `"Rejected"`), `enrollment_date`, `created_at`, `updated_at`. Compound unique index on `(student_id, subject_id)`. Rejected requests may be re-submitted by the student (updating status back to `"Pending"`).
5. `grades`: `_id`, `student_id` (ref -> `students._id`), `subject_id` (ref -> `subjects._id`), `enrollment_id` (unique ref -> `enrollments._id`), `grade` (`1.00–5.00` scale), `remarks`, `updated_at`.

## 5. Confirmed Academic & Reporting Rules
- **Admin provisioning:** Initial Admin account is seeded via CLI (`python -m utils.seed_admin`).
- **Student IDs:** Auto-generated via `generate_student_id()` in `<YY>-UR-<NNNN>` format.
- **Grading scale:** `1.00–5.00`.
- **Reports:** Printable web views (with clean print CSS) for Student, Enrollment, and Grade reports.

## 6. Naming Conventions
- Python variables, functions, and MongoDB document fields: `snake_case`.
- URL paths and HTML template filenames: `kebab-case` or lowercase `snake_case` matching blueprint names.
- Blueprint names: `main`, `auth`, `student`, `admin`.

## 7. Authentication & Authorization Rules
- Always enforce role and ownership checks on the backend—never rely on hiding UI buttons.
- Registration always assigns `role = "student"`; students can never register as admins.
- Students may only read/update their own profile (only permitted personal fields) and view their own enrollments/grades.
- Never store or display plain-text passwords.

## 8. UI/UX Conventions (PSU-Inspired Design System)
- **Visual identity:** Minimalist, institutional Pangasinan State University (PSU) portal (`static/images/psu-logo.png`), blue-and-white dominant with Logo Yellow (`#FFE047`) used sparingly as an accent indicator only.
- **Typography:** `Inter` (`400`–`700`) loaded in `templates/base.html`.
- **Palette tokens (`static/src/input.css`):** Primary Blue (`#0A28DD`), Hover (`#0820B3`), Dark Navy (`#172554`), Light Blue (`#EEF2FF`), Background (`#F7F9FC`), White (`#FFFFFF`), Border (`#DDE3EE`), Accent Yellow (`#FFE047`).
- Inherit from `templates/base.html` and shared `templates/layouts/` (`auth.html`, `_app_shell.html`, `student.html`, `admin.html`)—never duplicate sidebar/topbar markup.
- Use shared component classes in `static/src/input.css` (`.card`, `.btn-primary`, `.btn-secondary`, `.btn-danger`, `.btn-sm`, `.form-input`, `.form-select`, `.table-card`, `.data-table`, `.badge-*`, `.empty-state`).
- Use consistent outline SVG icons (`aria-hidden="true"`); never use emojis as UI icons.
- Rebuild CSS after template/style changes with `npm run build:css`.

## 9. Development Workflow
- Work incrementally, one small phase/feature at a time.
- Explain changes and verify with tests/manual steps before moving to the next phase.
