/* Frontend controller for Scholarship Finder AI */

const form = document.getElementById("scholarship-form");
const submitBtn = document.getElementById("submit-btn");
const resetBtn = document.getElementById("reset-btn");
const countryInput = document.getElementById("target-country");

const resultsSection = document.getElementById("results-section");
const resultsSubtitle = document.getElementById("results-subtitle");
const resultsMeta = document.getElementById("results-meta");
const resultsGrid = document.getElementById("results-grid");
const searchStatus = document.getElementById("search-status");
const broadenBanner = document.getElementById("broaden-banner");
const officialPortalBanner = document.getElementById("official-portal-banner");
const deadlineFilter = document.getElementById("deadline-filter");

const pakistanGrid = document.getElementById("pakistan-grid");
const pakistanStatus = document.getElementById("pakistan-status");

let lastSearchScholarships = [];
let lastSearchContext = null;

function createBadge(text, variantClass) {
  const span = document.createElement("span");
  span.className = `badge ${variantClass}`;
  span.textContent = text;
  return span;
}

function renderScholarshipCard(item) {
  const card = document.createElement("article");
  card.className = "scholarship-card";

  // Badges row (follows design.md status colors)
  const badges = document.createElement("div");
  badges.className = "card-badges";

  const isPartial = String(item.funding_type || "").toLowerCase().includes("partial");
  badges.appendChild(
    createBadge(
      isPartial ? "Partial" : "Fully Funded",
      isPartial ? "badge-warning" : "badge-success"
    )
  );

  // Only show countdown/urgency badges when deadline_iso is confirmed.
  const hasConfirmedDeadline =
    Boolean(item.deadline_iso) && typeof item.days_remaining === "number" && item.days_remaining >= 0;

  if (hasConfirmedDeadline) {
    if (item.days_remaining <= 7) {
      const unit = item.days_remaining === 1 ? "day" : "days";
      badges.appendChild(createBadge(`Last ${item.days_remaining} ${unit}`, "badge-danger"));
    } else if (item.days_remaining <= 30) {
      badges.appendChild(createBadge("Closing Soon", "badge-warning"));
    }
  }

  if (item.degree_levels) {
    badges.appendChild(createBadge(item.degree_levels, "badge-info"));
  }
  card.appendChild(badges);

  // Title & Provider
  const title = document.createElement("h3");
  title.className = "card-title";
  title.textContent = item.name || "Scholarship Program";
  card.appendChild(title);

  const metaParts = [item.provider, item.country].filter(Boolean);
  if (metaParts.length > 0) {
    const providerLine = document.createElement("p");
    providerLine.className = "card-provider";
    providerLine.textContent = metaParts.join(" • ");
    card.appendChild(providerLine);
  }

  // Deadline Box (no countdown if deadline is unconfirmed)
  const deadlineBox = document.createElement("div");
  deadlineBox.className = "deadline-box";

  const deadlineLabel = document.createElement("span");
  deadlineLabel.className = "deadline-label";
  deadlineLabel.textContent = "Application Deadline";

  const deadlineVal = document.createElement("span");
  deadlineVal.className = "deadline-value";
  const daysText = hasConfirmedDeadline ? ` (${item.days_remaining} days left)` : "";
  deadlineVal.textContent = `${item.deadline || "Check official website for current cycle"}${daysText}`;

  deadlineBox.appendChild(deadlineLabel);
  deadlineBox.appendChild(deadlineVal);

  if (item.last_verified) {
    const verifiedLine = document.createElement("span");
    verifiedLine.className = "deadline-verified";
    verifiedLine.textContent = `Last verified: ${item.last_verified}`;
    deadlineBox.appendChild(verifiedLine);
  }
  card.appendChild(deadlineBox);

  if (item.is_outdated) {
    const warning = document.createElement("div");
    warning.className = "outdated-warning";
    warning.textContent = "Details may be outdated, please re-verify";
    card.appendChild(warning);
  }

  // Eligibility
  const eligBlock = document.createElement("div");
  const eligLabel = document.createElement("div");
  eligLabel.className = "card-block-label";
  eligLabel.textContent = "Eligibility";
  const eligText = document.createElement("p");
  eligText.className = "card-text";
  eligText.textContent = item.eligibility || "See official website for full criteria.";
  eligBlock.appendChild(eligLabel);
  eligBlock.appendChild(eligText);
  card.appendChild(eligBlock);

  // Required Documents
  const docsBlock = document.createElement("div");
  const docsLabel = document.createElement("div");
  docsLabel.className = "card-block-label";
  docsLabel.textContent = "Required Documents";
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

  // Footer: Official Link + Mandatory Verification Note
  const footer = document.createElement("div");
  footer.className = "card-footer";

  const link = document.createElement("a");
  link.className = "btn btn-primary";
  link.href = item.official_url || "#";
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = "Visit Official Website";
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
  }
  const textNode = document.createElement("span");
  textNode.textContent = message;
  el.appendChild(textNode);
}

function hideStatus(el) {
  el.className = "status-banner hidden";
  el.textContent = "";
}

function renderOfficialProgramBanner(program) {
  officialPortalBanner.textContent = "";
  if (!program || !program.url) {
    officialPortalBanner.className = "status-banner official hidden";
    return;
  }

  officialPortalBanner.className = "status-banner official";
  const infoText = document.createElement("span");
  infoText.textContent = `Official ${program.country} Government Scholarship Portal: ${program.name}`;

  const link = document.createElement("a");
  link.className = "btn btn-secondary";
  link.href = program.url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  link.textContent = "Open Official Portal";

  officialPortalBanner.appendChild(infoText);
  officialPortalBanner.appendChild(link);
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

async function loadPakistanScholarships() {
  showStatus(pakistanStatus, "Loading Pakistan-specific scholarships...", "loading");
  try {
    const response = await fetch("/api/pakistan-scholarships");
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    const data = await response.json();
    hideStatus(pakistanStatus);
    pakistanGrid.textContent = "";
    (data.scholarships || []).forEach((item) => {
      pakistanGrid.appendChild(renderScholarshipCard(item));
    });
  } catch (err) {
    showStatus(
      pakistanStatus,
      `Could not load Pakistan scholarship programs (${err.message}).`,
      "error"
    );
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
  deadlineFilter.value = "all";
  lastSearchScholarships = [];
  lastSearchContext = null;
  resultsSection.classList.add("hidden");
  resultsGrid.textContent = "";
  resultsMeta.textContent = "";
  hideStatus(searchStatus);
  hideStatus(broadenBanner);
  renderOfficialProgramBanner(null);
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();

  const degreeLevel = document.getElementById("degree-level").value;
  const fieldOfStudy = document.getElementById("field-of-study").value.trim();
  const targetCountry = countryInput.value.trim();
  const university = document.getElementById("university").value.trim();
  const cgpaRaw = document.getElementById("cgpa").value.trim();
  const ieltsRaw = document.getElementById("ielts-score").value.trim();

  if (fieldOfStudy.length < 2 || targetCountry.length < 2) {
    resultsSection.classList.remove("hidden");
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
  resultsGrid.textContent = "";
  resultsMeta.textContent = "";
  hideStatus(broadenBanner);
  renderOfficialProgramBanner(null);
  resultsSubtitle.textContent = `Searching ${degreeLevel} scholarships in ${fieldOfStudy} (${targetCountry})...`;
  showStatus(
    searchStatus,
    "Searching live web listings and analyzing eligibility with AI...",
    "loading"
  );
  submitBtn.disabled = true;
  resultsSection.scrollIntoView({ behavior: "smooth", block: "start" });

  try {
    const response = await fetch("/api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || `Search failed (HTTP ${response.status})`);
    }

    if (data.provider && data.provider !== "none") {
      const providerLabel = data.fallback_used
        ? `Fallback AI: ${data.provider}`
        : `AI: ${data.provider}`;
      resultsMeta.appendChild(createBadge(providerLabel, "badge-info"));
    }
    resultsMeta.appendChild(
      createBadge(`${data.search_sources_count || 0} Official Sources`, "badge-success")
    );

    if (data.broadened && data.broadened_summary) {
      showStatus(broadenBanner, data.broadened_summary, "info");
    }

    renderOfficialProgramBanner(data.official_country_program);

    lastSearchScholarships = data.scholarships || [];
    lastSearchContext = {
      degreeLevel,
      fieldOfStudy,
      targetCountry,
      noResultsAfterBroadening: Boolean(data.no_results_after_broadening),
      noResultsMessage: data.no_results_message || "",
    };

    renderFilteredResults();
  } catch (err) {
    showStatus(searchStatus, err.message || "Search failed. Please try again.", "error");
  } finally {
    submitBtn.disabled = false;
  }
});

loadPakistanScholarships();
