import re
from urllib.parse import urlparse
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from pymongo.errors import DuplicateKeyError
from werkzeug.security import check_password_hash, generate_password_hash
from extensions import mongo
from models.user import User
from utils.db_init import build_user_doc

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _is_safe_redirect(target):
    """Allow only relative internal redirects to prevent open-redirect attacks."""
    if not target or not target.startswith("/") or target.startswith("//"):
        return False
    parsed = urlparse(target)
    return not parsed.scheme and not parsed.netloc


def _dashboard_url_for_user(user):
    """Return the home dashboard URL matching the user's role."""
    if user.is_admin:
        return url_for("admin.dashboard")
    return url_for("student.dashboard")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Register a new student account (always assigns the student role)."""
    if current_user.is_authenticated:
        return redirect(_dashboard_url_for_user(current_user))

    errors = {}
    form_email = ""

    if request.method == "POST":
        form_email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not form_email or not EMAIL_REGEX.match(form_email):
            errors["email"] = "Enter a valid email address."
        if len(password) < 8:
            errors["password"] = "Password must be at least 8 characters long."
        if password != confirm_password:
            errors["confirm_password"] = "Passwords do not match."

        if not errors and User.get_by_email(form_email):
            errors["email"] = "An account with this email is already registered."

        if not errors:
            # Always force role='student' on public registration
            user_doc = build_user_doc(
                email=form_email,
                password_hash=generate_password_hash(password),
                role="student",
                is_active=True,
            )
            try:
                mongo.db.users.insert_one(user_doc)
                flash("Registration successful! You can now sign in with your new account.", "success")
                return redirect(url_for("auth.login"))
            except DuplicateKeyError:
                errors["email"] = "An account with this email is already registered."

    return render_template("auth/register.html", errors=errors, email=form_email)


def _handle_login(admin_only=False):
    """Shared login handler for student/general and dedicated admin login pages."""
    if current_user.is_authenticated:
        return redirect(_dashboard_url_for_user(current_user))

    errors = {}
    form_email = ""
    template = "auth/admin_login.html" if admin_only else "auth/login.html"

    if request.method == "POST":
        form_email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not form_email:
            errors["email"] = "Enter your email address."
        if not password:
            errors["password"] = "Enter your password."

        if not errors:
            user = User.get_by_email(form_email)
            if not user or not check_password_hash(user.password_hash, password):
                errors["form"] = "Invalid email address or password."
            elif admin_only and not user.is_admin:
                errors["form"] = "Administrator privileges are required to sign in here."
            elif not user.is_active:
                errors["form"] = "This account has been deactivated. Contact an administrator."
            else:
                login_user(user)
                if user.must_reset_password and user.is_student:
                    flash(
                        "An administrator issued a temporary password for your account. Please set a new personal password now.",
                        "warning",
                    )
                    return redirect(url_for("student.account_settings"))
                flash("Signed in successfully.", "success")
                next_url = request.args.get("next")
                if _is_safe_redirect(next_url):
                    return redirect(next_url)
                return redirect(_dashboard_url_for_user(user))

    return render_template(template, errors=errors, email=form_email)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Sign in page for students (redirects authenticated users by role)."""
    return _handle_login(admin_only=False)


@auth_bp.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    """Dedicated sign in page for administrators."""
    return _handle_login(admin_only=True)


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    """Sign out the current user and redirect to the login page."""
    was_admin = current_user.is_admin
    logout_user()
    flash("You have been signed out.", "info")
    if was_admin:
        return redirect(url_for("auth.admin_login"))
    return redirect(url_for("auth.login"))
