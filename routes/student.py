import re
from bson import ObjectId
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from gridfs import GridFS
from pymongo.errors import DuplicateKeyError
from werkzeug.security import check_password_hash, generate_password_hash
from decorators import student_required
from extensions import mongo
from utils.student_documents import (
    build_document_response,
    find_student_document,
    load_student_document,
    validate_document_upload,
)
from utils.db_init import (
    build_enrollment_doc,
    build_student_doc,
    generate_student_id,
    utc_now,
)

student_bp = Blueprint("student", __name__, url_prefix="/student")

YEAR_LEVEL_OPTIONS = ("1st Year", "2nd Year", "3rd Year", "4th Year")
ENROLLMENT_STATUS_FILTERS = ("All", "Pending", "Approved", "Rejected")


def _get_current_student_profile():
    """Return the student profile document owned by the logged-in user, or None."""
    return mongo.db.students.find_one({"user_id": current_user.object_id})


def _get_subject_map(subject_ids):
    """Fetch subjects by ObjectId list and return a lookup dict keyed by _id."""
    if not subject_ids:
        return {}
    subjects = mongo.db.subjects.find({"_id": {"$in": list(subject_ids)}})
    return {subject["_id"]: subject for subject in subjects}


@student_bp.route("/dashboard")
@login_required
@student_required
def dashboard():
    """Display student profile summary, enrollment counts, and recent activity."""
    student = _get_current_student_profile()
    stats = {"pending": 0, "approved": 0, "rejected": 0, "total_enrollments": 0, "graded": 0}
    recent_enrollments = []

    if student:
        enrollments = list(
            mongo.db.enrollments.find({"student_id": student["_id"]}).sort("updated_at", -1)
        )
        stats["total_enrollments"] = len(enrollments)
        for item in enrollments:
            status = item.get("enrollment_status", "").lower()
            if status in stats:
                stats[status] += 1

        stats["graded"] = mongo.db.grades.count_documents({"student_id": student["_id"]})

        recent_slice = enrollments[:5]
        subject_map = _get_subject_map({item["subject_id"] for item in recent_slice})
        for item in recent_slice:
            subject = subject_map.get(item["subject_id"])
            recent_enrollments.append(
                {
                    "subject_code": subject["subject_code"] if subject else "Unknown",
                    "subject_name": subject["subject_name"] if subject else "Removed Subject",
                    "units": subject.get("units", "-") if subject else "-",
                    "enrollment_status": item.get("enrollment_status", "Pending"),
                    "enrollment_date": item.get("enrollment_date"),
                }
            )

    return render_template(
        "student/dashboard.html",
        user=current_user,
        student=student,
        stats=stats,
        recent_enrollments=recent_enrollments,
    )


@student_bp.route("/profile")
@login_required
@student_required
def profile():
    """View the student's own personal and academic information."""
    student = _get_current_student_profile()
    if not student:
        flash("Please complete your student profile to generate your Student ID.", "info")
        return redirect(url_for("student.setup_profile"))
    return render_template("student/profile.html", user=current_user, student=student)


@student_bp.route("/profile/setup", methods=["GET", "POST"])
@login_required
@student_required
def setup_profile():
    """Allow a student without a profile to submit their initial information once."""
    if _get_current_student_profile():
        flash("Your student profile is already set up.", "info")
        return redirect(url_for("student.profile"))

    errors = {}
    form_data = {
        "first_name": "",
        "middle_name": "",
        "last_name": "",
        "contact_number": "",
        "address": "",
        "course": "",
        "year_level": "",
    }

    if request.method == "POST":
        for field in form_data:
            form_data[field] = request.form.get(field, "").strip()

        if not form_data["first_name"]:
            errors["first_name"] = "Enter your first name."
        if not form_data["last_name"]:
            errors["last_name"] = "Enter your last name."
        if not form_data["contact_number"]:
            errors["contact_number"] = "Enter a valid contact number."
        if not form_data["address"]:
            errors["address"] = "Enter your home address."
        if not form_data["course"]:
            errors["course"] = "Enter your degree program or course (e.g., BSIT)."
        if form_data["year_level"] not in YEAR_LEVEL_OPTIONS:
            errors["year_level"] = "Select a valid year level."

        if not errors:
            generated_id = generate_student_id()
            student_doc = build_student_doc(
                user_id=current_user.object_id,
                student_id=generated_id,
                first_name=form_data["first_name"],
                last_name=form_data["last_name"],
                middle_name=form_data["middle_name"],
                contact_number=form_data["contact_number"],
                address=form_data["address"],
                course=form_data["course"].upper(),
                year_level=form_data["year_level"],
                enrollment_status="Active",
            )
            try:
                mongo.db.students.insert_one(student_doc)
                flash(
                    f"Student profile submitted! Your assigned Student ID is {generated_id}.",
                    "success",
                )
                return redirect(url_for("student.profile"))
            except DuplicateKeyError:
                flash("Your student profile already exists.", "info")
                return redirect(url_for("student.profile"))

    return render_template(
        "student/profile_setup.html",
        errors=errors,
        form_data=form_data,
        year_levels=YEAR_LEVEL_OPTIONS,
    )


@student_bp.route("/profile/edit", methods=["GET", "POST"])
@login_required
@student_required
def edit_profile():
    """Allow students to update only permitted personal fields (contact_number, address)."""
    student = _get_current_student_profile()
    if not student:
        flash("Please submit your student information first.", "warning")
        return redirect(url_for("student.setup_profile"))

    errors = {}
    form_data = {
        "contact_number": student.get("contact_number", ""),
        "address": student.get("address", ""),
    }

    if request.method == "POST":
        form_data["contact_number"] = request.form.get("contact_number", "").strip()
        form_data["address"] = request.form.get("address", "").strip()

        if not form_data["contact_number"]:
            errors["contact_number"] = "Contact number cannot be empty."
        if not form_data["address"]:
            errors["address"] = "Address cannot be empty."

        if not errors:
            # Backend strictly restricts updates to permitted personal fields only
            mongo.db.students.update_one(
                {"_id": student["_id"], "user_id": current_user.object_id},
                {
                    "$set": {
                        "contact_number": form_data["contact_number"],
                        "address": form_data["address"],
                        "updated_at": utc_now(),
                    }
                },
            )
            flash("Personal contact information updated.", "success")
            return redirect(url_for("student.profile"))

    return render_template(
        "student/profile_edit.html",
        student=student,
        errors=errors,
        form_data=form_data,
    )


@student_bp.route("/account", methods=["GET", "POST"])
@login_required
@student_required
def account_settings():
    """View account information and allow the student to change their password."""
    errors = {}

    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not current_password:
            errors["current_password"] = "Enter your current password."
        elif not check_password_hash(current_user.password_hash, current_password):
            errors["current_password"] = "Current password is incorrect."

        if len(new_password) < 8:
            errors["new_password"] = "New password must be at least 8 characters long."
        elif current_password and new_password == current_password:
            errors["new_password"] = "New password must be different from your current password."

        if new_password != confirm_password:
            errors["confirm_password"] = "New passwords do not match."

        if not errors:
            mongo.db.users.update_one(
                {"_id": current_user.object_id},
                {
                    "$set": {
                        "password_hash": generate_password_hash(new_password),
                        "must_reset_password": False,
                        "updated_at": utc_now(),
                    }
                },
            )
            flash("Your password has been updated.", "success")
            return redirect(url_for("student.account_settings"))

    return render_template("student/account_settings.html", user=current_user, errors=errors)


@student_bp.route("/documents", methods=["GET", "POST"])
@login_required
@student_required
def documents():
    """Allow students to upload and manage their own supporting documents."""
    student = _get_current_student_profile()
    if not student:
        flash("Complete your student profile before managing documents.", "warning")
        return redirect(url_for("student.setup_profile"))

    if request.method == "POST":
        upload = request.files.get("document")
        validated, error = validate_document_upload(upload)
        if error:
            flash(error, "danger")
            return redirect(url_for("student.documents"))

        filename, content_type, content = validated
        GridFS(mongo.db).put(
            content,
            filename=filename,
            content_type=content_type,
            metadata={
                "student_id": student["_id"],
                "uploaded_by": current_user.object_id,
            },
        )
        flash("Document uploaded successfully.", "success")
        return redirect(url_for("student.documents"))

    documents = list(
        mongo.db["fs.files"].find({"metadata.student_id": student["_id"]}).sort("uploadDate", -1)
    )
    return render_template("student/documents.html", student=student, documents=documents)


@student_bp.route("/documents/<document_id>/download")
@login_required
@student_required
def download_document(document_id):
    """Download a document only when it belongs to the logged-in student."""
    student = _get_current_student_profile()
    document = load_student_document(
        mongo.db, document_id, student["_id"] if student else None
    )
    if not document:
        abort(404)

    return build_document_response(document, as_attachment=True)


@student_bp.route("/documents/<document_id>/view")
@login_required
@student_required
def view_document(document_id):
    """Preview a document only when it belongs to the logged-in student."""
    student = _get_current_student_profile()
    document = load_student_document(
        mongo.db, document_id, student["_id"] if student else None
    )
    if not document:
        abort(404)

    return build_document_response(document, as_attachment=False)


@student_bp.route("/documents/<document_id>/delete", methods=["POST"])
@login_required
@student_required
def delete_document(document_id):
    """Delete a document only when it belongs to the logged-in student."""
    student = _get_current_student_profile()
    document = find_student_document(
        mongo.db, document_id, student["_id"] if student else None
    )
    if not document:
        abort(404)

    GridFS(mongo.db).delete(ObjectId(document_id))
    flash("Document deleted.", "success")
    return redirect(url_for("student.documents"))


@student_bp.route("/subjects")
@login_required
@student_required
def subjects():
    """List subjects currently offered by the university for enrollment."""
    student = _get_current_student_profile()
    search_query = request.args.get("q", "").strip()

    db_filter = {"is_available": True}
    if search_query:
        escaped = re.escape(search_query)
        db_filter["$or"] = [
            {"subject_code": {"$regex": escaped, "$options": "i"}},
            {"subject_name": {"$regex": escaped, "$options": "i"}},
        ]

    available_subjects = list(mongo.db.subjects.find(db_filter).sort("subject_code", 1))

    enrollment_by_subject = {}
    if student:
        student_enrollments = mongo.db.enrollments.find({"student_id": student["_id"]})
        enrollment_by_subject = {
            item["subject_id"]: item for item in student_enrollments
        }

    return render_template(
        "student/subjects.html",
        student=student,
        subjects=available_subjects,
        enrollment_by_subject=enrollment_by_subject,
        search_query=search_query,
    )


@student_bp.route("/enrollments/request/<subject_id>", methods=["POST"])
@login_required
@student_required
def request_enrollment(subject_id):
    """Submit a new enrollment request (or re-submit a rejected one) for an available subject."""
    next_target = request.form.get("next", "subjects")
    redirect_endpoint = (
        "student.enrollments" if next_target == "enrollments" else "student.subjects"
    )

    student = _get_current_student_profile()
    if not student:
        flash("Complete your student profile before submitting enrollment requests.", "warning")
        return redirect(url_for("student.setup_profile"))

    if not ObjectId.is_valid(subject_id):
        flash("Invalid subject selected.", "danger")
        return redirect(url_for(redirect_endpoint))

    subject = mongo.db.subjects.find_one(
        {"_id": ObjectId(subject_id), "is_available": True}
    )
    if not subject:
        flash("This subject is unavailable or no longer offered for enrollment.", "danger")
        return redirect(url_for(redirect_endpoint))

    existing = mongo.db.enrollments.find_one(
        {"student_id": student["_id"], "subject_id": subject["_id"]}
    )

    if existing:
        status = existing.get("enrollment_status")
        if status == "Rejected":
            now = utc_now()
            mongo.db.enrollments.update_one(
                {"_id": existing["_id"], "student_id": student["_id"]},
                {
                    "$set": {
                        "enrollment_status": "Pending",
                        "enrollment_date": now,
                        "updated_at": now,
                    }
                },
            )
            flash(
                f"Enrollment request for {subject['subject_code']} has been re-submitted (Pending).",
                "success",
            )
            return redirect(url_for(redirect_endpoint))

        flash(
            f"You already have a {status} enrollment record for {subject['subject_code']}.",
            "warning",
        )
        return redirect(url_for(redirect_endpoint))

    enrollment_doc = build_enrollment_doc(
        student_id=student["_id"],
        subject_id=subject["_id"],
        enrollment_status="Pending",
    )
    try:
        mongo.db.enrollments.insert_one(enrollment_doc)
        flash(
            f"Enrollment request submitted for {subject['subject_code']} ({subject['subject_name']}).",
            "success",
        )
    except DuplicateKeyError:
        flash(f"Enrollment request already exists for {subject['subject_code']}.", "warning")

    return redirect(url_for(redirect_endpoint))


@student_bp.route("/enrollments")
@login_required
@student_required
def enrollments():
    """View all enrollment requests and statuses owned by the logged-in student."""
    student = _get_current_student_profile()
    selected_status = request.args.get("status", "All").strip()
    if selected_status not in ENROLLMENT_STATUS_FILTERS:
        selected_status = "All"

    records = []
    if student:
        query = {"student_id": student["_id"]}
        if selected_status != "All":
            query["enrollment_status"] = selected_status

        enrollment_docs = list(mongo.db.enrollments.find(query).sort("updated_at", -1))
        subject_map = _get_subject_map({item["subject_id"] for item in enrollment_docs})

        for item in enrollment_docs:
            subject = subject_map.get(item["subject_id"])
            records.append(
                {
                    "subject_id": str(item["subject_id"]),
                    "subject_code": subject["subject_code"] if subject else "Unknown",
                    "subject_name": subject["subject_name"] if subject else "Removed Subject",
                    "units": subject.get("units", "-") if subject else "-",
                    "is_available": bool(subject.get("is_available", False)) if subject else False,
                    "enrollment_status": item.get("enrollment_status", "Pending"),
                    "enrollment_date": item.get("enrollment_date"),
                    "updated_at": item.get("updated_at"),
                }
            )

    return render_template(
        "student/enrollments.html",
        student=student,
        records=records,
        selected_status=selected_status,
        status_filters=ENROLLMENT_STATUS_FILTERS,
    )


@student_bp.route("/grades")
@login_required
@student_required
def grades():
    """View official academic grades owned by the logged-in student (read-only)."""
    student = _get_current_student_profile()
    grade_records = []

    if student:
        approved_ids = {
            e["_id"]
            for e in mongo.db.enrollments.find(
                {"student_id": student["_id"], "enrollment_status": "Approved"},
                {"_id": 1},
            )
        }
        grade_docs = list(
            mongo.db.grades.find(
                {"student_id": student["_id"], "enrollment_id": {"$in": list(approved_ids)}}
            ).sort("updated_at", -1)
        )
        subject_map = _get_subject_map({item["subject_id"] for item in grade_docs})

        for item in grade_docs:
            subject = subject_map.get(item["subject_id"])
            grade_records.append(
                {
                    "subject_code": subject["subject_code"] if subject else "Unknown",
                    "subject_name": subject["subject_name"] if subject else "Removed Subject",
                    "units": subject.get("units", "-") if subject else "-",
                    "grade": item.get("grade", "-"),
                    "remarks": item.get("remarks", ""),
                    "updated_at": item.get("updated_at"),
                }
            )

    return render_template(
        "student/grades.html",
        student=student,
        grade_records=grade_records,
    )
