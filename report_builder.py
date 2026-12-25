"""Build the family's GitHub Pages sites: one styled analysis page per
study (docs/index.html rendered from its README plus embedded interactive
figures), a card-grid landing page for the hub, and an index for the
scouting one-pagers.

The pages aim at the register of a professional analytics group or a data
journalist's methods page: restrained neutral chrome, one accent, a wide
readable measure, tables that scroll rather than overflow, the family's
glossary tooltips carried through, and the interactive plotly figures
embedded as cards. Light and dark are both first-class; the embedded
figures re-render through a light->dark palette map at view time, so
they follow the reader's color scheme like every other surface.

Run: python report_builder.py --all         every repo's docs/
     python report_builder.py <repo> ...    just those repos
"""
from __future__ import annotations

import html as html_lib
import json
import re
import shutil
import sys
from pathlib import Path

import family_brand
import family_fonts
import glossary
import markdown

REPO = Path(__file__).resolve().parent
SIBLINGS = REPO.parent
GH = "https://github.com/ismayc"
PAGES = "https://ismayc.github.io"
OG_IMAGE = family_brand.OG_IMAGE
FAVICON = family_brand.FAVICON

STUDIES = ["jersey-height-study", "playbyplay-study", "tracking-study",
           "lineup-valuation-study", "shot-quality-study", "draft-study"]
# A study listed nowhere here (a private one) still builds when named,
# `report_builder.py <repo>`, if it has docs/story.md; it gets no hub card
# and `--all` skips it. Its kicker, if any, is docs/kicker.txt in its repo,
# so this public file never names it.

# Display face for headings (family identity, shared with the mebounds
# story), inlined as data URIs so it renders identically offline.
FONTS = f"<style>{family_fonts.FONT_FACE_CSS}</style>"

# The family SVG chart engine that replaces plotly in published figures.
FAMPLOT_JS = (REPO / "famplot.js").read_text()

# Resolve the theme before first paint: saved choice, else OS preference.
# Also arm the scroll reveals here rather than at the end of the body, so
# the copy is never painted visible and then yanked back to opacity 0.
THEME_BOOT = """<script>
(function () {
  try {
    var t = localStorage.getItem("family:theme");
    if (t === "dark" || t === "light") {
      document.documentElement.dataset.theme = t;
    }
  } catch (e) {}
  try {
    if ("IntersectionObserver" in window &&
        !matchMedia("(prefers-reduced-motion: reduce)").matches) {
      document.documentElement.classList.add("reveal");
      // Failsafe: if the observer never runs (script error, blocked
      // inline JS), un-hide everything rather than serve a blank page.
      setTimeout(function () {
        if (!window.__revealReady) {
          document.documentElement.classList.remove("reveal");
        }
      }, 2500);
    }
  } catch (e) {}
})();
</script>"""

# Masthead toggle: cycles dark/light, persists, and rebroadcasts the theme
# to every embedded figure iframe (their engines listen for famTheme).
THEME_SCRIPT = """<script>
(function () {
  function current() {
    var t = document.documentElement.dataset.theme;
    if (t === "dark" || t === "light") { return t; }
    return matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark" : "light";
  }
  function broadcast() {
    var t = document.documentElement.dataset.theme || "auto";
    document.querySelectorAll("iframe").forEach(function (f) {
      try { f.contentWindow.postMessage({famTheme: t}, "*"); } catch (e) {}
    });
  }
  var btn = document.querySelector(".themebtn");
  if (btn) {
    btn.addEventListener("click", function () {
      var next = current() === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem("family:theme", next); } catch (e) {}
      broadcast();
    });
  }
  window.addEventListener("load", broadcast);
  // Each figure reports its rendered height (famplot's chart height follows
  // the frame's width); fit the frame to it so phones get no clipped chart
  // and no empty band under a shrunken one.
  window.addEventListener("message", function (e) {
    if (!e.data || !e.data.famHeight) { return; }
    document.querySelectorAll("iframe").forEach(function (f) {
      if (f.contentWindow !== e.source) { return; }
      var cs = getComputedStyle(f);
      var pad = parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom);
      f.style.height = Math.ceil(e.data.famHeight + pad + 4) + "px";
    });
  });
  document.querySelectorAll("iframe").forEach(function (f) {
    f.addEventListener("load", function () {
      var t = document.documentElement.dataset.theme || "auto";
      try { f.contentWindow.postMessage({famTheme: t}, "*"); } catch (e) {}
    });
  });
})();
</script>"""

# Reveal each block as it scrolls in, staggering siblings so a grid of
# cards cascades instead of swinging in as one slab. Everything already on
# screen at load fires immediately, because the observer reports intersecting
# targets on first observation.
REVEAL_SCRIPT = """<script>
(function () {
  var root = document.documentElement;
  if (!root.classList.contains("reveal")) { return; }
  var els = document.querySelectorAll(
    "main > *:not(.hero):not(.tiles):not(.cards)," +
    " .hero > *, .tiles > *, .cards > *");
  var io = new IntersectionObserver(function (entries) {
    // Stagger within the batch that crossed together, not by absolute
    // sibling index: a card grid cascades, a lone paragraph scrolled to
    // on its own gets no delay at all.
    var n = 0;
    entries.forEach(function (entry) {
      if (!entry.isIntersecting) { return; }
      var el = entry.target;
      el.style.transitionDelay = Math.min(n++ * 70, 420) + "ms";
      el.classList.add("is-in");
      io.unobserve(el);
    });
  }, {threshold: 0.08, rootMargin: "0px 0px -6% 0px"});
  Array.prototype.forEach.call(els, function (el) { io.observe(el); });
  window.__revealReady = true;
})();
</script>"""

# Sticky section nav: marks the link for the section being read. A section
# counts as current once its top passes just under the bar; the active link is
# kept in view when the row scrolls sideways on narrow screens.
NAV_SCRIPT = """<script>
(function () {
  var nav = document.querySelector(".sectionnav");
  if (!nav) { return; }
  var links = Array.prototype.slice.call(nav.querySelectorAll("a"));
  var row = nav.querySelector(".inner");
  var targets = links.map(function (a) {
    return document.getElementById(a.getAttribute("href").slice(1));
  });
  var last = null;
  // A wrapped nav is taller, so a jump must clear its measured height.
  function measure() {
    document.documentElement.style.setProperty(
      "--nav-h", nav.getBoundingClientRect().height + "px");
  }
  function update() {
    var edge = nav.getBoundingClientRect().bottom + 24, cur = -1;
    targets.forEach(function (t, i) {
      if (t && t.getBoundingClientRect().top <= edge) { cur = i; }
    });
    // At the foot of the page the last sections are too short to reach the
    // bar, so the final one counts as current there.
    var de = document.documentElement;
    if (window.scrollY + window.innerHeight >= de.scrollHeight - 2) { cur = targets.length - 1; }
    if (cur === last) { return; }
    last = cur;
    links.forEach(function (a, i) {
      if (i === cur) { a.setAttribute("aria-current", "true"); }
      else { a.removeAttribute("aria-current"); }
    });
    var a = links[cur];
    if (a && row) {
      var l = a.offsetLeft, r = l + a.offsetWidth;
      if (l < row.scrollLeft || r > row.scrollLeft + row.clientWidth) {
        row.scrollLeft = Math.max(0, l - 16);
      }
    }
  }
  // Straight from the event, not via requestAnimationFrame, which stalls in
  // background tabs and offscreen frames; eight rect reads per scroll is cheap.
  window.addEventListener("scroll", update, {passive: true});
  window.addEventListener("resize", function () { measure(); update(); });
  measure();
  update();
})();
</script>"""

NAV_BEAT = re.compile(r'<div class="eyebrow beat">([^<]+)</div>')
NAV_H2 = re.compile(r"<h2>([^<]+)</h2>")
METHOD_H2 = "Method, code, and verification"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", html_lib.unescape(text).lower()).strip("-")


def section_nav(body: str, short: dict[str, str] | None = None) -> tuple[str, str]:
    """Give each section an id and return the sticky nav that links them.

    Story pages group their sections under eyebrow beats ("The question",
    "Limits"), so the nav lists those, plus the method section at the end.
    A page without beats lists its h2 headings, with `short` giving a shorter
    nav label for a heading. Fewer than three sections gets no nav."""
    seen: set[str] = set()
    items: list[tuple[str, str]] = []

    def unique(s: str) -> str:
        base, n = s or "section", 2
        while s in seen or not s:
            s, n = f"{base}-{n}", n + 1
        seen.add(s)
        return s

    def beat(m: re.Match) -> str:
        sid = unique(slug(m[1]))
        items.append((sid, m[1]))
        return f'<div class="eyebrow beat" id="{sid}">{m[1]}</div>'

    def h2(m: re.Match) -> str:
        label = m[1]
        if has_beats and html_lib.unescape(label) not in (METHOD_H2, KEY_TERMS_H2):
            return m[0]
        sid = unique(slug(label))
        plain = html_lib.unescape(label)
        items.append((sid, "Method" if plain == METHOD_H2
                      else (short or {}).get(plain, label)))
        return f'<h2 id="{sid}">{label}</h2>'

    has_beats = bool(NAV_BEAT.search(body))
    # One pass over both patterns keeps the links in page order.
    body = re.sub(f"{NAV_BEAT.pattern}|{NAV_H2.pattern}",
                  lambda m: beat(NAV_BEAT.fullmatch(m[0])) if m[0].startswith("<div") else h2(NAV_H2.fullmatch(m[0])),
                  body)
    if len(items) < 3:
        return body, ""
    links = "".join(f'<a href="#{sid}">{label}</a>' for sid, label in items)
    return body, f'<nav class="sectionnav" aria-label="Sections"><div class="inner">{links}</div></nav>'


# Hub landing-page config: repo -> (kicker, one-line headline)
HUB_CARDS = {
    "jersey-height-study": (
        "46 seasons of rosters",
        "Much of the “players are getting shorter” trend is one 2019-20 "
        "step that the same returning players show: ~75% of the net "
        "decline (95% interval 42% to 169%), timed with a league "
        "measurement rule. The jersey numbers really did shrink: the "
        "median nearly halved. The WNBA never had the big-number habit "
        "to lose."),
    "playbyplay-study": (
        "Play-by-play, three NBA and three WNBA seasons",
        "The 2-for-1 adds a real possession at a small shot-quality "
        "cost, and ~+0.2 net points a quarter-end over three NBA "
        "seasons, an association rather than a controlled effect. "
        "Whether holding for the last shot costs points is unsettled: "
        "the answer flips sign on one thin group of possessions."),
    "tracking-study": (
        "686,381 frames of raw SportVU",
        "A 2.5–6 s per-game clock offset between tracking and "
        "play-by-play fabricates findings if unhandled. After "
        "calibration the possession join agrees on 97.6% of shots "
        "in-sample and 95.9% held out by game."),
    "lineup-valuation-study": (
        "Every five-man lineup, two seasons",
        "Player and lineup value from a teammates-only lineup ridge, "
        "checked against an opponent-adjusted stint model in both seasons, "
        "with intervals that show how little one season can separate."),
    "shot-quality-study": (
        "218,701 shots (+ G League, + WNBA)",
        "Shot selection repeats (r ≈ .9); shot-making half-repeats "
        "(r ≈ .6). The EB projection built on that beats naive "
        "carry-forward by ~10%, though plain shrinkage of raw points "
        "per shot ties it."),
    "draft-study": (
        "56,781 college player-seasons",
        "On held-out drafts, college box scores show no detectable gain "
        "over the pick."),
}

# Later analyses. A repo added here also needs a place in HUB_CATEGORIES, or
# the hub build stops. "href" overrides the card's read link; "extra" appends
# an additional link. A repo listed here that also has docs/story.md gets its
# page built like a study.
NEW_CARDS = {
    "mebounds": {
        "kicker": "2M play-by-play events, WNBA × NBA",
        "headline": (
            "Angel Reese's “mebound” holds up over her career: 132 "
            "mebounds, 11.9% of her rebounds (95% interval 9.9% to 13.8%), "
            "about three times the WNBA rate on missed twos. Her "
            "single-season leads are less certain."),
    },
    "draft-potential-by-team": {
        "kicker": "27 draft classes, priced by slot",
        "headline": (
            "Oklahoma City, with its Seattle years, leads at +489 Win "
            "Shares above slot, but 25 of 30 franchise intervals cross "
            "zero and none clears it after a multiplicity adjustment: "
            "provable draft skill is rare. The era's biggest steal went "
            "first overall."),
        "href": f"{PAGES}/draft-potential-by-team/analysis/",
        "extra": (f'<a href="{PAGES}/draft-potential-by-team/">'
                  "interactive viewer</a>"),
    },
    "contract-year-study": {
        "kicker": "NBA contract years, 1999-00 to 2025-26",
        "headline": (
            "Role players do a little better in contract years in the main "
            "comparison (+0.21 Box Plus/Minus), but not among veteran "
            "contracts; stars do not (−0.25)."),
    },
    "playoff-series-study": {
        "kicker": "Every NBA and WNBA playoff series",
        "headline": (
            "Game 1 three-point accuracy is not worse than the rest of the "
            "series (NBA −0.03 points). NBA teams take a smaller share of "
            "their shots from three in Game 1, and part of that gap comes "
            "from Game 1's lower free-throw rate."),
    },
    "elam-ending-study": {
        "kicker": "4,866 games under a target-score ending",
        "headline": (
            "Under TBT settings the Elam Ending barely moves the odds of "
            "the team ahead and turns off the clock that stretches a close NBA "
            "game's last two minutes to a median of 10.2 real minutes (how long "
            "an Elam ending would take is not measured). How many winners it "
            "would change (about 3% in a replay), this data cannot pin down."),
    },
    "heliocentrism-study": {
        "kicker": "35,492 NBA and 6,469 WNBA games",
        "headline": (
            "NBA offenses did not become solar systems: the top creator's "
            "per-game share went from 31.5% to 30.5% between the first and "
            "last five seasons, a fall not distinguishable from zero. In 2026 "
            "alone the WNBA's per-game share was higher, a gap that does not "
            "hold after adjusting for 30 seasons."),
    },
    "safe-lead-study": {
        "kicker": "35,492 NBA and 6,469 WNBA games",
        "headline": (
            "A double-digit lead entering the fourth is less safe than it was: "
            "NBA teams down 10 to 14 won 5.8% of the time in the first five "
            "seasons and 10.1% in the last five."),
    },
    "kills-study": {
        "kicker": "31,197 NBA and 3,880 WNBA games",
        "headline": (
            "Three straight stops tell you little that a defense's stop rate "
            "does not, but the count still has a record book: 22 straight "
            "scoreless possessions, twice."),
    },
    "fouls-study": {
        "kicker": "35,492 NBA and 6,469 WNBA games",
        "headline": (
            "Shooting fouls have been the NBA's most called foul every season "
            "since 2000-01, and officials differ from their crewmates in the "
            "same games by 9.8% (sd) in how many fouls they call."),
    },
    "attendance-study": {
        "kicker": "49,108 NBA and 6,494 WNBA games",
        "headline": (
            "Winning fills the arena: +10 points of record adds 3.2 points of "
            "NBA capacity. Early in a season, last season's record counts "
            "more; by the last third, this season's does. Caitlin Clark's "
            "2024 Fever added 89% to WNBA road crowds."),
    },
}

# Study-page footer: the steps that run in Python only, as each study's
# README states them (November 28, 2026 review). Each note ends with a space.
R_SCOPE_NOTES = {
    "tracking-study": (
        "R starts from the de-duplicated frames (<code>data/moments/</code>), "
        "because the raw feed is not kept on disk. "),
    "lineup-valuation-study": (
        "the stint builders run in Python only (2023-24 uses the nba-on-court "
        "package, 2025-26 its own PlayByPlayV3 builder), and R starts from "
        "the built stints. "),
    "shot-quality-study": "the source check runs in Python only. ",
    "playbyplay-study": (
        "the bulk-archive decision table in the correction note has no R "
        "version. "),
    "jersey-height-study": (
        "the number explorer tile runs in Python only, with its own replay "
        "gate. "),
}

# The hub groups every study by the kind of question it answers, in this
# order: (heading, one-line description, repos in card order).
HUB_CATEGORIES = [
    ("Game strategy and endings",
     "When to shoot, when a lead is safe, and what a different ending would "
     "change.",
     ["safe-lead-study", "playbyplay-study", "elam-ending-study"]),
    ("Shooting and offense",
     "What repeats in shooting, who creates the offense, and whether threes "
     "go cold in Game 1.",
     ["shot-quality-study", "heliocentrism-study", "playoff-series-study"]),
    ("Player value and contracts",
     "What a player adds to a lineup, whether a contract year changes "
     "performance, and whether the mebound is earned.",
     ["lineup-valuation-study", "contract-year-study", "mebounds"]),
    ("The draft",
     "What public college stats add to the pick, and whether any franchise "
     "provably beats its draft slots.",
     ["draft-study", "draft-potential-by-team"]),
    ("Measurement and data quality",
     "Whether a popular stat measures anything new, and two cases where the "
     "data moved instead of the game: a rule change behind a famous trend, "
     "and a clock latency in raw tracking.",
     ["kills-study", "jersey-height-study", "tracking-study"]),
    ("Officiating",
     "Which fouls and violations officials call most, and how officials "
     "working the same games differ.",
     ["fouls-study"]),
    ("Fans and the arena",
     "What fills the seats: winning this season and last, the visiting "
     "team, the calendar, and a new arena.",
     ["attendance-study"]),
]


# Short labels so the hub's sticky nav fits on one desktop row. The headings
# on the page keep their full names.
HUB_NAV_LABELS = {
    "Game strategy and endings": "Strategy",
    "Shooting and offense": "Shooting",
    "Player value and contracts": "Player value",
    "The draft": "Draft",
    "Measurement and data quality": "Measurement",
    "Officiating": "Officiating",
    "Fans and the arena": "Fans",
    "The layers on top": "Layers",
    "Also live": "Also live",
    "Standards & references": "References",
}


def check_hub_categories() -> None:
    """Stop the build unless each study card sits in exactly one category.

    Without this, a study added to NEW_CARDS alone would vanish from the hub
    with no error."""
    placed = [r for _, _, repos in HUB_CATEGORIES for r in repos]
    expected = set(HUB_CARDS) | set(NEW_CARDS)
    missing = sorted(expected - set(placed))
    unknown = sorted(set(placed) - expected)
    repeated = sorted({r for r in placed if placed.count(r) > 1})
    if missing or unknown or repeated:
        raise ValueError(
            f"HUB_CATEGORIES is out of step: missing {missing}, "
            f"no card for {unknown}, repeated {repeated}")


CSS = """
:root {
  --ink: #161512; --ink-2: #52514e; --ink-3: #898781;
  --surface: #faf9f6; --surface-2: #f2f1ea; --rule: #e1e0d9;
  --accent: #eb6834; --accent-ink: #a83f12; --fig-surface: #fcfcfb;
  --ease: cubic-bezier(.22, .61, .36, 1);
  --dg-box: #f2f1ea; --c1: #2a78d6; --c2: #eb6834; --c3: #1baf7a;
  --c4: #eda100; --c8: #e34948;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --ink: #f5f3ec; --ink-2: #c3c2b7; --ink-3: #898781;
    --surface: #0f0e0d; --surface-2: #1a1a19; --rule: #2c2c2a;
    --accent: #d95926; --accent-ink: #ea9066; --fig-surface: #1a1a19;
    --dg-box: #2a2a28; --c1: #3987e5; --c2: #d95926; --c3: #199e70;
    --c4: #c98500; --c8: #e66767;
  }
}
:root[data-theme="dark"] {
  --ink: #f5f3ec; --ink-2: #c3c2b7; --ink-3: #898781;
  --surface: #0f0e0d; --surface-2: #1a1a19; --rule: #2c2c2a;
  --accent: #d95926; --accent-ink: #ea9066; --fig-surface: #1a1a19;
  --dg-box: #2a2a28; --c1: #3987e5; --c2: #d95926; --c3: #199e70;
  --c4: #c98500; --c8: #e66767;
}
* { box-sizing: border-box; }
img { max-width: 100%; height: auto; }
body { margin: 0; background: var(--surface); color: var(--ink);
  font: 17px/1.65 system-ui, -apple-system, "Segoe UI", Helvetica, Arial,
  sans-serif; }
.display, h1, h2, .masthead .family, .card h3 {
  font-family: "Barlow Condensed", system-ui, sans-serif; }
.masthead { border-bottom: 1px solid var(--rule); }
.masthead .inner { width: min(1200px, 94vw); margin: 0 auto; padding: .8rem 0;
  display: flex; gap: 1rem; align-items: baseline; flex-wrap: wrap; }
.masthead a { color: var(--ink-2); text-decoration: none; font-size: .88rem; }
.masthead a:hover { color: var(--accent-ink); }
.masthead .family { font-weight: 600; font-size: 1.05rem;
  text-transform: uppercase; letter-spacing: .08em; color: var(--ink); }
.masthead .spacer { flex: 1; }
.themebtn { background: none; border: 1px solid var(--rule);
  border-radius: 999px; width: 30px; height: 30px; cursor: pointer;
  color: var(--ink-2); font-size: .95rem; line-height: 1;
  align-self: center; }
.themebtn:hover { border-color: var(--accent); color: var(--ink); }
.eyebrow { font-family: "Barlow Condensed", system-ui, sans-serif;
  font-weight: 500; font-size: 1rem; letter-spacing: .14em;
  text-transform: uppercase; color: var(--ink-3); margin-top: 1.6rem; }
.eyebrow + h1 { margin-top: .3rem; }
.eyebrow.beat { margin: 2.4rem 0 0; padding-top: 1.2rem;
  border-top: 1px solid var(--rule); color: var(--accent-ink); }
.eyebrow.beat + h2 { border-top: none; padding-top: 0; margin-top: .2rem; }
.tiles { display: grid;
  grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
  gap: .9rem; margin: 1.8rem 0; }
.tile { background: var(--surface-2); border: 1px solid var(--rule);
  border-radius: 8px; padding: 1rem 1.1rem .9rem; }
.tile .label { font-size: .78rem; letter-spacing: .06em;
  text-transform: uppercase; color: var(--ink-3); }
.tile .value { font-family: "Barlow Condensed", system-ui, sans-serif;
  font-weight: 600; font-size: 2.7rem; line-height: 1.05; margin-top: .2rem;
  color: var(--ink); }
.tile .value small { font-size: 1.4rem; color: var(--ink-2);
  font-weight: 500; }
.tile .sub { font-size: .84rem; color: var(--ink-2); margin-top: .15rem; }
main { width: min(1200px, 94vw); margin: 0 auto; padding: 1.5rem 0 4rem; }
h1 { font-weight: 600; font-size: 2.7rem; line-height: 1.02;
  text-transform: uppercase; letter-spacing: .01em; text-wrap: balance;
  margin: 1.2rem 0 .6rem; }
h2 { font-weight: 600; font-size: 1.75rem; line-height: 1.08;
  text-transform: uppercase; letter-spacing: .02em; margin: 2.2rem 0 .6rem;
  padding-top: 1rem; border-top: 1px solid var(--rule); }
h3 { font-size: 1.08rem; margin: 1.6rem 0 .4rem; }
a { color: var(--accent-ink); text-decoration-thickness: 1px;
  text-underline-offset: 2px; }
p, li { color: var(--ink); }
code { background: var(--surface-2); border: 1px solid var(--rule);
  border-radius: 4px; padding: .08em .35em; font-size: .86em; }
pre { background: var(--surface-2); border: 1px solid var(--rule);
  border-radius: 8px; padding: .8rem 1rem; overflow-x: auto; }
pre code { background: none; border: none; padding: 0; }
blockquote { margin: 1.2rem 0; padding: .8rem 1.1rem;
  background: var(--surface-2); border-left: 3px solid var(--accent);
  border-radius: 0 8px 8px 0; font-size: .92rem; }
blockquote p { margin: .3rem 0; }
.tablewrap { overflow-x: auto; margin: 1rem 0; }
table { border-collapse: collapse; width: 100%; font-size: .9rem;
  font-variant-numeric: tabular-nums; }
th { text-align: left; color: var(--ink-2); font-weight: 600;
  border-bottom: 2px solid var(--rule); padding: .4rem .6rem; }
td { border-bottom: 1px solid var(--rule); padding: .4rem .6rem;
  vertical-align: top; }
abbr[data-tip] { text-decoration: underline dotted var(--accent);
  text-underline-offset: 2px; cursor: help; position: relative; }
abbr[data-tip]:hover::after { content: attr(data-tip); position: absolute;
  left: 0; top: 1.5em; z-index: 40; background: var(--ink);
  color: var(--surface); padding: .5rem .75rem; border-radius: 7px;
  width: max-content; max-width: min(340px, 80vw); font-size: .82rem;
  line-height: 1.45; font-weight: 400; white-space: normal;
  box-shadow: 0 4px 16px rgba(0,0,0,.28); pointer-events: none; }
hr { border: none; border-top: 1px solid var(--rule); margin: 2rem 0; }
.figure-card { background: var(--fig-surface); border: 1px solid var(--rule);
  border-radius: 10px; margin: 1.4rem 0; overflow: hidden; }
.figure-card iframe { display: block; width: 100%; height: 560px;
  border: none; padding: .75rem 1rem 0 1.1rem;
  background: var(--fig-surface); }
/* inline explainer diagrams (famdiagram.py): colors are page tokens, so
   they follow the theme; the narrow layout replaces the wide one on phones */
.diagram-card .dg-wrap { padding: 1rem 1.1rem .6rem; }
.diagram-card svg.dg { display: block; width: 100%; height: auto; }
.diagram-card .dg-narrow { display: none; }
@media (max-width: 640px) {
  .diagram-card .dg-has-narrow .dg-wide { display: none; }
  .diagram-card .dg-has-narrow .dg-narrow { display: block; }
  .diagram-card .dg-wrap { padding: .7rem .6rem .4rem; }
}
.dg .dg-text { font-family: system-ui, -apple-system, "Segoe UI", Helvetica,
  Arial, sans-serif; }
.dg .dg-display { font-family: "Barlow Condensed", system-ui, sans-serif;
  font-weight: 600; letter-spacing: .01em; }
.dg-f-ink { fill: var(--ink); } .dg-s-ink { stroke: var(--ink); }
.dg-f-ink2 { fill: var(--ink-2); } .dg-s-ink2 { stroke: var(--ink-2); }
.dg-f-ink3 { fill: var(--ink-3); } .dg-s-ink3 { stroke: var(--ink-3); }
.dg-f-rule { fill: var(--rule); } .dg-s-rule { stroke: var(--rule); }
.dg-f-surface { fill: var(--fig-surface); } .dg-s-surface { stroke: var(--fig-surface); }
.dg-f-surface2 { fill: var(--dg-box); } .dg-s-surface2 { stroke: var(--dg-box); }
.dg-f-accent { fill: var(--accent); } .dg-s-accent { stroke: var(--accent); }
.dg-f-nba { fill: var(--c1); } .dg-s-nba { stroke: var(--c1); }
.dg-f-wnba { fill: var(--c2); } .dg-s-wnba { stroke: var(--c2); }
.dg-f-c3 { fill: var(--c3); } .dg-s-c3 { stroke: var(--c3); }
.dg-f-c4 { fill: var(--c4); } .dg-s-c4 { stroke: var(--c4); }
.dg-f-c8 { fill: var(--c8); } .dg-s-c8 { stroke: var(--c8); }
.dg-f-none { fill: none; } .dg-s-none { stroke: none; }
.dg line, .dg path { stroke-linecap: round; stroke-linejoin: round; }
.figure-card figcaption { padding: .55rem .9rem; font-size: .85rem;
  color: var(--ink-3); border-top: 1px solid var(--rule);
  background: var(--surface); }
footer { border-top: 1px solid var(--rule); margin-top: 3rem;
  padding: 1rem 1.25rem; font-size: .85rem; color: var(--ink-3);
  text-align: center; }
footer a { color: var(--ink-2); }
details.terms { margin: 1rem 0; border: 1px solid var(--rule);
  border-radius: 8px; background: var(--surface-2); font-size: .9rem; }
details.terms summary { padding: .55rem .9rem; cursor: pointer;
  color: var(--ink-2); font-weight: 600; }
details.terms ul { margin: 0; padding: .2rem 1.4rem .8rem; }
details.terms li { margin: .3rem 0; color: var(--ink-2); }
/* sticky section nav (study pages and the hub): the masthead scrolls away,
   this stays. It wraps on a desktop and scrolls sideways on a phone. */
.sectionnav { position: sticky; top: 0; z-index: 30; background: var(--surface);
  border-bottom: 1px solid var(--rule); }
.sectionnav .inner { width: min(1200px, 94vw); margin: 0 auto; display: flex;
  gap: 1.3rem; overflow-x: auto; white-space: nowrap; scrollbar-width: none;
  padding: .55rem 0 .45rem; }
.sectionnav .inner::-webkit-scrollbar { display: none; }
@media (min-width: 768px) { .sectionnav .inner { flex-wrap: wrap;
  row-gap: .25rem; } }
.sectionnav a { font-family: "Barlow Condensed", system-ui, sans-serif;
  font-weight: 500; font-size: .95rem; letter-spacing: .1em;
  text-transform: uppercase; color: var(--ink-3); text-decoration: none;
  padding-bottom: .15rem; border-bottom: 2px solid transparent; }
.sectionnav a:hover { color: var(--ink); }
.sectionnav a[aria-current="true"] { color: var(--accent-ink);
  border-bottom-color: var(--accent); }
main [id] { scroll-margin-top: calc(var(--nav-h, 2.9rem) + .7rem); }
/* hub cards */
.cards { display: grid; grid-template-columns:
  repeat(auto-fit, minmax(290px, 1fr)); gap: 1rem; margin: 1.5rem 0; }
.card { border: 1px solid var(--rule); border-radius: 10px;
  padding: 1rem 1.1rem; background: var(--surface-2);
  display: flex; flex-direction: column; gap: .45rem; }
.card .kicker { font-size: .78rem; text-transform: uppercase;
  letter-spacing: .09em; color: var(--accent-ink); font-weight: 600; }
.card h3 { margin: 0; font-weight: 600; font-size: 1.35rem;
  text-transform: uppercase; letter-spacing: .02em; line-height: 1.05; }
.card p { margin: 0; font-size: .92rem; color: var(--ink-2); flex: 1; }
.card .links { font-size: .88rem; }
.hero { padding: 2.2rem 0 .6rem; }
.hero h1 { font-size: clamp(3rem, 7vw, 4.6rem); margin: .4rem 0 .5rem; }
.hero p.deck { font-size: 1.15rem; color: var(--ink-2); max-width: 50rem; }
/* scroll reveals — each block of the page rises a little as it enters
   the viewport, siblings staggered. The html.reveal gate is set in the
   head boot script, and only when the reader hasn't asked for reduced
   motion, so no-JS and reduce-motion readers get plain static copy. The
   grid containers are exempted: their cells animate individually. */
html.reveal main > *,
html.reveal .hero > *,
html.reveal .tiles > *,
html.reveal .cards > * {
  opacity: 0; transform: translateY(18px);
  transition: opacity .7s var(--ease), transform .7s var(--ease);
}
html.reveal main > .hero,
html.reveal main > .tiles,
html.reveal main > .cards,
html.reveal .is-in { opacity: 1; transform: none; }
@media print {
  html.reveal main > *, html.reveal .hero > *,
  html.reveal .tiles > *, html.reveal .cards > * {
    opacity: 1 !important; transform: none !important; transition: none;
  }
}
"""


def page(title: str, body: str, deck: str = "", repo: str = "",
         nav_labels: dict[str, str] | None = None) -> str:
    fallback = ("Reconciled, validated basketball analytics on public data: "
                "part of the basketball-data-science family.")
    description = deck or fallback
    # Escape for attribute values. Unescape first so an entity already in
    # the text (&amp;) is not escaped twice. A raw double quote in a title
    # ended the og:title attribute early: the kills study's card read only
    # "Is a" in link previews (November 10, 2026).
    title_attr = html_lib.escape(html_lib.unescape(title), quote=True)
    description = html_lib.escape(html_lib.unescape(description), quote=True)
    og_url = f"{PAGES}/{repo or 'basketball-data-science'}/"
    gh_link = (f'<a href="{GH}/{repo}">Code on GitHub</a>' if repo
               else f'<a href="{GH}/basketball-data-science">GitHub</a>')
    nav = ""
    if repo or nav_labels:
        body, nav = section_nav(body, nav_labels)
    # The masthead has the family name (a link to the hub, which lists every
    # study and the scouting reports) and the code link only. The "All
    # studies" and "Scouting one-pagers" links left the hub on November 3,
    # 2026 and every other page on November 10.
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title_attr}</title>
<meta name="description" content="{description}">
{FAVICON}
<meta property="og:type" content="website">
<meta property="og:site_name" content="Basketball Data Science">
<meta property="og:title" content="{title_attr}">
<meta property="og:description" content="{description}">
<meta property="og:url" content="{og_url}">
<meta property="og:image" content="{OG_IMAGE}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:image" content="{OG_IMAGE}">
{FONTS}
{THEME_BOOT}
<style>{CSS}</style>
</head>
<body>
<header class="masthead"><div class="inner">
  <a class="family" href="{PAGES}/basketball-data-science/">Basketball Data Science</a>
  <span class="spacer"></span>
  {gh_link}
  <button class="themebtn" type="button" aria-label="Toggle color theme">◐</button>
</div></header>
{nav}
<main>
{body}
</main>
<footer>Public data · dual-implementation reconciled · every gate scripted ·
<a href="{GH}/basketball-data-science">the family on GitHub</a> ·
<a href="https://sunbirds.ai/">Consulting: sunbirds.ai</a></footer>
{THEME_SCRIPT}
{REVEAL_SCRIPT}
{NAV_SCRIPT if nav else ""}
</body>
</html>
"""


def absolutize_links(html: str, repo: str) -> str:
    """Relative README links (files in the repo) -> GitHub blob URLs."""
    def fix(m: re.Match) -> str:
        href = m.group(1)
        if href.startswith(("http", "#", "mailto:")):
            return m.group(0)
        return f'href="{GH}/{repo}/blob/main/{href}"'
    return re.sub(r'href="([^"]+)"', fix, html)


def wrap_tables(html: str) -> str:
    return (html.replace("<table>", '<div class="tablewrap"><table>')
            .replace("</table>", "</table></div>"))


def caption_from(stem: str) -> str:
    s = re.sub(r"^fig\d+_", "", stem)
    s = re.sub(r"_(py|r)$", "", s)
    return s.replace("_", " ").capitalize()


RESPONSIVE_SNIPPET = """<script>
(function () {
  // Figures are authored on the light family palette; on a dark scheme the
  // same spec is re-rendered through this light->dark map (chrome and series
  // steps from the family palette). Each plot's light spec is remembered so
  // theme flips are lossless in both directions.
  var MAP = {"white": "#1a1a19", "#fff": "#1a1a19", "#fcfcfb": "#1a1a19",
    "#ffffff": "#1a1a19",
    "#f2f1ea": "#21201e", "#eceae2": "#262624", "#e1e0d9": "#2c2c2a",
    "#c3c2b7": "#383835", "#52514e": "#c3c2b7", "#2a3f5f": "#c3c2b7",
    "#0b0b0b": "#f5f3ec", "#161512": "#f5f3ec", "#2a78d6": "#3987e5",
    "#eb6834": "#d95926", "#1baf7a": "#199e70"};
  var mq = window.matchMedia("(prefers-color-scheme: dark)");
  // The parent page's manual theme toggle overrides the OS preference; it
  // arrives as a postMessage from the embedding page.
  var override = null;
  var themeFn = null;
  function isDark() {
    return override ? override === "dark" : mq.matches;
  }
  function stampBody() {
    document.body.classList.toggle("fam-dark", override === "dark");
    document.body.classList.toggle("fam-light", override === "light");
  }
  window.addEventListener("message", function (e) {
    if (!e.data || !e.data.famTheme) { return; }
    var t = e.data.famTheme;
    override = (t === "dark" || t === "light") ? t : null;
    stampBody();
    if (themeFn) { themeFn(); }
  });
  function darken(o) {
    if (typeof o === "string") { return MAP[o.toLowerCase()] || o; }
    if (Array.isArray(o)) { return o.map(darken); }
    if (o && typeof o === "object") {
      var r = {}; for (var k in o) { r[k] = darken(o[k]); } return r;
    }
    return o;
  }
  function copy(o) { return JSON.parse(JSON.stringify(o)); }
  // Hand-built figure pages (e.g. animated histograms) often omit chrome
  // colors and inherit plotly's defaults; pin those to the family's light
  // values so the dark map has something to map.
  function withDefaults(layout) {
    var L = layout ? copy(layout) : {};
    L.paper_bgcolor = L.paper_bgcolor || "#fcfcfb";
    L.plot_bgcolor = L.plot_bgcolor || "#fcfcfb";
    L.font = L.font || {}; L.font.color = L.font.color || "#52514e";
    ["xaxis", "yaxis"].forEach(function (a) {
      L[a] = L[a] || {};
      L[a].gridcolor = L[a].gridcolor || "#e1e0d9";
      if (L[a].zeroline !== false) {
        L[a].zerolinecolor = L[a].zerolinecolor || "#e1e0d9";
      }
    });
    return L;
  }
  // Route every author-side render through the theme: remember the light
  // spec, darken it when the scheme is dark.
  var origReact = null;
  function installWrapper() {
    if (origReact || !window.Plotly) { return; }
    origReact = Plotly.react;
    Plotly.react = function (gd, data, layout, config) {
      var el = typeof gd === "string" ? document.getElementById(gd) : gd;
      var L = withDefaults(layout), D = copy(data || []);
      if (el) { el._lightSpec = {data: copy(D), layout: copy(L),
                                 config: config}; }
      if (isDark()) { D = darken(D); L = darken(L); }
      return origReact.call(Plotly, el || gd, D, L, config);
    };
  }
  installWrapper();
  window.addEventListener("load", function () {
    installWrapper();
    var gs = Array.prototype.slice.call(
      document.querySelectorAll(".plotly-graph-div, .js-plotly-plot"));
    // Plots rendered before the wrapper installed (write_html pages, or a
    // hand-built page that drew during parse): their current spec is the
    // light spec.
    gs.forEach(function (g) {
      if (!g._lightSpec) {
        g._lightSpec = {data: copy(g.data),
                        layout: withDefaults(g.layout)};
      }
    });
    // Re-render each plot from its light spec, darkened when the scheme is
    // dark. Sizing is plotly's own job: the layouts get autosize and every
    // figure ships config {responsive: true}, which react() preserves.
    function theme() {
      gs.forEach(function (g) {
        var src = g._lightSpec;
        var D = copy(src.data), L = copy(src.layout);
        delete L.width; L.autosize = true;
        if (isDark()) { D = darken(D); L = darken(L); }
        origReact.call(Plotly, g, D, L, src.config);
      });
    }
    themeFn = theme;
    stampBody();
    theme();
    if (mq.addEventListener) { mq.addEventListener("change", theme); }
  });
})();
</script>"""

# Dark styling for the figure page itself and for any hand-rolled HTML
# controls a figure embeds (e.g. the jersey study's season buttons). The
# media query covers the OS preference; the fam-dark/fam-light classes are
# stamped by the runtime when the parent page's manual toggle overrides it.
FIGURE_DARK_CSS = """<style>html,body{margin:0;height:100%}
.js-plotly-plot,.plotly-graph-div{height:auto!important}
@media (prefers-color-scheme: dark){
  body:not(.fam-light){background:#1a1a19;color:#c3c2b7}
  body:not(.fam-light) .controls button{background:#1a1a19;color:#c3c2b7;border-color:#383835}
  body:not(.fam-light) .controls button.on{background:#3987e5;color:#0f0e0d;border-color:#3987e5}
  body:not(.fam-light) .seasonlab{color:#f5f3ec}
}
body.fam-dark{background:#1a1a19;color:#c3c2b7}
body.fam-dark .controls button{background:#1a1a19;color:#c3c2b7;border-color:#383835}
body.fam-dark .controls button.on{background:#3987e5;color:#0f0e0d;border-color:#3987e5}
body.fam-dark .seasonlab{color:#f5f3ec}</style>"""


# Bring embedded figures onto the family palette at publish time (the
# committed pipeline outputs stay untouched). Maps the legacy navy/steel
# series colors and plotly's default-template inks and grids to the family
# equivalents; hexes chosen so no figure ends up with two identical series.
FIGURE_COLOR_MAP = {
    "#1E3A5F": "#2a78d6",   # legacy navy marks/buttons -> family blue
    "#9AAFC9": "#9ec5f4",   # legacy steel pair -> family blue, light step
    "#2a3f5f": "#52514e",   # plotly template ink -> family ink-2
    "#C8D4E3": "#e1e0d9",   # plotly template axis lines -> family rule
    "#EBF0F8": "#eceae2",   # plotly template grid -> warm hairline
    "#E5ECF6": "#f2f1ea",   # plotly template plot bg -> family surface-2
    '"paper_bgcolor":"white"': '"paper_bgcolor":"#fcfcfb"',
    '"plot_bgcolor":"white"': '"plot_bgcolor":"#fcfcfb"',
}


def make_figure_responsive(text: str) -> str:
    """Publish-time rewrite of a study figure: swap the plotly CDN engine
    for the family SVG engine (famplot), map any legacy colors onto the
    family palette, let the copy fill its iframe and follow resizes, and
    adapt it to the viewer's color scheme. The committed plotly originals
    stay untouched and remain reproducible from each study's code."""
    text = re.sub(
        r'<script[^>]*src="https://cdn\.plot\.ly/[^"]*"[^>]*></script>',
        lambda m: "<script>" + FAMPLOT_JS + "</script>", text, count=1)
    for old, new in FIGURE_COLOR_MAP.items():
        if old.startswith("#"):
            text = re.sub(re.escape(old), new, text, flags=re.IGNORECASE)
        else:
            text = text.replace(old, new)
    # The chart div takes its height from famplot's SVG (whose height
    # follows the width); a pinned pixel height would overflow the frame
    # once the page fits the frame to the reported chart height.
    text = re.sub(r'style="height:(?:\d+px|100%); width:(?:\d+px|100%);"',
                  'style="height:auto; width:100%;"', text, count=1)
    text = text.replace("<head>", "<head>" + FIGURE_DARK_CSS, 1)
    if "</body>" in text:
        text = text.replace("</body>", RESPONSIVE_SNIPPET + "</body>", 1)
    else:
        text += RESPONSIVE_SNIPPET
    return text


def figures_section(repo_dir: Path, docs: Path) -> str:
    """Copy each interactive figure into docs/figures and embed it."""
    figs = sorted(p for p in (repo_dir / "figures").rglob("*.html")
                  if not p.stem.endswith("_r"))
    if not figs:
        return ""
    out = ["<h2>Interactive figures</h2>",
           "<p>Drawn in the family chart style; hover for values. "
           "Interactive plotly versions of every figure are available by "
           "running the study's figure code on GitHub "
           "(<code>python/</code> → <code>figures/</code>), and static R "
           "twins live in the repo.</p>"]
    for f in figs:
        rel = f.relative_to(repo_dir / "figures")
        dest = docs / "figures" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        text = f.read_text()
        dest.write_text(make_figure_responsive(text))
        # Size each embed to its figure's authored height so compact charts
        # don't float in a fixed-height frame and tall ones don't clip.
        hm = re.search(r'"height":\s*(\d+)', text)
        h = int(hm.group(1)) if hm else 500
        season = f" ({rel.parts[0]})" if len(rel.parts) > 1 else ""
        out.append(
            f'<figure class="figure-card">'
            f'<iframe src="figures/{rel.as_posix()}" loading="lazy" '
            f'style="height:{h + 16}px" '
            f'title="{caption_from(f.stem)}"></iframe>'
            f'<figcaption>{caption_from(f.stem)}{season}</figcaption>'
            f'</figure>')
    return "\n".join(out)


STUDY_MENTIONS = {
    "shot-quality study": "shot-quality-study",
    "shot quality study": "shot-quality-study",
    "play-by-play study": "playbyplay-study",
    "playbyplay study": "playbyplay-study",
    "tracking study": "tracking-study",
    "lineup-valuation study": "lineup-valuation-study",
    "lineup valuation study": "lineup-valuation-study",
    "draft study": "draft-study",
    "jersey study": "jersey-height-study",
    "jersey-height study": "jersey-height-study",
}


def link_study_mentions(html: str, self_repo: str = "") -> str:
    """Auto-link prose mentions of sibling studies to their Pages sites,
    the same way glossary terms get tooltips. Skips text already inside
    an anchor, and never links a page's mentions of itself."""
    phrases = {k: v for k, v in STUDY_MENTIONS.items() if v != self_repo}
    if not phrases:
        return html
    pat = re.compile("(" + "|".join(re.escape(k) for k in
                                    sorted(phrases, key=len, reverse=True))
                     + ")", re.IGNORECASE)

    def sub(m: re.Match) -> str:
        target = phrases[m.group(1).lower()]
        return f'<a href="{PAGES}/{target}/">{m.group(1)}</a>'

    out, depth = [], 0
    for seg in re.split(r"(<[^>]+>)", html):
        if seg.startswith("<"):
            low = seg.lower()
            if low.startswith("<a ") or low == "<a>":
                depth += 1
            elif low.startswith("</a"):
                depth = max(0, depth - 1)
            out.append(seg)
        else:
            out.append(seg if depth else pat.sub(sub, seg))
    return "".join(out)


def tipify_html(body: str) -> str:
    """Glossary hover tooltips on rendered HTML, outside tags and outside
    any <details> terms panel."""
    out, skip = [], 0
    for part in re.split(r"(<details[\s\S]*?</details>|<[^>]+>)", body):
        if part.startswith("<details"):
            out.append(part)
        elif part.startswith("<"):
            out.append(part)
        else:
            out.append(glossary.wrap_terms(part))
    return "".join(out)


def figure_card(repo_dir: Path, docs: Path, ref: str, caption: str) -> str:
    src = repo_dir / "figures" / f"{ref}.html"
    rel = Path(ref + ".html")
    dest = docs / "figures" / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    text = src.read_text()
    dest.write_text(make_figure_responsive(text))
    # Size the embed to the figure's authored height so compact charts
    # don't float in a fixed-height frame and tall ones don't clip.
    hm = re.search(r'"height":\s*(\d+)', text)
    h = int(hm.group(1)) if hm else 500
    return (f'<figure class="figure-card">'
            f'<iframe src="figures/{rel.as_posix()}" loading="lazy" '
            f'style="height:{h + 16}px" '
            f'title="{caption_from(Path(ref).stem)}"></iframe>'
            f'<figcaption>{caption}</figcaption></figure>')


def diagram_card(repo_dir: Path, ref: str, caption: str) -> str:
    """Inline an explainer diagram (famdiagram.py) so it takes the page's
    theme tokens; a figures/<ref>_narrow.svg replaces it on phones."""
    wide = (repo_dir / "figures" / f"{ref}.svg").read_text().strip()
    narrow_p = repo_dir / "figures" / f"{ref}_narrow.svg"
    if narrow_p.exists():
        inner = (f'<div class="dg-has-narrow"><div class="dg-wide">{wide}</div>'
                 f'<div class="dg-narrow">{narrow_p.read_text().strip()}'
                 f'</div></div>')
    else:
        inner = wide
    return (f'<figure class="figure-card diagram-card">'
            f'<div class="dg-wrap">{inner}</div>'
            f'<figcaption>{caption}</figcaption></figure>')


KEY_TERMS_H2 = "Key terms"
# Skipped by local tooltips: headings stay plain, and a term is never nested.
_NO_TIP = {"h1", "h2", "h3", "h4", "abbr", "a", "code", "pre", "summary", "script", "style"}
# In the page body, not the shared stylesheet, so a study with no terms file
# builds byte for byte as before. Focus shows the tip for keyboards and touch.
_KEY_TERMS_CSS = ("<style>abbr[data-tip]:focus::after{content:attr(data-tip);position:absolute;"
                  "left:0;top:1.5em;z-index:40;background:var(--ink);color:var(--surface);"
                  "padding:.5rem .75rem;border-radius:7px;width:max-content;"
                  "max-width:min(340px,80vw);font-size:.82rem;line-height:1.45;font-weight:400;"
                  "white-space:normal;box-shadow:0 4px 16px rgba(0,0,0,.28);pointer-events:none}"
                  "abbr[data-tip]:focus{outline:none}"
                  "abbr[data-tip]:hover::after,abbr[data-tip]:focus::after{left:var(--tip-x,0px)}"
                  ".keyterms{margin:1rem 0}.keyterms dt{font-weight:600;margin-top:.9rem}"
                  ".keyterms dd{margin:.15rem 0 0;color:var(--ink-2)}</style>"
                  # Move a tip left when it would run off the screen.
                  "<script>(function(){function place(e){var t=e.target;"
                  "if(!t.matches||!t.matches('abbr[data-tip]'))return;"
                  "t.style.setProperty('--tip-x','0px');"
                  "var s=getComputedStyle(t,'::after'),w=parseFloat(s.width)||0,"
                  "p=(parseFloat(s.paddingLeft)||0)+(parseFloat(s.paddingRight)||0),"
                  "x=t.getBoundingClientRect().left,"
                  "room=document.documentElement.clientWidth-8,"
                  "shift=Math.min(0,room-(x+w+p));"
                  "shift=Math.max(shift,8-x);"
                  "t.style.setProperty('--tip-x',shift+'px');}"
                  "document.addEventListener('mouseover',place);"
                  "document.addEventListener('focusin',place);})();</script>")


def local_terms(repo_dir: Path) -> list[dict]:
    """A study's own terms from docs/terms.json: terms that only it uses, so
    they stay out of the family glossary. A study need not have the file."""
    p = repo_dir / "docs" / "terms.json"
    return json.loads(p.read_text()) if p.exists() else []


def tipify_local(body: str, terms: list[dict]) -> str:
    """Hover tips for a study's own terms, longest alias first, in rendered
    HTML. Each tip is focusable, so touch and keyboard readers can open it."""
    if not terms:
        return body
    defs = {a: t["definition"] for t in terms for a in t["aliases"]}
    pat = re.compile(r"(?<![A-Za-z0-9_-])("
                     + "|".join(re.escape(a) for a in sorted(defs, key=len, reverse=True))
                     + r")(?![A-Za-z0-9_-])")

    def tip(m: re.Match) -> str:
        d = html_lib.escape(defs[m[1]], quote=True)
        return f'<abbr title="{d}" tabindex="0">{m[1]}</abbr>'

    out, stack = [], []
    for part in re.split(r"(<[^>]+>)", body):
        tag = re.match(r"<(/?)([a-zA-Z0-9]+)", part)
        if tag and tag[2].lower() in _NO_TIP:
            if tag[1]:
                if stack:
                    stack.pop()
            elif not part.endswith("/>"):
                stack.append(tag[2].lower())
            out.append(part)
        elif part.startswith("<") or stack:
            out.append(part)
        else:
            out.append(pat.sub(tip, part))
    return "".join(out)


def key_terms_section(terms: list[dict]) -> str:
    """The same definitions at the end of the page, for print and for phones."""
    if not terms:
        return ""
    items = "".join(f"<dt>{html_lib.escape(t['term'])}</dt><dd>{html_lib.escape(t['definition'])}</dd>"
                    for t in terms)
    return f'\n{_KEY_TERMS_CSS}<h2>{KEY_TERMS_H2}</h2><dl class="keyterms">{items}</dl>'


def terms_panel(md_text: str) -> str:
    keys = glossary.terms_for(md_text)
    if not keys:
        return ""
    items = "".join(f"<li><strong>{k}</strong>: {glossary.TERMS[k][0]}</li>"
                    for k in keys)
    return ("<details class=\"terms\"><summary>Terms used in this "
            "analysis</summary><ul>" + items + "</ul></details>")


def build_study(repo: str) -> None:
    repo_dir = SIBLINGS / repo
    docs = repo_dir / "docs"
    docs.mkdir(exist_ok=True)
    story = repo_dir / "docs" / "story.md"
    if story.exists():
        md_text = story.read_text()
        own_terms = local_terms(repo_dir)
        used = re.findall(r"\{\{fig:([^|}]+)\|([^}]*)\}\}", md_text)
        placeholders = {}
        for i, (ref, cap) in enumerate(used):
            key = f"FIGPLACEHOLDER{i}ENDFIG"
            md_text = md_text.replace("{{fig:%s|%s}}" % (ref, cap), key, 1)
            placeholders[key] = figure_card(repo_dir, docs, ref.strip(),
                                            cap.strip())
        # Diagrams go in after the glossary pass, which would otherwise
        # put <abbr> tooltips inside their SVG text.
        dused = re.findall(r"\{\{svg:([^|}]+)\|([^}]*)\}\}", md_text)
        diagrams = {}
        for i, (ref, cap) in enumerate(dused):
            key = f"SVGPLACEHOLDER{i}ENDSVG"
            md_text = md_text.replace("{{svg:%s|%s}}" % (ref, cap), key, 1)
            # The caption gets its tips here, since the SVG text must not get any.
            diagrams[key] = diagram_card(repo_dir, ref.strip(),
                                         tipify_local(cap.strip(), own_terms))
        html = markdown.markdown(md_text,
                                 extensions=["tables", "fenced_code"])
        html = wrap_tables(absolutize_links(html, repo))
        for key, card in placeholders.items():
            html = html.replace(f"<p>{key}</p>", card).replace(key, card)
        # terms panel right after the lede paragraph
        panel = terms_panel(story.read_text())
        if panel:
            html = html.replace("</p>", "</p>\n" + panel, 1)
        html = tipify_html(html)
        html = tipify_local(html, own_terms)
        for key, card in diagrams.items():
            html = html.replace(f"<p>{key}</p>", card).replace(key, card)
        referenced = {r.strip() for r, _ in used}
        leftovers = [f for f in sorted((repo_dir / "figures").rglob("*.html"))
                     if not f.stem.endswith("_r")
                     and f.relative_to(repo_dir / "figures"
                                       ).with_suffix("").as_posix()
                     not in referenced]
        if leftovers:
            html += "\n<h2>Additional figures</h2>"
            for f in leftovers:
                ref = f.relative_to(repo_dir / "figures"
                                    ).with_suffix("").as_posix()
                season = (f" ({ref.split('/')[0]})" if "/" in ref else "")
                html += "\n" + figure_card(
                    repo_dir, docs, ref, caption_from(f.stem) + season)
        html += (f'\n<h2>Method, code, and verification</h2>'
                 f'<p>The full technical write-up (data provenance, model '
                 f'specification, validation gates, and stated limitations) '
                 f'is the <a href="{GH}/{repo}#readme">README</a>. The '
                 f'analysis is implemented independently in R and Python and '
                 f'reconciled to numeric tolerance; '
                 f'{R_SCOPE_NOTES.get(repo, "")}<code>run_checks.sh</code> '
                 f'replays every gate.</p>')
        html += key_terms_section(own_terms)
    else:
        md_text = (repo_dir / "README.md").read_text()
        html = markdown.markdown(md_text, extensions=["tables", "fenced_code"])
        html = wrap_tables(absolutize_links(html, repo))
        html += "\n" + figures_section(repo_dir, docs)
    title = re.search(r"<h1>(.*?)</h1>", html, re.DOTALL)
    title_text = re.sub(r"<[^>]+>", "", title.group(1)) if title else repo
    html = link_study_mentions(html, self_repo=repo)
    # instant styled tooltips on the published page; README keeps title=
    # for GitHub's native rendering
    html = html.replace('<abbr title="', '<abbr data-tip="')
    kicker = (HUB_CARDS.get(repo, ("", ""))[0]
              or NEW_CARDS.get(repo, {}).get("kicker", "")
              or unlisted_kicker(repo))
    if kicker:
        html = html.replace(
            "<h1>", f'<div class="eyebrow">{kicker}</div>\n<h1>', 1)
    (docs / "index.html").write_text(page(title_text, html, repo=repo))
    print(f"built {repo}/docs/index.html")


def unlisted_kicker(repo: str) -> str:
    f = SIBLINGS / repo / "docs" / "kicker.txt"
    return f.read_text().strip() if f.exists() else ""


def build_hub() -> None:
    # The hub repo is cloned as "basketball-data-science" by clone_family.sh
    # but lives as "hub" in this checkout; write wherever it actually is.
    repo_dir = SIBLINGS / "basketball-data-science"
    if not (repo_dir / "docs").exists() and (SIBLINGS / "hub" / "docs").exists():
        repo_dir = SIBLINGS / "hub"
    docs = repo_dir / "docs"
    docs.mkdir(exist_ok=True)
    def card(r, kicker, headline, href=None, extra=None):
        read = href or f"{PAGES}/{r}/"
        links = f'<a href="{read}">Read the analysis →</a>'
        if extra:
            links += f" ·\n  {extra}"
        links += f' ·\n  <a href="{GH}/{r}">code</a>'
        return f"""<div class="card">
  <span class="kicker">{kicker}</span>
  <h3><a href="{read}">{r.replace("-", " ")}</a></h3>
  <p>{headline}</p>
  <span class="links">{links}</span>
</div>"""

    def study_card(r):
        if r in HUB_CARDS:
            return card(r, *HUB_CARDS[r])
        c = NEW_CARDS[r]
        return card(r, c["kicker"], c["headline"], c.get("href"), c.get("extra"))

    check_hub_categories()
    n_studies = sum(len(repos) for _, _, repos in HUB_CATEGORIES)
    categories = "\n".join(
        f"""<h2>{title}</h2>
<p>{blurb}</p>
<div class="cards">
{"".join(study_card(r) for r in repos)}
</div>""" for title, blurb, repos in HUB_CATEGORIES)
    layers = f"""<div class="card">
  <span class="kicker">SQL layer</span>
  <h3>basketball sql layer</h3>
  <p>The headline tables re-expressed as DuckDB window-function SQL,
  reconciled to exactly 0.0 against the polars outputs.</p>
  <span class="links"><a href="{GH}/basketball-sql-layer">code</a></span>
</div>
<div class="card">
  <span class="kicker">Scouting</span>
  <h3><a href="{PAGES}/nba-scouting-onepagers/">nba scouting onepagers</a></h3>
  <p>Auto-generated opponent one-pagers for all 30 teams, full 2025-26
  season, gated byte-for-byte against the data.</p>
  <span class="links"><a href="{PAGES}/nba-scouting-onepagers/">Browse
  the reports →</a> · <a href="{GH}/nba-scouting-onepagers">code</a></span>
</div>
<div class="card">
  <span class="kicker">Tooling</span>
  <h3>basketball analysis tools</h3>
  <p>The glossary/tooltip engine, nba_api shims, cross-study identity
  tests, and the family-wide check orchestrator.</p>
  <span class="links"><a href="{GH}/basketball-analysis-tools">code</a></span>
</div>"""
    body = f"""<div class="hero">
<div class="eyebrow">{n_studies} studies &middot; three layers &middot; one discipline</div>
<h1>Basketball data science</h1>
<p class="deck">{n_studies} studies and three working layers on public NBA,
WNBA, G League, and college data, written as narratives, run as pipelines,
and gated like production code.</p>
</div>
<p>The studies are grouped by the question they answer: how to play the end
of a game, how shots and offense are created, what a player is worth, what
can be known about a draft, and whether the measurement itself can be
trusted. Start anywhere. Each one stands alone.</p>
<p>One discipline runs through all of it. Every analysis is implemented
twice, in R and in Python, and the two must reconcile to numeric tolerance
before any finding is written. That gate is not ceremony. It caught a
text-versus-numeric sort that corrupted every scoreboard number in the
play-by-play study, and a dplyr masking bug that silently degraded a
standard-error column while every sum still matched. A few steps run in
Python only, and each study's README names them: the tracking study's R
starts from the de-duplicated frames, the lineup study builds its stints in
Python, and a few source and cross-feed checks have no R version. Results are validated
against independent external data before being believed, no analysis
number in any README is typed by hand (findings scripts
write them from committed outputs, with drift gates), numbers in the
narrative pages are bound to exact output cells and rechecked on every check
run, and each study states plainly what it cannot claim.</p>
<p>Each card below opens the study as a narrative (the question, the
evidence, and the specific figures that carry it), with the full technical
write-up one link deeper.</p>
{categories}
<h2>The layers on top</h2>
<div class="cards">
{layers}
</div>
<h2>Also live</h2>
<p>Six seasons of the NBA over/under tracker
(<a href="{PAGES}/2026-nba-over-under.html">2025-26</a> ·
<a href="{PAGES}/2021-nba-over-under.html">2020-21</a> and the years
between), the <a href="{PAGES}/nba-player-finder/">NBA Player Finder</a>,
<a href="{PAGES}/nba-schedule/">NBA</a> /
<a href="{PAGES}/wnba-schedule/">WNBA</a> schedule viewers, and the rest of
<a href="https://chester.rbind.io/portfolio">chester.rbind.io/portfolio</a>.</p>
<h2>Standards &amp; references</h2>
<p><a href="{GH}/basketball-data-science/blob/main/docs/glossary.md">Glossary</a> ·
<a href="{GH}/basketball-data-science/blob/main/docs/analysis-audit.md">Analysis
audit</a> ·
<a href="{GH}/basketball-data-science/blob/main/docs/data-provenance.md">Data
provenance (sources and seasons)</a> ·
<a href="{GH}/basketball-data-science/blob/main/docs/public-data-availability.md">Public-data
survey</a></p>"""
    body = link_study_mentions(body)
    (docs / "index.html").write_text(page(
        "Basketball Data Science: studies, tools, and standards", body,
        "Reconciled, validated basketball analytics on public data.",
        nav_labels=HUB_NAV_LABELS))
    print("built basketball-data-science/docs/index.html")


def build_scouting_index() -> None:
    repo_dir = SIBLINGS / "nba-scouting-onepagers"
    docs = repo_dir / "docs"
    cards = []
    for md_file in sorted(docs.glob("*.md")):
        abbr = md_file.stem
        h1 = md_file.read_text().splitlines()[0]
        team = h1.replace("# Scouting one-pager: ", "").split(" (")[0]
        cards.append(f'<div class="card"><h3>{team}</h3>'
                     f'<span class="links"><a href="{abbr}.html">'
                     f'one-pager →</a></span></div>')
    body = f"""<div class="hero">
<div class="eyebrow">The scouting layer &middot; 30 teams &middot; 2025-26</div>
<h1>Opponent scouting one-pagers</h1>
<p class="deck">One page per team for the full 2025-26 season: the daily
deliverable of a coaching-analytics seat, generated end-to-end from public
data.</p>
</div>
<p>Each report reads the way a staff consumes it: the keys up top, then
the evidence beneath them. The shot profile prices where a team shoots
from using a model whose season-to-season transfer was validated by
backtest; personnel is split into shot <em>diet</em> (the part that
repeats year over year) and shot <em>making</em> (the part that is half
noise), and the making numbers are shrunk by empirical Bayes before any
bullet is allowed to call someone a shot-maker, so a hot month cannot
drive a game plan. Lineups come from the per-team files, player impact
from the 2025-26 lineup ridge model (teammates only, not opponent-adjusted), and every claim in the keys traces
to a number in a table below it.</p>
<p>The reports cannot silently drift: the pipeline regenerates the Phoenix
report in memory on every family check run and fails unless the committed
copy matches byte-for-byte.</p>
<div class="cards">
{"".join(cards)}
</div>
<p><a href="{GH}/nba-scouting-onepagers">How they're built →</a></p>"""
    (docs / "index.html").write_text(page(
        "NBA opponent scouting one-pagers, 2025-26", body,
        "Auto-generated scouting reports for all 30 NBA teams.",
        repo="nba-scouting-onepagers"))
    print("built nba-scouting-onepagers/docs/index.html")


def main(argv: list[str]) -> int:
    storied_new = [r for r in NEW_CARDS
                   if (SIBLINGS / r / "docs" / "story.md").exists()]
    targets = (STUDIES + storied_new
               if (not argv or argv[0] == "--all") else argv)
    for r in targets:
        if (r in STUDIES or r in storied_new
                or (SIBLINGS / r / "docs" / "story.md").exists()):
            build_study(r)
        else:
            # naming a repo the builder does not know used to do nothing
            print(f"not a study with a docs/story.md: {r}", file=sys.stderr)
            return 1
    if not argv or argv[0] == "--all":
        build_hub()
        build_scouting_index()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
