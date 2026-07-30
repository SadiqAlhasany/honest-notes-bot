import hashlib
import io
import json
import unittest
import zipfile

from honest_package import InvalidPdfError, make_honest_file


class HonestPackageTests(unittest.TestCase):
    def test_package_contains_utf8_owner_manifest_and_unchanged_pdf(self):
        pdf_bytes = b"%PDF-1.4\nminimal test document\n%%EOF\n"
        owner_name = "علي حسن كريم"

        package_bytes = make_honest_file(pdf_bytes, owner_name, "Stroke")

        with zipfile.ZipFile(io.BytesIO(package_bytes)) as archive:
            self.assertEqual(
                set(archive.namelist()),
                {"manifest.json", "document.pdf"},
            )
            self.assertEqual(archive.read("document.pdf"), pdf_bytes)
            manifest = json.loads(archive.read("manifest.json").decode("utf-8"))

        self.assertEqual(manifest["format"], "honest-notes")
        self.assertEqual(manifest["version"], 2)
        self.assertEqual(manifest["owner"], owner_name)
        self.assertEqual(manifest["title"], "Stroke")
        self.assertEqual(manifest["contentType"], "application/pdf")
        self.assertEqual(manifest["document"], "document.pdf")
        self.assertEqual(manifest["sha256"], hashlib.sha256(pdf_bytes).hexdigest())

    def test_non_pdf_content_is_rejected(self):
        with self.assertRaises(InvalidPdfError):
            make_honest_file(
                b"<html>Google Drive error page</html>",
                "علي حسن كريم",
                "Stroke",
            )


if __name__ == "__main__":
    unittest.main()
