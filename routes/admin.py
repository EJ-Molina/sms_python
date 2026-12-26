import math
import re
import secrets
from bson import ObjectId
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from gridfs import GridFS
from pymongo.errors import DuplicateKeyError
from werkzeug.security import generate_password_hash
from decorators import admin_required
from extensions import mongo
from utils.student_documents import (
    build_document_response,
    delete_student_documents,
    find_student_document,
    load_student_document,
)
from utils.db_init import (
    build_enrollment_doc,
    build_grade_doc,
    build_student_doc,
    build_subject_doc,
    build_user_doc,
    generate_student_id,
    utc_now,
)

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

YEAR_LEVEL_OPTIONS = ("1st Year", "2nd Year", "3rd Year", "4th Year")
STUDENT_STATUS_OPTIONS = ("Active", "Inactive", "Graduated", "Dropped")
ENROLLMENT_STATUS_OPTIONS = ("Pending", "Approved", "Rejected")
REMARK_OPTIONS = ("Passed", "Failed", "Incomplete", "Dropped")
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _to_object_id(value):
    """Convert a string to ObjectId if valid, otherwise return None."""
    return ObjectId(value) if value and ObjectId.is_valid(value) else None


def _build_lookup_maps(student_ids=None, subject_ids=None):
    """Fetch referenced students and subjects in bulk and return lookup dicts."""
    students_map = {}
    subjects_map = {}
    if student_ids:
        for doc in mongo.db.students.find({"_id": {"$in": list(student_ids)}}):
            students_map[doc["_id"]] = doc
    if subject_ids:
        for doc in mongo.db.subjects.find({"_id": {"$in": list(subject_ids)}}):
            subjects_map[doc["_id"]] = doc
    return students_map, subjects_map


def _full_name(student):
    """Format a student document's full name consistently."""
    if not student:
        return "Unknown Student"
    parts = [student.get("first_name", ""), student.get("middle_name", ""), student.get("last_name", "")]
    return " ".join(part for part in parts if part).strip()


# ---------------------------------------------------------------------------
# 1. Dashboard
# ---------------------------------------------------------------------------
@admin_bp.route("/dashboard")
@login_required
@admin_required
def dashboard():
    """Display system-wide counts and recent pending enrollment requests."""
    stats = {
        "total_students": mongo.db.students.count_documents({}),
        "total_student_accounts": mongo.db.users.count_documents({"role": "student"}),
        "available_subjects": mongo.db.subjects.count_documents({"is_available": True}),
        "total_subjects": mongo.db.subjects.count_documents({}),
        "total_enrollments": mongo.db.enrollments.count_documents({}),
        "pending_enrollments": mongo.db.enrollments.count_documents({"enrollment_status": "Pending"}),
        "approved_enrollments": mongo.db.enrollments.count_documents({"enrollment_status": "Approved"}),
        "rejected_enrollments": mongo.db.enrollments.count_documents({"enrollment_status": "Rejected"}),
        "total_grades": mongo.db.grades.count_documents({}),
    }

    pending_docs = list(
        mongo.db.enrollments.find({"enrollment_status": "Pending"})
        .sort("created_at", -1)
        .limit(8)
    )
    students_map, subjects_map = _build_lookup_maps(
        {item["student_id"] for item in pending_docs},
        {item["subject_id"] for item in pending_docs},
    )

    recent_pending = []
    for item in pending_docs:
        student = students_map.get(item["student_id"])
        subject = subjects_map.get(item["subject_id"])
        recent_pending.append(
            {
                "id": str(item["_id"]),
                "student_oid": str(student["_id"]) if student else "",
                "student_id": student["student_id"] if student else "-",
                "student_name": _full_name(student),
                "subject_code": subject["subject_code"] if subject else "-",
                "subject_name": subject["subject_name"] if subject else "Removed Subject",
                "enrollment_date": item.get("enrollment_date"),
            }
        )

    return render_template(
        "admin/dashboard.html",
        user=current_user,
        stats=stats,
        recent_pending=recent_pending,
    )


# ---------------------------------------------------------------------------
# 2. Student Record Management & Search / Filtering
# ---------------------------------------------------------------------------
@admin_bp.route("/students")
@login_required
@admin_required
def students():
    """List student records with search (name/ID) and filtering (course/year level)."""
    search_query = request.args.get("q", "").strip()
    selected_course = request.args.get("course", "").strip()
    selected_year = request.args.get("year_level", "").strip()

    query = {}
    if search_query:
        escaped = re.escape(search_query)
        query["$or"] = [
            {"student_id": {"$regex": escaped, "$options": "i"}},
            {"first_name": {"$regex": escaped, "$options": "i"}},
            {"middle_name": {"$regex": escaped, "$options": "i"}},
            {"last_name": {"$regex": escaped, "$options": "i"}},
        ]
    if selected_course:
        query["course"] = selected_course
    if selected_year:
        query["year_level"] = selected_year

    student_list = list(mongo.db.students.find(query).sort("student_id", 1))
    courses = sorted(
        {c for c in mongo.db.students.distinct("course") if isinstance(c, str) and c.strip()}
    )

    return render_template(
        "admin/students/list.html",
        students=student_list,
        courses=courses,
        year_levels=YEAR_LEVEL_OPTIONS,
        search_query=search_query,
        selected_course=selected_course,
        selected_year=selected_year,
    )


def _validate_student_profile_form(form):
    """Validate and normalize shared student profile fields for add/edit forms."""
    data = {
        "first_name": form.get("first_name", "").strip(),
        "middle_name": form.get("middle_name", "").strip(),
        "last_name": form.get("last_name", "").strip(),
        "contact_number": form.get("contact_number", "").strip(),
        "address": form.get("address", "").strip(),
        "course": form.get("course", "").strip(),
        "year_level": form.get("year_level", "").strip(),
        "enrollment_status": form.get("enrollment_status", "").strip(),
    }
    errors = {}
    if not data["first_name"]:
        errors["first_name"] = "First name is required."
    if not data["last_name"]:
        errors["last_name"] = "Last name is required."
    if not data["contact_number"]:
        errors["contact_number"] = "Contact number is required."
    if not data["address"]:
        errors["address"] = "Address is required."
    if not data["course"]:
        errors["course"] = "Course / degree program is required."
    if data["year_level"] not in YEAR_LEVEL_OPTIONS:
        errors["year_level"] = "Select a valid year level."
    if data["enrollment_status"] not in STUDENT_STATUS_OPTIONS:
        errors["enrollment_status"] = "Select a valid enrollment status."
    return data, errors


@admin_bp.route("/students/add", methods=["GET", "POST"])
@login_required
@admin_required
def add_student():
    """Create a new student user account and student profile together."""
    errors = {}
    form_data = {
        "email": "",
        "first_name": "",
        "middle_name": "",
        "last_name": "",
        "contact_number": "",
        "address": "",
        "course": "",
        "year_level": "",
        "enrollment_status": "Active",
    }

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        initial_password = request.form.get("initial_password", "")
        form_data, errors = _validate_student_profile_form(request.form)
        form_data["email"] = email

        if not email or not EMAIL_REGEX.match(email):
            errors["email"] = "Enter a valid email address."
        elif mongo.db.users.find_one({"email": email}):
            errors["email"] = "An account with this email already exists."

        if len(initial_password) < 8:
            errors["initial_password"] = "Initial password must be at least 8 characters."

        if not errors:
            user_doc = build_user_doc(
                email=form_data["email"],
                password_hash=generate_password_hash(initial_password),
                role="student",
                is_active=True,
                must_reset_password=True,
            )
            user_res = None
            try:
                user_res = mongo.db.users.insert_one(user_doc)
                generated_id = generate_student_id()
                student_doc = build_student_doc(
                    user_id=user_res.inserted_id,
                    student_id=generated_id,
                    first_name=form_data["first_name"],
                    last_name=form_data["last_name"],
                    middle_name=form_data["middle_name"],
                    contact_number=form_data["contact_number"],
                    address=form_data["address"],
                    course=form_data["course"].upper(),
                    year_level=form_data["year_level"],
                    enrollment_status=form_data["enrollment_status"],
                )
                student_res = mongo.db.students.insert_one(student_doc)
                flash(
                    f"Student record created with ID {generated_id}.",
                    "success",
                )
                return redirect(url_for("admin.student_detail", student_oid=str(student_res.inserted_id)))
            except DuplicateKeyError:
                if user_res is not None:
                    mongo.db.users.delete_one({"_id": user_res.inserted_id})
                errors["email"] = "A duplicate email or student ID conflict occurred."

    return render_template(
        "admin/students/form.html",
        mode="add",
        errors=errors,
        form_data=form_data,
        year_levels=YEAR_LEVEL_OPTIONS,
        status_options=STUDENT_STATUS_OPTIONS,
    )


@admin_bp.route("/students/<student_oid>")
@login_required
@admin_required
def student_detail(student_oid):
    """Display full student profile, account status, enrollments, and grades."""
    oid = _to_object_id(student_oid)
    student = mongo.db.students.find_one({"_id": oid}) if oid else None
    if not student:
        flash("Student record not found.", "danger")
        return redirect(url_for("admin.students"))

    account = mongo.db.users.find_one({"_id": student["user_id"]})
    documents = list(
        mongo.db["fs.files"].find({"metadata.student_id": student["_id"]}).sort("uploadDate", -1)
    )
    enrollment_docs = list(
        mongo.db.enrollments.find({"student_id": student["_id"]}).sort("updated_at", -1)
    )
    grade_docs = list(mongo.db.grades.find({"student_id": student["_id"]}))
    grades_by_enrollment = {g["enrollment_id"]: g for g in grade_docs}

    _, subjects_map = _build_lookup_maps(subject_ids={e["subject_id"] for e in enrollment_docs})

    enrollments_view = []
    for enr in enrollment_docs:
        subject = subjects_map.get(enr["subject_id"])
        grade_doc = grades_by_enrollment.get(enr["_id"])
        enrollments_view.append(
            {
                "id": str(enr["_id"]),
                "subject_code": subject["subject_code"] if subject else "-",
                "subject_name": subject["subject_name"] if subject else "Removed Subject",
                "units": subject.get("units", "-") if subject else "-",
                "enrollment_status": enr.get("enrollment_status", "Pending"),
                "enrollment_date": enr.get("enrollment_date"),
                "grade": grade_doc.get("grade") if grade_doc else None,
                "remarks": grade_doc.get("remarks", "") if grade_doc else "",
            }
        )

    return render_template(
        "admin/students/detail.html",
        student=student,
        account=account,
        enrollments=enrollments_view,
        documents=documents,
    )


@admin_bp.route("/students/<student_oid>/documents/<document_id>/download")
@login_required
@admin_required
def download_student_document(student_oid, document_id):
    """Allow admins to download a document belonging to the selected student."""
    student_id = _to_object_id(student_oid)
    document = load_student_document(mongo.db, document_id, student_id)
    if not student_id or not document:
        abort(404)

    return build_document_response(document, as_attachment=True)


@admin_bp.route("/students/<student_oid>/documents/<document_id>/view")
@login_required
@admin_required
def view_student_document(student_oid, document_id):
    """Allow admins to preview a document belonging to the selected student."""
    student_id = _to_object_id(student_oid)
    document = load_student_document(mongo.db, document_id, student_id)
    if not student_id or not document:
        abort(404)

    return build_document_response(document, as_attachment=False)


@admin_bp.route(
    "/students/<student_oid>/documents/<document_id>/delete",
    methods=["POST"],
)
@login_required
@admin_required
def delete_student_document(student_oid, document_id):
    """Allow admins to delete documents belonging to the selected student."""
    student_id = _to_object_id(student_oid)
    document = find_student_document(mongo.db, document_id, student_id)
    if not student_id or not document:
        abort(404)

    GridFS(mongo.db).delete(ObjectId(document_id))
    flash("Student document deleted.", "success")
    return redirect(url_for("admin.student_detail", student_oid=student_oid))


@admin_bp.route("/students/<student_oid>/edit", methods=["GET", "POST"])
@login_required
@admin_required
def edit_student(student_oid):
    """Edit a student's personal and official academic information."""
    oid = _to_object_id(student_oid)
    student = mongo.db.students.find_one({"_id": oid}) if oid else None
    if not student:
        flash("Student record not found.", "danger")
        return redirect(url_for("admin.students"))

    errors = {}
    form_data = {
        "first_name": student.get("first_name", ""),
        "middle_name": student.get("middle_name", ""),
        "last_name": student.get("last_name", ""),
        "contact_number": student.get("contact_number", ""),
        "address": student.get("address", ""),
        "course": student.get("course", ""),
        "year_level": student.get("year_level", ""),
        "enrollment_status": student.get("enrollment_status", "Active"),
    }

    if request.method == "POST":
        form_data, errors = _validate_student_profile_form(request.form)

        if not errors:
            mongo.db.students.update_one(
                {"_id": student["_id"]},
                {
                    "$set": {
                        "first_name": form_data["first_name"],
                        "middle_name": form_data["middle_name"],
                        "last_name": form_data["last_name"],
                        "contact_number": form_data["contact_number"],
                        "address": form_data["address"],
                        "course": form_data["course"].upper(),
                        "year_level": form_data["year_level"],
                        "enrollment_status": form_data["enrollment_status"],
                        "updated_at": utc_now(),
                    }
                },
            )
            flash("Student record updated.", "success")
            return redirect(url_for("admin.student_detail", student_oid=student_oid))

    return render_template(
        "admin/students/form.html",
        mode="edit",
        student=student,
        errors=errors,
        form_data=form_data,
        year_levels=YEAR_LEVEL_OPTIONS,
        status_options=STUDENT_STATUS_OPTIONS,
    )


@admin_bp.route("/students/<student_oid>/delete", methods=["POST"])
@login_required
@admin_required
def delete_student(student_oid):
    """Delete a student record along with its enrollments, grades, and student login account."""
    oid = _to_object_id(student_oid)
    student = mongo.db.students.find_one({"_id": oid}) if oid else None
    if not student:
        flash("Student record not found.", "danger")
        return redirect(url_for("admin.students"))

    delete_student_documents(mongo.db, student["_id"])
    mongo.db.grades.delete_many({"student_id": student["_id"]})
    mongo.db.enrollments.delete_many({"student_id": student["_id"]})
    mongo.db.students.delete_one({"_id": student["_id"]})
    mongo.db.users.delete_one({"_id": student["user_id"], "role": "student"})

    flash(f"Student record {student['student_id']} and related records were deleted.", "info")
    return redirect(url_for("admin.students"))


# ---------------------------------------------------------------------------
# 3. Student Account Management
# ---------------------------------------------------------------------------
@admin_bp.route("/accounts")
@login_required
@admin_required
def accounts():
    """View registered student accounts, activation state, and password reset actions."""
    search_query = request.args.get("q", "").strip()
    user_query = {"role": "student"}
    if search_query:
        user_query["email"] = {"$regex": re.escape(search_query), "$options": "i"}

    user_docs = list(mongo.db.users.find(user_query).sort("created_at", -1))
    user_ids = [u["_id"] for u in user_docs]
    student_by_user = {}
    if user_ids:
        for stu in mongo.db.students.find({"user_id": {"$in": user_ids}}):
            student_by_user[stu["user_id"]] = stu

    account_rows = []
    for u in user_docs:
        stu = student_by_user.get(u["_id"])
        account_rows.append(
            {
                "user_id": str(u["_id"]),
                "email": u["email"],
                "is_active": bool(u.get("is_active", True)),
                "must_reset_password": bool(u.get("must_reset_password", False)),
                "created_at": u.get("created_at"),
                "student_oid": str(stu["_id"]) if stu else None,
                "student_id": stu["student_id"] if stu else None,
                "student_name": _full_name(stu) if stu else "Profile Not Submitted",
            }
        )

    return render_template(
        "admin/accounts.html",
        accounts=account_rows,
        search_query=search_query,
    )


@admin_bp.route("/accounts/<user_id>/toggle-active", methods=["POST"])
@login_required
@admin_required
def toggle_account_active(user_id):
    """Activate or deactivate a student login account."""
    oid = _to_object_id(user_id)
    user_doc = mongo.db.users.find_one({"_id": oid, "role": "student"}) if oid else None
    if not user_doc:
        flash("Student account not found.", "danger")
        return redirect(url_for("admin.accounts"))

    new_state = not bool(user_doc.get("is_active", True))
    mongo.db.users.update_one(
        {"_id": user_doc["_id"]},
        {"$set": {"is_active": new_state, "updated_at": utc_now()}},
    )
    status_word = "activated" if new_state else "deactivated"
    flash(f"Account {user_doc['email']} has been {status_word}.", "success")
    return redirect(url_for("admin.accounts"))


@admin_bp.route("/accounts/<user_id>/reset-password", methods=["POST"])
@login_required
@admin_required
def reset_account_password(user_id):
    """Set a temporary password hash for a student account without exposing any prior password."""
    oid = _to_object_id(user_id)
    user_doc = mongo.db.users.find_one({"_id": oid, "role": "student"}) if oid else None
    if not user_doc:
        flash("Student account not found.", "danger")
        return redirect(url_for("admin.accounts"))

    temp_password = secrets.token_urlsafe(8)
    mongo.db.users.update_one(
        {"_id": user_doc["_id"]},
        {
            "$set": {
                "password_hash": generate_password_hash(temp_password),
                "must_reset_password": True,
                "updated_at": utc_now(),
            }
        },
    )
    flash(
        f"Password reset for {user_doc['email']}. Temporary password (shown once): {temp_password}",
        "warning",
    )
    return redirect(url_for("admin.accounts"))


# ---------------------------------------------------------------------------
# 4. Subject Management
# ---------------------------------------------------------------------------
@admin_bp.route("/subjects")
@login_required
@admin_required
def subjects():
    """List all subjects with search and availability filters."""
    search_query = request.args.get("q", "").strip()
    availability = request.args.get("available", "all").strip()

    query = {}
    if search_query:
        escaped = re.escape(search_query)
        query["$or"] = [
            {"subject_code": {"$regex": escaped, "$options": "i"}},
            {"subject_name": {"$regex": escaped, "$options": "i"}},
        ]
    if availability == "yes":
        query["is_available"] = True
    elif availability == "no":
        query["is_available"] = False

    subject_list = list(mongo.db.subjects.find(query).sort("subject_code", 1))
    return render_template(
        "admin/subjects/list.html",
        subjects=subject_list,
        search_query=search_query,
        availability=availability,
    )


def _validate_subject_form(form):
    """Validate and normalize subject form inputs."""
    errors = {}
    data = {
        "subject_code": form.get("subject_code", "").strip().upper(),
        "subject_name": form.get("subject_name", "").strip(),
        "description": form.get("description", "").strip(),
        "units_raw": form.get("units", "").strip(),
        "is_available": form.get("is_available") == "on",
    }

    if not data["subject_code"]:
        errors["subject_code"] = "Subject code is required."
    if not data["subject_name"]:
        errors["subject_name"] = "Subject name is required."

    units = None
    try:
        units = int(data["units_raw"])
        if units < 1 or units > 12:
            errors["units"] = "Units must be between 1 and 12."
    except ValueError:
        errors["units"] = "Enter a valid whole number of units."

    data["units"] = units if units is not None else data["units_raw"]
    return data, errors


@admin_bp.route("/subjects/add", methods=["GET", "POST"])
@login_required
@admin_required
def add_subject():
    """Create a new subject offering."""
    errors = {}
    form_data = {
        "subject_code": "",
        "subject_name": "",
        "description": "",
        "units": 3,
        "is_available": True,
    }

    if request.method == "POST":
        form_data, errors = _validate_subject_form(request.form)
        if not errors and mongo.db.subjects.find_one({"subject_code": form_data["subject_code"]}):
            errors["subject_code"] = "A subject with this code already exists."

        if not errors:
            subject_doc = build_subject_doc(
                subject_code=form_data["subject_code"],
                subject_name=form_data["subject_name"],
                description=form_data["description"],
                units=form_data["units"],
                is_available=form_data["is_available"],
            )
            try:
                mongo.db.subjects.insert_one(subject_doc)
                flash(f"Subject {form_data['subject_code']} created.", "success")
                return redirect(url_for("admin.subjects"))
            except DuplicateKeyError:
                errors["subject_code"] = "A subject with this code already exists."

    return render_template(
        "admin/subjects/form.html",
        mode="add",
        errors=errors,
        form_data=form_data,
    )


@admin_bp.route("/subjects/<subject_id>/edit", methods=["GET", "POST"])
@login_required
@admin_required
def edit_subject(subject_id):
    """Update an existing subject's details and availability."""
    oid = _to_object_id(subject_id)
    subject = mongo.db.subjects.find_one({"_id": oid}) if oid else None
    if not subject:
        flash("Subject not found.", "danger")
        return redirect(url_for("admin.subjects"))

    errors = {}
    form_data = {
        "subject_code": subject.get("subject_code", ""),
        "subject_name": subject.get("subject_name", ""),
        "description": subject.get("description", ""),
        "units": subject.get("units", 3),
        "is_available": bool(subject.get("is_available", True)),
    }

    if request.method == "POST":
        form_data, errors = _validate_subject_form(request.form)
        if not errors:
            conflict = mongo.db.subjects.find_one(
                {"subject_code": form_data["subject_code"], "_id": {"$ne": subject["_id"]}}
            )
            if conflict:
                errors["subject_code"] = "Another subject already uses this code."

        if not errors:
            try:
                mongo.db.subjects.update_one(
                    {"_id": subject["_id"]},
                    {
                        "$set": {
                            "subject_code": form_data["subject_code"],
                            "subject_name": form_data["subject_name"],
                            "description": form_data["description"],
                            "units": form_data["units"],
                            "is_available": form_data["is_available"],
                            "updated_at": utc_now(),
                        }
                    },
                )
                flash(f"Subject {form_data['subject_code']} updated.", "success")
                return redirect(url_for("admin.subjects"))
            except DuplicateKeyError:
                errors["subject_code"] = "Another subject already uses this code."

    return render_template(
        "admin/subjects/form.html",
        mode="edit",
        subject=subject,
        errors=errors,
        form_data=form_data,
    )


@admin_bp.route("/subjects/<subject_id>/toggle", methods=["POST"])
@login_required
@admin_required
def toggle_subject_availability(subject_id):
    """Quickly open or close a subject for student enrollment."""
    oid = _to_object_id(subject_id)
    subject = mongo.db.subjects.find_one({"_id": oid}) if oid else None
    if not subject:
        flash("Subject not found.", "danger")
        return redirect(url_for("admin.subjects"))

    new_available = not bool(subject.get("is_available", False))
    mongo.db.subjects.update_one(
        {"_id": subject["_id"]},
        {"$set": {"is_available": new_available, "updated_at": utc_now()}},
    )
    state_label = "available" if new_available else "unavailable"
    flash(f"{subject['subject_code']} is now {state_label} for enrollment.", "success")
    return redirect(url_for("admin.subjects"))


@admin_bp.route("/subjects/<subject_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_subject(subject_id):
    """Delete a subject only if no enrollments reference it."""
    oid = _to_object_id(subject_id)
    subject = mongo.db.subjects.find_one({"_id": oid}) if oid else None
    if not subject:
        flash("Subject not found.", "danger")
        return redirect(url_for("admin.subjects"))

    if mongo.db.enrollments.count_documents({"subject_id": subject["_id"]}) > 0:
        flash(
            f"Cannot delete {subject['subject_code']} because students have enrollment records for it. Mark it unavailable instead.",
            "warning",
        )
        return redirect(url_for("admin.subjects"))

    mongo.db.subjects.delete_one({"_id": subject["_id"]})
    flash(f"Subject {subject['subject_code']} deleted.", "info")
    return redirect(url_for("admin.subjects"))


# ---------------------------------------------------------------------------
# 5. Enrollment Management
# ---------------------------------------------------------------------------
@admin_bp.route("/enrollments")
@login_required
@admin_required
def enrollments():
    """List and filter all student enrollment requests and records."""
    selected_status = request.args.get("status", "All").strip()
    if selected_status not in ("All",) + ENROLLMENT_STATUS_OPTIONS:
        selected_status = "All"

    search_query = request.args.get("q", "").strip()

    query = {}
    if selected_status != "All":
        query["enrollment_status"] = selected_status

    enrollment_docs = list(mongo.db.enrollments.find(query).sort("updated_at", -1))
    students_map, subjects_map = _build_lookup_maps(
        {item["student_id"] for item in enrollment_docs},
        {item["subject_id"] for item in enrollment_docs},
    )

    records = []
    search_lower = search_query.lower()
    for item in enrollment_docs:
        student = students_map.get(item["student_id"])
        subject = subjects_map.get(item["subject_id"])
        student_id_str = student["student_id"] if student else "-"
        student_name = _full_name(student)
        subject_code = subject["subject_code"] if subject else "-"
        subject_name = subject["subject_name"] if subject else "Removed Subject"

        if search_lower:
            haystack = f"{student_id_str} {student_name} {subject_code} {subject_name}".lower()
            if search_lower not in haystack:
                continue

        records.append(
            {
                "id": str(item["_id"]),
                "student_oid": str(student["_id"]) if student else "",
                "student_id": student_id_str,
                "student_name": student_name,
                "subject_code": subject_code,
                "subject_name": subject_name,
                "units": subject.get("units", "-") if subject else "-",
                "enrollment_status": item.get("enrollment_status", "Pending"),
                "enrollment_date": item.get("enrollment_date"),
            }
        )

    return render_template(
        "admin/enrollments/list.html",
        records=records,
        selected_status=selected_status,
        status_filters=("All",) + ENROLLMENT_STATUS_OPTIONS,
        search_query=search_query,
    )


@admin_bp.route("/enrollments/add", methods=["GET", "POST"])
@login_required
@admin_required
def add_enrollment():
    """Manually create an enrollment record for a student and subject."""
    students_list = list(mongo.db.students.find().sort("student_id", 1))
    subjects_list = list(mongo.db.subjects.find().sort("subject_code", 1))
    errors = {}
    form_data = {
        "student_oid": "",
        "subject_id": "",
        "enrollment_status": "Approved",
    }

    if request.method == "POST":
        form_data["student_oid"] = request.form.get("student_oid", "").strip()
        form_data["subject_id"] = request.form.get("subject_id", "").strip()
        form_data["enrollment_status"] = request.form.get("enrollment_status", "Approved").strip()

        stu_oid = _to_object_id(form_data["student_oid"])
        sub_oid = _to_object_id(form_data["subject_id"])
        student = mongo.db.students.find_one({"_id": stu_oid}) if stu_oid else None
        subject = mongo.db.subjects.find_one({"_id": sub_oid}) if sub_oid else None

        if not student:
            errors["student_oid"] = "Select a valid student."
        if not subject:
            errors["subject_id"] = "Select a valid subject."
        if form_data["enrollment_status"] not in ENROLLMENT_STATUS_OPTIONS:
            errors["enrollment_status"] = "Select a valid enrollment status."

        if not errors:
            existing = mongo.db.enrollments.find_one(
                {"student_id": student["_id"], "subject_id": subject["_id"]}
            )
            if existing:
                errors["subject_id"] = (
                    f"{student['student_id']} already has a {existing['enrollment_status']} enrollment record for {subject['subject_code']}."
                )

        if not errors:
            doc = build_enrollment_doc(
                student_id=student["_id"],
                subject_id=subject["_id"],
                enrollment_status=form_data["enrollment_status"],
            )
            try:
                mongo.db.enrollments.insert_one(doc)
                flash(
                    f"Enrollment added: {student['student_id']} -> {subject['subject_code']} ({form_data['enrollment_status']}).",
                    "success",
                )
                return redirect(url_for("admin.enrollments"))
            except DuplicateKeyError:
                errors["subject_id"] = "Duplicate enrollment record already exists."

    return render_template(
        "admin/enrollments/form.html",
        students=students_list,
        subjects=subjects_list,
        status_options=ENROLLMENT_STATUS_OPTIONS,
        form_data=form_data,
        errors=errors,
    )


@admin_bp.route("/enrollments/<enrollment_id>/status", methods=["POST"])
@login_required
@admin_required
def update_enrollment_status(enrollment_id):
    """Approve, reject, or update an enrollment record's status."""
    oid = _to_object_id(enrollment_id)
    new_status = request.form.get("enrollment_status", "").strip()
    next_url = request.form.get("next", "")

    if not oid or new_status not in ENROLLMENT_STATUS_OPTIONS:
        flash("Invalid enrollment update request.", "danger")
        return redirect(url_for("admin.enrollments"))

    enrollment = mongo.db.enrollments.find_one({"_id": oid})
    if not enrollment:
        flash("Enrollment record not found.", "danger")
        return redirect(url_for("admin.enrollments"))

    if new_status != "Approved" and mongo.db.grades.count_documents({"enrollment_id": enrollment["_id"]}) > 0:
        flash(
            "Cannot change status of an enrollment that already has a recorded grade. Remove the enrollment first if needed.",
            "warning",
        )
        if next_url == "student_detail":
            return redirect(url_for("admin.student_detail", student_oid=str(enrollment["student_id"])))
        return redirect(url_for("admin.enrollments"))

    mongo.db.enrollments.update_one(
        {"_id": enrollment["_id"]},
        {"$set": {"enrollment_status": new_status, "updated_at": utc_now()}},
    )
    flash(f"Enrollment status updated to {new_status}.", "success")

    if next_url == "dashboard":
        return redirect(url_for("admin.dashboard"))
    if next_url == "student_detail":
        return redirect(url_for("admin.student_detail", student_oid=str(enrollment["student_id"])))
    return redirect(url_for("admin.enrollments"))


@admin_bp.route("/enrollments/<enrollment_id>/delete", methods=["POST"])
@login_required
@admin_required
def delete_enrollment(enrollment_id):
    """Remove an enrollment record and any grade linked to it."""
    oid = _to_object_id(enrollment_id)
    enrollment = mongo.db.enrollments.find_one({"_id": oid}) if oid else None
    if not enrollment:
        flash("Enrollment record not found.", "danger")
        return redirect(url_for("admin.enrollments"))

    mongo.db.grades.delete_many({"enrollment_id": enrollment["_id"]})
    mongo.db.enrollments.delete_one({"_id": enrollment["_id"]})
    flash("Enrollment record removed.", "info")

    if request.form.get("next") == "student_detail":
        return redirect(url_for("admin.student_detail", student_oid=str(enrollment["student_id"])))
    return redirect(url_for("admin.enrollments"))


# ---------------------------------------------------------------------------
# 6. Grade Management (1.00 - 5.00 scale)
# ---------------------------------------------------------------------------
@admin_bp.route("/grades")
@login_required
@admin_required
def grades():
    """List approved enrollments along with their assigned grades for easy entry/editing."""
    search_query = request.args.get("q", "").strip()
    filter_state = request.args.get("state", "all").strip()

    approved_docs = list(
        mongo.db.enrollments.find({"enrollment_status": "Approved"}).sort("updated_at", -1)
    )
    students_map, subjects_map = _build_lookup_maps(
        {item["student_id"] for item in approved_docs},
        {item["subject_id"] for item in approved_docs},
    )
    grade_docs = mongo.db.grades.find(
        {"enrollment_id": {"$in": [item["_id"] for item in approved_docs]}}
    )
    grades_by_enrollment = {g["enrollment_id"]: g for g in grade_docs}

    rows = []
    search_lower = search_query.lower()
    for item in approved_docs:
        student = students_map.get(item["student_id"])
        subject = subjects_map.get(item["subject_id"])
        grade_doc = grades_by_enrollment.get(item["_id"])

        if filter_state == "graded" and not grade_doc:
            continue
        if filter_state == "ungraded" and grade_doc:
            continue

        student_id_str = student["student_id"] if student else "-"
        student_name = _full_name(student)
        subject_code = subject["subject_code"] if subject else "-"
        subject_name = subject["subject_name"] if subject else "Removed Subject"

        if search_lower:
            haystack = f"{student_id_str} {student_name} {subject_code} {subject_name}".lower()
            if search_lower not in haystack:
                continue

        rows.append(
            {
                "enrollment_id": str(item["_id"]),
                "student_oid": str(student["_id"]) if student else "",
                "student_id": student_id_str,
                "student_name": student_name,
                "subject_code": subject_code,
                "subject_name": subject_name,
                "units": subject.get("units", "-") if subject else "-",
                "grade": grade_doc.get("grade") if grade_doc else None,
                "remarks": grade_doc.get("remarks", "") if grade_doc else "",
                "updated_at": grade_doc.get("updated_at") if grade_doc else None,
            }
        )

    return render_template(
        "admin/grades/list.html",
        rows=rows,
        search_query=search_query,
        filter_state=filter_state,
    )


@admin_bp.route("/grades/<enrollment_id>", methods=["GET", "POST"])
@login_required
@admin_required
def manage_grade(enrollment_id):
    """Assign or update a grade for a specific approved enrollment."""
    oid = _to_object_id(enrollment_id)
    enrollment = mongo.db.enrollments.find_one({"_id": oid}) if oid else None
    if not enrollment:
        flash("Enrollment record not found.", "danger")
        return redirect(url_for("admin.grades"))

    if enrollment.get("enrollment_status") != "Approved":
        flash("Grades can only be assigned to Approved enrollments.", "warning")
        return redirect(url_for("admin.grades"))

    student = mongo.db.students.find_one({"_id": enrollment["student_id"]})
    subject = mongo.db.subjects.find_one({"_id": enrollment["subject_id"]})
    existing_grade = mongo.db.grades.find_one({"enrollment_id": enrollment["_id"]})

    errors = {}
    form_data = {
        "grade": existing_grade.get("grade", "") if existing_grade else "",
        "remarks": existing_grade.get("remarks", "") if existing_grade else "",
    }

    if request.method == "POST":
        raw_grade = request.form.get("grade", "").strip()
        remarks = request.form.get("remarks", "").strip()
        form_data = {"grade": raw_grade, "remarks": remarks}

        formatted_grade = None
        try:
            numeric_grade = float(raw_grade)
            if not math.isfinite(numeric_grade) or numeric_grade < 1.0 or numeric_grade > 5.0:
                errors["grade"] = "Grade must be between 1.00 and 5.00."
            else:
                formatted_grade = f"{numeric_grade:.2f}"
        except ValueError:
            errors["grade"] = "Enter a valid numeric grade (1.00 to 5.00)."

        if not remarks:
            # Sensible automatic fallback when remarks left blank
            if formatted_grade is not None:
                remarks = "Passed" if float(formatted_grade) <= 3.0 else "Failed"
            else:
                errors["remarks"] = "Enter remarks (e.g., Passed, Failed, Incomplete)."

        if not errors:
            if existing_grade:
                mongo.db.grades.update_one(
                    {"_id": existing_grade["_id"]},
                    {
                        "$set": {
                            "grade": formatted_grade,
                            "remarks": remarks,
                            "updated_at": utc_now(),
                        }
                    },
                )
                flash("Grade updated successfully.", "success")
            else:
                grade_doc = build_grade_doc(
                    student_id=enrollment["student_id"],
                    subject_id=enrollment["subject_id"],
                    enrollment_id=enrollment["_id"],
                    grade=formatted_grade,
                    remarks=remarks,
                )
                mongo.db.grades.insert_one(grade_doc)
                flash("Grade recorded successfully.", "success")

            if request.args.get("next") == "student_detail" and student:
                return redirect(url_for("admin.student_detail", student_oid=str(student["_id"])))
            return redirect(url_for("admin.grades"))

    cancel_url = (
        url_for("admin.student_detail", student_oid=str(student["_id"]))
        if request.args.get("next") == "student_detail" and student
        else url_for("admin.grades")
    )

    return render_template(
        "admin/grades/form.html",
        enrollment=enrollment,
        student=student,
        subject=subject,
        existing_grade=existing_grade,
        form_data=form_data,
        remark_options=REMARK_OPTIONS,
        cancel_url=cancel_url,
        errors=errors,
    )


# ---------------------------------------------------------------------------
# 7. Printable Report Generation
# ---------------------------------------------------------------------------
@admin_bp.route("/reports")
@login_required
@admin_required
def reports():
    """Display the report selection hub."""
    return render_template("admin/reports/index.html")


@admin_bp.route("/reports/students")
@login_required
@admin_required
def report_students():
    """Printable student directory report."""
    selected_course = request.args.get("course", "").strip()
    selected_year = request.args.get("year_level", "").strip()
    selected_status = request.args.get("enrollment_status", "").strip()

    query = {}
    if selected_course:
        query["course"] = selected_course
    if selected_year:
        query["year_level"] = selected_year
    if selected_status:
        query["enrollment_status"] = selected_status

    student_list = list(mongo.db.students.find(query).sort("student_id", 1))
    courses = sorted(
        {c for c in mongo.db.students.distinct("course") if isinstance(c, str) and c.strip()}
    )

    return render_template(
        "admin/reports/students.html",
        students=student_list,
        courses=courses,
        year_levels=YEAR_LEVEL_OPTIONS,
        status_options=STUDENT_STATUS_OPTIONS,
        selected_course=selected_course,
        selected_year=selected_year,
        selected_status=selected_status,
        generated_at=utc_now(),
    )


@admin_bp.route("/reports/enrollments")
@login_required
@admin_required
def report_enrollments():
    """Printable enrollment report filterable by status and subject."""
    selected_status = request.args.get("status", "All").strip()
    selected_subject = request.args.get("subject_id", "").strip()

    query = {}
    if selected_status in ENROLLMENT_STATUS_OPTIONS:
        query["enrollment_status"] = selected_status
    else:
        selected_status = "All"

    sub_oid = _to_object_id(selected_subject)
    if sub_oid:
        query["subject_id"] = sub_oid
    else:
        selected_subject = ""

    enrollment_docs = list(mongo.db.enrollments.find(query).sort("enrollment_date", -1))
    students_map, subjects_map = _build_lookup_maps(
        {item["student_id"] for item in enrollment_docs},
        {item["subject_id"] for item in enrollment_docs},
    )

    summary = {"Pending": 0, "Approved": 0, "Rejected": 0}
    rows = []
    for item in enrollment_docs:
        st = item.get("enrollment_status", "Pending")
        if st in summary:
            summary[st] += 1
        student = students_map.get(item["student_id"])
        subject = subjects_map.get(item["subject_id"])
        rows.append(
            {
                "student_id": student["student_id"] if student else "-",
                "student_name": _full_name(student),
                "course": student.get("course", "-") if student else "-",
                "subject_code": subject["subject_code"] if subject else "-",
                "subject_name": subject["subject_name"] if subject else "Removed Subject",
                "units": subject.get("units", "-") if subject else "-",
                "enrollment_status": st,
                "enrollment_date": item.get("enrollment_date"),
            }
        )

    all_subjects = list(mongo.db.subjects.find().sort("subject_code", 1))
    return render_template(
        "admin/reports/enrollments.html",
        rows=rows,
        summary=summary,
        subjects=all_subjects,
        status_filters=("All",) + ENROLLMENT_STATUS_OPTIONS,
        selected_status=selected_status,
        selected_subject=selected_subject,
        generated_at=utc_now(),
    )


@admin_bp.route("/reports/grades")
@login_required
@admin_required
def report_grades():
    """Printable academic grades report filterable by student or subject."""
    selected_student = request.args.get("student_oid", "").strip()
    selected_subject = request.args.get("subject_id", "").strip()

    query = {}
    stu_oid = _to_object_id(selected_student)
    sub_oid = _to_object_id(selected_subject)
    if stu_oid:
        query["student_id"] = stu_oid
    else:
        selected_student = ""
    if sub_oid:
        query["subject_id"] = sub_oid
    else:
        selected_subject = ""

    grade_docs = list(mongo.db.grades.find(query).sort("updated_at", -1))
    students_map, subjects_map = _build_lookup_maps(
        {item["student_id"] for item in grade_docs},
        {item["subject_id"] for item in grade_docs},
    )

    rows = []
    for item in grade_docs:
        student = students_map.get(item["student_id"])
        subject = subjects_map.get(item["subject_id"])
        rows.append(
            {
                "student_id": student["student_id"] if student else "-",
                "student_name": _full_name(student),
                "course": student.get("course", "-") if student else "-",
                "subject_code": subject["subject_code"] if subject else "-",
                "subject_name": subject["subject_name"] if subject else "Removed Subject",
                "units": subject.get("units", "-") if subject else "-",
                "grade": item.get("grade", "-"),
                "remarks": item.get("remarks", "-"),
                "updated_at": item.get("updated_at"),
            }
        )

    all_students = list(mongo.db.students.find().sort("student_id", 1))
    all_subjects = list(mongo.db.subjects.find().sort("subject_code", 1))
    return render_template(
        "admin/reports/grades.html",
        rows=rows,
        students=all_students,
        subjects=all_subjects,
        selected_student=selected_student,
        selected_subject=selected_subject,
        generated_at=utc_now(),
    )
