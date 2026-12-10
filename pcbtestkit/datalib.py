"""Knowledge that is data, not code: materials, printers, part-need rules, package tolerances, price tables and slide
packages are JSON files, like the class systems. This module loads them and checks them.

Every kind has a folder of built-in files in the package (``pcbtestkit/<kind>/``), a folder of your own under the
settings home (``~/.pcbtestkit/<kind>/``, ``PCBTESTKIT_HOME``) and a project folder (``<project>/.pcbtestkit/<kind>/``);
a later file with the same ``id`` replaces an earlier one, so a project can tune a built-in record. A file holds one
record (an object with ``id``) or several (``{"records": [...]}``) and may carry ``tests``: vectors that the kind's
own check runs (``pcbtestkit <kind> validate``).

A field schema is a dict ``{name: spec}`` where spec is a tuple ``(type, required, extra)``: type one of "str",
"num", "int", "bool", "list", "dict", "any", "num|null", "str|null"; extra a tuple of allowed values or a
``(low, high)`` range for numbers, or None.
"""
from __future__ import annotations

import json
import os
from typing import Any, Callable, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))

Schema = Dict[str, Tuple[str, bool, Any]]


def _settings_home() -> str:
    from . import settings
    return settings.home()


def folders(kind: str, project_dir: str = "") -> List[str]:
    out = [os.path.join(HERE, kind), os.path.join(_settings_home(), kind)]
    if project_dir:
        out.append(os.path.join(project_dir, ".pcbtestkit", kind))
    return out


def _records(data: Any) -> List[Dict[str, Any]]:
    if isinstance(data, dict) and isinstance(data.get("records"), list):
        return [r for r in data["records"] if isinstance(r, dict)]
    if isinstance(data, dict):
        return [data]
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    return []


def read_file(path: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    """(records, tests, error) of one data file."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as e:
        return [], [], "%s: %s" % (os.path.basename(path), e)
    tests = data.get("tests") if isinstance(data, dict) else None
    recs = _records(data)
    for r in recs:
        r.setdefault("_file", os.path.basename(path))
    return recs, (tests if isinstance(tests, list) else []), ""


def load(kind: str, project_dir: str = "", inline: Optional[List[Dict[str, Any]]] = None
         ) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    """({id: record}, warnings) of every file of ``kind``; ``inline`` records (from pcbtestkit.json) come last."""
    out: Dict[str, Dict[str, Any]] = {}
    warns: List[str] = []
    for d in folders(kind, project_dir):
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            if not name.endswith(".json") or name.startswith("."):
                continue
            recs, _tests, err = read_file(os.path.join(d, name))
            if err:
                warns.append(err)
            for r in recs:
                if r.get("id"):
                    out[str(r["id"])] = r
                else:
                    warns.append("%s: a record without an id is skipped" % name)
    for r in inline or []:
        if isinstance(r, dict) and r.get("id"):
            rr = dict(r)
            rr["_file"] = "pcbtestkit.json"
            out[str(rr["id"])] = rr
    return out, warns


def check_fields(rec: Dict[str, Any], schema: Schema, where: str) -> List[str]:
    """Errors of one record against a field schema: missing required fields, wrong types, values out of range."""
    errs: List[str] = []
    for name, (typ, req, extra) in schema.items():
        if name not in rec or rec[name] is None:
            if req and not (name in rec and "null" in typ):
                errs.append("%s: field %r is missing" % (where, name))
            continue
        v = rec[name]
        ok = True
        for t in typ.split("|"):
            ok = {"str": isinstance(v, str), "num": isinstance(v, (int, float)) and not isinstance(v, bool),
                  "int": isinstance(v, int) and not isinstance(v, bool), "bool": isinstance(v, bool),
                  "list": isinstance(v, list), "dict": isinstance(v, dict), "any": True,
                  "null": v is None}.get(t, False)
            if ok:
                break
        if not ok:
            errs.append("%s: field %r must be %s, not %r" % (where, name, typ.replace("|", " or "), v))
            continue
        if isinstance(extra, tuple) and extra:
            if isinstance(extra[0], (int, float)) and len(extra) == 2 and isinstance(v, (int, float)) and \
                    not isinstance(extra[0], bool):
                if not (extra[0] <= v <= extra[1]):
                    errs.append("%s: field %r = %s is outside %s..%s" % (where, name, v, extra[0], extra[1]))
            elif isinstance(v, str) and v not in extra:
                errs.append("%s: field %r = %r is not one of %s" % (where, name, v, ", ".join(map(str, extra))))
            elif isinstance(v, list) and any(x not in extra for x in v if isinstance(x, str)):
                bad = [x for x in v if isinstance(x, str) and x not in extra]
                errs.append("%s: field %r has unknown values %s" % (where, name, ", ".join(bad)))
    return errs


def validate_kind(kind: str, schema: Schema, run_test: Optional[Callable[[Dict[str, Any], Dict[str, Dict[str, Any]]],
                                                                         str]] = None,
                  paths: Optional[List[str]] = None, project_dir: str = "",
                  extra_check: Optional[Callable[[Dict[str, Any]], List[str]]] = None) -> Dict[str, Any]:
    """Check every file of ``kind`` (or just ``paths``): fields, unique ids, and the test vectors (``run_test``
    returns "" when a vector passes, else why it failed). {"ok", "files", "records", "errors", "tests"}."""
    files: List[str] = []
    if paths:
        files = list(paths)
    else:
        for d in folders(kind, project_dir):
            if os.path.isdir(d):
                files += [os.path.join(d, n) for n in sorted(os.listdir(d)) if n.endswith(".json") and not n.startswith(".")]
    errors: List[str] = []
    seen: Dict[str, str] = {}
    allrec: Dict[str, Dict[str, Any]] = {}
    tests: List[Tuple[str, Dict[str, Any]]] = []
    for f in files:
        recs, t, err = read_file(f)
        name = os.path.basename(f)
        if err:
            errors.append(err)
            continue
        if not recs and not t:
            errors.append("%s: no records" % name)
        for r in recs:
            where = "%s/%s" % (name, r.get("id", "?"))
            errors += check_fields(r, schema, where)
            if extra_check:
                errors += ["%s: %s" % (where, e) for e in extra_check(r)]
            rid = str(r.get("id", ""))
            if rid and rid in seen and seen[rid] == f:
                errors.append("%s: id %r appears twice" % (name, rid))
            seen[rid] = f
            if rid:
                allrec[rid] = r
        tests += [(name, x) for x in t if isinstance(x, dict)]
    passed = 0
    if run_test:
        if not paths:
            base, _w = load(kind, project_dir)
            base.update(allrec)
            allrec = base
        for name, vec in tests:
            why = run_test(vec, allrec)
            if why:
                errors.append("%s: test %s failed: %s" % (name, vec.get("name") or json.dumps(vec)[:60], why))
            else:
                passed += 1
    return {"ok": not errors, "files": len(files), "records": len(allrec), "errors": errors,
            "tests": {"run": len(tests) if run_test else 0, "passed": passed}}


def public(rec: Dict[str, Any]) -> Dict[str, Any]:
    """A record without its private keys (``_file``)."""
    return {k: v for k, v in rec.items() if not k.startswith("_")}
