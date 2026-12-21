"""Скрипт шаблона «RedSMS by HTTP»: подпись запроса, отбор полей и ошибки без ключа и логина."""
import hashlib
import json
import shutil
import subprocess
import unittest
from pathlib import Path

import yaml

FILE = Path(__file__).resolve().parents[1] / "template" / "redsms-by-http.yaml"
LOGIN, KEY = "test-login", "test-key"
INFO = {"login": LOGIN, "balance": 1824.48, "active": True, "monthLimitAmount": "1000", "currentMonthAmount": 64.7,
        "restOfMonthLimit": 935.3, "manager": {"name": "Менеджер", "phone": "+70000000000"}}
HARNESS = """
const [src, value, status, body] = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const headers = {};
globalThis.md5 = s => require('crypto').createHash('md5').update(s).digest('hex');
globalThis.HttpRequest = class {
  constructor(options) { headers.options = options; }
  addHeader(h) { const i = h.indexOf(': '); headers[h.slice(0, i)] = h.slice(i + 2); }
  get(url) { headers.url = url; return body; }
  getStatus() { return status; }
};
const out = {headers};
try { out.result = new Function('value', src)(value); } catch (e) { out.error = String(e); }
console.log(JSON.stringify(out));
"""


def _template():
    return yaml.safe_load(FILE.read_text(encoding="utf-8"))["zabbix_export"]["templates"][0]


@unittest.skipUnless(shutil.which("node"), "нет node")
class ScriptTests(unittest.TestCase):
    def run_item(self, body, status=200):
        src = next(i["params"] for i in _template()["items"] if i["type"] == "SCRIPT")
        stdin = json.dumps([src, json.dumps({"login": LOGIN, "key": KEY}), status, body])
        done = subprocess.run(["node", "-e", HARNESS], input=stdin, capture_output=True, encoding="utf-8", check=True)
        return json.loads(done.stdout)

    def test_request_is_signed(self):
        headers = self.run_item(json.dumps({"info": INFO, "success": True}))["headers"]
        self.assertEqual(headers["url"], "https://cp.redsms.ru/api/client/info")
        self.assertEqual(headers["options"], {"SSLVerifyPeer": True, "SSLVerifyHost": True})
        self.assertEqual(headers["login"], LOGIN)
        self.assertEqual(headers["secret"], hashlib.md5((headers["ts"] + KEY).encode()).hexdigest())

    def test_result_has_only_needed_fields(self):
        result = json.loads(self.run_item(json.dumps({"info": INFO}))["result"])
        self.assertEqual(result, {"balance": 1824.48, "active": True, "restOfMonthLimit": 935.3,
                                  "currentMonthAmount": 64.7})

    def test_limit_that_is_off_leaves_no_field(self):
        # null в числовом элементе сделал бы его неподдерживаемым, и открытая авария по лимиту не закрылась бы
        limit = ("monthLimitAmount", "restOfMonthLimit", "currentMonthAmount")
        for case, info in (("нет поля", {k: v for k, v in INFO.items() if k not in limit}),
                           ("null", {**INFO, **dict.fromkeys(limit)})):
            with self.subTest(case=case):
                self.assertEqual(json.loads(self.run_item(json.dumps({"info": info}))["result"]),
                                 {"balance": 1824.48, "active": True})

    def test_failure_is_an_error_without_credentials(self):
        echo = f"{LOGIN} {KEY}"
        for body, status, error in ((echo, 401, "401"), (echo, 502, "502"), (f"<html>{echo}", 200, "не JSON"),
                                    (json.dumps({"success": False, "message": echo}), 200, "нет баланса"),
                                    (json.dumps({"info": {**INFO, "active": None}}), 200, "признака доступа")):
            with self.subTest(error=error):
                out = self.run_item(body, status)
                self.assertNotIn("result", out)
                self.assertIn(error, out["error"])
                self.assertNotIn(KEY, out["error"])
                self.assertNotIn(LOGIN, out["error"])


class TemplateTests(unittest.TestCase):
    def test_key_is_secret_and_empty(self):
        key = next(m for m in _template()["macros"] if m["macro"] == "{$REDSMS.API.KEY}")
        self.assertEqual((key["type"], key.get("value")), ("SECRET_TEXT", None))


if __name__ == "__main__":
    unittest.main()
