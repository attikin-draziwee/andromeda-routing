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

    def test_bad_base(self):
        for value in (b"", b"<html>not a database</html>", self.base[:-1], self.base + entry(m.CODE), self.base + entry("TLD-RU")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                m.build(value, ["amocrm.ru"])

if __name__ == "__main__":
    unittest.main()
