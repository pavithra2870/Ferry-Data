from ferry.privacy import mask


def test_phones_and_emails_are_masked_but_dates_are_not():
    masked = mask({"p": "(555) 010-2345", "q": ["+1 555 010 2345", "5550102345"],
                   "e": "write to asha.rao@example.com", "d": "2024-03-05", "s": "03/04/2025",
                   "n": "duplicate:5550102345:a|b"})
    assert masked["p"] == "(999) 999-9999"
    assert masked["q"] == ["+9 999 999 9999", "9999999999"]
    assert masked["e"] == "write to name@domain.tld"
    assert masked["d"] == "2024-03-05" and masked["s"] == "03/04/2025"
    assert "555" not in masked["n"]
