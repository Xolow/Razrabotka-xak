from price_control.files import Storage


def test_keys_stay_inside_the_storage_root(tmp_path):
    storage = Storage(tmp_path)
    storage.write("raw/job/labels", b"abc", "raw")
    assert storage.read_checked("raw/job/labels", __import__("hashlib").sha256(b"abc").hexdigest(), 3) == b"abc"
    for key in ("../raw/job", "/etc/passwd", "raw/../../outside", "http://example"):
        try:
            storage.resolve(key, "raw")
        except ValueError:
            continue
        raise AssertionError(key)
