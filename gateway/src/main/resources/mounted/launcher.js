/*
 * Web IDE launch tile - redirect stub.
 *
 * Served at /res/scriptide/launcher.js and mounted as the Gateway home-page
 * "Web IDE" nav tile (see ScriptIdeModuleHook#setup and
 * ModuleConstants.LAUNCHER_BUNDLE_NAME). The Gateway shell script-loads this
 * file, reads the UMD global window.ScriptIdeLauncher, and renders its
 * `ScriptIdeLauncher` export as a React function component. That component
 * opens the standalone full-page SPA in a NEW TAB and leaves the Gateway page
 * where it was; see below for the blocked case.
 *
 * A new tab, not a redirect (01/09/2026): the IDE is a place you sit in
 * for a while with unsaved buffers, so taking over the Gateway tab means the
 * Back button lands you on a page holding editors you did not mean to leave.
 *
 * Popup blockers are the catch. window.open without user activation is blocked
 * silently and returns null, and the click's activation is spent by the first
 * successful open. So the open happens once per click (a timestamp guard stops a
 * second render of the component from opening or redirecting), a tab that did
 * open is never followed by a redirect, and a blocked open leaves the Gateway tab
 * where it is with a plain "Open Web IDE" link (target=_blank) rather than
 * replacing the page. After a successful open the Gateway tab goes back to the
 * page it came from, since /app/script-ide itself is blank.
 *
 * Hand-written rather than bundled, on purpose. It needs no React import (it
 * returns null), and keeping it out of the Vite bundle means the one file the
 * Gateway shell loads through SystemJS stays dependency-free - which matters,
 * because React 19 dropped UMD builds and the shell's loader needs a UMD global.
 * The wrapper mirrors the shape webpack's `libraryTarget: "umd"` emits, so the
 * loader resolves it as window[moduleName][exportName].
 *
 * The redirect target is duplicated from ScriptIdePaths.SPA_LAUNCH_TARGET - a
 * static asset cannot import a Java constant. Keep the two in sync. The trailing
 * slash is load-bearing: /data/scriptide (no slash) returns 404.
 */
(function (root, factory) {
  if (typeof exports === "object" && typeof module === "object") {
    module.exports = factory();
  } else if (typeof define === "function" && define.amd) {
    define("ScriptIdeLauncher", [], factory);
  } else if (typeof exports === "object") {
    exports.ScriptIdeLauncher = factory();
  } else {
    root.ScriptIdeLauncher = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  // Keep in sync with ScriptIdePaths.SPA_LAUNCH_TARGET.
  var TARGET = "/data/scriptide/";

  // A render of the component within this window of the last open is the same
  // click, not a new one.
  var GUARD_MS = 3000;
  var lastOpenAt = 0;
  var LINK_ID = "script-ide-launch-fallback";

  // Returns true if a tab was actually opened.
  //
  // Do NOT pass "noopener" in the features string: per spec that makes
  // window.open return null even when it succeeded, so blocked and opened
  // become indistinguishable. Open plainly, then sever the opener by hand - the
  // target is same-origin, so the assignment is allowed.
  function openIdeTab() {
    try {
      var handle = window.open(TARGET, "_blank");
      if (!handle) {
        return false;
      }
      try {
        handle.opener = null;
      } catch (e) {
        // Hygiene only: the target is our own same-origin SPA.
      }
      return true;
    } catch (e) {
      return false;
    }
  }

  // The shell does not expose React to this file, so the fallback is plain DOM:
  // a link the user's own click can open, removed once the route changes.
  function showFallbackLink() {
    if (document.getElementById(LINK_ID)) {
      return;
    }
    var box = document.createElement("div");
    box.id = LINK_ID;
    box.style.cssText = "position:fixed;top:30%;left:50%;transform:translateX(-50%);" +
      "padding:24px 32px;background:#fff;color:#222;border:1px solid #ccc;" +
      "border-radius:6px;box-shadow:0 2px 12px rgba(0,0,0,.2);z-index:9999;text-align:center;";
    var text = document.createElement("p");
    text.textContent = "Your browser blocked the new tab.";
    text.style.margin = "0 0 12px";
    var link = document.createElement("a");
    link.href = TARGET;
    link.target = "_blank";
    link.rel = "noopener";
    link.textContent = "Open Web IDE";
    box.appendChild(text);
    box.appendChild(link);
    document.body.appendChild(box);
    var here = window.location.pathname;
    var timer = setInterval(function () {
      if (window.location.pathname !== here) {
        clearInterval(timer);
        box.remove();
      }
    }, 500);
  }

  function ScriptIdeLauncher() {
    var now = Date.now();
    if (now - lastOpenAt < GUARD_MS) {
      return null;
    }
    if (openIdeTab()) {
      lastOpenAt = now;
      if (window.history.length > 1) {
        setTimeout(function () { window.history.back(); }, 0);
      }
    } else {
      showFallbackLink();
    }
    return null;
  }

  return {
    ScriptIdeLauncher: ScriptIdeLauncher,
    default: ScriptIdeLauncher
  };
});
