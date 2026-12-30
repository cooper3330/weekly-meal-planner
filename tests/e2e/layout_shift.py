"""A layout-shift observer for browser tests (ADR 0032 Decision 8; #247 reuses it).

``OBSERVER`` is an init script: add it to a context with ``context.add_init_script`` so it is
registered before the page loads, with ``buffered: true``. After the load, ``READ`` returns the
sum of the shift values, ignoring shifts that follow user input.
"""

OBSERVER = """
window.__layoutShift = 0;
new PerformanceObserver((list) => {
  for (const entry of list.getEntries()) {
    if (!entry.hadRecentInput) window.__layoutShift += entry.value;
  }
}).observe({type: 'layout-shift', buffered: true});
"""

READ = "() => window.__layoutShift"
