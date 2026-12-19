import importlib.util
import pathlib
import unittest

spec = importlib.util.spec_from_file_location("build_geosite", pathlib.Path(__file__).with_name("build-geosite.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

def entry(code):
    domain = b"\x08\x02" + m.bfield(2, b"example.com")
    return m.bfield(1, m.bfield(1, code.encode()) + m.bfield(2, domain))

class BuildTest(unittest.TestCase):
    def setUp(self):
        self.base = b"".join(entry(code) for code in sorted(m.REQUIRED | {"PRIVATE", "YOUTUBE"}))

    def test_append_preserve(self):
        out, count = m.build(self.base, ["amocrm.ru"])
        self.assertTrue(out.startswith(self.base))
        self.assertEqual(count, 5)
        parsed = m.scan_database(out)
        self.assertEqual(set(parsed), m.REQUIRED | {"PRIVATE", "YOUTUBE", m.CODE})
        count, data = parsed.pop(m.CODE)
        self.assertEqual(count, 1)
        self.assertEqual(list(m.fields(data)), [(1, 2, m.CODE.encode()), (2, 2, b"\x08\x02\x12\x09amocrm.ru")])
        self.assertEqual(parsed, m.scan_database(self.base))

    def test_normalize(self):
        self.assertEqual(m.load_domains(b"AMOCRM.RU\r\n# test\napi.amocrm.ru\namocrm.ru\n"), ["amocrm.ru", "api.amocrm.ru"])

    def test_bad_lists(self):
        for value in (b"", b"# comment\n", b"ru", b"*.amocrm.ru", b"domain:amocrm.ru", b"https://amocrm.ru", b"1.2.3.4", b"a..ru", b"-a.ru", b"a-.ru", b"amocrm.ru\n<html>error</html>"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                m.load_domains(value)

    def test_mixed_normalize(self):
        self.assertEqual(
            m.load_domains(b"stepik.org\nKEYWORD:STEPIK\n# test\nkeyword:stepik\nstepik.net\n"),
            ["keyword:stepik", "stepik.net", "stepik.org"],
        )

    def test_keyword_wire_type_and_upstream_preservation(self):
        rules = m.load_domains(b"stepik.org\nkeyword:stepik\n")
        out, count = m.build(self.base, rules)
        self.assertEqual(count, 5)
        self.assertTrue(out.startswith(self.base))
        parsed = m.scan_database(out)
        number, raw = parsed.pop(m.CODE)
        self.assertEqual(parsed, m.scan_database(self.base))
        self.assertEqual(number, 2)
        self.assertEqual(list(m.fields(raw)), [
            (1, 2, m.CODE.encode()),
            (2, 2, b"\x08\x00\x12\x06stepik"),
            (2, 2, b"\x08\x02\x12\x0astepik.org"),
        ])

    def test_keyword_only(self):
        rules = m.load_domains(b"keyword:stepik\n")
        out, _ = m.build(self.base, rules)
        self.assertEqual(m.scan_database(out)[m.CODE][0], 1)

    def test_bad_keywords(self):
        for value in (b"stepik", b"keyword:", b"keyword:ru", b"keyword:com", b"keyword:1234",
                      b"keyword:stepik.net", b"keyword:*stepik*", b"keyword:step ik",
                      b"keyword:-stepik", b"keyword:stepik-", b"keyword:stepik/",
                      b"keyword:stepik # comment", b"regexp:.*stepik.*",
                      b"keyword:" + b"a" * 64, "keyword:степик".encode("utf-8")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                m.load_domains(value)

    def test_keyword_limit_combined(self):
        with self.assertRaises(ValueError):
            m.load_domains(("keyword:stepik\n" + "\n".join(f"site{i}.example" for i in range(1000))).encode())

    def test_cli_mixed_build_and_checksum(self):
        import hashlib
        import subprocess
        import sys
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "base.dat").write_bytes(self.base)
            (root / "base.sha256").write_text(hashlib.sha256(self.base).hexdigest())
            (root / "rules.txt").write_text("AMOCRM.RU\nkeyword:stepik\nstepik.net\n")
            output = root / "out"
            args = [sys.executable, str(pathlib.Path(__file__).with_name("build-geosite.py")),
                    "--base", str(root / "base.dat"), "--checksum", str(root / "base.sha256"),
                    "--list", str(root / "rules.txt"), "--out", str(output)]
            subprocess.run(args, check=True, capture_output=True)
            data = (output / "geosite.dat").read_bytes()
            self.assertTrue(data.startswith(self.base))
            self.assertEqual(m.scan_database(data)[m.CODE][0], 3)
            self.assertEqual((output / "ru-extra.txt").read_text(),
                             "amocrm.ru\nkeyword:stepik\nstepik.net\n")
            self.assertEqual((output / "geosite.dat.sha256sum").read_text().split()[0],
                             hashlib.sha256(data).hexdigest())
            before = {p.name: p.read_bytes() for p in output.iterdir()}
            (root / "rules.txt").write_text("keyword:*stepik*\n")
            failed = subprocess.run(args, capture_output=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertEqual({p.name: p.read_bytes() for p in output.iterdir()}, before)

    def test_bad_base(self):
        for value in (b"", b"<html>not a database</html>", self.base[:-1], self.base + entry(m.CODE), self.base + entry("TLD-RU")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                m.build(value, ["amocrm.ru"])

if __name__ == "__main__":
    unittest.main()
