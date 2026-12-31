"""Run from project root. No imports from the application or external packages."""

import argparse
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

parser = argparse.ArgumentParser()
parser.add_argument("--reference", action="store_true")
args = parser.parse_args()
if args.reference:
    import solutions as impl
else:
    import tasks as impl

doc = dict(id="a", version=2, text="申请由主管审核。")
claim = dict(source_id="a", version=2, quote="主管审核")
draft = dict(id="v2", user="u", ready=True, expires=20)
cases = {
    "fuse": [
        ((["a", "b"], ["b", "c"]), ["b", "a", "c"]),
        ((["a", "b"], ["b", "a"]), ["a", "b"]),
        (([], ["q"]), ["q"]),
        (([], []), []),
    ],
    "supports": [
        ((doc, claim), True),
        ((doc, dict(claim, version=1)), False),
        ((doc, dict(claim, source_id="b")), False),
        ((doc, dict(claim, quote="")), False),
        ((doc, dict(claim, quote="经理审核")), False),
    ],
    "can_submit": [
        ((draft, "u", "v2", 19), True),
        ((draft, "u", "v2", 20), False),
        ((draft, "u", "v1", 5), False),
        ((draft, "x", "v2", 5), False),
        ((dict(draft, ready=False), "u", "v2", 5), False),
        (({}, "u", "", 2), False),
    ],
    "score": [
        (([],), (0, 0, 0, 0)),
        (([(True, False, True), (False, False, True), (True, True, False)],), (2, 3, 1, 2)),
        (([(False, True, True), (False, False, False)],), (0, 2, 0, 0)),
    ],
}
passed = 0
for name, samples in cases.items():
    for index, (inputs, expected) in enumerate(samples, 1):
        try:
            actual = getattr(impl, name)(*inputs)
        except NotImplementedError:
            print(name, "待完成")
            break
        if actual != expected:
            print(name, index, "期望", expected, "实际", actual)
        else:
            passed += 1
total = sum(map(len, cases.values()))
print("参考解" if args.reference else "独立练习", f"{passed}/{total}")
raise SystemExit(passed != total)
