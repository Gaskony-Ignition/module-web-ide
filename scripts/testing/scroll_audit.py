"""The scroll check the live suites share: at a laptop's size nothing may scroll that is not meant to."""

SIZES = ((1366, 640), (1920, 1080))

# What an open dialog leaves behind it on the page: the trees and CodeMirror's own scroller.
PAGE_SURFACES = ("file-tree", "cm-scroller")

# Every element whose computed overflow is auto/scroll and whose content really
# overflows, or that reserves room for a scroll bar. The caller whitelists.
JS_SCROLL_AUDIT = """() => {
  const out = [];
  const name = (el) => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '')
    + (typeof el.className === 'string' && el.className.trim() ? '.' + el.className.trim().split(/\\s+/).join('.') : '');
  for (const el of document.querySelectorAll('*')) {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || el.clientWidth === 0 && el.clientHeight === 0) continue;
    const ys = cs.overflowY === 'auto' || cs.overflowY === 'scroll';
    const xs = cs.overflowX === 'auto' || cs.overflowX === 'scroll';
    const barY = ys && el.offsetWidth - el.clientWidth - parseFloat(cs.borderLeftWidth) - parseFloat(cs.borderRightWidth) > 1;
    const barX = xs && el.offsetHeight - el.clientHeight - parseFloat(cs.borderTopWidth) - parseFloat(cs.borderBottomWidth) > 1;
    const overY = ys && el.scrollHeight > el.clientHeight;
    const overX = xs && el.scrollWidth > el.clientWidth;
    if (overY || overX || barY || barX) {
      out.push({el: name(el), overY, overX, barY, barX, sh: el.scrollHeight, ch: el.clientHeight,
                sw: el.scrollWidth, cw: el.clientWidth});
    }
  }
  const d = document.documentElement;
  return {items: out, page: {y: d.scrollHeight - d.clientHeight, x: d.scrollWidth - d.clientWidth,
                             by: document.body.scrollHeight - document.body.clientHeight}};
}"""


def scroll_faults(page, allowed=()):
    """The page's own scroll, and every scroll bar on anything not named in `allowed` or PAGE_SURFACES; [] when none."""
    r = page.evaluate(JS_SCROLL_AUDIT)
    faults = [i for i in r["items"] if not any(w in i["el"] for w in (*PAGE_SURFACES, *allowed))]
    return faults + ([{"page": r["page"]}] if max(r["page"].values()) > 0 else [])


def at_each_size(page, look, allowed=()):
    """{size: [scroll faults, what `look()` finds]} at 1366x640 and 1920x1080; the page is left at the first."""
    out = {}
    for width, height in (*SIZES[1:], SIZES[0]):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(300)
        out[f"{width}x{height}"] = [scroll_faults(page, allowed), look()]
    return out


def in_view(locator):
    """Whether the whole of it is on screen and none of its text is cut off."""
    return locator.evaluate(
        "e => { const b = e.getBoundingClientRect(); return b.height > 0 && b.top >= 0 && b.left >= 0"
        " && b.bottom <= innerHeight && b.right <= innerWidth && e.scrollWidth <= e.clientWidth + 1; }")
