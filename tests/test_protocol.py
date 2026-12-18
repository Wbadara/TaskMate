import unittest

from shared.protocol import (
    ProtocolError,
    decode_message,
    encode_message,
    make_event,
    make_request,
    make_response,
)


class ProtocolTests(unittest.TestCase):
    def test_round_trip_unicode_message(self):
        original = make_request("abc123", "ECHO", {"text": "Halo, dunia 🌏"})
        self.assertEqual(decode_message(encode_message(original)), original)

    def test_rejects_invalid_json(self):
        with self.assertRaises(ProtocolError):
            decode_message(b"{invalid json}\n")

    def test_rejects_non_object_json(self):
        with self.assertRaises(ProtocolError):
            decode_message(b"[1, 2, 3]\n")

    def test_rejects_non_dictionary_encode_input(self):
        with self.assertRaises(ProtocolError):
            encode_message(["not", "an", "object"])

    def test_builders_have_expected_kinds(self):
        self.assertEqual(make_request("1", "PING")["kind"], "REQUEST")
        self.assertEqual(make_response("1", "OK")["kind"], "RESPONSE")
        self.assertEqual(make_event("NOTICE")["kind"], "EVENT")


if __name__ == "__main__":
    unittest.main()
