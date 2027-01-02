"""The UI rules as checks on the one stylesheet (ADR 0032 Decision 2, #234 AC-8, AC-11, AC-14).

The test parses ``app.css`` offline. A new colour, size or weight needs a token, and a new
text-on-background pair needs a row in ``CONTRAST_TABLE`` in the same change.
"""

import colorsys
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
    ("--green", "--tint", 4.5, "tonal button text"),
    ("--danger", "--tint", 4.5, "the grocery retry sign (tonal button in --danger)"),
    ("--ink", "--tint", 4.5, "text of a hovered or focused row"),
    ("--muted", "--tint", 4.5, "greyed text of a hovered or focused row"),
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
    # AC-37: the summary is marked by its text and heading, not by a line (ADR 0035 Decision 3).
    assert rule_for(".error-summary", "border") is None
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


# --- the page frame and the component system (#264, ADR 0035) ----------------------------


def hex_hsl(colour: str) -> tuple[float, float, float]:
    """(hue in degrees, saturation, lightness) of ``#rrggbb``."""
    h = colour.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))
    hue, light, sat = colorsys.rgb_to_hls(r, g, b)
    return hue * 360, sat, light


def is_beige(colour: str) -> bool:
    hue, _sat, light = hex_hsl(colour)
    return light > 0.85 and 25 <= hue <= 60


@pytest.mark.parametrize(
    ("colour", "beige"), [("#f6f5ef", True), ("#eef3f0", False), ("#80744a", False)]
)
def test_beige_checker(colour: str, beige: bool) -> None:
    assert is_beige(colour) is beige


def test_ground_is_not_beige() -> None:
    ground = tokens(read_css())["--ground"]
    assert ground.lower() == "#eef3f0"
    assert not is_beige(ground)


def merged(selector: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for selectors, decls in rules(read_css()):
        if selector in selectors:
            out.update(decls)
    return out


def px(value: str) -> int:
    """A token or a px literal as pixels, through the :root tokens."""
    found = tokens(read_css())
    m = re.fullmatch(r"var\((--[\w-]+)\)", value.strip())
    if m:
        return px(found[m[1]])
    assert value.endswith("px"), value
    return int(value[:-2])


# Borders (AC-37, ADR 0035 Decision 3)

DIVIDERS = (".row + .row", ".item + .item", ".recipe-item + .recipe-item")
BORDER_ALLOW: dict[str, set[str]] = {
    **{s: {"border-top", "border-top-color", "border-top-width"} for s in DIVIDERS},
    "input": {"border"},
    "select": {"border"},
    "textarea": {"border"},
    ".check": {"border"},
    ".option.picked": {"outline", "outline-style"},
    ".option.unavailable": {"outline", "outline-style"},
    # The chosen Like or Dislike button's ring (ADR 0038 amends ADR 0035 Decision 3).
    '.feedback button[aria-pressed="true"]': {"outline"},
}


def border_problems(css: str) -> list[str]:
    problems = []
    for selectors, decls in rules(css):
        for prop, value in decls.items():
            if not re.match(r"(border|outline)(-|$)", prop) or "radius" in prop:
                continue  # radii have test_radii_are_tokens; outline-offset only moves a ring
            if prop == "outline-offset" or value in ("none", "0"):
                continue
            for selector in selectors:
                focus = selector.endswith(":focus-visible") and prop == "outline"
                if not focus and prop not in BORDER_ALLOW.get(selector, set()):
                    problems.append(f"{selector} {{ {prop}: {value} }}")
    return problems


def test_borders_only_on_allowed_selectors() -> None:
    assert border_problems(read_css()) == []


@pytest.mark.parametrize(
    "bad",
    [
        ".card { border: 1px solid red; }",
        ".button { border: 1px solid; }",
        "button { outline: 1px solid; }",
        ".option.picked { border: 2px solid red; }",
        ".item { border-bottom: 1px solid red; }",
    ],
)
def test_border_checker_refuses(bad: str) -> None:
    assert border_problems(bad)


@pytest.mark.parametrize(
    "good",
    [
        ".item + .item { border-top: 1px solid var(--line); }",
        ".card { border-radius: var(--radius-outer); }",
        ".card { border: 0; }",
        "a:focus-visible { outline: 3px solid var(--green); outline-offset: 2px; }",
        "@media print { .item + .item { border-top-color: #000; } }",
        ".option.unavailable { outline-style: dashed; }",
    ],
)
def test_border_checker_allows(good: str) -> None:
    assert border_problems(good) == []


def test_picked_ring_is_an_outline() -> None:
    assert merged(".option.picked")["outline"] == "2px solid var(--green)"
    assert "border" not in merged(".option.picked")
    assert merged(".option.unavailable")["outline-style"] == "dashed"
    assert "border" not in merged(".option.unavailable")


def test_cards_bars_and_buttons_have_no_border() -> None:
    for selector in (".card", ".tabbar", ".pickbar", ".button"):
        assert merged(selector).get("border", "0") == "0", selector
    assert merged(".item + .item")["border-top"] == "1px solid var(--line)"
    assert merged(".check")["border"] == "2px solid var(--green)"


# Radii (AC-39, ADR 0035 Decision 5)

RADIUS_OK = {"0", "var(--radius-outer)", "var(--radius-inner)"}


def radius_problems(css: str) -> list[str]:
    return [
        f"{prop}: {value}"
        for prop, value in declarations(without_root(css))
        if re.fullmatch(r"border(-[a-z]+)*-radius", prop) and not set(value.split()) <= RADIUS_OK
    ]


def test_radii_are_tokens() -> None:
    css = read_css()
    assert radius_problems(css) == []
    found = tokens(css)
    assert "--radius" not in found
    assert found["--radius-outer"] == "16px"
    assert found["--radius-inner"] == "4px"


@pytest.mark.parametrize("value", ["999px", "50%", "12px", "var(--space-2)", "var(--radius)"])
def test_radius_checker_refuses(value: str) -> None:
    assert radius_problems(f".x {{ border-radius: {value}; }}")


def test_inner_radius_is_outer_minus_gap() -> None:
    padding = merged(".card")["padding"]
    assert px("var(--radius-outer)") - px(padding) == px("var(--radius-inner)")


# Spacing (AC-34, ADR 0035 Decision 6)

SPACING_PROP = re.compile(
    r"(margin|padding|scroll-margin|scroll-padding)(-[a-z]+)?|gap|row-gap|column-gap"
)
SIZE_TOKEN = r"var\(--(?:space-\d+|inset|tabbar-h|pickbar-h|tap)\)"
SPACING_VALUE = re.compile(
    rf"0|auto|var\(--(?:space-\d+|inset)\)|calc\({SIZE_TOKEN}(?: \+ {SIZE_TOKEN})*\)"
)


def split_top_level(value: str) -> list[str]:
    parts, depth, current = [], 0, ""
    for ch in value.strip():
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if ch == " " and depth == 0:
            if current:
                parts.append(current)
            current = ""
        else:
            current += ch
    return [*parts, current] if current else parts


def spacing_problems(css: str) -> list[str]:
    problems = []
    for selectors, decls in rules(css):
        for prop, value in decls.items():
            if not SPACING_PROP.fullmatch(prop):
                continue
            for position in split_top_level(value):
                if SPACING_VALUE.fullmatch(position):
                    continue
                if selectors == [".visually-hidden"] and prop == "margin" and value == "-1px":
                    continue
                problems.append(f"{', '.join(selectors)} {{ {prop}: {value} }}")
    return problems


def test_spacing_is_tokens() -> None:
    css = read_css()
    assert spacing_problems(css) == []
    found = tokens(css)
    assert found["--space-8"] == "32px"
    assert found["--tap"] == "44px"
    assert "--space-5" not in found


@pytest.mark.parametrize(
    "bad",
    [
        ".x { margin: 3px; }",
        ".x { padding: 1rem; }",
        ".x { margin: 0.15rem 0; }",
        ".x { padding: calc(var(--space-2) + 1px); }",
        ".x { margin: 0 var(--space-3) 4px 0; }",
        ".x { margin: -1px; }",
        ".x { gap: 1em; }",
        ".x { scroll-margin-top: 10px; }",
    ],
)
def test_spacing_checker_refuses(bad: str) -> None:
    assert spacing_problems(bad)


@pytest.mark.parametrize(
    "good",
    [
        ".x { padding-bottom: calc(var(--tabbar-h) + var(--pickbar-h) + var(--space-6)); }",
        ".x { padding-bottom: calc(var(--tabbar-h) + var(--space-6)); }",
        ".x { margin: 0 var(--space-3) 0 0; }",
        ".x { margin-inline: auto; padding-inline: var(--inset); }",
        ".x { margin-left: calc(var(--tap) + var(--space-3)); }",
        ".visually-hidden { margin: -1px; }",
    ],
)
def test_spacing_checker_allows(good: str) -> None:
    assert spacing_problems(good) == []


def first_space(selector: str, props: tuple[str, ...]) -> int:
    """The first spacing token of the first of ``props`` that the rule for ``selector`` sets."""
    decls = merged(selector)
    for prop in props:
        if prop in decls:
            m = re.search(r"var\((--space-\d+)\)", decls[prop])
            assert m, (selector, prop, decls[prop])
            return px(f"var({m[1]})")
    raise AssertionError(f"{selector} sets none of {props}")


def test_group_gap_smaller_than_between() -> None:
    inside = (".card > * + *", ".field", ".strip")
    between = (".card + .card", "section + section", ".field + .field")
    props = ("gap", "row-gap", "margin-top", "margin")
    smallest_between = min(first_space(s, props) for s in between)
    for selector in inside:
        gap = first_space(selector, props)
        assert gap in (4, 8), (selector, gap)  # --space-1 or --space-2
        assert gap < smallest_between, selector
    assert smallest_between >= 16


# One width and one edge (AC-38, ADR 0035 Decision 4)

PAGE_BOXES = ("main", ".pickbar-inner", ".tabbar-inner")


def test_one_page_width() -> None:
    css = read_css()
    found = tokens(css)
    assert found["--page-width"] == "40rem"
    assert found["--inset"] == "var(--space-4)"
    for selector in PAGE_BOXES:
        decls = merged(selector)
        assert decls["max-width"] == "var(--page-width)", selector
        assert decls["margin-inline"] == "auto", selector
        assert decls["padding-inline"] == "var(--inset)", selector
    for selectors, decls in rules(css):
        if "max-width" in decls and not set(selectors) & set(PAGE_BOXES):
            assert decls["max-width"] == "100%", selectors  # no other page-level width
    assert "min-width: 600px" not in css  # one inset at every width


# Hover and focus (AC-43, ADR 0035 Decision 14)


def media_blocks(css: str, query: str) -> list[str]:
    """The text inside each ``@media <query> { ... }`` block (braces matched)."""
    blocks = []
    for m in re.finditer(re.escape(f"@media {query}"), css):
        start = css.index("{", m.start())
        depth = 0
        for i in range(start, len(css)):
            depth += {"{": 1, "}": -1}.get(css[i], 0)
            if depth == 0:
                blocks.append(css[start + 1 : i])
                break
    return blocks


def hover_problems(css: str) -> list[str]:
    inside = media_blocks(css, "(hover: hover)")
    outside = css
    for block in inside:
        outside = outside.replace(block, "")
    problems = [
        f"{s} is outside @media (hover: hover)"
        for sels, _ in rules(outside)
        for s in sels
        if ":hover" in s
    ]
    seen = {s for sels, _ in rules("".join(inside)) for s in sels}
    problems += [
        f"no {want} inside the hover media"
        for want in ("a.row:hover", ".item:hover")
        if want not in seen
    ]
    for base, state in (("a.row", ":focus-visible"), (".item", ":focus-within")):
        focus = [
            s for sels, d in rules(outside) for s in sels if s == base + state and "background" in d
        ]
        if not focus:
            problems.append(f"{base}{state} sets no background outside the hover media")
    return problems


def test_hover_only_inside_hover_media() -> None:
    assert hover_problems(read_css()) == []
    for selector in ("a.row:hover", ".item:hover"):
        assert merged(selector)["background"] == "var(--tint)"


def test_hover_checker_refuses_bare_hover() -> None:
    bad = (
        "a.row:hover { background: var(--tint); } a.row:focus-visible { background: var(--tint); }"
        " .item:focus-within { background: var(--tint); }"
        " @media (hover: hover) { a.row:hover { background: var(--tint); }"
        " .item:hover { background: var(--tint); } }"
    )
    assert hover_problems(bad)
    good = bad.replace("a.row:hover { background: var(--tint); } a.row:focus", "a.row:focus", 1)
    assert hover_problems(good) == []


# Colour means something (AC-44, ADR 0035 Decision 14)

PALETTE = {
    "--green",
    "--lime",
    "--danger",
    "--ground",
    "--card",
    "--ink",
    "--muted",
    "--line",
    "--tint",
    *[f"--tile-{n}" for n in range(6)],
}


def colour_tokens(css: str) -> set[str]:
    return {k for k, v in tokens(css).items() if re.match(r"#[0-9a-fA-F]{3,8}$|rgba?\(|hsla?\(", v)}


def test_colour_tokens_are_the_palette() -> None:
    assert colour_tokens(read_css()) == PALETTE


def test_colour_checker_sees_a_new_token() -> None:
    assert colour_tokens(":root { --orange: #ff8800; --green: #12402b; }") == {
        "--orange",
        "--green",
    }
    assert colour_tokens(":root { --orange: #ff8800; }") - PALETTE == {"--orange"}


# Lime means picked, current or chosen (ADR 0035 Decision 14, amended by ADR 0038): the chosen
# Like or Dislike button is the third "selected" state.
LIME_SELECTORS = ('.feedback button[aria-pressed="true"]',)


def test_lime_is_for_picked_and_current_only() -> None:
    for selectors, decls in rules(read_css()):
        if any("var(--lime)" in v for v in decls.values()):
            assert all(
                ".current" in s or "picked" in s or s in LIME_SELECTORS for s in selectors
            ), selectors


def test_the_chosen_rating_button_is_lime_with_an_inside_ring() -> None:
    chosen = merged('.feedback button[aria-pressed="true"]')
    assert chosen["background"] == "var(--lime)"
    assert chosen["color"] == "var(--green)"
    assert chosen["outline"] == "2px solid var(--green)"
    # Drawn inside the button so it never pokes past the card's content edge (rule 3.10).
    assert chosen["outline-offset"] == "-2px"
    # The unchosen button stays tonal: no ring and no fill of its own.
    assert "outline" not in merged(".feedback button")
    assert "background" not in merged(".feedback button")


def test_submits_are_auto_width_and_right_aligned() -> None:
    for selector in (".feedback .save-note", ".feedback .summarize-again", ".feedback .save-tag"):
        decls = merged(selector)
        assert decls.get("width") != "100%", selector
        assert decls.get("margin-left") == "auto", selector


def test_key_point_actions_sit_in_one_fixed_column() -> None:
    actions = merged(".feedback .key-point .row-actions")
    assert actions["display"] == "flex"
    assert actions["flex-direction"] == "column"
    assert actions["align-items"] == "flex-end"
    assert actions["align-self"] == "center"


def test_button_variants_in_the_stylesheet() -> None:
    assert merged(".button.primary")["background"] == "var(--green)"
    assert merged(".button.primary")["color"] == "var(--card)"
    assert merged(".button.tonal")["background"] == "var(--tint)"
    assert merged(".button.tonal")["color"] == "var(--green)"
    assert merged(".button.text")["color"] == "var(--green)"
    assert merged(".button.text")["text-decoration"].startswith("underline")
    assert ".secondary" not in read_css()
    for selectors, decls in rules(read_css()):
        if any(s in ("button", ".button") for s in selectors):
            assert decls.get("background") != "var(--green)"  # only .primary fills


def test_text_buttons_sit_flush_with_the_content_edges() -> None:
    """Rule 3.10: a text button keeps its 44 px height but has no inline padding of its own."""
    for selector in (".feedback .button.text", ".button.text.all-weeks"):
        decls = merged(selector)
        assert decls.get("padding-inline") == "0", selector
    assert merged(".feedback button")["min-height"] == "44px"
    assert merged(".button.text.all-weeks")["min-height"] == "44px"


def test_legend_floats_inside_the_fieldset_card() -> None:
    """With no border a bare legend straddles the card top edge; floating it keeps it inside."""
    assert rule_for("legend", "float") == "left"
    assert rule_for("legend", "width") == "100%"


def test_icons_are_solid() -> None:
    # ADR 0035 Decision 16: solid shapes filled with the text colour, no outline.
    assert rule_for(".icon", "fill") == "currentColor"
    assert rule_for(".icon", "stroke") == "none"
    assert rule_for(".icon", "stroke-width") is None


# --- guards for rules the app already keeps (#271, ADR 0035 Decision 15) -------------------

PATTERN_FUNCTIONS = ("url(", "image-set(", "gradient(", "repeating-")
FONT_URL = re.compile(r'url\("/static/fonts/[\w.-]+\.woff2"\)')


def font_face_bodies(css: str) -> list[str]:
    return re.findall(r"@font-face\s*\{([^{}]*)\}", css)


def pattern_problems(css: str) -> list[str]:
    """A background that draws a picture, pattern or gradient, or a ``url(`` that is not a font."""
    problems = []
    for prop, value in declarations(css):
        low = value.lower()
        if prop == "background-image" and low != "none":
            problems.append(f"background-image: {value}")
        elif prop == "background" and any(f in low for f in PATTERN_FUNCTIONS):
            problems.append(f"background: {value}")
    rest = css
    for body in font_face_bodies(css):
        for src in re.findall(r"src\s*:\s*([^;]+)", body):
            urls = re.findall(r"url\([^)]*\)", src)
            if not all(FONT_URL.fullmatch(u) for u in urls):
                problems.append(f"@font-face src outside /static/fonts/: {src.strip()}")
        rest = rest.replace(body, re.sub(r"src\s*:[^;]+;?", "", body))
    if "url(" in rest.lower():
        problems.append("url( outside the src of an @font-face rule")
    return sorted(set(problems))


def test_no_pattern_background() -> None:
    assert pattern_problems(read_css()) == []


FONT_FACE = (
    '@font-face { font-family: "B"; font-weight: 400; '
    'src: url("/static/fonts/bricolage-grotesque-400.woff2") format("woff2"); }'
)


@pytest.mark.parametrize(
    "bad",
    [
        "body { background: url(/x.png) }",
        ".a { background-image: url(/x.svg) }",
        ".a { background-image: linear-gradient(red, blue); }",
        ".a { background: repeating-linear-gradient(red, blue); }",
        ".a { background: image-set(url(a.png) 1x); }",
        ".a { content: url(/x.png); }",
        '@font-face { src: url("/elsewhere/a.woff2") format("woff2"); }',
        '@font-face { src: url("https://example.com/a.woff2"); }',
        FONT_FACE + ".a { mask: url(/static/fonts/x.woff2); }",
    ],
)
def test_pattern_checker_refuses(bad: str) -> None:
    assert pattern_problems(bad)


@pytest.mark.parametrize(
    "good",
    [
        ".a { background: var(--card); }",
        ".a { background-image: none; }",
        "@media print { body { background: none; } }",
        FONT_FACE,
        FONT_FACE + FONT_FACE.replace("400", "700"),
    ],
)
def test_pattern_checker_allows(good: str) -> None:
    assert pattern_problems(good) == []


def motion_problems(css: str) -> list[str]:
    problems = ["@keyframes" for _ in re.findall(r"@(?:-\w+-)?keyframes", css, re.I)]
    for prop, value in declarations(css):
        moving = re.match(r"(-\w+-)?(animation|transition)(-|$)", prop)
        if moving or (prop == "scroll-behavior" and value.lower() == "smooth"):
            problems.append(f"{prop}: {value}")
    return problems


def test_no_motion() -> None:
    assert motion_problems(read_css()) == []


@pytest.mark.parametrize(
    "bad",
    [
        "@keyframes spin { from { opacity: 0; } to { opacity: 1; } }",
        ".a { animation: spin 1s; }",
        ".a { animation-duration: 1s; }",
        ".a { transition: opacity 0.2s; }",
        ".a { transition-property: color; }",
        "html { scroll-behavior: smooth; }",
        ".placeholder { -webkit-animation: pulse 1s; }",
    ],
)
def test_motion_checker_refuses(bad: str) -> None:
    assert motion_problems(bad)


@pytest.mark.parametrize(
    "good",
    [
        ".a { color: var(--ink); }",
        "html { scroll-behavior: auto; }",
        ".a { background: var(--tint); }",
    ],
)
def test_motion_checker_allows(good: str) -> None:
    assert motion_problems(good) == []
