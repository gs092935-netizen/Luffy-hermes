---
name: "Lumis AI Agent"
description: "Dark-first, tactile minimalist mobile UI system for Lumis, an autonomous AI agent with voice, routines, and app integrations."
---

## Overview

Lumis is an autonomous AI agent designed for fast, glanceable mobile control—handling email triage, research, inter-agent coordination, and automated routines. The interface evokes calm precision and trustworthy autonomy: deep charcoal surfaces keep long agent reports legible without glare, while warm amber accents highlight active voice calls, live notifications, and key agent status badges.

The visual style blends **Minimalism** and **Soft Glassmorphism**: floating pill navigation bars, generously rounded grouped list cards, high-contrast white action pills, and restrained hairline dividers.

## Colors

The palette pairs a deep neutral charcoal canvas with crisp off-white typography and a focused warm amber accent (`#F59E0B`), mirroring the reference mobile agent interface.

- **Primary (Action Pill):** High-contrast pure white (`#FFFFFF`) on dark surfaces for primary confirmation pills ("Done", active filter chips), with deep charcoal (`#121214`) text.
- **Accent (Amber):** Warm amber (`#F59E0B`) reserved for active voice-call buttons, notification toggles, and agent status badges.
- **Surfaces:** Step outward from `#121214` canvas ground to `#1D1D20` grouped cards and `#28282D` interactive pills/controls, avoiding pure `#000000`.

```yaml
colors:
  accent: "#F59E0B"
  on-accent: "#121214"
  success: "#22C55E"
  on-success: "#052E16"
  warning: "#F59E0B"
  on-warning: "#121214"
  dark:
    primary: "#FFFFFF"
    on-primary: "#121214"
    primary-container: "#2C2C32"
    on-primary-container: "#F4F4F6"
    secondary: "#F59E0B"
    on-secondary: "#121214"
    secondary-container: "#3B2B10"
    on-secondary-container: "#FCD34D"
    error: "#F87171"
    on-error: "#450A0A"
    background: "#121214"
    on-background: "#F4F4F6"
    surface: "#121214"
    surface-container-lowest: "#0D0D0F"
    surface-container-low: "#1D1D20"
    surface-container: "#242428"
    surface-container-high: "#2E2E34"
    surface-container-highest: "#3A3A42"
    on-surface: "#F4F4F6"
    on-surface-variant: "#9E9EA8"
    outline: "#52525B"
    outline-variant: "#2C2C32"
  light:
    primary: "#18181B"
    on-primary: "#FFFFFF"
    primary-container: "#E4E4E7"
    on-primary-container: "#18181B"
    secondary: "#B45309"
    on-secondary: "#FFFFFF"
    secondary-container: "#FEF3C7"
    on-secondary-container: "#78350F"
    error: "#DC2626"
    on-error: "#FFFFFF"
    background: "#FAFAFA"
    on-background: "#18181B"
    surface: "#FAFAFA"
    surface-container-lowest: "#FFFFFF"
    surface-container-low: "#F4F4F5"
    surface-container: "#E4E4E7"
    surface-container-high: "#D4D4D8"
    surface-container-highest: "#C4C4C9"
    on-surface: "#18181B"
    on-surface-variant: "#52525B"
    outline: "#71717A"
    outline-variant: "#E4E4E7"
```

## Typography

Lumis pairs **Mulish** for crisp geometric headings and screen titles with **Instrument Sans** for highly legible mobile body copy, status reports, and list rows, plus **Spline Sans Mono** for timestamps, version numbers, and technical metadata.

```yaml
typography:
  display-lg:
    fontFamily: "Mulish"
    fontSize: 36px
    fontWeight: 700
    lineHeight: 42px
    letterSpacing: -0.5px
  display-lg-mobile:
    fontFamily: "Mulish"
    fontSize: 28px
    fontWeight: 700
    lineHeight: 34px
    letterSpacing: -0.4px
  headline-lg:
    fontFamily: "Mulish"
    fontSize: 24px
    fontWeight: 700
    lineHeight: 30px
    letterSpacing: -0.3px
  headline-lg-mobile:
    fontFamily: "Mulish"
    fontSize: 22px
    fontWeight: 700
    lineHeight: 28px
    letterSpacing: -0.25px
  headline-md:
    fontFamily: "Mulish"
    fontSize: 18px
    fontWeight: 600
    lineHeight: 24px
    letterSpacing: -0.15px
  title-md:
    fontFamily: "Instrument Sans"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 22px
    letterSpacing: 0px
  body-lg:
    fontFamily: "Instrument Sans"
    fontSize: 15px
    fontWeight: 400
    lineHeight: 22px
    letterSpacing: 0px
  body-md:
    fontFamily: "Instrument Sans"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0px
  body-sm:
    fontFamily: "Instrument Sans"
    fontSize: 13px
    fontWeight: 400
    lineHeight: 18px
    letterSpacing: 0px
  label-lg:
    fontFamily: "Instrument Sans"
    fontSize: 14px
    fontWeight: 600
    lineHeight: 18px
    letterSpacing: 0px
  label-md:
    fontFamily: "Instrument Sans"
    fontSize: 13px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0.1px
  label-sm:
    fontFamily: "Instrument Sans"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0.2px
  mono-sm:
    fontFamily: "Spline Sans Mono"
    fontSize: 12px
    fontWeight: 400
    lineHeight: 16px
    letterSpacing: 0px
```

## Layout & Spacing

Mobile-first **Fluid Grid** (`390px` viewport) built on a strict `4px` / `8px` spacing rhythm. Page margins are `16px`, grouped setting cards use `16px` horizontal padding and `14px` vertical row padding, and floating top/bottom bars sit `16px` inset from the viewport edges with generous clearance for scrollable content beneath.

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 12px
  gutter-lg: 16px
  gutter-xl: 24px
  section: 28px
  page-margin: 16px
```

## Elevation & Depth

Hierarchy relies on **Tonal Layers** and **Soft Glassmorphism**:
- Ground (`#121214`) sits behind grouped dark cards (`#1D1D20`) with subtle `1px` `outline-variant` borders (`#2C2C32`) and zero drop shadows.
- Floating navigation pills and the bottom chat composer use translucent elevated charcoal (`surface-container-high`) with subtle backdrop blur and crisp `1px` edge definition so scrolling messages pass cleanly underneath.

## Shapes

Generously rounded organic geometry matching modern iOS/Android agent apps:
- Grouped list cards and chat bubbles use `16px`–`20px` corners.
- Interactive buttons, filter chips, switches, avatars, and floating navigation bars use `full` (`9999px`) pill geometry.

```yaml
rounded:
  sm: 8px
  DEFAULT: 12px
  md: 16px
  lg: 20px
  xl: 24px
  full: 9999px
```

## Motion & Micro-interaction

Motion is crisp, tactile, and understated. Toggles, pill presses, and filter chips respond immediately (`120ms`), while sheets and profile views decelerate smoothly (`220ms`). Nothing loops decoratively.

```yaml
motion:
  state-change:
    duration: 120ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 220ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
  surface-exit:
    duration: 160ms
    delay: 0ms
    timingFunction: cubic-bezier(0.3, 0, 1, 1)
```

## Voice & Content Strategy

- **Tone of voice:** Direct, helpful, and conversational—clear status updates without robotic filler.
- **Capitalisation:** Sentence case for section headers, list rows, and helper text; concise title case for app/plugin names.
- **Terminology:** Refer to the assistant as an **Agent** or **Bot** (`Lumis`), automated tasks as **Routines**, capabilities as **Skills**, and external integrations as **Plugins** / **Apps**.
- **Button labels:** Short verb-first or state-clear labels (`Connect`, `Connected`, `Edit`, `Done`).
- **Numbers & time:** Use `tabular-nums` for percentages (`27%`), badge counts (`1`, `7 connected`), and timestamps (`11:15 AM IST`).

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Chip** → `@components/chip.html` — `chip-action`, `chip-input`, `chip-with-icon`
- **Input Field** → `@components/input-field.html` — `input-field-text`, `input-field-icon`
- **Toggle** → `@components/toggle.html` — `toggle-standard`, `toggle-label`, `toggle-description`
