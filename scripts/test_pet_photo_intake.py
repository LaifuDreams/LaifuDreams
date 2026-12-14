import ast
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import secrets
import tempfile
import time
import unittest
from unittest.mock import patch

from flask import Flask, abort, request, session
from PIL import Image

from pet_photo_intake import FILE_LIMIT, INVITE_TTL, STAGING_TTL, PetPhotos, register_pet_photos


ROOT = Path(__file__).resolve().parents[1]
START = "/your-pet-dreams/photos"
ORDER_1 = "synthetic-order-one"
ORDER_2 = "synthetic-order-two"


def make_app(home):
    app = Flask("intake_fixture", template_folder=str(ROOT / "templates"),
                static_folder=str(ROOT / "static"), static_url_path="/static")
    app.config.update(SECRET_KEY="synthetic-tests-only", TESTING=True,
                      MAX_CONTENT_LENGTH=12 * 1024 * 1024, SESSION_COOKIE_SECURE=True)
    app.add_url_rule("/privacy", "privacy", lambda: "")

    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe()
        return session["csrf_token"]

    app.jinja_env.globals["csrf_token"] = csrf_token
    with patch.object(Path, "home", return_value=home):
        limits = register_pet_photos(app, lambda path: "https://laifudreams.com" + path)
    # Exercise the actual app CSRF hook without booting the unrelated production adapters.
    parsed = ast.parse((ROOT / "app.py").read_text())
    hook = next(node for node in parsed.body if isinstance(node, ast.FunctionDef) and node.name == "_ensure_csrf")
    hook.decorator_list = []
    namespace = dict(request=request, session=session, secrets=secrets, abort=abort,
                     csrf_token=csrf_token, _pet_photo_intake_limits=limits,
                     _public_crawler_request=lambda: False)
    exec(compile(ast.Module(body=[hook], type_ignores=[]), "app.py", "exec"), namespace)
    app.before_request(namespace["_ensure_csrf"])
    return app


def photo():
    output = BytesIO()
    image = Image.new("RGB", (12, 20), "#9f557b")
    exif = Image.Exif()
    exif[270] = "synthetic metadata"
    exif[274] = 6
    image.save(output, "JPEG", exif=exif)
    output.seek(0)
    return output, "test.jpg"


class IntakeTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        parent = self.home / "Library" / "Application Support"
        parent.mkdir(parents=True)
        self.inbox = PetPhotos(parent / "LaifuDreams Private Intake")
        self.app = make_app(self.home)
        self.client = self.app.test_client()
        self.cli = self.app.test_cli_runner()

    def token(self, path=START):
        response = self.client.get(path)
        return re.search(rb'name="csrf_token" value="([^"]+)"', response.data)[1].decode()

    def authorize(self, order=ORDER_1):
        code = self.inbox.invite(order)
        response = self.client.post(START + "/access", data={"code": code, "csrf_token": self.token()})
        self.assertEqual(response.status_code, 303)
        return code

    def submit(self, photos, **fields):
        payload = {"photos": photos, "photo_permission": "yes", "csrf_token": self.token(START + "/upload")}
        payload.update(fields)
        response = self.client.post(START + "/upload", data=payload)
        if response.request.input_stream:
            response.request.input_stream.close()
        return response

    def test_feature_is_disabled_and_uploads_need_invitation(self):
        self.assertEqual(self.client.get(START).status_code, 404)
        self.assertEqual(self.cli.invoke(args=["pet-photos", "enable"]).exit_code, 0)
        guest_upload = self.client.post(START + "/upload", data={"photos": photo()})
        self.assertEqual(guest_upload.status_code, 403)
        self.assertIn("no-store", guest_upload.headers["Cache-Control"])
        self.assertEqual(guest_upload.headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(self.client.post(START + "/access", data={"code": "invalid"}).status_code, 400)
        wrong = self.client.post(START + "/access", data={"code": "invalid", "csrf_token": self.token()})
        self.assertEqual(wrong.status_code, 403)
        self.assertEqual(self.cli.invoke(args=["pet-photos", "invite", ORDER_1]).exit_code, 1)
        self.assertEqual(self.client.get("/static/intake.sqlite3").status_code, 404)

    def test_submission_is_private_atomic_and_order_specific(self):
        self.inbox.enable()
        code = self.authorize()
        second = self.app.test_client()
        other_code = self.inbox.invite(ORDER_2)
        token = re.search(rb'name="csrf_token" value="([^"]+)"', second.get(START).data)[1].decode()
        self.assertEqual(second.post(START + "/access", data={"code": other_code, "csrf_token": token}).status_code, 303)
        response = self.submit([photo(), photo(), photo()], phone_model="Synthetic handset", notes="Brown collar")
        self.assertEqual(response.status_code, 303)
        self.assertIn(b"We received", self.client.get(response.headers["Location"]).data)
        self.assertEqual(second.get(response.headers["Location"]).status_code, 303)
        self.assertFalse(self.inbox.active(sha256(code.encode()).hexdigest()))
        self.assertTrue(self.inbox.active(sha256(other_code.encode()).hexdigest()))
        with self.inbox.connect() as db:
            images = db.execute("SELECT order_ref, jpeg FROM photos").fetchall()
        self.assertEqual([row[0] for row in images], [ORDER_1] * 3)
        with Image.open(BytesIO(images[0][1])) as image:
            self.assertEqual(image.size, (20, 12))
            self.assertFalse(image.getexif())
        self.assertEqual(self.inbox.root.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.inbox.database.stat().st_mode & 0o777, 0o600)
        reissue = self.cli.invoke(args=["pet-photos", "invite", ORDER_1, "--payment-verified"])
        self.assertEqual(reissue.exit_code, 1)
        dest = self.home / "orders"
        dest.mkdir(mode=0o700)
        folder = dest / "one"
        collected = self.cli.invoke(args=["pet-photos", "collect", ORDER_1, str(folder)])
        self.assertEqual(collected.exit_code, 0, collected.output)
        self.assertIn("Brown collar", (folder / "order.txt").read_text())
        self.assertEqual(len(list(folder.glob("photo-*.jpg"))), 3)
        self.assertEqual(self.cli.invoke(args=["pet-photos", "close", ORDER_1]).exit_code, 0)
        with self.inbox.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM photos").fetchone()[0], 0)

    def test_invalid_inputs_allow_retry(self):
        self.inbox.enable()
        self.authorize()
        self.assertEqual(self.submit([photo()] * 0).status_code, 400)
        self.assertEqual(self.submit([photo() for _ in range(4)]).status_code, 400)
        self.assertEqual(self.submit([photo()], photo_permission="").status_code, 400)
        self.assertEqual(self.submit([photo()], csrf_token="wrong").status_code, 400)
        self.assertEqual(self.submit([photo(), (BytesIO(b"<svg/>"), "malicious.jpg")]).status_code, 400)
        self.assertEqual(self.submit([(BytesIO(b"x" * (FILE_LIMIT + 1)), "large.jpg")]).status_code, 400)
        self.assertEqual(self.submit([(BytesIO(b"x" * (11 * 1024 * 1024)), "large.jpg")]).status_code, 413)
        self.assertEqual(self.submit([photo()]).status_code, 303)

    def test_expiration_replacement_and_concurrent_submission(self):
        self.inbox.enable()
        first = self.inbox.invite(ORDER_1)
        second = self.inbox.invite(ORDER_1)
        first = sha256(first.encode()).hexdigest()
        second = sha256(second.encode()).hexdigest()
        self.assertFalse(self.inbox.active(first))
        self.assertTrue(self.inbox.active(second))
        with patch("pet_photo_intake.time.time", return_value=time.time() + INVITE_TTL + 1):
            self.assertFalse(self.inbox.active(second))
            self.assertEqual(self.inbox.purge(), 1)
        code = sha256(self.inbox.invite(ORDER_1).encode()).hexdigest()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.inbox.submit(code, [b"synthetic"], "", ""), range(2)))
        self.assertEqual(sorted(results), [False, True])
        with patch("pet_photo_intake.time.time", return_value=time.time() + STAGING_TTL + 1):
            self.assertEqual(self.inbox.purge(), 1)
        with self.inbox.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM photos").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
