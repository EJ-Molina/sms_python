import io
import unittest
from unittest.mock import MagicMock

from bson import ObjectId
from werkzeug.datastructures import FileStorage

from utils.student_documents import (
    MAX_DOCUMENT_SIZE,
    find_student_document,
    validate_document_upload,
)


class ValidateDocumentUploadTests(unittest.TestCase):
    def test_accepts_pdf_based_on_file_signature(self):
        upload = FileStorage(
            stream=io.BytesIO(b"%PDF-1.7\nexample"),
            filename="enrollment.pdf",
            content_type="application/pdf",
        )

        validated, error = validate_document_upload(upload)

        self.assertIsNone(error)
        self.assertEqual(validated[:2], ("enrollment.pdf", "application/pdf"))

    def test_rejects_mismatched_content_even_with_allowed_extension(self):
        upload = FileStorage(
            stream=io.BytesIO(b"not a pdf"),
            filename="enrollment.pdf",
            content_type="application/pdf",
        )

        validated, error = validate_document_upload(upload)

        self.assertIsNone(validated)
        self.assertIn("contents do not match", error)

    def test_rejects_files_over_size_limit(self):
        upload = FileStorage(
            stream=io.BytesIO(b"%PDF-" + b"x" * MAX_DOCUMENT_SIZE),
            filename="large.pdf",
            content_type="application/pdf",
        )

        validated, error = validate_document_upload(upload)

        self.assertIsNone(validated)
        self.assertIn("10 MB or smaller", error)

    def test_document_lookup_is_scoped_to_its_student(self):
        database = MagicMock()
        student_id = ObjectId()
        document_id = str(ObjectId())

        find_student_document(database, document_id, student_id)

        database["fs.files"].find_one.assert_called_once_with(
            {
                "_id": ObjectId(document_id),
                "metadata.student_id": student_id,
            }
        )
