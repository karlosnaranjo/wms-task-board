import io
import logging
import unittest

from agent.logsafe import MASK, Redactor, install_redaction

SENTINEL = "fag_SENTINEL-secret-123"


class RedactorTest(unittest.TestCase):
    def test_replaces_known_secrets(self):
        r = Redactor([SENTINEL])
        r.add("sk-ant-account-token")
        out = r.clean(f"a {SENTINEL} b sk-ant-account-token c {SENTINEL}")
        self.assertEqual(out, f"a {MASK} b {MASK} c {MASK}")

    def test_longest_first_and_ignores_empty(self):
        r = Redactor(["abc", "abcdef", "", None])
        self.assertEqual(r.clean("xabcdefx"), f"x{MASK}x")

    def test_non_text_and_none(self):
        r = Redactor([SENTINEL])
        self.assertEqual(r.clean(None), "")
        self.assertEqual(r.clean(ValueError(SENTINEL)), MASK)

    def test_logging_filter_cleans_message_args_and_traceback(self):
        r = Redactor([SENTINEL])
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        install_redaction(handler, r)
        log = logging.getLogger("agent.test.logsafe")
        log.propagate = False
        log.addHandler(handler)
        try:
            log.warning("token %s", SENTINEL)
            try:
                raise RuntimeError(SENTINEL)
            except RuntimeError:
                log.exception("fallo")
        finally:
            log.removeHandler(handler)
        self.assertNotIn(SENTINEL, stream.getvalue())
        self.assertIn(MASK, stream.getvalue())


if __name__ == "__main__":
    unittest.main()
