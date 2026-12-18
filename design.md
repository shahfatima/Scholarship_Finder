# Design System — Scholarship Finder AI (Pakistani Students)

> **Rule:** Every new frontend file (HTML, CSS, JS, templates, components) **must** follow the colors, typography, button styles, and layout rules defined in this document. Use CSS custom properties matching these exact tokens rather than ad-hoc values.

---

## 1. Brand Aesthetic & Principles
- **Tone:** Trustworthy, clear, encouraging, and academic — designed specifically for Pakistani students (Matric/FSc/A-Levels, BS, MS/MPhil, PhD) exploring local (HEC, PEEF, Ehsaas/USP, provincial) and international (Fulbright, Chevening, DAAD, CSC, MEXT, Erasmus) scholarships.
- **Clarity First:** Avoid cluttered government-portal aesthetics. Surface deadlines, funding type (Fully Funded / Partial), and eligibility at a glance.
- **Mobile-First & Accessible:** Many students browse on mobile devices; maintain high contrast (WCAG AA+) and `44px` minimum tap targets.

---

## 2. Color Palette (Hex Codes)

### Brand Colors
| Token | Hex | Usage |
| :--- | :--- | :--- |
| `--color-primary` | `#0F5132` | Primary CTAs, active nav states, brand accents (Pakistan-inspired deep emerald) |
| `--color-primary-hover` | `#0A3622` | Primary button hover/active state |
| `--color-primary-soft` | `#ECFDF5` | Selected chip backgrounds, subtle highlight banners |
| `--color-accent` | `#D97706` | Featured scholarship badges, AI highlight icons, secondary emphasis (scholarly gold) |
| `--color-accent-hover` | `#B45309` | Accent hover state |
| `--color-accent-soft` | `#FFFBEB` | Highlight callout background |

### Neutral & Surface Colors
| Token | Hex | Usage |
| :--- | :--- | :--- |
| `--color-bg` | `#FAFBF9` | Main page background (warm off-white) |
| `--color-surface` | `#FFFFFF` | Cards, modals, input backgrounds, header |
| `--color-surface-subtle` | `#F3F4F6` | Secondary containers, table headers, skeleton loaders |
| `--color-border` | `#E5E7EB` | Default card, input, and divider borders |
| `--color-border-strong` | `#D1D5DB` | Input hover borders and secondary button outlines |

### Text Colors
| Token | Hex | Usage |
| :--- | :--- | :--- |
| `--color-text-primary` | `#111827` | Headings, card titles, primary body text |
| `--color-text-secondary` | `#4B5563` | Descriptions, metadata labels, subtitles |
| `--color-text-muted` | `#6B7280` | Placeholders, timestamps, helper text |
| `--color-text-on-primary` | `#FFFFFF` | Text/icons inside `#0F5132` buttons and badges |

### Semantic Status Colors
| Status | Text / Border Hex | Soft Background Hex | Usage |
| :--- | :--- | :--- | :--- |
| **Success / Open** | `#15803D` | `#DCFCE7` | Fully funded tags, open applications, eligible match |
| **Warning / Closing Soon** | `#B45309` | `#FEF3C7` | Deadlines within 14 days, partial funding |
| **Danger / Closed** | `#B91C1C` | `#FEE2E2` | Expired deadlines, validation errors |
| **Info / AI Match** | `#1D4ED8` | `#DBEAFE` | AI recommendations, tips, informational alerts |

---

## 3. Typography & Fonts

### Font Families
- **Headings (`--font-heading`):** `'Plus Jakarta Sans', 'Inter', system-ui, -apple-system, sans-serif`
- **Body & UI (`--font-body`):** `'Inter', system-ui, -apple-system, sans-serif`
- **Monospace (`--font-mono`):** `'JetBrains Mono', ui-monospace, SFMono-Regular, monospace` *(use for CGPA, percentages, dates, and reference IDs)*
- **Optional Urdu Support (`--font-urdu`):** `'Noto Nastaliq Urdu', serif` *(if Urdu labels/helpers are added)*

### Type Scale
| Element | Size | Weight | Line Height | Tracking |
| :--- | :--- | :--- | :--- | :--- |
| **H1 (Hero Title)** | `2.25rem` (`36px`) desktop / `1.75rem` (`28px`) mobile | `700` | `1.2` | `-0.02em` |
| **H2 (Section Title)** | `1.5rem` (`24px`) | `700` | `1.3` | `-0.01em` |
| **H3 (Card Title)** | `1.125rem` (`18px`) | `600` | `1.35` | `0` |
| **Body Default** | `1rem` (`16px`) | `400` | `1.6` | `0` |
| **Body Small / Meta** | `0.875rem` (`14px`) | `400` / `500` | `1.5` | `0` |
| **Badge / Pill** | `0.75rem` (`12px`) | `600` | `1.2` | `0.01em` |

---

## 4. Button Styles

All buttons share:
- **Border Radius:** `10px` (`--radius-md`)
- **Font:** `var(--font-body)`, `0.9375rem` (`15px`), `font-weight: 600`
- **Padding:** `10px 18px` (`min-height: 44px` for touch accessibility)
- **Transition:** `background-color 150ms ease, border-color 150ms ease, transform 100ms ease`
- **Focus Ring:** `outline: 2px solid #0F5132; outline-offset: 2px;`
- **Disabled State:** `opacity: 0.55; cursor: not-allowed; pointer-events: none;`

### Variants
1. **Primary Button (`.btn-primary`)**
   - Background: `#0F5132`, Text: `#FFFFFF`, Border: `1px solid #0F5132`
   - Hover: `#0A3622`
2. **Secondary / Outline Button (`.btn-secondary`)**
   - Background: `#FFFFFF`, Text: `#111827`, Border: `1px solid #D1D5DB`
   - Hover: Background `#F3F4F6`, Border `#9CA3AF`
3. **Accent Button (`.btn-accent`)**
   - Background: `#D97706`, Text: `#FFFFFF`, Border: `1px solid #D97706`
   - Hover: `#B45309`
4. **Ghost Button (`.btn-ghost`)**
   - Background: `transparent`, Text: `#0F5132`, Border: `1px solid transparent`
   - Hover: Background `#ECFDF5`

---

## 5. Layout, Spacing & Component Rules

### Container & Grid
- **Max Page Width:** `1200px`, centered (`margin: 0 auto`)
- **Horizontal Gutters:** `16px` (mobile), `24px` (tablet & desktop)
- **Spacing Scale (8px base):** `4px`, `8px`, `12px`, `16px`, `24px`, `32px`, `48px`, `64px`
- **Responsive Grid Breakpoints:**
  - Mobile (`< 640px`): `1 column`, gap `16px`
  - Tablet (`640px – 1023px`): `2 columns`, gap `20px`
  - Desktop (`>= 1024px`): `3 columns`, gap `24px`

### Navigation Header
- **Height:** `64px`, sticky top, background `#FFFFFF` (with subtle bottom border `1px solid #E5E7EB`)
- Keep top-level nav minimal (Logo/Title + max 3–4 links or primary action).

### Cards (Scholarship & AI Result Cards)
- **Background:** `#FFFFFF`
- **Border:** `1px solid #E5E7EB`
- **Border Radius:** `14px` (`--radius-lg`)
- **Padding:** `20px`
- **Shadow:** `0 1px 2px rgba(17, 24, 39, 0.05)` (Hover: `0 6px 16px rgba(17, 24, 39, 0.08)`, border `#D1D5DB`)
- **Content Rule:** Keep cards scannable — show title, provider/country, max 3–4 metadata pills (e.g., Degree Level, Funding Type, Deadline), short 2-line summary, and 1 primary action.

### Inputs & Form Controls
- **Background:** `#FFFFFF`
- **Border:** `1px solid #D1D5DB`, Border Radius: `10px`, Min Height: `44px`, Padding: `10px 14px`
- **Focus State:** `border-color: #0F5132; box-shadow: 0 0 0 3px rgba(15, 81, 50, 0.14); outline: none;`
- Always pair every input with a visible `<label>` in `#111827` (`14px`, `font-weight: 500`).

### AI Assistant / Chat Panel
- User messages aligned right with `#0F5132` background and `#FFFFFF` text (`border-radius: 14px 14px 4px 14px`).
- AI messages aligned left with `#FFFFFF` background, `1px solid #E5E7EB` border, and `#111827` text (`border-radius: 14px 14px 14px 4px`).
- Clearly separate AI-generated advice with an `#ECFDF5` or `#DBEAFE` badge and remind students to verify final deadlines on official portals.

### Status Banners, Urgency Badges & Deadline Filter
- **Urgency Badges (`.badge`):**
  - `Last X days` (`0–7` days remaining): `#FEE2E2` background, `#B91C1C` text.
  - `Closing Soon` (`8–30` days remaining): `#FEF3C7` background, `#B45309` text.
  - `Applications currently closed` (`.badge-closed`): `#F3F4F6` background, `#374151` text, `1px solid #D1D5DB` border; card button label updates to `"Official Page"`.
  - Cards with unconfirmed deadlines (`Check official website for current cycle`) omit countdowns and urgency badges.
- **Deadline Box & Verification Warning:**
  - `.deadline-box`: `#F3F4F6` background, `10px` radius, `10px 12px` padding, `JetBrains Mono` for deadline and `Last verified: YYYY-MM-DD`.
  - `.outdated-warning`: `#FEF3C7` background, `#B45309` text, `10px` radius, `8px 10px` padding when `last_verified` is older than 30 days (`"Details may be outdated, please re-verify"`) or when page text cites older cycle years (e.g., 2020–2024) without current-cycle dates (`"Page may be outdated, verify on the official site"`).
- **Status Banners (`.status-banner`, `10px` radius, `14px 16px` padding):**
  - `.status-banner.info`: `#DBEAFE` background, `#1D4ED8` text, `1px solid #93C5FD` border (search broadening explanations).
  - `.status-banner.warning`: `#FEF3C7` background, `#B45309` text, `1px solid #FCD34D` border (Serper quota/HTTP 429 fallback notices).
  - `.status-banner.official`: `#ECFDF5` background, `#0F5132` text, `1px solid #A7F3D0` border (official government scholarship portal callouts).
  - `.status-banner.error`: `#FEE2E2` background, `#B91C1C` text, `1px solid #FCA5A5` border (errors and empty verified-results states).
- **Results Filter Control (`.filter-select`):**
  - `Deadline within:` dropdown (`All`, `7 days`, `30 days`, `90 days`) aligned in the results header using standard input tokens (`1px solid #D1D5DB`, `10px` radius, `min-height: 44px`).

### Hero Full-Width Layout & Single Shared Card Component
- **Full-Width Hero (`.hero-intro`):** Badge, `<h1>` headline (`Plus Jakarta Sans`, `700`, `clamp(2rem, 3.1vw, 2.75rem)`, `line-height: 1.15`, `letter-spacing: -0.02em`), and summary paragraph (`Inter`, `400`) span the full `1200px` container width (2-line desktop headline, 1–2 line lead, search form card directly below in the same width). Below `900px`, font sizes scale down cleanly (`clamp(1.55rem, 4.5vw, 2.1rem)` for `h1`) with zero horizontal overflow.
- **Single Shared Card Component (`.scholarship-card`):** All programmes — both search results and the 6 Pakistan flagship programmes (HEC, Fulbright, Chevening, DAAD, Commonwealth, Erasmus Mundus) — render once using the single unified `.scholarship-card` layout (deadline box, eligibility, required documents, collapsible `"Source text"` proof drawer with verbatim `source_snippet` and `source_url`, `"Apply on Official Site"` button) inside `.cards-grid`, with no duplicate compact preview row.

### Search Progress Steps & Motion Rules
- **Search Progress Stepper (`.search-progress`) & Collapsible Search Details (`.search-details`):** Displays real backend search stages (`Searching portals` -> `Fetching official pages` -> `Analyzing eligibility` -> optional `Broadening search`) plus evaluated URL traces (`.search-url-trace`, showing fetched status and acceptance/rejection reason for each discovered URL) in `#FFFFFF` card surface with `1px solid #E5E7EB` border and `#0F5132` active indicator. Once search finishes, `.search-details` collapses behind a compact clickable `"Search details"` summary line so result cards stay at the top.
- **Low-Results Official Portal Guidance (`.low-results-portal`):** Shown below the results grid when fewer than 3 verified cards are found, pairing the `"Try a broader field or another country"` hint with the target country's official government scholarship portal link.
- **Purposeful Motion (Vanilla CSS/JS only, disabled under `prefers-reduced-motion: reduce`):**
  - **Card Cursor Tilt & Hover Lift (`.scholarship-card`):** Subtle pointer-tracking 3D tilt (max `±4°`) paired with `-3px` hover lift on `(pointer: fine)` devices (disabled on touch).
  - **Scroll Reveal (`.scroll-reveal`):** Subtle vertical rise (`14px`) and opacity fade-in triggered via `IntersectionObserver`.
  - **Closing Soon Pulse:** `.badge-closing-soon` applies a gentle ring pulse (`#D97706` / `#FEF3C7`).
