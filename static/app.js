/* Frontend controller for Scholarship Finder AI */

const form = document.getElementById("scholarship-form");
const degreeSelect = document.getElementById("degree-level");
const segmentButtons = document.querySelectorAll(".segment-btn");
const submitBtn = document.getElementById("submit-btn");
const resetBtn = document.getElementById("reset-btn");
const countryInput = document.getElementById("target-country");

const resultsSection = document.getElementById("results-section");
const resultsSubtitle = document.getElementById("results-subtitle");
const resultsMeta = document.getElementById("results-meta");
const resultsGrid = document.getElementById("results-grid");
const searchDetails = document.getElementById("search-details");
const searchDetailsMeta = document.getElementById("search-details-meta");
const searchProgress = document.getElementById("search-progress");
const searchUrlTrace = document.getElementById("search-url-trace");
const searchStatus = document.getElementById("search-status");
const searchWarningBanner = document.getElementById("search-warning-banner");
const broadenBanner = document.getElementById("broaden-banner");
const officialPortalBanner = document.getElementById("official-portal-banner");
const deadlineFilter = document.getElementById("deadline-filter");

const pakistanGrid = document.getElementById("pakistan-grid");
const pakistanStatus = document.getElementById("pakistan-status");

let lastSearchScholarships = [];
let lastSearchContext = null;

const SVG_NS = "http://www.w3.org/2000/svg";

const LUCIDE_PATHS = {
  calendar: [
    ["rect", { width: "18", height: "18", x: "3", y: "4", rx: "2", ry: "2" }],
    ["line", { x1: "16", x2: "16", y1: "2", y2: "6" }],
    ["line", { x1: "8", x2: "8", y1: "2", y2: "6" }],
    ["line", { x1: "3", x2: "21", y1: "10", y2: "10" }],
  ],
  checkCircle: [
    ["path", { d: "M22 11.08V12a10 10 0 1 1-5.93-9.14" }],
    ["polyline", { points: "22 4 12 14.01 9 11.01" }],
  ],
  fileText: [
    ["path", { d: "M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" }],
    ["path", { d: "M14 2v4a2 2 0 0 0 2 2h4" }],
    ["path", { d: "M10 9H8" }],
    ["path", { d: "M16 13H8" }],
    ["path", { d: "M16 17H8" }],
  ],
  arrowUpRight: [
    ["path", { d: "M7 7h10v10" }],
    ["path", { d: "M7 17 17 7" }],
  ],
  alertTriangle: [
    ["path", { d: "m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z" }],
    ["path", { d: "M12 9v4" }],
    ["path", { d: "M12 17h.01" }],
  ],
  globe: [
    ["circle", { cx: "12", cy: "12", r: "10" }],
    ["path", { d: "M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20" }],
    ["path", { d: "M2 12h20" }],
  ],
  externalLink: [
    ["path", { d: "M15 3h6v6" }],
    ["path", { d: "M10 14 21 3" }],
    ["path", { d: "M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" }],
  ],
};

function createLucideIcon(name, className = "icon-xs") {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "2");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", className);

  (LUCIDE_PATHS[name] || []).forEach(([tag, attrs]) => {
    const el = document.createElementNS(SVG_NS, tag);
    Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
    svg.appendChild(el);
  });
  return svg;
}

function svgEl(tag, attrs) {
  const el = document.createElementNS(SVG_NS, tag);
  Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, String(v)));
  return el;
}

function createCountryFlagSvg(countryName) {
  const raw = String(countryName || "").toLowerCase();
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 16");
  svg.setAttribute("class", "flag-svg");
  svg.setAttribute("aria-hidden", "true");

  if (raw.includes("united kingdom") || raw === "uk" || raw.includes("britain")) {
    svg.appendChild(svgEl("rect", { width: 24, height: 16, fill: "#012169" }));
    svg.appendChild(svgEl("path", { d: "M0 0L24 16M24 0L0 16", stroke: "#FFFFFF", "stroke-width": 3 }));
    svg.appendChild(svgEl("path", { d: "M0 0L24 16M24 0L0 16", stroke: "#C8102E", "stroke-width": 1.4 }));
    svg.appendChild(svgEl("path", { d: "M12 0V16M0 8H24", stroke: "#FFFFFF", "stroke-width": 4.4 }));
    svg.appendChild(svgEl("path", { d: "M12 0V16M0 8H24", stroke: "#C8102E", "stroke-width": 2.4 }));
    return svg;
  }

  if (raw.includes("germany")) {
    svg.appendChild(svgEl("rect", { y: 0, width: 24, height: 5.4, fill: "#111827" }));
    svg.appendChild(svgEl("rect", { y: 5.3, width: 24, height: 5.4, fill: "#DD0000" }));
    svg.appendChild(svgEl("rect", { y: 10.6, width: 24, height: 5.4, fill: "#FFCE00" }));
    return svg;
  }

  if (raw.includes("united states") || raw === "usa" || raw === "us") {
    svg.appendChild(svgEl("rect", { width: 24, height: 16, fill: "#FFFFFF" }));
    for (let i = 0; i < 16; i += 4) {
      svg.appendChild(svgEl("rect", { y: i, width: 24, height: 2, fill: "#B22234" }));
    }
    svg.appendChild(svgEl("rect", { width: 11, height: 8.5, fill: "#3C3B6E" }));
    return svg;
  }

  if (raw.includes("pakistan")) {
    svg.appendChild(svgEl("rect", { width: 6, height: 16, fill: "#FFFFFF" }));
    svg.appendChild(svgEl("rect", { x: 6, width: 18, height: 16, fill: "#01411C" }));
    svg.appendChild(svgEl("circle", { cx: 15.5, cy: 8, r: 4, fill: "#FFFFFF" }));
    svg.appendChild(svgEl("circle", { cx: 16.8, cy: 7.4, r: 3.4, fill: "#01411C" }));
    return svg;
  }

  if (raw.includes("europe")) {
    svg.appendChild(svgEl("rect", { width: 24, height: 16, fill: "#003399" }));
    svg.appendChild(svgEl("circle", { cx: 12, cy: 8, r: 4.5, fill: "none", stroke: "#FFCC00", "stroke-width": 1.4, "stroke-dasharray": "1.2 1.8" }));
    return svg;
  }

  if (raw.includes("turkey") || raw.includes("türkiye")) {
    svg.appendChild(svgEl("rect", { width: 24, height: 16, fill: "#E30A17" }));
    svg.appendChild(svgEl("circle", { cx: 10, cy: 8, r: 3.8, fill: "#FFFFFF" }));
    svg.appendChild(svgEl("circle", { cx: 11.3, cy: 8, r: 3, fill: "#E30A17" }));
    return svg;
  }

  if (raw.includes("china")) {
    svg.appendChild(svgEl("rect", { width: 24, height: 16, fill: "#DE2910" }));
    svg.appendChild(svgEl("circle", { cx: 5.5, cy: 4.8, r: 2.2, fill: "#FFDE00" }));
    return svg;
  }

  if (raw.includes("canada")) {
    svg.appendChild(svgEl("rect", { width: 24, height: 16, fill: "#FFFFFF" }));
    svg.appendChild(svgEl("rect", { width: 6, height: 16, fill: "#D80621" }));
    svg.appendChild(svgEl("rect", { x: 18, width: 6, height: 16, fill: "#D80621" }));
    svg.appendChild(svgEl("circle", { cx: 12, cy: 8, r: 2.8, fill: "#D80621" }));
    return svg;
  }

  if (raw.includes("australia")) {
    svg.appendChild(svgEl("rect", { width: 24, height: 16, fill: "#00008B" }));
    svg.appendChild(svgEl("rect", { width: 10, height: 7, fill: "#FFFFFF" }));
    svg.appendChild(svgEl("path", { d: "M5 0V7M0 3.5H10", stroke: "#D80621", "stroke-width": 1.6 }));
    return svg;
  }

  return createLucideIcon("globe", "icon-sm");
}

function createBadge(text, variantClass) {
  const span = document.createElement("span");
  span.className = `badge ${variantClass}`;
  span.textContent = text;
  return span;
}

const prefersReducedMotion =
  window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const hasFinePointer =
  window.matchMedia && window.matchMedia("(pointer: fine)").matches;

const scrollObserver =
  !prefersReducedMotion && "IntersectionObserver" in window
    ? new IntersectionObserver(
        (entries, obs) => {
          entries.forEach((entry) => {
            if (entry.isIntersecting) {
              entry.target.classList.add("is-visible");
              obs.unobserve(entry.target);
            }
          });
        },
        { threshold: 0.05, rootMargin: "80px 0px 80px 0px" }
      )
    : null;

function observeScrollReveal(el) {
  el.classList.add("scroll-reveal");
  if (!scrollObserver) {
    el.classList.add("is-visible");
    return;
  }
  scrollObserver.observe(el);
  window.setTimeout(() => {
    el.classList.add("is-visible");
  }, 600);
}

document.querySelectorAll(".scroll-reveal").forEach((section) => {
  observeScrollReveal(section);
});

function attachCardTilt(card) {
  if (prefersReducedMotion || !hasFinePointer) {
    return;
  }
  let targetX = 0;
  let targetY = 0;
  let curX = 0;
  let curY = 0;
  let hovering = false;
  let rafId = null;

  function step() {
    curX += (targetX - curX) * 0.14;
    curY += (targetY - curY) * 0.14;
    const lift = hovering ? -3 : 0;
    if (!hovering && Math.abs(curX) <= 0.02 && Math.abs(curY) <= 0.02) {
      card.style.transform = "";
      rafId = null;
      return;
    }
    card.style.transform = `translateY(${lift}px) rotateX(${curX.toFixed(2)}deg) rotateY(${curY.toFixed(2)}deg)`;
    if (hovering || Math.abs(targetX - curX) > 0.02 || Math.abs(targetY - curY) > 0.02) {
      rafId = window.requestAnimationFrame(step);
    } else {
      card.style.transform = "";
      rafId = null;
    }
  }

  card.addEventListener("pointermove", (event) => {
    if (event.pointerType === "touch") return;
    hovering = true;
    const rect = card.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const nx = ((event.clientX - rect.left) / rect.width) * 2 - 1;
    const ny = ((event.clientY - rect.top) / rect.height) * 2 - 1;
    // Max 4 degrees tilt toward cursor + subtle hover lift
    targetY = Math.max(-4, Math.min(4, nx * 4));
    targetX = Math.max(-4, Math.min(4, -ny * 4));
    if (!rafId) {
      rafId = window.requestAnimationFrame(step);
    }
  });

  card.addEventListener("pointerleave", () => {
    hovering = false;
    targetX = 0;
    targetY = 0;
    if (!rafId) {
      rafId = window.requestAnimationFrame(step);
    }
  });
}

function renderSkeletonCards(container, count = 3) {
  container.textContent = "";
  for (let i = 0; i < count; i += 1) {
    const skel = document.createElement("div");
    skel.className = "skeleton-card";
    skel.setAttribute("aria-hidden", "true");
    ["sm", "title", "box", "body", "body short", "btn"].forEach((cls) => {
      const line = document.createElement("div");
      line.className = `skeleton-line ${cls}`;
      skel.appendChild(line);
    });
    container.appendChild(skel);
  }
}

function renderScholarshipCard(item) {
  const card = document.createElement("article");
  card.className = "scholarship-card";
  observeScrollReveal(card);
  attachCardTilt(card);

  const topMeta = document.createElement("div");
  topMeta.className = "card-top-meta";

  const countryLabel = item.country || "International";
  const flagPill = document.createElement("div");
  flagPill.className = "country-flag-pill";
  flagPill.appendChild(createCountryFlagSvg(countryLabel));
  const countryText = document.createElement("span");
  countryText.textContent = countryLabel;
  flagPill.appendChild(countryText);
  topMeta.appendChild(flagPill);

  const topBadges = document.createElement("div");
  topBadges.className = "card-badges";
  const isPartial = String(item.funding_type || "").toLowerCase().includes("partial");
  topBadges.appendChild(
    createBadge(
      isPartial ? "Partial" : "Fully Funded",
      isPartial ? "badge-warning" : "badge-success"
    )
  );
  if (item.degree_levels) {
    topBadges.appendChild(createBadge(item.degree_levels, "badge-info"));
  }
  topMeta.appendChild(topBadges);
  card.appendChild(topMeta);

  const title = document.createElement("h3");
  title.className = "card-title";
  title.textContent = item.name || "Scholarship Program";
  card.appendChild(title);

  if (item.provider) {
    const providerLine = document.createElement("p");
    providerLine.className = "card-provider";
    providerLine.textContent = item.provider;
    card.appendChild(providerLine);
  }

  const isClosed = item.applications_closed === true;
  const hasConfirmedDeadline =
    !isClosed &&
    Boolean(item.deadline_iso) &&
    typeof item.days_remaining === "number" &&
    item.days_remaining >= 0;

  const deadlineBox = document.createElement("div");
  deadlineBox.className = "deadline-box";
  if (isClosed) {
    deadlineBox.classList.add("is-closed");
  } else if (hasConfirmedDeadline) {
    if (item.days_remaining <= 7) {
      deadlineBox.classList.add("is-urgent");
    } else if (item.days_remaining <= 30) {
      deadlineBox.classList.add("is-closing-soon");
    }
  }

  const deadlineHeader = document.createElement("div");
  deadlineHeader.className = "deadline-header-row";

  const deadlineLabel = document.createElement("span");
  deadlineLabel.className = "deadline-label";
  deadlineLabel.appendChild(createLucideIcon("calendar", "icon-xs"));
  const dlLabelText = document.createElement("span");
  dlLabelText.textContent = "Application Deadline";
  deadlineLabel.appendChild(dlLabelText);
  deadlineHeader.appendChild(deadlineLabel);

  if (isClosed) {
    deadlineHeader.appendChild(createBadge("Applications currently closed", "badge-closed"));
  } else if (hasConfirmedDeadline) {
    if (item.days_remaining <= 7) {
      const unit = item.days_remaining === 1 ? "day" : "days";
      deadlineHeader.appendChild(
        createBadge(`Last ${item.days_remaining} ${unit}`, "badge-danger")
      );
    } else if (item.days_remaining <= 30) {
      deadlineHeader.appendChild(createBadge("Closing Soon", "badge-warning badge-closing-soon"));
    } else {
      deadlineHeader.appendChild(createBadge(`${item.days_remaining} days left`, "badge-success"));
    }
  }
  deadlineBox.appendChild(deadlineHeader);

  const deadlineVal = document.createElement("span");
  deadlineVal.className = "deadline-value";
  deadlineVal.textContent = isClosed
    ? "Applications currently closed"
    : item.deadline || "Check official website for current cycle";
  deadlineBox.appendChild(deadlineVal);

  if (item.last_verified) {
    const verifiedLine = document.createElement("span");
    verifiedLine.className = "deadline-verified";
    verifiedLine.textContent = `Last verified: ${item.last_verified}`;
    deadlineBox.appendChild(verifiedLine);
  }
  card.appendChild(deadlineBox);

  if (item.page_outdated) {
    const staleWarn = document.createElement("div");
    staleWarn.className = "outdated-warning";
    staleWarn.appendChild(createLucideIcon("alertTriangle", "icon-xs"));
    const staleText = document.createElement("span");
    staleText.textContent = item.stale_page_note || "Page may be outdated, verify on the official site";
    staleWarn.appendChild(staleText);
    card.appendChild(staleWarn);
  }

  if (item.is_outdated) {
    const warning = document.createElement("div");
    warning.className = "outdated-warning";
    warning.appendChild(createLucideIcon("alertTriangle", "icon-xs"));
    const warnText = document.createElement("span");
    warnText.textContent = "Details may be outdated, please re-verify";
    warning.appendChild(warnText);
    card.appendChild(warning);
  }

  const eligBlock = document.createElement("div");
  const eligLabel = document.createElement("div");
  eligLabel.className = "card-block-label";
  eligLabel.appendChild(createLucideIcon("checkCircle", "icon-xs"));
  const eligHeading = document.createElement("span");
  eligHeading.textContent = item.eligibility_match === true ? "Eligibility Match" : "Eligibility";
  eligLabel.appendChild(eligHeading);

  const eligText = document.createElement("p");
  eligText.className = "card-text";
  eligText.textContent = item.eligibility || "See the official page for details";
  eligBlock.appendChild(eligLabel);
  eligBlock.appendChild(eligText);
  card.appendChild(eligBlock);

  const docsBlock = document.createElement("div");
  const docsLabel = document.createElement("div");
  docsLabel.className = "card-block-label";
  docsLabel.appendChild(createLucideIcon("fileText", "icon-xs"));
  const docsHeading = document.createElement("span");
  docsHeading.textContent = "Required Documents";
  docsLabel.appendChild(docsHeading);

  const docsList = document.createElement("ul");
  docsList.className = "docs-list";
  const docs = Array.isArray(item.required_documents) ? item.required_documents : [];
  docs.forEach((doc) => {
    const li = document.createElement("li");
    li.textContent = doc;
    docsList.appendChild(li);
  });
  docsBlock.appendChild(docsLabel);
  docsBlock.appendChild(docsList);
  card.appendChild(docsBlock);

  if (item.source_snippet || (item.source_url && item.source_url !== "#")) {
    const sourceDetails = document.createElement("details");
    sourceDetails.className = "source-text-details";
    const sourceSummary = document.createElement("summary");
    sourceSummary.className = "source-text-summary";
    sourceSummary.textContent = "Source text";
    sourceDetails.appendChild(sourceSummary);

    const sourceBody = document.createElement("div");
    sourceBody.className = "source-text-body";
    if (item.source_snippet) {
      const snippetP = document.createElement("p");
      snippetP.className = "source-snippet";
      snippetP.textContent = item.source_snippet;
      sourceBody.appendChild(snippetP);
    }
    if (item.source_url && item.source_url !== "#") {
      const sourceLink = document.createElement("a");
      sourceLink.className = "source-url-link";
      sourceLink.href = item.source_url;
      sourceLink.target = "_blank";
      sourceLink.rel = "noopener noreferrer";
      sourceLink.textContent = item.source_url;
      sourceBody.appendChild(sourceLink);
    }
    sourceDetails.appendChild(sourceBody);
    card.appendChild(sourceDetails);
  }

  const footer = document.createElement("div");
  footer.className = "card-footer";

  const link = document.createElement("a");
  link.className = "btn btn-primary";
  link.href = item.official_url || "#";
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  const linkLabel = document.createElement("span");
  if (isClosed) {
    linkLabel.textContent = "Official Page";
  } else if (item.is_listing_page === true) {
    linkLabel.textContent = "Official Programme List";
  } else {
    linkLabel.textContent = "Apply on Official Site";
  }
  link.appendChild(linkLabel);
  link.appendChild(createLucideIcon("arrowUpRight", "icon-sm"));
  footer.appendChild(link);

  const note = document.createElement("p");
  note.className = "verification-note";
  note.textContent =
    item.verification_note || "Please verify all details and deadlines on the official website.";
  footer.appendChild(note);

  card.appendChild(footer);
  return card;
}

function showStatus(el, message, type) {
  el.textContent = "";
  el.className = `status-banner ${type}`;
  if (type === "loading") {
    const spinner = document.createElement("span");
    spinner.className = "spinner";
    spinner.setAttribute("aria-hidden", "true");
    el.appendChild(spinner);
  } else if (type === "warning" || type === "error") {
    el.appendChild(createLucideIcon("alertTriangle", "icon-sm"));
  }
  const textNode = document.createElement("span");
  textNode.textContent = message;
  el.appendChild(textNode);
}

function hideStatus(el) {
  el.className = "status-banner hidden";
  el.textContent = "";
}

function renderProgressSteps(steps) {
  searchProgress.textContent = "";
  if (!steps || steps.length === 0) {
    searchProgress.classList.add("hidden");
    return;
  }
  searchProgress.classList.remove("hidden");
  steps.forEach((step) => {
    const row = document.createElement("div");
    row.className = `progress-step is-${step.state}`;
    const dot = document.createElement("span");
    dot.className = "progress-dot";
    dot.setAttribute("aria-hidden", "true");
    const text = document.createElement("span");
    text.textContent = step.message;
    row.appendChild(dot);
    row.appendChild(text);
    searchProgress.appendChild(row);
  });
}

function renderUrlTrace(urlTrace) {
  if (!searchUrlTrace) return;
  searchUrlTrace.textContent = "";
  if (!Array.isArray(urlTrace) || urlTrace.length === 0) {
    searchUrlTrace.classList.add("hidden");
    return;
  }
  searchUrlTrace.classList.remove("hidden");

  const heading = document.createElement("p");
  heading.className = "trace-heading";
  heading.textContent = `Evaluated URLs (${urlTrace.length})`;
  searchUrlTrace.appendChild(heading);

  const list = document.createElement("ul");
  list.className = "trace-list";
  urlTrace.forEach((entry) => {
    const li = document.createElement("li");
    li.className = `trace-item is-${entry.status || "rejected"}`;

    const tag = document.createElement("span");
    tag.className = "trace-fetch-tag";
    tag.textContent = entry.fetched ? "Fetched" : "Not fetched";

    const domainEl = document.createElement("code");
    domainEl.className = "trace-domain";
    domainEl.textContent = entry.domain || entry.url || "";

    const reasonEl = document.createElement("span");
    reasonEl.className = "trace-reason";
    reasonEl.textContent = entry.reason || "";

    li.appendChild(tag);
    li.appendChild(domainEl);
    li.appendChild(reasonEl);
    list.appendChild(li);
  });
  searchUrlTrace.appendChild(list);
}

function renderOfficialProgramBanner(program, totalCount = 0) {
  officialPortalBanner.textContent = "";
  if (totalCount >= 3) {
    officialPortalBanner.className = "status-banner official low-results-portal hidden";
    return;
  }

  officialPortalBanner.className = "status-banner official low-results-portal";
  const copyWrap = document.createElement("div");
  copyWrap.className = "low-results-copy";

  const hintText = document.createElement("p");
  hintText.className = "low-results-hint";
  hintText.textContent = "Limited verified matches found. Try a broader field or another country.";
  copyWrap.appendChild(hintText);

  if (program && program.url) {
    const portalText = document.createElement("p");
    portalText.className = "low-results-portal-name";
    portalText.textContent = `Official ${program.country} Government Scholarship Portal: ${program.name}`;
    copyWrap.appendChild(portalText);
  }

  officialPortalBanner.appendChild(copyWrap);

  if (program && program.url) {
    const link = document.createElement("a");
    link.className = "btn btn-secondary";
    link.href = program.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    const btnText = document.createElement("span");
    btnText.textContent = "Open Official Portal";
    link.appendChild(btnText);
    link.appendChild(createLucideIcon("externalLink", "icon-sm"));
    officialPortalBanner.appendChild(link);
  }
}

function renderFilteredResults() {
  resultsGrid.textContent = "";
  hideStatus(searchStatus);

  const selectedWindow = deadlineFilter.value;
  let filtered = lastSearchScholarships;

  if (selectedWindow !== "all") {
    const maxDays = Number(selectedWindow);
    filtered = lastSearchScholarships.filter(
      (item) =>
        Boolean(item.deadline_iso) &&
        typeof item.days_remaining === "number" &&
        item.days_remaining >= 0 &&
        item.days_remaining <= maxDays
    );
  }

  if (lastSearchContext) {
    const {
      degreeLevel,
      fieldOfStudy,
      targetCountry,
      noResultsAfterBroadening,
      noResultsMessage,
    } = lastSearchContext;
    if (noResultsAfterBroadening) {
      resultsSubtitle.textContent = `No verified official results found for ${degreeLevel} in ${fieldOfStudy} (${targetCountry}).`;
      showStatus(
        searchStatus,
        noResultsMessage || "No verified official results, check the official portal",
        "error"
      );
      return;
    }

    const filterSuffix =
      selectedWindow === "all" ? "" : ` (filtered: deadline within ${selectedWindow} days)`;
    resultsSubtitle.textContent = `Showing ${filtered.length} of ${lastSearchScholarships.length} scholarships for ${degreeLevel} in ${fieldOfStudy} (${targetCountry})${filterSuffix} — sorted by nearest deadline.`;
  }

  if (filtered.length === 0 && lastSearchScholarships.length > 0) {
    showStatus(
      searchStatus,
      `No scholarships in these results have a confirmed deadline within ${selectedWindow} days. Select "All" to view all matching scholarships.`,
      "info"
    );
    return;
  }

  filtered.forEach((item) => {
    resultsGrid.appendChild(renderScholarshipCard(item));
  });
}

function syncDegreeButtons(degreeValue) {
  degreeSelect.value = degreeValue;
  segmentButtons.forEach((btn) => {
    const active = btn.dataset.degree === degreeValue;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-checked", active ? "true" : "false");
  });
}

segmentButtons.forEach((btn) => {
  btn.addEventListener("click", () => {
    if (btn.dataset.degree) {
      syncDegreeButtons(btn.dataset.degree);
    }
  });
});

degreeSelect.addEventListener("change", () => {
  syncDegreeButtons(degreeSelect.value);
});

async function loadPakistanScholarships() {
  showStatus(pakistanStatus, "Loading live official Pakistan programmes...", "loading");
  renderSkeletonCards(pakistanGrid, 6);
  try {
    const response = await fetch("/api/pakistan-scholarships");
    if (!response.ok) {
      throw new Error("Could not load programmes");
    }
    const data = await response.json();
    const programs = data.scholarships || [];
    if (programs.length === 0) {
      throw new Error("Could not load programmes");
    }

    hideStatus(pakistanStatus);
    pakistanGrid.textContent = "";
    programs.forEach((item) => {
      pakistanGrid.appendChild(renderScholarshipCard(item));
    });
  } catch (_err) {
    pakistanGrid.textContent = "";
    showStatus(pakistanStatus, "Could not load programmes", "error");
  }
}

document.querySelectorAll(".chip-btn").forEach((chip) => {
  chip.addEventListener("click", () => {
    countryInput.value = chip.dataset.country || "";
    countryInput.focus();
  });
});

deadlineFilter.addEventListener("change", () => {
  if (lastSearchContext) {
    renderFilteredResults();
  }
});

resetBtn.addEventListener("click", () => {
  form.reset();
  syncDegreeButtons("MS");
  deadlineFilter.value = "all";
  lastSearchScholarships = [];
  lastSearchContext = null;
  resultsSection.classList.add("hidden");
  resultsGrid.textContent = "";
  resultsMeta.textContent = "";
  renderProgressSteps([]);
  renderUrlTrace([]);
  if (searchDetails) {
    searchDetails.classList.add("hidden");
    searchDetails.open = true;
  }
  if (searchDetailsMeta) {
    searchDetailsMeta.textContent = "";
  }
  hideStatus(searchStatus);
  hideStatus(searchWarningBanner);
  hideStatus(broadenBanner);
  renderOfficialProgramBanner(null, 99);
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();

  const degreeLevel = degreeSelect.value;
  const fieldOfStudy = document.getElementById("field-of-study").value.trim();
  const targetCountry = countryInput.value.trim();
  const university = document.getElementById("university").value.trim();
  const cgpaRaw = document.getElementById("cgpa").value.trim();
  const ieltsRaw = document.getElementById("ielts-score").value.trim();

  if (fieldOfStudy.length < 2 || targetCountry.length < 2) {
    resultsSection.classList.remove("hidden");
    resultsGrid.textContent = "";
    renderProgressSteps([]);
    showStatus(
      searchStatus,
      "Please enter both your Field of Study and Target Country.",
      "error"
    );
    return;
  }

  const payload = {
    degree_level: degreeLevel,
    field_of_study: fieldOfStudy,
    target_country: targetCountry,
    university,
    cgpa: cgpaRaw !== "" ? Number(cgpaRaw) : null,
    ielts_score: ieltsRaw !== "" ? Number(ieltsRaw) : null,
  };

  deadlineFilter.value = "all";
  lastSearchScholarships = [];
  lastSearchContext = null;
  resultsSection.classList.remove("hidden");
  resultsMeta.textContent = "";
  hideStatus(searchWarningBanner);
  hideStatus(broadenBanner);
  hideStatus(searchStatus);
  renderOfficialProgramBanner(null, 99);
  resultsSubtitle.textContent = `Searching ${degreeLevel} scholarships in ${fieldOfStudy} (${targetCountry})...`;

  const liveSteps = [];
  if (searchDetails) {
    searchDetails.classList.remove("hidden");
    searchDetails.open = true;
  }
  if (searchDetailsMeta) {
    searchDetailsMeta.textContent = "Live";
  }
  renderProgressSteps([
    { stage: "connecting", message: "Starting live search...", state: "active" },
  ]);
  renderUrlTrace([]);
  renderSkeletonCards(resultsGrid, 3);
  submitBtn.disabled = true;
  resultsSection.scrollIntoView({ behavior: prefersReducedMotion ? "auto" : "smooth", block: "start" });

  try {
    const response = await fetch("/api/search/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (!response.ok || !response.body) {
      throw new Error(`Search failed (HTTP ${response.status})`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let finalData = null;

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";

      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) continue;
        const evt = JSON.parse(trimmed);
        if (evt.type === "progress") {
          liveSteps.forEach((s) => {
            s.state = "done";
          });
          liveSteps.push({ stage: evt.stage, message: evt.message, state: "active" });
          renderProgressSteps(liveSteps);
        } else if (evt.type === "result") {
          liveSteps.forEach((s) => {
            s.state = "done";
          });
          renderProgressSteps(liveSteps);
          finalData = evt.data;
        } else if (evt.type === "error") {
          liveSteps.forEach((s) => {
            if (s.state === "active") s.state = "error";
          });
          renderProgressSteps(liveSteps);
          throw new Error(evt.detail || "Search failed");
        }
      }
    }

    if (!finalData) {
      throw new Error("Search completed without a result payload.");
    }

    if (finalData.provider && finalData.provider !== "none") {
      const providerLabel = finalData.fallback_used
        ? `Fallback AI: ${finalData.provider}`
        : `AI: ${finalData.provider}`;
      resultsMeta.appendChild(createBadge(providerLabel, "badge-info"));
    }
    resultsMeta.appendChild(
      createBadge(`${finalData.search_sources_count || 0} Official Sources`, "badge-success")
    );
    if (finalData.search_provider && finalData.search_provider !== "none") {
      resultsMeta.appendChild(createBadge(`Search: ${finalData.search_provider}`, "badge-info"));
    }

    if (finalData.search_warning) {
      showStatus(searchWarningBanner, finalData.search_warning, "warning");
    }

    if (finalData.broadened && finalData.broadened_summary) {
      showStatus(broadenBanner, finalData.broadened_summary, "info");
    }

    renderUrlTrace(finalData.url_trace || []);

    lastSearchScholarships = finalData.scholarships || [];
    lastSearchContext = {
      degreeLevel,
      fieldOfStudy,
      targetCountry,
      noResultsAfterBroadening: Boolean(finalData.no_results_after_broadening),
      noResultsMessage: finalData.no_results_message || "",
    };

    if (searchDetails) {
      searchDetails.classList.remove("hidden");
      searchDetails.open = false;
    }
    if (searchDetailsMeta) {
      const detailParts = [`${liveSteps.length} steps`];
      if (finalData.broadened) detailParts.push("search broadened");
      if (typeof finalData.serper_credits_used === "number") {
        detailParts.push(`${finalData.serper_credits_used} search credit${finalData.serper_credits_used === 1 ? "" : "s"}`);
      }
      searchDetailsMeta.textContent = `(${detailParts.join(" · ")})`;
    }

    renderOfficialProgramBanner(finalData.official_country_program, lastSearchScholarships.length);
    renderFilteredResults();
  } catch (err) {
    resultsGrid.textContent = "";
    showStatus(searchStatus, err.message || "Search failed. Please try again.", "error");
  } finally {
    submitBtn.disabled = false;
  }
});

loadPakistanScholarships();
