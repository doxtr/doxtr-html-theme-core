(() => {
  "use strict";

  const STORAGE_KEY = "doxtr-color-scheme";
  const FULL_WIDTH_KEY = "doxtr-full-width";
  const LEFT_SIDEBAR_KEY = "doxtr-sidebar-left-collapsed";
  const RIGHT_SIDEBAR_KEY = "doxtr-sidebar-right-collapsed";
  let applyingScheme = false;

  function isComposingEnter(event) {
    return Boolean(event && (event.isComposing || event.keyCode === 229));
  }

  function getOsPrefersDark() {
    return Boolean(
      window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
    );
  }

  function resolveColorScheme(mode) {
    if (mode === "light" || mode === "dark" || mode === "auto") return mode;
    const root = document.documentElement;
    const ds = root && root.dataset ? root.dataset.colorScheme : "";
    if (ds === "light" || ds === "dark") return ds;
    const meta =
      (typeof document.getElementById === "function" &&
        document.getElementById("doxtr-color-scheme-meta")) ||
      (typeof document.querySelector === "function"
        ? document.querySelector('meta[name="color-scheme"]')
        : null);
    const metaVal = meta ? String(meta.getAttribute("content") || "").trim().toLowerCase() : "";
    if (metaVal === "light" || metaVal === "dark") return metaVal;
    return "auto";
  }

  function syncPygmentsDark(mode) {
    const link = document.getElementById("pygments_dark_css");
    if (!link) return;
    if (mode === "light") {
      link.media = "not all";
      link.disabled = true;
    } else if (mode === "dark") {
      link.media = "all";
      link.disabled = false;
    } else {
      link.media = "(prefers-color-scheme: dark)";
      link.disabled = false;
    }
  }

  function syncThemeImages(mode) {
    const resolved = resolveColorScheme(mode);
    const effectiveDark =
      resolved === "dark" || (resolved !== "light" && getOsPrefersDark());
    const srcAttr = effectiveDark ? "data-doxtr-dark-src" : "data-doxtr-light-src";
    document.querySelectorAll("[data-doxtr-dark-src]").forEach((el) => {
      const targetUrl = el.getAttribute(srcAttr);
      if (!targetUrl) return;
      if (el.tagName === "OBJECT") {
        if (el.getAttribute("data") !== targetUrl) {
          el.setAttribute("data", targetUrl);
        }
      } else if (el.getAttribute("src") !== targetUrl) {
        el.setAttribute("src", targetUrl);
      }
      el.setAttribute("data-doxtr-theme-synced", "true");
    });
    const hrefAttr = effectiveDark ? "data-doxtr-dark-href" : "data-doxtr-light-href";
    document.querySelectorAll("[data-doxtr-dark-href]").forEach((el) => {
      const targetHref = el.getAttribute(hrefAttr);
      if (targetHref && el.getAttribute("href") !== targetHref) {
        el.setAttribute("href", targetHref);
      }
    });
  }

  function dispatchThemeChange(mode, effectiveDark) {
    if (typeof window.dispatchEvent === "function" && typeof CustomEvent === "function") {
      try {
        window.dispatchEvent(
          new CustomEvent("doxtr:themechange", {
            detail: { mode: mode || "auto", effective: effectiveDark ? "dark" : "light" },
          })
        );
      } catch (_) {}
    }
  }

  function applyColorScheme(mode, persist) {
    const root = document.documentElement;
    const meta = document.getElementById("doxtr-color-scheme-meta");
    applyingScheme = true;
    try {
      if (mode === "light" || mode === "dark") {
        root.dataset.colorScheme = mode;
        if (meta) meta.setAttribute("content", mode);
      } else {
        delete root.dataset.colorScheme;
        if (meta) meta.setAttribute("content", "light dark");
      }
      syncPygmentsDark(mode);
      syncThemeImages(mode);
    } finally {
      applyingScheme = false;
    }

    if (persist) {
      try {
        const osMode = getOsPrefersDark() ? "dark" : "light";
        if (!mode || mode === "auto" || mode === osMode) {
          window.localStorage.removeItem(STORAGE_KEY);
        } else {
          window.localStorage.setItem(STORAGE_KEY, mode);
        }
      } catch (_) {}
    }

    const effectiveDark =
      mode === "dark" || (mode !== "light" && getOsPrefersDark());
    const toggle = document.querySelector("[data-doxtr-theme-toggle]");
    if (toggle) {
      toggle.setAttribute(
        "aria-label",
        effectiveDark ? "Switch to light theme" : "Switch to dark theme"
      );
      toggle.setAttribute("aria-pressed", String(effectiveDark));
    }
    dispatchThemeChange(mode, effectiveDark);
  }

  function initThemeImages() {
    syncThemeImages();
    document
      .querySelectorAll('[data-doxtr-dark-src][data-doxtr-auto-invert="true"]')
      .forEach((el) => {
        if (
          el.getAttribute("data-doxtr-error-bound") === "true" ||
          typeof el.addEventListener !== "function"
        ) {
          return;
        }
        el.setAttribute("data-doxtr-error-bound", "true");
        el.addEventListener("error", () => {
          const lightUrl = el.getAttribute("data-doxtr-light-src");
          const curUrl = el.tagName === "OBJECT" ? el.getAttribute("data") : el.getAttribute("src");
          if (lightUrl && curUrl !== lightUrl) {
            if (el.tagName === "OBJECT") {
              el.setAttribute("data", lightUrl);
            } else {
              el.setAttribute("src", lightUrl);
            }
          }
          if (typeof el.removeAttribute === "function") {
            el.removeAttribute("data-doxtr-theme-synced");
          } else {
            el.setAttribute("data-doxtr-theme-synced", "false");
          }
        });
      });

    if (window.matchMedia) {
      const mq = window.matchMedia("(prefers-color-scheme: dark)");
      const onOsChange = () => {
        if (resolveColorScheme() === "auto") {
          syncThemeImages("auto");
          dispatchThemeChange("auto", getOsPrefersDark());
        }
      };
      if (mq && typeof mq.addEventListener === "function") {
        mq.addEventListener("change", onOsChange);
      } else if (mq && typeof mq.addListener === "function") {
        mq.addListener(onOsChange);
      }
    }

    if (typeof window.addEventListener === "function") {
      window.addEventListener("pageshow", (event) => {
        if (!event || !event.persisted) return;
        let stored = null;
        try {
          stored = window.localStorage.getItem(STORAGE_KEY);
        } catch (_) {}
        const nextMode =
          stored === "light" || stored === "dark" ? stored : resolveColorScheme();
        applyColorScheme(nextMode, false);
      });
      window.addEventListener("storage", (event) => {
        if (!event || event.key !== STORAGE_KEY) return;
        const nextMode =
          event.newValue === "light" || event.newValue === "dark" ? event.newValue : "auto";
        applyColorScheme(nextMode, false);
      });
    }

    if (typeof MutationObserver === "function" && document.documentElement) {
      const observer = new MutationObserver(() => {
        if (applyingScheme) return;
        syncThemeImages();
      });
      observer.observe(document.documentElement, {
        attributes: true,
        attributeFilter: ["data-color-scheme"],
      });
    }
  }

  function initThemeToggle() {
    const btn = document.querySelector("[data-doxtr-theme-toggle]");
    if (!btn) return;
    applyColorScheme(resolveColorScheme(), false);
    btn.addEventListener("click", () => {
      const active = resolveColorScheme();
      const effectiveDark =
        active === "dark" || (active !== "light" && getOsPrefersDark());
      applyColorScheme(effectiveDark ? "light" : "dark", true);
    });
  }

  function dispatchLayoutChange() {
    if (typeof window.dispatchEvent === "function" && typeof Event === "function") {
      try {
        window.dispatchEvent(new Event("doxtr:layoutchange"));
      } catch (_) {}
    }
  }

  function applyFullWidth(enabled, persist) {
    const root = document.documentElement;
    const isEnabled = Boolean(enabled);
    if (isEnabled) {
      root.dataset.doxtrFullWidth = "true";
    } else {
      delete root.dataset.doxtrFullWidth;
    }
    if (persist) {
      try {
        if (isEnabled) {
          window.localStorage.setItem(FULL_WIDTH_KEY, "true");
        } else {
          window.localStorage.removeItem(FULL_WIDTH_KEY);
        }
      } catch (_) {}
    }
    document.querySelectorAll("[data-doxtr-width-toggle]").forEach((btn) => {
      btn.setAttribute("aria-pressed", String(isEnabled));
      btn.setAttribute(
        "aria-label",
        isEnabled ? "Switch to standard page width" : "Switch to full screen width"
      );
      btn.setAttribute(
        "title",
        isEnabled ? "Return to standard page width" : "Expand to full screen width"
      );
    });
    dispatchLayoutChange();
  }

  function applySidebarCollapsed(side, collapsed, persist) {
    if (side !== "left" && side !== "right") return;
    const root = document.documentElement;
    const isCollapsed = Boolean(collapsed);
    const dataKey = side === "left" ? "doxtrLeftCollapsed" : "doxtrRightCollapsed";
    const storageKey = side === "left" ? LEFT_SIDEBAR_KEY : RIGHT_SIDEBAR_KEY;
    if (isCollapsed) {
      root.dataset[dataKey] = "true";
    } else {
      delete root.dataset[dataKey];
    }
    if (persist) {
      try {
        if (isCollapsed) {
          window.localStorage.setItem(storageKey, "true");
        } else {
          window.localStorage.removeItem(storageKey);
        }
      } catch (_) {}
    }
    const labelName = side === "left" ? "navigation sidebar" : "on-this-page sidebar";
    document.querySelectorAll(`[data-doxtr-toggle-${side}-sidebar]`).forEach((btn) => {
      btn.setAttribute("aria-expanded", String(!isCollapsed));
      btn.setAttribute(
        "aria-label",
        isCollapsed ? `Show ${labelName}` : `Hide ${labelName}`
      );
      btn.setAttribute(
        "title",
        isCollapsed ? `Show ${labelName}` : `Fold ${labelName}`
      );
    });
    dispatchLayoutChange();
  }

  function initLayoutControls() {
    const root = document.documentElement;
    applyFullWidth(root.dataset.doxtrFullWidth === "true", false);
    applySidebarCollapsed("left", root.dataset.doxtrLeftCollapsed === "true", false);
    applySidebarCollapsed("right", root.dataset.doxtrRightCollapsed === "true", false);

    document.querySelectorAll("[data-doxtr-width-toggle]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const next = document.documentElement.dataset.doxtrFullWidth !== "true";
        applyFullWidth(next, true);
      });
    });

    ["left", "right"].forEach((side) => {
      const dataKey = side === "left" ? "doxtrLeftCollapsed" : "doxtrRightCollapsed";
      document.querySelectorAll(`[data-doxtr-toggle-${side}-sidebar]`).forEach((btn) => {
        btn.addEventListener("click", () => {
          const next = document.documentElement.dataset[dataKey] !== "true";
          applySidebarCollapsed(side, next, true);
          if (next && btn.hasAttribute("data-doxtr-sidebar-inner-fold")) {
            const headerBtn = document.querySelector(
              `.doxtr-header [data-doxtr-toggle-${side}-sidebar]`
            );
            if (headerBtn && typeof headerBtn.focus === "function") {
              headerBtn.focus();
            }
          }
        });
      });
    });
  }

  function addLightDismissFallback(dialog) {
    if ("closedBy" in HTMLDialogElement.prototype) return;
    let pointerStartedOutside = false;
    dialog.addEventListener("pointerdown", (event) => {
      if (event.target === dialog || event.target.hasAttribute("data-doxtr-drawer-backdrop")) {
        pointerStartedOutside = true;
      } else {
        const rect = dialog.getBoundingClientRect();
        pointerStartedOutside =
          event.clientX < rect.left ||
          event.clientX > rect.right ||
          event.clientY < rect.top ||
          event.clientY > rect.bottom;
      }
    });
    dialog.addEventListener("pointerup", () => {
      if (pointerStartedOutside && dialog.open) {
        dialog.close();
      }
      pointerStartedOutside = false;
    });
  }

  function initDrawer() {
    const dialog = document.getElementById("doxtr-mobile-drawer");
    const openBtn = document.querySelector("[data-doxtr-open-drawer]");
    const closeBtn = document.querySelector("[data-doxtr-close-drawer]");
    const panel = document.querySelector("[data-doxtr-drawer-panel]");
    const backdrop = document.querySelector("[data-doxtr-drawer-backdrop]");
    if (!dialog) return;

    addLightDismissFallback(dialog);

    if (openBtn) {
      openBtn.addEventListener("click", () => {
        if (!dialog.open) {
          dialog.showModal();
          if (panel && !CSS.supports("scroll-initial-target", "nearest")) {
            requestAnimationFrame(() => {
              requestAnimationFrame(() => {
                panel.scrollIntoView({ behavior: "instant", inline: "start" });
              });
            });
          }
        }
      });
    }

    if (closeBtn) {
      closeBtn.addEventListener("click", () => dialog.close());
    }

    if (backdrop) {
      backdrop.addEventListener("click", () => dialog.close());
      if ("IntersectionObserver" in window) {
        const observer = new IntersectionObserver(
          (entries) => {
            for (const entry of entries) {
              if (dialog.open && entry.isIntersecting && entry.intersectionRatio > 0.75) {
                dialog.close();
              }
            }
          },
          { root: dialog.querySelector(".doxtr-drawer-track"), threshold: 0.75 }
        );
        observer.observe(backdrop);
      }
    }
  }

  function legacyCopy(text) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    ta.style.pointerEvents = "none";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (_) {}
    document.body.removeChild(ta);
    return ok;
  }

  async function writeClipboard(text) {
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (_) {}
    }
    return legacyCopy(text);
  }

  function initCopyButtons() {
    const pres = document.querySelectorAll("div.highlight pre");
    let count = 0;
    let repeatToggle = false;
    pres.forEach((pre) => {
      if (pre.closest(".doxtr-code-wrap")) return;
      count += 1;
      const codeId = pre.id || `doxtr-code-${count}`;
      pre.id = codeId;
      pre.setAttribute("tabindex", "0");
      pre.setAttribute("role", "region");
      pre.setAttribute("aria-label", "Code sample");

      const wrap = document.createElement("div");
      wrap.className = "doxtr-code-wrap";
      pre.parentNode.insertBefore(wrap, pre);
      wrap.appendChild(pre);

      const controls = document.createElement("div");
      controls.className = "doxtr-copy-wrap";

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "doxtr-copy-btn";
      btn.textContent = "Copy";
      btn.setAttribute("command", "--copy");
      btn.setAttribute("commandfor", codeId);
      btn.setAttribute("aria-label", "Copy code block");

      const status = document.createElement("span");
      status.className = "doxtr-copy-status";
      status.setAttribute("role", "status");

      controls.appendChild(btn);
      controls.appendChild(status);
      wrap.appendChild(controls);

      async function handleCopy() {
        const text = pre.innerText || pre.textContent || "";
        const ok = await writeClipboard(text);
        repeatToggle = !repeatToggle;
        if (ok) {
          btn.dataset.copied = "true";
          status.textContent = repeatToggle ? "Copied\u00A0" : "Copied";
          window.setTimeout(() => {
            delete btn.dataset.copied;
          }, 1800);
        } else {
          status.textContent = "Copy failed";
        }
      }

      pre.addEventListener("command", (event) => {
        if (event.command === "--copy") {
          handleCopy();
        }
      });

      if (!("CommandEvent" in window)) {
        btn.addEventListener("click", handleCopy);
      }
    });
  }

  function initScrollRegions() {
    const tables = document.querySelectorAll(".doxtr-article table");
    tables.forEach((table) => {
      if (table.closest(".doxtr-scroll-region")) return;
      if (
        table.classList.contains("NEEDS_DATATABLES") ||
        table.classList.contains("need") ||
        table.closest(".needstable, .needstable_wrapper")
      ) {
        return;
      }
      const region = document.createElement("div");
      region.className = "doxtr-scroll-region";
      region.setAttribute("tabindex", "0");
      region.setAttribute("role", "region");
      region.setAttribute("aria-label", "Scrollable table");
      table.parentNode.insertBefore(region, table);
      region.appendChild(table);
    });
  }

  function initScrollspy() {
    const toc = document.querySelector("[data-doxtr-toc]");
    if (!toc) return;
    const links = Array.from(toc.querySelectorAll('a[href^="#"]'));
    if (!links.length) return;

    function syncAriaCurrent() {
      let matched = toc.querySelector(":target-current");
      if (!matched) {
        matched = toc.querySelector(".target-current");
      }
      links.forEach((link) => {
        if (link === matched) {
          link.setAttribute("aria-current", "true");
        } else {
          link.removeAttribute("aria-current");
        }
      });
    }

    document.addEventListener("scrollend", syncAriaCurrent, { passive: true });

    const targets = links
      .map((link) => {
        const id = decodeURIComponent(link.getAttribute("href").slice(1));
        return { link, el: document.getElementById(id) };
      })
      .filter((item) => item.el);

    if ("IntersectionObserver" in window && targets.length) {
      const observer = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            if (entry.isIntersecting) {
              links.forEach((l) => l.classList.remove("target-current"));
              const active = targets.find((t) => t.el === entry.target);
              if (active) active.link.classList.add("target-current");
              syncAriaCurrent();
              break;
            }
          }
        },
        { rootMargin: "-15% 0px -70% 0px", threshold: 0 }
      );
      targets.forEach((t) => observer.observe(t.el));
    }
  }

  window.DoxtrCore = {
    applyColorScheme,
    syncThemeImages,
    applyFullWidth,
    applySidebarCollapsed,
    isComposingEnter,
  };

  function boot() {
    initThemeImages();
    initThemeToggle();
    initLayoutControls();
    initDrawer();
    initCopyButtons();
    initScrollRegions();
    initScrollspy();
  }

  if (document.readyState === "interactive" || document.readyState === "complete") {
    boot();
  } else {
    document.addEventListener("DOMContentLoaded", boot);
  }
})();
