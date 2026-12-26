from io import BytesIO

from bson import ObjectId
from flask import send_file
from gridfs import GridFS
from werkzeug.utils import secure_filename

MAX_DOCUMENT_SIZE = 10 * 1024 * 1024
ALLOWED_DOCUMENTS = {
    ".pdf": ("application/pdf", lambda data: data.startswith(b"%PDF-")),
    ".jpg": ("image/jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".jpeg": ("image/jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".png": ("image/png", lambda data: data.startswith(b"\x89PNG\r\n\x1a\n")),
}


def validate_document_upload(upload):
    """Validate an uploaded PDF or image by extension, size, and file signature."""
    if not upload or not upload.filename:
        return None, "Choose a document to upload."

    filename = secure_filename(upload.filename)
    extension = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    file_type = ALLOWED_DOCUMENTS.get(extension)
    if not filename or not file_type:
        return None, "Upload a PDF, JPG, JPEG, or PNG file."

    content = upload.stream.read(MAX_DOCUMENT_SIZE + 1)
    if len(content) > MAX_DOCUMENT_SIZE:
        return None, "Documents must be 10 MB or smaller."
    if not content or not file_type[1](content):
        return None, "The file contents do not match the selected document type."

    return (filename, file_type[0], content), None


def find_student_document(database, document_id, student_id):
    """Find a GridFS record only when it belongs to the specified student."""
    if not student_id or not ObjectId.is_valid(document_id):
        return None

    object_id = ObjectId(document_id)
    return database["fs.files"].find_one(
        {"_id": object_id, "metadata.student_id": student_id}
    )


def load_student_document(database, document_id, student_id):
    """Return file data only for a valid GridFS document owned by the student."""
    metadata = find_student_document(database, document_id, student_id)
    if not metadata:
        return None

    stored_file = GridFS(database).get(metadata["_id"])
    return {
        "content": stored_file.read(),
        "content_type": metadata.get("contentType", "application/octet-stream"),
        "filename": metadata.get("filename", "student-document"),
    }


def build_document_response(document, as_attachment):
    """Create a private response for viewing or downloading a student document."""
    response = send_file(
        BytesIO(document["content"]),
        mimetype=document["content_type"],
        as_attachment=as_attachment,
        download_name=document["filename"],
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def delete_student_documents(database, student_id):
    """Remove all GridFS files owned by a student."""
    storage = GridFS(database)
    documents = list(
        database["fs.files"].find({"metadata.student_id": student_id}, {"_id": 1})
    )
    for document in documents:
        storage.delete(document["_id"])
