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
