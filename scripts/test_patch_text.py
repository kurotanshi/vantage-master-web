"""python3 scripts/test_patch_text.py"""
import importlib.util
import pathlib

spec = importlib.util.spec_from_file_location("pt", pathlib.Path(__file__).with_name("patch-text.py"))
pt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pt)


def raises(fn) -> bool:
    try:
        fn()
    except ValueError:
        return True
    return False


# ansi: whole strings only, may use NUL padding, Big5 output
data = b"\0Magic Power\0\0Magic\0\0\0\0Heal\0"
out, n = pt.patch(data, "ansi", "Magic", "魔法")
assert n == 1 and out == b"\0Magic Power\0\0" + "魔法".encode("cp950") + b"\0\0\0\0\0Heal\0", out
assert raises(lambda: pt.patch(b"\0abcd\ne\0", "ansi", "abcd\ne", "一二\n三"))  # 7 bytes, slot holds 6
assert raises(lambda: pt.patch(b"\0ab cd\nef\0", "ansi", "ab cd\nef", "一二三"))  # line wider than 5
assert raises(lambda: pt.patch(b"\0abc\ndef\0", "ansi", "abc\ndef", "一\n二\n三"))  # more lines
assert pt.patch(b"\0Clare\0\0\0", "ansi", "Clare", "克蕾爾")[1] == 1  # single line: slot only

# utf16: whole, aligned strings only, space-padded
u = lambda s: s.encode("utf-16-le")
data = b"\0\0" + u("Magic Power") + b"\0\0" + u("Magic") + b"\0\0"
out, n = pt.patch(data, "utf16", "Magic", "魔法")
assert n == 1 and out == b"\0\0" + u("Magic Power") + b"\0\0" + u("魔法   ") + b"\0\0", out
assert len(out) == len(data)

assert pt.unescape("a\\r\\nb") == "a\r\nb"
print("ok")
