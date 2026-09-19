"""Parser for Bohemia's config syntax: config.cpp, model.cfg, *.rvmat.

    class Name : Parent { key = value; arr[] = {1, "two", {3}}; arr[] += {..}; class Sub {..}; };
    delete Name;  enum {..};  #define / #include / #ifdef (minimal)

Identifiers are case-insensitive (looked up lowercased, original case kept).
Values: int/float, string, or an expression kept as text; eval_num() turns
"rad 90" and simple arithmetic into a number.

flatten(cls, scope) resolves inheritance: the parent is searched among the
siblings of the class, then in the enclosing scopes, exactly like the engine.
"""
import math
import os
import re
from collections import OrderedDict

P_DRIVE = "P:\\"


class CfgClass:
    def __init__(self, name, parent="", external=False):
        self.name = name
        self.parent = parent
        self.external = external            # 'class X;' forward declaration
        self.items = OrderedDict()          # lower name -> (orig name, value)
        self.deleted = set()

    def set(self, key, value):
        self.items[key.lower()] = (key, value)

    def get(self, key, default=None):
        it = self.items.get(key.lower())
        return default if it is None else it[1]

    def classes(self):
        return OrderedDict((k, v[1]) for k, v in self.items.items() if isinstance(v[1], CfgClass))

    def props(self):
        return OrderedDict((v[0], v[1]) for k, v in self.items.items() if not isinstance(v[1], CfgClass))

    def find(self, path):
        """'CfgVehicles/Car/Wheels' -> CfgClass or None."""
        node = self
        for part in re.split(r"[\\/.>]+", path):
            if not part:
                continue
            nxt = node.get(part)
            if not isinstance(nxt, CfgClass):
                return None
            node = nxt
        return node

    def __repr__(self):
        return "CfgClass(%s : %s, %d items)" % (self.name, self.parent, len(self.items))


class ArrayAppend(list):
    """arr[] += {...} - merged with the inherited array on flatten."""


class ParseError(Exception):
    pass


# ---------------------------------------------------------------- lexing

_TOKEN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<str>"(?:[^"]|"")*"|'(?:[^']|'')*')
  | (?P<num>[-+]?(?:0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?))
  | (?P<id>[A-Za-z_$][A-Za-z0-9_$]*)
  | (?P<op>\+=|[{}\[\]:;,=()+\-*/<>!&|^%~?])
  | (?P<other>.)
""", re.VERBOSE)


def _strip_comments(text):
    out = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == '"' or c == "'":
            j = i + 1
            while j < n and text[j] != c:
                j += 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _preprocess(text, base_dir, defines, depth=0):
    """#define NAME value (no-arg), #include, #ifdef/#ifndef/#else/#endif
    (only evaluated on our defines), everything else dropped."""
    text = _strip_comments(text)
    # join backslash-continued lines
    text = re.sub(r"\\\r?\n", " ", text)
    lines = text.split("\n")
    out = []
    skip = [False]
    for ln in lines:
        s = ln.strip()
        if s.startswith("#"):
            m = re.match(r"#\s*(\w+)\s*(.*)", s)
            if not m:
                continue
            d, rest = m.group(1).lower(), m.group(2).strip()
            if d == "ifdef":
                skip.append(skip[-1] or rest.split()[0] not in defines if rest else True)
            elif d == "ifndef":
                skip.append(skip[-1] or (rest.split()[0] in defines if rest else False))
            elif d == "if":
                skip.append(skip[-1])
            elif d == "else":
                if len(skip) > 1:
                    skip[-1] = (not skip[-1]) or skip[-2]
            elif d == "endif":
                if len(skip) > 1:
                    skip.pop()
            elif skip[-1]:
                continue
            elif d == "define":
                mm = re.match(r"(\w+)(\([^)]*\))?\s*(.*)", rest)
                if mm and not mm.group(2):
                    defines[mm.group(1)] = mm.group(3).strip()
                elif mm:
                    defines[mm.group(1)] = None      # function macro: unsupported, left alone
            elif d == "undef":
                defines.pop(rest.split()[0] if rest else "", None)
            elif d == "include":
                inc = rest.strip().strip('"<>')
                if depth < 8:
                    p = _resolve_include(inc, base_dir)
                    if p and os.path.isfile(p):
                        with open(p, "r", encoding="utf-8", errors="replace") as f:
                            out.append(_preprocess(f.read(), os.path.dirname(p), defines, depth + 1))
            continue
        if skip[-1]:
            continue
        out.append(ln)
    text = "\n".join(out)
    # substitute simple defines (outside strings)
    simple = {k: v for k, v in defines.items() if v is not None and re.match(r"^\w+$", k)}
    if simple:
        pat = re.compile(r"\b(" + "|".join(re.escape(k) for k in sorted(simple, key=len, reverse=True)) + r")\b")

        def sub_outside_strings(t):
            parts = re.split(r'("(?:[^"]|"")*")', t)
            for i in range(0, len(parts), 2):
                parts[i] = pat.sub(lambda m: simple[m.group(1)], parts[i])
            return "".join(parts)
        text = sub_outside_strings(text)
    return text


def _resolve_include(inc, base_dir):
    inc = inc.replace("/", "\\")
    cands = []
    if base_dir:
        cands.append(os.path.join(base_dir, inc))
    cands.append(os.path.join(P_DRIVE, inc.lstrip("\\")))
    for c in cands:
        if os.path.isfile(c):
            return c
    return None


def _tokens(text):
    for m in _TOKEN.finditer(text):
        k = m.lastgroup
        if k == "ws":
            continue
        yield k, m.group(0)


# ---------------------------------------------------------------- parsing

class _Parser:
    def __init__(self, text):
        self.toks = list(_tokens(text))
        self.i = 0

    def peek(self, k=0):
        j = self.i + k
        return self.toks[j] if j < len(self.toks) else (None, None)

    def next(self):
        t = self.peek()
        self.i += 1
        return t

    def expect(self, val):
        k, v = self.next()
        if v != val:
            raise ParseError("expected %r got %r near token %d" % (val, v, self.i))
        return v

    def parse_root(self):
        root = CfgClass("")
        while self.peek()[0] is not None:
            self.parse_stmt(root)
        return root

    def parse_stmt(self, cls):
        k, v = self.peek()
        if k == "id" and v.lower() == "class":
            self.next()
            _, name = self.next()
            parent = ""
            if self.peek()[1] == ":":
                self.next()
                _, parent = self.next()
            if self.peek()[1] == ";":
                self.next()
                cls.set(name, CfgClass(name, parent, external=True))
                return
            self.expect("{")
            sub = CfgClass(name, parent)
            while self.peek()[1] != "}":
                if self.peek()[0] is None:
                    raise ParseError("unterminated class %s" % name)
                self.parse_stmt(sub)
            self.expect("}")
            if self.peek()[1] == ";":
                self.next()
            cls.set(name, sub)
            return
        if k == "id" and v.lower() == "delete":
            self.next()
            _, name = self.next()
            cls.deleted.add(name.lower())
            if self.peek()[1] == ";":
                self.next()
            return
        if k == "id" and v.lower() == "enum":
            self.next()
            self.expect("{")
            depth = 1
            while depth and self.peek()[0] is not None:
                _, t = self.next()
                depth += (t == "{") - (t == "}")
            if self.peek()[1] == ";":
                self.next()
            return
        if k == "id":
            self.next()
            name = v
            if self.peek()[1] == "[":
                self.next()
                self.expect("]")
                _, op = self.next()
                if op not in ("=", "+="):
                    raise ParseError("expected = after %s[]" % name)
                self.expect("{")
                arr = self.parse_array()
                if self.peek()[1] == ";":
                    self.next()
                cls.set(name, ArrayAppend(arr) if op == "+=" else arr)
                return
            if self.peek()[1] == "=":
                self.next()
                val = self.parse_value(stop=(";",))
                if self.peek()[1] == ";":
                    self.next()
                cls.set(name, val)
                return
            # stray identifier - skip to ;
            while self.peek()[0] is not None and self.peek()[1] != ";":
                self.next()
            if self.peek()[1] == ";":
                self.next()
            return
        # anything else: skip a token
        self.next()

    def parse_array(self):
        out = []
        while True:
            k, v = self.peek()
            if v == "}":
                self.next()
                return out
            if v == ",":
                self.next()
                continue
            if v == "{":
                self.next()
                out.append(self.parse_array())
                continue
            if k is None:
                raise ParseError("unterminated array")
            out.append(self.parse_value(stop=(",", "}")))

    def parse_value(self, stop):
        parts = []
        depth = 0
        while True:
            k, v = self.peek()
            if k is None:
                break
            if depth == 0 and v in stop:
                break
            if v == "(":
                depth += 1
            elif v == ")":
                depth -= 1
            self.next()
            parts.append((k, v))
        if len(parts) == 1:
            k, v = parts[0]
            if k == "str":
                return _unquote(v)
            if k == "num":
                return _num(v)
            return v
        return " ".join(v for _, v in parts)


def _unquote(s):
    q = s[0]
    return s[1:-1].replace(q + q, q)


def _num(v):
    try:
        if v.lower().startswith(("0x", "-0x", "+0x")):
            return int(v, 16)
        if re.match(r"^[-+]?\d+$", v):
            return int(v)
        return float(v)
    except ValueError:
        return v


def parse_text(text, base_dir="", defines=None):
    defines = {} if defines is None else defines
    text = _preprocess(text, base_dir, defines)
    return _Parser(text).parse_root()


def parse_file(path, defines=None):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        text = f.read()
    if text.startswith("\ufeff"):
        text = text[1:]
    if text[:4] == "\0raP":
        raise ParseError("%s is rapified (binary config); derap it first" % path)
    return parse_text(text, os.path.dirname(path), defines)


# ---------------------------------------------------------------- numbers

def eval_num(v, default=None):
    """Number from a config value: 3, "3", "rad 90", "-rad 45", "0.5*2"."""
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return float(v)
    if v is None:
        return default
    s = str(v).strip().strip('"').strip()
    if not s:
        return default
    num = r"([-+]?[\d.]+(?:[eE][-+]?\d+)?)"
    s = re.sub(r"\brad\s*\(\s*" + num + r"\s*\)", r"(\1*0.017453292519943295)", s, flags=re.I)
    s = re.sub(r"\brad\s*" + num, r"(\1*0.017453292519943295)", s, flags=re.I)
    s = re.sub(r"\bdeg\s*\(\s*" + num + r"\s*\)", r"(\1*57.29577951308232)", s, flags=re.I)
    s = re.sub(r"\bdeg\s*" + num, r"(\1*57.29577951308232)", s, flags=re.I)
    s = re.sub(r"\bpi\b", "3.141592653589793", s, flags=re.I)
    if not re.match(r"^[\d.eE+\-*/() ]+$", s):
        return default
    try:
        return float(eval(s, {"__builtins__": {}}, {}))
    except Exception:
        return default


# ---------------------------------------------------------------- inheritance

def _lookup(name, scopes):
    """Find class `name` searching each scope (innermost first)."""
    ln = name.lower()
    for sc in reversed(scopes):
        it = sc.items.get(ln)
        if it is not None and isinstance(it[1], CfgClass):
            return it[1]
    return None


def flatten(cls, scopes, _depth=0):
    """OrderedDict of merged properties/classes for cls (parents first).
    Nested classes are returned as CfgClass objects already flattened into
    plain OrderedDicts under key '__classes__'."""
    if _depth > 40:
        return OrderedDict()
    merged = OrderedDict()
    sub = OrderedDict()
    if cls.parent:
        par = _lookup(cls.parent, scopes)
        if par is not None and par is not cls:
            pm = flatten(par, scopes, _depth + 1)
            sub = OrderedDict(pm.pop("__classes__", OrderedDict()))
            merged.update(pm)
    child_scopes = scopes + [cls]
    for lk, (orig, val) in cls.items.items():
        if isinstance(val, CfgClass):
            if val.external:
                continue
            f = flatten(val, child_scopes, _depth + 1)
            if lk in sub and isinstance(sub[lk], dict):
                base = OrderedDict(sub[lk])
                bsub = OrderedDict(base.pop("__classes__", OrderedDict()))
                fsub = f.pop("__classes__", OrderedDict())
                base.update(f)
                bsub.update(fsub)
                base["__classes__"] = bsub
                f = base
            f["__name__"] = orig
            sub[lk] = f
        elif isinstance(val, ArrayAppend):
            prev = merged.get(orig)
            if prev is None:
                for k in list(merged):
                    if k.lower() == lk:
                        prev = merged.pop(k)
                        break
            merged[orig] = list(prev or []) + list(val)
        else:
            for k in list(merged):
                if k.lower() == lk and k != orig:
                    merged.pop(k)
            merged[orig] = val
    for dname in cls.deleted:
        sub.pop(dname, None)
    merged["__classes__"] = sub
    return merged


def to_plain(obj, depth=0, max_depth=12):
    """flatten() output -> JSON-friendly nested dicts (classes inline)."""
    if depth > max_depth:
        return None
    if isinstance(obj, dict):
        out = OrderedDict()
        for k, v in obj.items():
            if k == "__classes__":
                for ck, cv in v.items():
                    out[cv.get("__name__", ck)] = to_plain(cv, depth + 1, max_depth)
            elif k == "__name__":
                continue
            else:
                out[k] = to_plain(v, depth + 1, max_depth)
        return out
    if isinstance(obj, list):
        return [to_plain(x, depth + 1, max_depth) for x in obj]
    return obj


# ---------------------------------------------------------------- model.cfg

def find_up(start_dir, filename, stop_at_root=True):
    """Nearest file named `filename` walking up from start_dir."""
    d = os.path.abspath(start_dir)
    for _ in range(12):
        p = os.path.join(d, filename)
        if os.path.isfile(p):
            return p
        # also case-insensitive on Windows, but accept different casing dirs
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return None


def _ci_get(d, key, default=None):
    lk = key.lower()
    for k, v in d.items():
        if k.lower() == lk:
            return v
    return default


def model_cfg_info(cfg_root, model_name):
    """Skeleton bones, sections and animations for a model class (matched
    by p3d base name, case-insensitive). Returns None if no class."""
    models = cfg_root.get("CfgModels")
    skels = cfg_root.get("CfgSkeletons")
    if not isinstance(models, CfgClass):
        return None
    target = None
    mn = model_name.lower()
    for lk, (orig, val) in models.items.items():
        if lk == mn and isinstance(val, CfgClass):
            target = val
            break
    if target is None:
        return None
    scopes = [cfg_root, models]
    flat = flatten(target, scopes)
    classes = flat.get("__classes__", OrderedDict())
    info = OrderedDict()
    info["class"] = target.name
    info["skeletonName"] = flat.get("skeletonName", _ci_get(flat, "skeletonName", ""))
    # sections with sectionsInherit
    sections = []
    seen = set()

    def add_sections(cls_flat):
        for s in cls_flat.get("sections", _ci_get(cls_flat, "sections", [])) or []:
            if isinstance(s, str) and s.lower() not in seen:
                seen.add(s.lower())
                sections.append(s)
    inh = _ci_get(flat, "sectionsInherit", "")
    if inh and isinstance(inh, str):
        base = models.get(inh)
        if isinstance(base, CfgClass):
            add_sections(flatten(base, scopes))
    add_sections(flat)
    info["sections"] = sections
    # skeleton
    bones = []
    skel_name = info["skeletonName"]
    if isinstance(skels, CfgClass) and isinstance(skel_name, str) and skel_name:
        bones = skeleton_bones(skels, skel_name, [cfg_root, skels])
    info["bones"] = bones
    # animations
    anims = []
    acls = _ci_get(classes, "animations")
    if acls:
        for ak, av in acls.get("__classes__", OrderedDict()).items():
            a = OrderedDict()
            a["name"] = av.get("__name__", ak)
            for key in ("type", "source", "selection", "axis", "begin", "end", "memory",
                        "minValue", "maxValue", "minPhase", "maxPhase", "angle0", "angle1",
                        "offset0", "offset1", "hideValue", "unHideValue", "sourceAddress",
                        "initPhase", "axisPos", "axisDir", "angle", "axisOffset", "animPeriod"):
                v = _ci_get(av, key)
                if v is not None:
                    a[key] = v
            anims.append(a)
    info["animations"] = anims
    return info


def skeleton_bones(skels, name, scopes, _depth=0):
    cls = skels.get(name)
    if not isinstance(cls, CfgClass) or _depth > 10:
        return []
    flat = flatten(cls, scopes)
    bones = []
    inh = _ci_get(flat, "skeletonInherit", "")
    if isinstance(inh, str) and inh:
        bones += skeleton_bones(skels, inh, scopes, _depth + 1)
    arr = _ci_get(flat, "skeletonBones", []) or []
    for i in range(0, len(arr) - 1, 2):
        b, p = arr[i], arr[i + 1]
        if isinstance(b, str):
            bones.append([b, p if isinstance(p, str) else ""])
    return bones


# ---------------------------------------------------------------- config.cpp

def find_vehicle_class(cfg_root, p3d_basename):
    """CfgVehicles / CfgNonAIVehicles class whose model ends with the p3d
    name. Returns (class_name, flattened plain dict) or None."""
    base = p3d_basename.lower()
    if base.endswith(".p3d"):
        base = base[:-4]
    for container in ("CfgVehicles", "CfgNonAIVehicles"):
        cont = cfg_root.get(container)
        if not isinstance(cont, CfgClass):
            continue
        for lk, (orig, val) in cont.items.items():
            if not isinstance(val, CfgClass) or val.external:
                continue
            m = val.get("model")
            if isinstance(m, str):
                mb = m.replace("/", "\\").split("\\")[-1].lower()
                if mb.endswith(".p3d"):
                    mb = mb[:-4]
                if mb == base:
                    flat = flatten(val, [cfg_root, cont])
                    return orig, to_plain(flat)
    return None


# ---------------------------------------------------------------- rvmat

def parse_rvmat(path):
    root = parse_file(path)
    flat = flatten(root, [])
    plain = to_plain(flat)
    out = OrderedDict()
    for key in ("ambient", "diffuse", "forcedDiffuse", "emmisive", "specular", "specularPower",
                "PixelShaderID", "VertexShaderID", "renderFlags", "surfaceInfo", "mainLight", "fogMode"):
        v = _ci_get(plain, key)
        if v is not None:
            out[key] = v
    texgens = {}
    stages = []
    for k, v in plain.items():
        if not isinstance(v, dict):
            continue
        lk = k.lower()
        if lk.startswith("texgen"):
            texgens[lk[6:]] = v
        elif lk.startswith("stage"):
            try:
                idx = int(lk[5:])
            except ValueError:
                continue
            st = OrderedDict()
            st["i"] = idx
            st["texture"] = _ci_get(v, "texture", "")
            tg = _ci_get(v, "texGen")
            uvs = _ci_get(v, "uvSource")
            uvt = _ci_get(v, "uvTransform")
            if tg is not None and str(tg) in texgens:
                g = texgens[str(tg)]
                uvs = uvs or _ci_get(g, "uvSource")
                uvt = uvt or _ci_get(g, "uvTransform")
            st["uvSource"] = uvs or "tex"
            if uvt:
                st["uvTransform"] = uvt
            st["kind"] = stage_kind(st["texture"])
            stages.append(st)
    stages.sort(key=lambda s: s["i"])
    out["stages"] = stages
    out["path"] = path
    return out


_KIND_RE = re.compile(r"_(co|ca|nohq|noh|no|nopx|dt|dtsmdi|mc|as|smdi|sm|mca|adshq|ads|ti|lco|sky|e)(?:\.paa)?$", re.I)


def stage_kind(texture):
    """co/ca/nohq/dt/mc/as/smdi/fresnel/env/... from a texture name."""
    t = (texture or "").strip()
    if not t:
        return ""
    if t.startswith("#("):
        m = re.search(r"\)\s*(\w+)\s*\(", t)
        fn = m.group(1).lower() if m else ""
        if fn == "color":
            mm = re.search(r"color\s*\(([^)]*)\)", t, re.I)
            parts = [p.strip() for p in mm.group(1).split(",")] if mm else []
            if len(parts) >= 5:
                return parts[4].lower()
            return "color"
        return fn or "proc"
    base = t.replace("/", "\\").split("\\")[-1].lower()
    if base.endswith(".paa"):
        base = base[:-4]
    m = _KIND_RE.search(base)
    if m:
        k = m.group(1).lower()
        return {"noh": "nohq", "no": "nohq", "nopx": "nohq", "sm": "smdi"}.get(k, k)
    if "env" in base:
        return "env"
    return "co"
