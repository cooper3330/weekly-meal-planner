"""The UI rules as checks on the one stylesheet (ADR 0032 Decision 2, #234 AC-8, AC-11, AC-14).

The test parses ``app.css`` offline. A new colour, size or weight needs a token, and a new
text-on-background pair needs a row in ``CONTRAST_TABLE`` in the same change.
"""

import re

import pytest

from tests.web.plan_support import ROOT

CSS_PATH = ROOT / "src" / "mealplanner" / "web" / "static" / "app.css"

FONT_TOKENS = {
    "--fs-small": "13px",
    "--fs-body": "16px",
    "--fs-title": "20px",
    "--fs-display": "32px",
}
DEFAULT_SIZED = (
    "h1",
    "h2",
    "h3",
    "h4",
    "small",
    "button",
    "input",
    "select",
    "textarea",
    "summary",
    "legend",
)


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def read_css() -> str:
    return strip_comments(CSS_PATH.read_text())


def root_block(css: str) -> str:
    m = re.search(r":root\s*\{([^{}]*)\}", css)
    assert m, "app.css has no :root block"
    return m[1]


def without_root(css: str) -> str:
    return re.sub(r":root\s*\{[^{}]*\}", "", css, count=1)


def tokens(css: str) -> dict[str, str]:
    return {k: v.strip() for k, v in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", root_block(css))}


def declarations(css: str) -> list[tuple[str, str]]:
    """Every ``property: value`` pair in the stylesheet (selectors are not declarations)."""
    return [
        (p.strip().lower(), v.strip())
        for p, v in re.findall(r"[;{]\s*([a-zA-Z-]+)\s*:\s*([^;{}]+)(?=[;}])", css)
    ]


def rules(css: str) -> list[tuple[list[str], dict[str, str]]]:
    """(selectors, declarations) for each rule, including those inside ``@media``."""
    out = []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if sel.strip().startswith("@") or ":root" in sel:
            continue
        selectors = [s.strip() for s in sel.split(",") if s.strip()]
        decls = {p.strip(): v.strip() for p, v in re.findall(r"([\w-]+)\s*:\s*([^;]+)", body)}
        out.append((selectors, decls))
    return out


def print_block(css: str) -> str:
    start = css.index("@media print")
    depth = 0
    for i in range(css.index("{", start), len(css)):
        depth += {"{": 1, "}": -1}.get(css[i], 0)
        if depth == 0:
            return css[start : i + 1]
    raise AssertionError("unbalanced @media print block")


# --- fonts -------------------------------------------------------------------------------


def check_font_sizes(css: str) -> list[str]:
    problems = []
    for prop, value in declarations(without_root(css)):
        if prop == "font":
            problems.append(f"font shorthand: {value}")
        elif prop == "font-size" and not re.fullmatch(
            r"var\(--fs-(small|body|title|display)\)", value
        ):
            problems.append(f"font-size {value}")
    return problems


def test_font_sizes_are_tokens() -> None:
    css = read_css()
    found = tokens(css)
    for name, size in FONT_TOKENS.items():
        assert found.get(name) == size, name
    assert check_font_sizes(css) == []


@pytest.mark.parametrize(
    "bad",
    [
        "a { font: 16px sans-serif; }",
        "a { font-size: 1rem; }",
        "a { font-size: 1.2em; }",
        "a { font-size: 120%; }",
        "a { font-size: 14px; }",
        "a { font-size: var(--other); }",
    ],
)
def test_font_size_checker_refuses(bad: str) -> None:
    assert check_font_sizes(bad)


def test_default_sized_elements_get_tokens() -> None:
    sized = set()
    for selectors, decls in rules(read_css()):
        if re.fullmatch(r"var\(--fs-\w+\)", decls.get("font-size", "")):
            sized.update(selectors)
    missing = [el for el in DEFAULT_SIZED if el not in sized]
    assert not missing, f"no token font-size for: {', '.join(missing)}"


def test_font_weights() -> None:
    weights = [v for p, v in declarations(without_root(read_css())) if p == "font-weight"]
    assert weights
    assert all(w in ("400", "700") for w in weights), weights


# --- flat, calm styling ------------------------------------------------------------------


def test_no_shadow_gradient_animation() -> None:
    css = read_css().lower()
    for banned in ("box-shadow", "text-shadow", "gradient(", "animation", "transition"):
        assert banned not in css, banned


def test_no_uppercase() -> None:
    assert not re.search(r"text-transform\s*:\s*uppercase", read_css(), re.I)


def test_no_one_sided_borders() -> None:
    for prop, value in declarations(read_css()):
        assert not re.match(r"border-(left|right|inline)", prop), prop
        if prop in ("border-top", "border-bottom"):
            assert value == "1px solid var(--line)", f"{prop}: {value}"


NAMED_COLOURS = (
    "aliceblue",
    "antiquewhite",
    "aqua",
    "aquamarine",
    "azure",
    "beige",
    "bisque",
    "black",
    "blanchedalmond",
    "blue",
    "blueviolet",
    "brown",
    "burlywood",
    "cadetblue",
    "chartreuse",
    "chocolate",
    "coral",
    "cornflowerblue",
    "cornsilk",
    "crimson",
    "cyan",
    "darkblue",
    "darkcyan",
    "darkgoldenrod",
    "darkgray",
    "darkgreen",
    "darkgrey",
    "darkkhaki",
    "darkmagenta",
    "darkolivegreen",
    "darkorange",
    "darkorchid",
    "darkred",
    "darksalmon",
    "darkseagreen",
    "darkslateblue",
    "darkslategray",
    "darkslategrey",
    "darkturquoise",
    "darkviolet",
    "deeppink",
    "deepskyblue",
    "dimgray",
    "dimgrey",
    "dodgerblue",
    "firebrick",
    "floralwhite",
    "forestgreen",
    "fuchsia",
    "gainsboro",
    "ghostwhite",
    "gold",
    "goldenrod",
    "gray",
    "green",
    "greenyellow",
    "grey",
    "honeydew",
    "hotpink",
    "indianred",
    "indigo",
    "ivory",
    "khaki",
    "lavender",
    "lavenderblush",
    "lawngreen",
    "lemonchiffon",
    "lightblue",
    "lightcoral",
    "lightcyan",
    "lightgoldenrodyellow",
    "lightgray",
    "lightgreen",
    "lightgrey",
    "lightpink",
    "lightsalmon",
    "lightseagreen",
    "lightskyblue",
    "lightslategray",
    "lightslategrey",
    "lightsteelblue",
    "lightyellow",
    "lime",
    "limegreen",
    "linen",
    "magenta",
    "maroon",
    "mediumaquamarine",
    "mediumblue",
    "mediumorchid",
    "mediumpurple",
    "mediumseagreen",
    "mediumslateblue",
    "mediumspringgreen",
    "mediumturquoise",
    "mediumvioletred",
    "midnightblue",
    "mintcream",
    "mistyrose",
    "moccasin",
    "navajowhite",
    "navy",
    "oldlace",
    "olive",
    "olivedrab",
    "orange",
    "orangered",
    "orchid",
    "palegoldenrod",
    "palegreen",
    "paleturquoise",
    "palevioletred",
    "papayawhip",
    "peachpuff",
    "peru",
    "pink",
    "plum",
    "powderblue",
    "purple",
    "rebeccapurple",
    "red",
    "rosybrown",
    "royalblue",
    "saddlebrown",
    "salmon",
    "sandybrown",
    "seagreen",
    "seashell",
    "sienna",
    "silver",
    "skyblue",
    "slateblue",
    "slategray",
    "slategrey",
    "snow",
    "springgreen",
    "steelblue",
    "tan",
    "teal",
    "thistle",
    "tomato",
    "turquoise",
    "violet",
    "wheat",
    "white",
    "whitesmoke",
    "yellow",
    "yellowgreen",
)


def colour_problems(css: str) -> list[str]:
    """Colour literals outside ``:root``. The one exception: ``#000`` and ``#fff`` inside
    ``@media print``, which prints plain black on white."""
    body = without_root(css)
    if "@media print" in body:
        block = print_block(body)
        body = body.replace(block, re.sub(r"#(?:000|fff)\b", "", block, flags=re.I))
    problems = re.findall(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?)\(", body)
    for _prop, value in declarations(body):
        plain = re.sub(r"var\([^)]*\)", "", value.lower())  # var(--green) is a token, not a name
        problems.extend(w for w in re.findall(r"[a-z]+", plain) if w in NAMED_COLOURS)
    return problems


def test_colours_only_in_root() -> None:
    assert colour_problems(read_css()) == []


@pytest.mark.parametrize(
    "bad",
    [
        ":root { --a: #fff; } a { color: #123456; }",
        ":root { --a: #fff; } a { color: rgb(0, 0, 0); }",
        ":root { --a: #fff; } a { color: hsl(0, 0%, 0%); }",
        ":root { --a: #fff; } a { color: red; }",
        ":root { --a: #fff; } a { border: 1px solid black; }",
        ":root { --a: #fff; } @media screen { a { color: #000; } }",
    ],
)
def test_colour_checker_refuses(bad: str) -> None:
    assert colour_problems(bad)


def test_colour_checker_allows_print_black_and_white() -> None:
    css = ":root { --a: #fff; } @media print { body { background: #fff; color: #000; } }"
    assert colour_problems(css) == []


# --- contrast ----------------------------------------------------------------------------


def luminance(hex_colour: str) -> float:
    h = hex_colour.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    channels = []
    for i in (0, 2, 4):
        c = int(h[i : i + 2], 16) / 255
        channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_contrast_formula() -> None:
    assert contrast("#000000", "#ffffff") == pytest.approx(21.0)
    assert contrast("#ffffff", "#000000") == pytest.approx(21.0)
    assert contrast("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)
    assert contrast("#777777", "#ffffff") < 4.5


# (foreground token, background token, minimum ratio, where the stylesheet uses the pair)
CONTRAST_TABLE = [
    ("--ink", "--ground", 4.5, "body text"),
    ("--ink", "--card", 4.5, "card text, tab labels"),
    ("--muted", "--ground", 4.5, "hints and meta text on the page"),
    ("--muted", "--card", 4.5, "hints, meta text, greyed checked-off grocery text"),
    ("--danger", "--card", 4.5, "error text"),
    ("--danger", "--ground", 4.5, "error text on the page"),
    ("--green", "--lime", 4.5, "current tab"),
    ("--lime", "--green", 4.5, "lime on green"),
    ("--card", "--green", 4.5, "primary button"),
    ("--green", "--card", 4.5, "outline button text, link text"),
    ("--green", "--ground", 4.5, "link text on the page"),
    *[("--green", f"--tile-{n}", 3.0, "plate outline on its tile") for n in range(6)],
    # Control outlines and indicators (WCAG 1.4.11).
    ("--line", "--card", 3.0, "input, select and textarea outlines on a card"),
    ("--line", "--ground", 3.0, "input, select and textarea outlines on the page"),
    ("--green", "--card", 3.0, "focus outline, outline button border"),
    ("--green", "--ground", 3.0, "focus outline on the page"),
]


@pytest.mark.parametrize(("fg", "bg", "minimum", "where"), CONTRAST_TABLE)
def test_contrast_table(fg: str, bg: str, minimum: float, where: str) -> None:
    found = tokens(read_css())
    ratio = contrast(found[fg], found[bg])
    assert ratio >= minimum, f"{fg} on {bg} ({where}) is {ratio:.2f}:1, needs {minimum}:1"


def test_required_tokens_exist() -> None:
    found = tokens(read_css())
    assert found["--green"].lower() == "#12402b"
    assert found["--lime"].lower() == "#c6f36b"
    for name in ("--ground", "--card", "--ink", "--muted", "--line", "--danger"):
        assert re.fullmatch(r"#[0-9a-fA-F]{6}", found[name]), name
    for name in ("--tabbar-h", "--pickbar-h"):
        assert name in found
    assert any(k.startswith("--space") for k in found)


# --- forms and errors (#243) -------------------------------------------------------------


def rule_for(selector: str, prop: str) -> str | None:
    """The value of ``prop`` in the last rule that lists ``selector`` and sets it."""
    found = None
    for selectors, decls in rules(read_css()):
        if selector in selectors and prop in decls:
            found = decls[prop]
    return found


def test_error_summary_full_outline() -> None:
    assert rule_for(".error-summary", "border") == "2px solid var(--danger)"
    found = tokens(read_css())
    assert contrast(found["--danger"], found["--card"]) >= 4.5  # the summary is a white card
    assert contrast(found["--danger"], found["--ground"]) >= 4.5
    assert rule_for(".error-summary", "color") == "var(--danger)"
    assert rule_for(".field-error", "color") == "var(--danger)"


def test_form_controls_44px() -> None:
    for selector in ("input", "select", "textarea", 'input[type="checkbox"]'):
        assert rule_for(selector, "min-height") == "44px", selector
    assert rule_for('input[type="checkbox"]', "width") == "44px"


def test_field_controls_share_one_outline() -> None:
    for selector in ("input", "select", "textarea"):
        assert rule_for(selector, "border") == "1px solid var(--line)", selector
    assert rule_for(".field label", "font-size") == "var(--fs-body)"


def test_fieldset_has_no_rule_of_its_own() -> None:
    """A fieldset is a ``.card`` in the markup, so the stylesheet draws it once."""
    assert rule_for("fieldset", "border") is None
