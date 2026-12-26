from datetime import datetime, timezone
from pymongo import ASCENDING, ReturnDocument
from extensions import mongo


def utc_now():
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def init_db_indexes(db=None):
    """Create required unique and query indexes across SIMS MongoDB collections."""
    database = db if db is not None else mongo.db

    # users: one account per email address
    database.users.create_index([("email", ASCENDING)], unique=True, name="uq_users_email")

    # students: one profile per user account and unique school ID
    database.students.create_index([("user_id", ASCENDING)], unique=True, name="uq_students_user_id")
    database.students.create_index([("student_id", ASCENDING)], unique=True, name="uq_students_student_id")
    database.students.create_index(
        [("course", ASCENDING), ("year_level", ASCENDING)],
        name="idx_students_course_year",
    )

    # subjects: unique subject code
    database.subjects.create_index([("subject_code", ASCENDING)], unique=True, name="uq_subjects_code")

    # enrollments: prevent duplicate student + subject enrollment requests
    database.enrollments.create_index(
        [("student_id", ASCENDING), ("subject_id", ASCENDING)],
        unique=True,
        name="uq_enrollments_student_subject",
    )
    database.enrollments.create_index([("enrollment_status", ASCENDING)], name="idx_enrollments_status")

    # grades: one grade document per enrollment record
    database.grades.create_index([("enrollment_id", ASCENDING)], unique=True, name="uq_grades_enrollment_id")
    database.grades.create_index([("student_id", ASCENDING)], name="idx_grades_student_id")

    # GridFS student document listings
    database["fs.files"].create_index(
        [("metadata.student_id", ASCENDING), ("uploadDate", -1)],
        name="idx_fs_files_student_upload_date",
    )


def generate_student_id(db=None, year=None):
    """Generate an auto-incremented school ID in <YY>-UR-<NNNN> format (e.g., 26-UR-0001)."""
    database = db if db is not None else mongo.db
    target_year = year if year is not None else utc_now().year
    yy = target_year % 100
    counter_key = f"student_id_{yy:02d}"

    counter = database.counters.find_one_and_update(
        {"_id": counter_key},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    seq = counter["seq"]
    return f"{yy:02d}-UR-{seq:04d}"


def build_user_doc(email, password_hash, role="student", is_active=True, must_reset_password=False):
    """Build a normalized document for the users collection."""
    now = utc_now()
    return {
        "email": email.strip().lower(),
        "password_hash": password_hash,
        "role": role,
        "is_active": bool(is_active),
        "must_reset_password": bool(must_reset_password),
        "created_at": now,
        "updated_at": now,
    }


def build_student_doc(
    user_id,
    student_id,
    first_name,
    last_name,
    middle_name="",
    contact_number="",
    address="",
    course="",
    year_level="",
    enrollment_status="Active",
):
    """Build a normalized document for the students collection."""
    now = utc_now()
    return {
        "user_id": user_id,
        "student_id": student_id.strip().upper(),
        "first_name": first_name.strip(),
        "last_name": last_name.strip(),
        "middle_name": middle_name.strip(),
        "contact_number": contact_number.strip(),
        "address": address.strip(),
        "course": course.strip(),
        "year_level": str(year_level).strip(),
        "enrollment_status": enrollment_status.strip(),
        "created_at": now,
        "updated_at": now,
    }


def build_subject_doc(subject_code, subject_name, description="", units=3, is_available=True):
    """Build a normalized document for the subjects collection."""
    now = utc_now()
    return {
        "subject_code": subject_code.strip().upper(),
        "subject_name": subject_name.strip(),
        "description": description.strip(),
        "units": units,
        "is_available": bool(is_available),
        "created_at": now,
        "updated_at": now,
    }


def build_enrollment_doc(student_id, subject_id, enrollment_status="Pending"):
    """Build a normalized document for the enrollments collection."""
    now = utc_now()
    return {
        "student_id": student_id,
        "subject_id": subject_id,
        "enrollment_status": enrollment_status,
        "enrollment_date": now,
        "created_at": now,
        "updated_at": now,
    }


def build_grade_doc(student_id, subject_id, enrollment_id, grade, remarks=""):
    """Build a normalized document for the grades collection."""
    return {
        "student_id": student_id,
        "subject_id": subject_id,
        "enrollment_id": enrollment_id,
        "grade": grade,
        "remarks": remarks.strip(),
        "updated_at": utc_now(),
    }


if __name__ == "__main__":
    from app import create_app

    application = create_app()
    with application.app_context():
        init_db_indexes()
        print("MongoDB indexes initialized successfully.")
