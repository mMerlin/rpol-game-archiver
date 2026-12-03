"""The site's rendered HTML -> RUBB, for the constructs the survey found. Strict: any element, class or attribute
that is not understood raises `Unsupported`, and the post stays HTML. A converted post is only used after the
render check (check.py) shows that the plugin renders the RUBB to the same HTML the site gave.

The reverse of what the RUBB plugin writes (its `wrapper.js`), in the angle-bracket form authors use in this
game (`<b>`, `<orange>`, `<quote Name>`)."""
import re
from html.parser import HTMLParser

COLOURS = {"red", "orange", "aqua", "blue", "darkblue", "green", "darkgreen", "brown", "purple", "yellow", "pink",
           "royalred", "coral", "goldenrod", "seagreen", "periwinkle", "lavender", "rose", "gray"}
# `tt` and `mono` both render as span.mono; `tt` is on the editor toolbar and is what authors write (the saved
# sources use it and never `mono`), so the conversion writes `tt`.
SPAN_CLASS_TAGS = {"sm": "small", "mono": "tt", "cursive": "cursive", "serif": "serif", "large": "large",
                   "smallcaps": "smallcaps"}
PASSTHROUGH = {"b", "i", "u", "s", "sup", "sub"}
_VOID = {"br", "hr", "img", "wbr"}
_BLANKS = re.compile(r"^\[(\d+) blank lines? suppressed\]$")


class Unsupported(Exception):
    """The post holds something the converter does not know; the message names it."""


class Node:
    __slots__ = ("tag", "attrs", "kids", "text")

    def __init__(self, tag=None, attrs=None, text=None):
        self.tag, self.attrs, self.kids, self.text = tag, dict(attrs or {}), [], text

    def classes(self) -> list:
        return (self.attrs.get("class") or "").split()


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        n = Node(tag, [(k, v if v is not None else "") for k, v in attrs])
        self.stack[-1].kids.append(n)
        if tag not in _VOID:
            self.stack.append(n)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].kids.append(Node(tag, [(k, v if v is not None else "") for k, v in attrs]))

    def handle_endtag(self, tag):
        if tag in _VOID:
            return
        if not any(n.tag == tag for n in self.stack[1:]):
            raise Unsupported(f"stray </{tag}>")
        while self.stack[-1].tag != tag:
            raise Unsupported(f"<{self.stack[-1].tag}> closed by </{tag}>")
        self.stack.pop()

    def handle_data(self, data):
        self.stack[-1].kids.append(Node(text=data))


def parse(html: str) -> Node:
    t = _Tree()
    t.feed(html)
    t.close()
    if len(t.stack) > 1:
        raise Unsupported(f"<{t.stack[-1].tag}> never closed")
    return t.root


def _drop_edit_note(node: Node) -> bool:
    """Remove the site's "This message was last edited…" span (it is not part of the post). True if one was found."""
    found = False
    keep = []
    for k in node.kids:
        if k.tag == "span" and "systemmessage" in k.classes():
            found = True
            continue
        found |= _drop_edit_note(k) if k.tag else False
        keep.append(k)
    node.kids = keep
    return found


def _trim_trailing_break(node: Node) -> None:
    """The site ends every post with one `<br/>` (and the plugin does too), so it is not part of the source."""
    kids = node.kids
    while kids and kids[-1].tag is None and not kids[-1].text.strip():
        kids.pop()
    if kids and kids[-1].tag == "br":
        kids.pop()


def to_rubb(html: str) -> tuple[str, dict]:
    """(RUBB text, info). info: `edit_note` (the post had the site's edit note), `lossy` (information may be
    missing), `constructs` (what was seen). Raises Unsupported."""
    root = parse(html)
    info = {"edit_note": _drop_edit_note(root), "lossy": False, "constructs": set()}
    _trim_trailing_break(root)
    text = _emit(root.kids, info)
    info["constructs"] = sorted(info["constructs"])
    return text, info


def _emit(kids: list, info: dict) -> str:
    out, after_br = [], False
    for k in kids:
        if k.tag is None:
            s = k.text
            if after_br and s.startswith("\n"):
                s = s[1:]  # the newline the site writes after each <br/>
            after_br = False
            out.append(s.replace("\xa0", " "))
            continue
        after_br = k.tag == "br"
        out.append(_element(k, info))
    return "".join(out)


def _check_attrs(n: Node, allowed: set) -> None:
    extra = set(n.attrs) - allowed
    if extra:
        raise Unsupported(f"<{n.tag}> attribute {sorted(extra)[0]}")


def _element(n: Node, info: dict) -> str:
    tag, cl = n.tag, n.classes()
    info["constructs"].add(tag + ("." + ".".join(cl) if cl else ""))
    if tag == "br":
        return "\n"
    if tag == "hr":
        return "<hr>"
    if tag in PASSTHROUGH and not n.attrs:
        return f"<{tag}>{_emit(n.kids, info)}</{tag}>"
    if tag == "span" and len(cl) == 1 and set(n.attrs) == {"class"}:
        c = cl[0]
        if c in COLOURS:
            return f"<{c}>{_emit(n.kids, info)}</{c}>"
        if c in SPAN_CLASS_TAGS:
            name = SPAN_CLASS_TAGS[c]
            return f"<{name}>{_emit(n.kids, info)}</{name}>"
    if tag == "div" and cl == ["center"] and set(n.attrs) == {"class"}:
        return f"<center>{_emit(n.kids, info)}</center>"
    if tag == "div" and set(cl) == {"center", "m-a", "med"}:
        return _quote(n, info)
    if tag == "ul" and not n.attrs:
        return _list(n, info)
    if tag == "pre" and cl == ["usergenerated"] and set(n.attrs) == {"class"}:
        return "<pre>" + _emit(n.kids, info).strip("\n") + "</pre>"
    if tag == "a":
        return _link(n, info)
    if tag == "span" and cl == ["private"]:
        info["lossy"] = True  # the site shows private lines only to those they are for
        raise Unsupported("private line")
    if tag == "span" and "helphover" in cl:
        raise Unsupported("dice roll")
    raise Unsupported(f"<{tag}{'.' + '.'.join(cl) if cl else ''}>" + (f" {sorted(n.attrs)}" if n.attrs else ""))


def _quote(n: Node, info: dict) -> str:
    _check_attrs(n, {"class", "style"})
    kids = [k for k in n.kids if not (k.tag is None and not k.text.strip())]
    if (len(kids) != 2 or kids[0].tag != "div" or kids[0].classes() != ["tal"] or kids[1].tag != "div"
            or kids[1].classes() != ["quote", "tal"]):
        raise Unsupported("quote layout")
    head = [k for k in kids[0].kids]
    if len(head) != 1 or head[0].tag != "b":
        raise Unsupported("quote header")
    name = _emit(head[0].kids, info)
    if not name.endswith(":"):
        raise Unsupported("quote header")
    name = name[:-1]
    body = _emit(kids[1].kids, info)
    return f"<quote{'' if name == 'quote' else ' ' + name}>{body}</quote>"


def _list(n: Node, info: dict) -> str:
    items = []
    for k in n.kids:
        if k.tag != "li" or k.attrs:
            raise Unsupported("list content")
        items.append(_emit(k.kids, info))
    return "[list]" + "".join("[*]" + i for i in items) + "[/list]"


def _link(n: Node, info: dict) -> str:
    href = n.attrs.get("href")
    if not href:
        raise Unsupported("link without href")
    if set(n.attrs) == {"href", "rel"} and n.attrs["rel"] == "nofollow":
        return href  # an auto-linked address: the plugin makes the (shortened) link text itself
    if set(n.attrs) == {"data-lightbox", "href"} and len(n.kids) == 1 and n.kids[0].tag == "img":
        img = n.kids[0]
        if set(img.attrs) == {"alt", "src"} and img.attrs["alt"] == "" and img.attrs["src"] == href:
            info["constructs"].add("img")
            return f'<img src="{href}">'
    if set(n.attrs) == {"href"}:
        return f'<a href="{href}">{_emit(n.kids, info)}</a>'
    raise Unsupported(f"<a> {sorted(n.attrs)}")
